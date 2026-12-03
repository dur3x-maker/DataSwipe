import asyncio
import csv
import io
import json
import shutil
import uuid
import zipfile
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from fastapi import BackgroundTasks, Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from .auth import AuthContext, consume_demo_reservation, ensure_demo_reservation, login, mark_demo_uploaded, release_demo_reservation, require_auth, start_demo
from .config import settings
from .db import connect, init_db, now_iso
from .worker import active_downloads, cleanup_loop, process_dataset


ALLOWED_EXTENSIONS = {".mp4", ".mov", ".m4v", ".webm", ".avi", ".mkv"}
ALLOWED_TYPES = {"video/mp4", "video/quicktime", "video/webm", "video/x-msvideo", "video/x-matroska", "application/octet-stream"}
PREFERENCE_EXTENSIONS = {".jsonl", ".csv"}


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    cleanup = asyncio.create_task(cleanup_loop())
    yield
    cleanup.cancel()


app = FastAPI(title="DataSwipe API", docs_url=None, redoc_url=None, lifespan=lifespan)


class LoginBody(BaseModel):
    username: str
    password: str


class DatasetBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    interval_sec: float = Field(default=2, ge=0.25, le=3600)
    kind: str = "video"
    left_category: str | None = None
    right_category: str | None = None


class LabelBody(BaseModel):
    label: str
    action_id: str = Field(min_length=8, max_length=100)


class PreferenceChoiceBody(BaseModel):
    choice: str
    action_id: str = Field(min_length=8, max_length=100)


def dataset_or_404(db, dataset_id, auth: AuthContext):
    row = db.execute(
        "SELECT * FROM datasets WHERE id=? AND owner_type=? AND owner_id=?",
        (dataset_id, auth.role, auth.subject),
    ).fetchone()
    if not row:
        raise HTTPException(404, "Dataset not found")
    return row


def stats(db, dataset):
    if dataset["kind"] in {"preference", "response", "classification"}:
        row = db.execute("SELECT COUNT(*) total, SUM(choice='A') a, SUM(choice='B') b, SUM(choice='SKIP') skipped, SUM(choice='UNLABELED') unlabeled FROM preferences WHERE dataset_id=?", (dataset["id"],)).fetchone()
        return {k: int(row[k] or 0) for k in ("total", "a", "b", "skipped", "unlabeled")}
    row = db.execute("SELECT COUNT(*) total, SUM(label='GOOD') good, SUM(label='BAD') bad, SUM(label='UNLABELED') unlabeled FROM frames WHERE dataset_id=?", (dataset["id"],)).fetchone()
    return {k: int(row[k] or 0) for k in ("total", "good", "bad", "unlabeled")}


def serialize_dataset(db, row):
    result = dict(row)
    result["stats"] = stats(db, row)
    result["videos"] = [] if row["kind"] != "video" else [dict(x) for x in db.execute("SELECT id,original_name,duration_sec,width,height,size_bytes,status,error FROM videos WHERE dataset_id=? ORDER BY created_at", (row["id"],))]
    return result


@app.get("/api/health")
def health():
    return {"ok": True}


@app.post("/api/login")
def api_login(body: LoginBody):
    return {"token": login(body.username, body.password), "role": "owner"}


@app.post("/api/demo/start")
def api_demo_start(request: Request):
    return {"token": start_demo(request), "role": "demo"}


@app.get("/api/session")
def session(auth: AuthContext = Depends(require_auth)):
    return {"role": auth.role}


@app.get("/api/datasets")
def list_datasets(auth: AuthContext = Depends(require_auth)):
    with connect() as db:
        rows = db.execute("SELECT * FROM datasets WHERE owner_type=? AND owner_id=? ORDER BY updated_at DESC", (auth.role, auth.subject))
        return [serialize_dataset(db, r) for r in rows]


@app.post("/api/datasets")
def create_dataset(body: DatasetBody, auth: AuthContext = Depends(require_auth)):
    if body.kind not in {"video", "preference", "response", "classification"}:
        raise HTTPException(422, "Dataset kind must be video, preference, or response")
    if body.kind == "classification" and (not body.left_category or not body.right_category or not body.left_category.strip() or not body.right_category.strip() or body.left_category.strip() == body.right_category.strip()):
        raise HTTPException(422, "Two distinct category names are required")
    if body.kind == "classification" and (len(body.left_category.strip()) > 80 or len(body.right_category.strip()) > 80):
        raise HTTPException(422, "Category names must be at most 80 characters")
    dataset_id = uuid.uuid4().hex
    now = now_iso()
    root = settings.data_dir / "datasets" / dataset_id / "uploads"
    with connect() as db:
        if not auth.is_owner:
            db.execute("BEGIN IMMEDIATE")
        if not auth.is_owner and db.execute("SELECT 1 FROM datasets WHERE owner_type='demo' AND owner_id=?", (auth.subject,)).fetchone():
            raise HTTPException(409, "This demo already has a dataset")
        root.mkdir(parents=True, exist_ok=True)
        db.execute("INSERT INTO datasets(id,name,interval_sec,kind,owner_type,owner_id,created_at,updated_at,left_category,right_category) VALUES(?,?,?,?,?,?,?,?,?,?)", (dataset_id, body.name.strip(), body.interval_sec, body.kind, auth.role, auth.subject, now, now, body.left_category.strip() if body.kind == "classification" else None, body.right_category.strip() if body.kind == "classification" else None))
        return serialize_dataset(db, dataset_or_404(db, dataset_id, auth))


@app.get("/api/datasets/{dataset_id}")
def get_dataset(dataset_id: str, auth: AuthContext = Depends(require_auth)):
    with connect() as db:
        return serialize_dataset(db, dataset_or_404(db, dataset_id, auth))


@app.post("/api/datasets/{dataset_id}/videos")
async def upload_videos(dataset_id: str, files: list[UploadFile] = File(...), auth: AuthContext = Depends(require_auth)):
    if not auth.is_owner:
        ensure_demo_reservation(auth.subject)
        if len(files) != 1:
            release_demo_reservation(auth.subject)
            raise HTTPException(400, "Demo accepts exactly one video")
    with connect() as db:
        if not auth.is_owner:
            db.execute("BEGIN IMMEDIATE")
        dataset = dataset_or_404(db, dataset_id, auth)
        if dataset["kind"] != "video":
            raise HTTPException(400, "This dataset accepts a JSONL or CSV preference file")
        video_count = db.execute("SELECT COUNT(*) FROM videos WHERE dataset_id=?", (dataset_id,)).fetchone()[0]
        if not auth.is_owner:
            if dataset["status"] == "uploading":
                raise HTTPException(409, "A demo upload is already in progress")
            if video_count:
                raise HTTPException(409, "Demo accepts only one uploaded video")
            db.execute("UPDATE datasets SET status='uploading',updated_at=? WHERE id=?", (now_iso(), dataset_id))
    uploaded = []
    try:
        for file in files:
            used_bytes = sum(p.stat().st_size for p in settings.data_dir.rglob("*") if p.is_file())
            if used_bytes >= settings.max_disk_bytes:
                raise HTTPException(507, "Server storage limit reached")
            extension = Path(file.filename or "").suffix.lower()
            if extension not in ALLOWED_EXTENSIONS or (file.content_type and file.content_type not in ALLOWED_TYPES):
                raise HTTPException(415, "Unsupported video format")
            video_id = uuid.uuid4().hex
            stored_name = video_id + extension
            destination = settings.data_dir / "datasets" / dataset_id / "uploads" / stored_name
            total = 0
            with destination.open("wb") as output:
                while chunk := await file.read(1024 * 1024):
                    total += len(chunk)
                    upload_limit = settings.max_upload_bytes if auth.is_owner else settings.demo_max_upload_bytes
                    if total > upload_limit:
                        raise HTTPException(413, "Video exceeds the upload limit")
                    if used_bytes + total > settings.max_disk_bytes:
                        raise HTTPException(507, "Server storage limit reached")
                    output.write(chunk)
            with connect() as db:
                db.execute("INSERT INTO videos(id,dataset_id,original_name,stored_name,size_bytes,created_at) VALUES(?,?,?,?,?,?)", (video_id, dataset_id, Path(file.filename or "video").name[:200], stored_name, total, now_iso()))
                demo_deadline = (datetime.now(timezone.utc) + timedelta(seconds=settings.retention_seconds)).isoformat() if not auth.is_owner else None
                db.execute("UPDATE datasets SET status='draft',delete_after=COALESCE(delete_after,?),updated_at=? WHERE id=?", (demo_deadline, now_iso(), dataset_id))
            if not auth.is_owner:
                mark_demo_uploaded(auth.subject)
            uploaded.append({"id": video_id, "name": file.filename, "size_bytes": total})
    except Exception:
        if 'destination' in locals():
            destination.unlink(missing_ok=True)
        if not auth.is_owner:
            with connect() as db:
                db.execute("UPDATE datasets SET status='draft',updated_at=? WHERE id=? AND owner_type='demo' AND owner_id=?", (now_iso(), dataset_id, auth.subject))
            release_demo_reservation(auth.subject)
        raise
    return uploaded


@app.post("/api/datasets/{dataset_id}/process")
async def start_processing(dataset_id: str, background_tasks: BackgroundTasks, auth: AuthContext = Depends(require_auth)):
    with connect() as db:
        dataset = dataset_or_404(db, dataset_id, auth)
        if dataset["kind"] != "video":
            raise HTTPException(400, "Preference datasets do not require video processing")
        count = db.execute("SELECT COUNT(*) FROM videos WHERE dataset_id=?", (dataset_id,)).fetchone()[0]
        if not count:
            raise HTTPException(400, "Upload at least one video")
        if dataset["status"] == "ready":
            return {"status": "ready"}
        if dataset["status"] == "processing":
            return {"status": "processing"}
        if not auth.is_owner and count != 1:
            raise HTTPException(400, "Demo requires exactly one video")
        db.execute("UPDATE datasets SET status='queued',error=NULL,updated_at=? WHERE id=?", (now_iso(), dataset_id))
    if not auth.is_owner:
        ensure_demo_reservation(auth.subject)
    background_tasks.add_task(process_dataset, dataset_id)
    return {"status": "queued"}


@app.get("/api/datasets/{dataset_id}/frames")
def list_frames(dataset_id: str, auth: AuthContext = Depends(require_auth)):
    with connect() as db:
        dataset = dataset_or_404(db, dataset_id, auth)
        if dataset["kind"] != "video":
            raise HTTPException(400, "This is a preference dataset")
        rows = db.execute("SELECT id,video_id,frame_index,filename,timestamp_sec,label,updated_at FROM frames WHERE dataset_id=? ORDER BY video_id,frame_index", (dataset_id,)).fetchall()
        return [dict(r) for r in rows]


def parse_preference_file(filename: str, raw: bytes, kind: str = "preference") -> list[tuple[str, str, str]]:
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(400, "The preference file must be UTF-8 encoded")
    extension = Path(filename).suffix.lower()
    records: list[tuple[str, str, str]] = []
    if extension == ".jsonl":
        for line_number, line in enumerate(text.splitlines(), 1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                raise HTTPException(400, f"Invalid JSON on line {line_number}")
            records.append(validate_preference_record(record, f"line {line_number}", kind))
    elif extension == ".csv":
        reader = csv.DictReader(io.StringIO(text))
        required = {"text"} if kind == "classification" else {"prompt", "completion"} if kind == "response" else {"prompt", "response_a", "response_b"}
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise HTTPException(400, f"CSV must contain {', '.join(sorted(required))} columns")
        for row_number, record in enumerate(reader, 2):
            records.append(validate_preference_record(record, f"row {row_number}", kind))
    else:
        raise HTTPException(415, "Preference import accepts JSONL or CSV")
    if not records:
        raise HTTPException(400, "The preference file contains no records")
    return records


def validate_preference_record(record, location: str, kind: str = "preference") -> tuple[str, str, str]:
    if not isinstance(record, dict):
        raise HTTPException(400, f"Preference record at {location} must be an object")
    values = []
    for field in (("text",) if kind == "classification" else ("prompt", "completion") if kind == "response" else ("prompt", "response_a", "response_b")):
        value = record.get(field)
        if not isinstance(value, str) or not value.strip():
            raise HTTPException(400, f"{field} at {location} must be a non-empty string")
        values.append(value if kind == "classification" else value.strip())
    return (values[0], "", "") if kind == "classification" else (values[0], values[1], "") if kind == "response" else tuple(values)


@app.post("/api/datasets/{dataset_id}/preferences/import")
async def import_preferences(dataset_id: str, file: UploadFile = File(...), auth: AuthContext = Depends(require_auth)):
    filename = Path(file.filename or "").name
    if Path(filename).suffix.lower() not in PREFERENCE_EXTENSIONS:
        raise HTTPException(415, "Preference import accepts JSONL or CSV")
    if not auth.is_owner:
        ensure_demo_reservation(auth.subject)
    with connect() as db:
        if not auth.is_owner:
            db.execute("BEGIN IMMEDIATE")
        dataset = dataset_or_404(db, dataset_id, auth)
        if dataset["kind"] not in {"preference", "response", "classification"}:
            raise HTTPException(400, "This dataset accepts video files")
        if dataset["status"] == "uploading":
            raise HTTPException(409, "An import is already in progress")
        if db.execute("SELECT 1 FROM preferences WHERE dataset_id=? LIMIT 1", (dataset_id,)).fetchone():
            raise HTTPException(409, "This preference dataset already contains records")
        db.execute("UPDATE datasets SET status='uploading',updated_at=? WHERE id=?", (now_iso(), dataset_id))
    try:
        total = 0
        content = bytearray()
        used_bytes = sum(path.stat().st_size for path in settings.data_dir.rglob("*") if path.is_file())
        if used_bytes >= settings.max_disk_bytes:
            raise HTTPException(507, "Server storage limit reached")
        upload_limit = settings.max_upload_bytes if auth.is_owner else settings.demo_max_upload_bytes
        while chunk := await file.read(1024 * 1024):
            total += len(chunk)
            if total > upload_limit:
                raise HTTPException(413, "Preference file exceeds the upload limit")
            if used_bytes + total > settings.max_disk_bytes:
                raise HTTPException(507, "Server storage limit reached")
            content.extend(chunk)
        records = parse_preference_file(filename, bytes(content), dataset["kind"])
        now = now_iso()
        deadline = (datetime.now(timezone.utc) + timedelta(seconds=settings.retention_seconds)).isoformat() if not auth.is_owner else None
        with connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM preferences WHERE dataset_id=? LIMIT 1", (dataset_id,)).fetchone():
                raise HTTPException(409, "This preference dataset already contains records")
            db.executemany(
                "INSERT INTO preferences(id,dataset_id,position,prompt,response_a,response_b,updated_at) VALUES(?,?,?,?,?,?,?)",
                [(uuid.uuid4().hex, dataset_id, position, *record, now) for position, record in enumerate(records)],
            )
            db.execute("UPDATE datasets SET status='ready',progress=1,stage_current=?,stage_total=?,delete_after=COALESCE(delete_after,?),updated_at=? WHERE id=?", (len(records), len(records), deadline, now, dataset_id))
        if not auth.is_owner:
            mark_demo_uploaded(auth.subject)
            consume_demo_reservation(auth.subject)
        return {"imported": len(records), "filename": filename}
    except Exception:
        with connect() as db:
            db.execute("UPDATE datasets SET status='draft',updated_at=? WHERE id=? AND NOT EXISTS (SELECT 1 FROM preferences WHERE dataset_id=?)", (now_iso(), dataset_id, dataset_id))
        if not auth.is_owner:
            release_demo_reservation(auth.subject)
        raise


@app.get("/api/datasets/{dataset_id}/preferences")
def list_preferences(dataset_id: str, auth: AuthContext = Depends(require_auth)):
    with connect() as db:
        dataset = dataset_or_404(db, dataset_id, auth)
        if dataset["kind"] not in {"preference", "response", "classification"}:
            raise HTTPException(400, "This is a video dataset")
        rows = db.execute("SELECT id,position,prompt,response_a,response_b,choice,updated_at FROM preferences WHERE dataset_id=? ORDER BY position", (dataset_id,)).fetchall()
        return [dict(row) for row in rows]


@app.put("/api/datasets/{dataset_id}/preferences/{preference_id}/choice")
def set_preference_choice(dataset_id: str, preference_id: str, body: PreferenceChoiceBody, auth: AuthContext = Depends(require_auth)):
    if body.choice not in {"A", "B", "SKIP", "UNLABELED"}:
        raise HTTPException(422, "Choice must be A, B, SKIP, or UNLABELED")
    with connect() as db:
        dataset = dataset_or_404(db, dataset_id, auth)
        if dataset["kind"] not in {"preference", "response", "classification"}:
            raise HTTPException(400, "This is a video dataset")
        existing_action = db.execute("SELECT new_choice FROM preference_history WHERE action_id=?", (body.action_id,)).fetchone()
        if existing_action:
            return {"choice": existing_action["new_choice"], "saved": True}
        item = db.execute("SELECT choice FROM preferences WHERE id=? AND dataset_id=?", (preference_id, dataset_id)).fetchone()
        if not item:
            raise HTTPException(404, "Preference pair not found")
        now = now_iso()
        db.execute("UPDATE preferences SET choice=?,updated_at=? WHERE id=?", (body.choice, now, preference_id))
        db.execute("INSERT INTO preference_history(dataset_id,preference_id,previous_choice,new_choice,action_id,created_at) VALUES(?,?,?,?,?,?)", (dataset_id, preference_id, item["choice"], body.choice, body.action_id, now))
        if auth.is_owner:
            db.execute("UPDATE datasets SET updated_at=?,delete_after=NULL WHERE id=?", (now, dataset_id))
        else:
            db.execute("UPDATE datasets SET updated_at=? WHERE id=?", (now, dataset_id))
    return {"choice": body.choice, "saved": True}


@app.get("/media/{dataset_id}/{kind}/{frame_id}")
def media(dataset_id: str, kind: str, frame_id: str, auth: AuthContext = Depends(require_auth)):
    if kind not in {"frame", "thumb"}:
        raise HTTPException(404)
    with connect() as db:
        dataset = dataset_or_404(db, dataset_id, auth)
        if dataset["kind"] != "video":
            raise HTTPException(400, "This is a preference dataset")
        row = db.execute("SELECT filename,thumb_filename FROM frames WHERE id=? AND dataset_id=?", (frame_id, dataset_id)).fetchone()
        if not row:
            raise HTTPException(404)
    folder, name = ("frames", row["filename"]) if kind == "frame" else ("thumbs", row["thumb_filename"])
    path = settings.data_dir / "datasets" / dataset_id / folder / name
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=31536000, immutable"})


@app.put("/api/datasets/{dataset_id}/frames/{frame_id}/label")
def set_label(dataset_id: str, frame_id: str, body: LabelBody, auth: AuthContext = Depends(require_auth)):
    if body.label not in {"GOOD", "BAD", "UNLABELED"}:
        raise HTTPException(422, "Invalid label")
    with connect() as db:
        dataset = dataset_or_404(db, dataset_id, auth)
        if dataset["kind"] != "video":
            raise HTTPException(400, "This is a preference dataset")
        existing_action = db.execute("SELECT new_label FROM label_history WHERE action_id=?", (body.action_id,)).fetchone()
        if existing_action:
            return {"label": existing_action["new_label"], "saved": True}
        frame = db.execute("SELECT label FROM frames WHERE id=? AND dataset_id=?", (frame_id, dataset_id)).fetchone()
        if not frame:
            raise HTTPException(404, "Frame not found")
        db.execute("UPDATE frames SET label=?,updated_at=? WHERE id=?", (body.label, now_iso(), frame_id))
        db.execute("INSERT INTO label_history(dataset_id,frame_id,previous_label,new_label,action_id,created_at) VALUES(?,?,?,?,?,?)", (dataset_id, frame_id, frame["label"], body.label, body.action_id, now_iso()))
        if auth.is_owner:
            db.execute("UPDATE datasets SET updated_at=?,delete_after=NULL WHERE id=?", (now_iso(), dataset_id))
        else:
            db.execute("UPDATE datasets SET updated_at=? WHERE id=?", (now_iso(), dataset_id))
    return {"label": body.label, "saved": True}


@app.post("/api/datasets/{dataset_id}/undo")
def undo(dataset_id: str, auth: AuthContext = Depends(require_auth)):
    with connect() as db:
        dataset = dataset_or_404(db, dataset_id, auth)
        if dataset["kind"] in {"preference", "response", "classification"}:
            action = db.execute("SELECT * FROM preference_history WHERE dataset_id=? ORDER BY id DESC LIMIT 1", (dataset_id,)).fetchone()
            if not action:
                raise HTTPException(409, "Nothing to undo")
            db.execute("UPDATE preferences SET choice=?,updated_at=? WHERE id=?", (action["previous_choice"], now_iso(), action["preference_id"]))
            db.execute("DELETE FROM preference_history WHERE id=?", (action["id"],))
            return {"preference_id": action["preference_id"], "choice": action["previous_choice"]}
        action = db.execute("SELECT * FROM label_history WHERE dataset_id=? ORDER BY id DESC LIMIT 1", (dataset_id,)).fetchone()
        if not action:
            raise HTTPException(409, "Nothing to undo")
        db.execute("UPDATE frames SET label=?,updated_at=? WHERE id=?", (action["previous_label"], now_iso(), action["frame_id"]))
        db.execute("DELETE FROM label_history WHERE id=?", (action["id"],))
        return {"frame_id": action["frame_id"], "label": action["previous_label"]}


def export_rows(db, dataset_id):
    return [dict(r) for r in db.execute("SELECT id frame_id,filename,video_id,timestamp_sec,label FROM frames WHERE dataset_id=? ORDER BY video_id,frame_index", (dataset_id,))]


def make_csv(rows):
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=["frame_id", "filename", "video_id", "timestamp_sec", "label"])
    writer.writeheader(); writer.writerows(rows)
    return output.getvalue()


def preference_export_rows(db, dataset_id):
    rows = db.execute("SELECT prompt,response_a,response_b,choice FROM preferences WHERE dataset_id=? AND choice IN ('A','B') ORDER BY position", (dataset_id,)).fetchall()
    return [
        {
            "prompt": row["prompt"],
            "chosen": row["response_a"] if row["choice"] == "A" else row["response_b"],
            "rejected": row["response_b"] if row["choice"] == "A" else row["response_a"],
        }
        for row in rows
    ]


def response_export_rows(db, dataset_id):
    return [{"prompt": row["prompt"], "completion": row["response_a"], "label": row["choice"] == "B"}
            for row in db.execute("SELECT prompt,response_a,choice FROM preferences WHERE dataset_id=? AND choice IN ('A','B') ORDER BY position", (dataset_id,))]


def classification_export_rows(db, dataset):
    return [{"text": row["prompt"], "label": dataset["left_category"] if row["choice"] == "A" else dataset["right_category"]}
            for row in db.execute("SELECT prompt,choice FROM preferences WHERE dataset_id=? AND choice IN ('A','B') ORDER BY position", (dataset["id"],))]


def make_preference_csv(rows, kind="preference"):
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=["text", "label"] if kind == "classification" else ["prompt", "completion", "label"] if kind == "response" else ["prompt", "chosen", "rejected"])
    writer.writeheader()
    writer.writerows(({**row, "label": str(row["label"]).lower()} for row in rows) if kind == "response" else rows)
    return output.getvalue()


def arm_deletion(dataset_id: str):
    deadline = datetime.now(timezone.utc) + timedelta(seconds=settings.retention_seconds)
    with connect() as db:
        db.execute("UPDATE datasets SET delete_after=COALESCE(delete_after,?) WHERE id=?", (deadline.isoformat(), dataset_id))


@app.get("/api/datasets/{dataset_id}/export.csv")
def export_csv(dataset_id: str, background_tasks: BackgroundTasks, auth: AuthContext = Depends(require_auth)):
    with connect() as db:
        dataset = dataset_or_404(db, dataset_id, auth)
        content = make_preference_csv(preference_export_rows(db, dataset_id)) if dataset["kind"] == "preference" else make_preference_csv(response_export_rows(db, dataset_id), "response") if dataset["kind"] == "response" else make_preference_csv(classification_export_rows(db, dataset), "classification") if dataset["kind"] == "classification" else make_csv(export_rows(db, dataset_id))
    background_tasks.add_task(arm_deletion, dataset_id)
    return StreamingResponse(iter([content.encode()]), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="dataswipe-{dataset_id[:8]}.csv"'})


@app.get("/api/datasets/{dataset_id}/export.jsonl")
def export_jsonl(dataset_id: str, background_tasks: BackgroundTasks, auth: AuthContext = Depends(require_auth)):
    with connect() as db:
        dataset = dataset_or_404(db, dataset_id, auth)
        if dataset["kind"] not in {"preference", "response", "classification"}:
            raise HTTPException(400, "JSONL export is available for text datasets")
        rows = classification_export_rows(db, dataset) if dataset["kind"] == "classification" else response_export_rows(db, dataset_id) if dataset["kind"] == "response" else preference_export_rows(db, dataset_id)
        content = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    background_tasks.add_task(arm_deletion, dataset_id)
    return StreamingResponse(iter([content.encode()]), media_type="application/jsonl", headers={"Content-Disposition": f'attachment; filename="dataswipe-{dataset_id[:8]}.jsonl"'})


@app.get("/api/datasets/{dataset_id}/export.zip")
def export_zip(dataset_id: str, background_tasks: BackgroundTasks, auth: AuthContext = Depends(require_auth)):
    root = settings.data_dir / "datasets" / dataset_id
    exports = root / "exports"; exports.mkdir(exist_ok=True)
    archive = exports / "dataset.zip"
    with connect() as db:
        dataset_row = dataset_or_404(db, dataset_id, auth)
        if dataset_row["kind"] != "video":
            raise HTTPException(400, "ZIP export is available for video datasets")
        dataset = serialize_dataset(db, dataset_row); rows = export_rows(db, dataset_id)
    manifest = {"format_version": 1, "dataset": {"id": dataset_id, "name": dataset["name"], "interval_sec": dataset["interval_sec"], "created_at": dataset["created_at"]}, "videos": dataset["videos"], "statistics": dataset["stats"], "structure": {"frames": "frames/", "labels": "labels.csv"}}
    active_downloads.add(dataset_id)
    try:
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            zf.writestr("labels.csv", make_csv(rows)); zf.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False))
            for row in rows:
                path = root / "frames" / row["filename"]
                if path.exists(): zf.write(path, f"frames/{row['filename']}")
    finally:
        active_downloads.discard(dataset_id)
    background_tasks.add_task(arm_deletion, dataset_id)
    return FileResponse(archive, filename=f"dataswipe-{dataset_id[:8]}.zip", background=background_tasks)


@app.post("/api/datasets/{dataset_id}/keep")
def cancel_deletion(dataset_id: str, auth: AuthContext = Depends(require_auth)):
    if not auth.is_owner:
        raise HTTPException(403, "Demo retention cannot be extended")
    with connect() as db:
        dataset_or_404(db, dataset_id, auth); db.execute("UPDATE datasets SET delete_after=NULL WHERE id=?", (dataset_id,))
    return {"delete_after": None}


@app.delete("/api/datasets/{dataset_id}")
def delete_dataset(dataset_id: str, auth: AuthContext = Depends(require_auth)):
    with connect() as db:
        row = dataset_or_404(db, dataset_id, auth)
        if row["status"] == "processing" or dataset_id in active_downloads:
            raise HTTPException(409, "Dataset is busy")
        db.execute("DELETE FROM label_history WHERE dataset_id=?", (dataset_id,))
        db.execute("DELETE FROM preference_history WHERE dataset_id=?", (dataset_id,))
        db.execute("DELETE FROM datasets WHERE id=?", (dataset_id,))
        if not auth.is_owner:
            db.execute("DELETE FROM demo_sessions WHERE id=?", (auth.subject,))
    if not auth.is_owner:
        release_demo_reservation(auth.subject)
    shutil.rmtree(settings.data_dir / "datasets" / dataset_id, ignore_errors=True)
    return {"deleted": True}
