import asyncio
import json
import os
import shutil
import subprocess
import time
import uuid
from math import ceil
from pathlib import Path
from datetime import datetime, timedelta, timezone
from .config import settings
from .db import connect, now_iso
from .auth import consume_demo_reservation, release_demo_after_processing_error


semaphore = asyncio.Semaphore(settings.max_jobs)
active_downloads: set[str] = set()


def ffmpeg_binary() -> str:
    configured = os.getenv("DATASWIPE_FFMPEG")
    if configured:
        return configured
    system = shutil.which("ffmpeg")
    if system:
        return system
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:
        raise RuntimeError("FFmpeg is not installed") from exc


def run(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, check=False)


def update_progress(dataset_id: str, progress: float, phase: str, current: int, total: int):
    with connect() as db:
        db.execute(
            "UPDATE datasets SET progress=?,processing_phase=?,stage_current=?,stage_total=?,updated_at=? WHERE id=?",
            (max(0, min(progress, 0.99)), phase, current, total, now_iso(), dataset_id),
        )


def extract_with_progress(ffmpeg: str, source: Path, pattern: Path, interval: float, duration: float, callback) -> None:
    command = [ffmpeg, "-hide_banner", "-loglevel", "error", "-i", str(source), "-vf", f"fps=1/{interval}", "-q:v", "2", "-progress", "pipe:1", "-nostats", str(pattern)]
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    last_update = 0.0
    assert process.stdout is not None
    for line in process.stdout:
        key, _, value = line.strip().partition("=")
        if key != "out_time":
            continue
        try:
            hours, minutes, seconds = value.split(":")
            elapsed = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
        except (ValueError, TypeError):
            continue
        now = time.monotonic()
        if now - last_update >= 0.4:
            callback(min(1.0, elapsed / max(duration, 0.001)), max(0, round(elapsed / interval)))
            last_update = now
    _, stderr = process.communicate()
    if process.returncode:
        raise RuntimeError("FFmpeg could not extract frames from a video: " + (stderr or "unknown error")[-160:])
    callback(1.0, max(0, round(duration / interval)))


def probe(path: Path) -> dict:
    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        result = run([ffprobe, "-v", "error", "-show_entries", "format=duration", "-show_entries", "stream=width,height", "-select_streams", "v:0", "-of", "json", str(path)])
        if result.returncode:
            raise RuntimeError("The uploaded file is not a readable video")
        data = json.loads(result.stdout)
        stream = (data.get("streams") or [{}])[0]
        return {"duration": float(data.get("format", {}).get("duration") or 0), "width": stream.get("width"), "height": stream.get("height")}
    try:
        import imageio_ffmpeg
        reader = imageio_ffmpeg.read_frames(str(path), pix_fmt="rgb24")
        metadata = next(reader)
        reader.close()
        width, height = metadata.get("size") or (None, None)
        return {"duration": float(metadata.get("duration") or 0), "width": width, "height": height}
    except Exception as exc:
        raise RuntimeError("The uploaded file is not a readable video") from exc


async def process_dataset(dataset_id: str):
    async with semaphore:
        await asyncio.to_thread(_process_dataset, dataset_id)


def _process_dataset(dataset_id: str):
    root = settings.data_dir / "datasets" / dataset_id
    frames_dir, thumbs_dir = root / "frames", root / "thumbs"
    frames_dir.mkdir(parents=True, exist_ok=True)
    thumbs_dir.mkdir(parents=True, exist_ok=True)
    with connect() as db:
        row = db.execute("SELECT interval_sec,owner_type,owner_id FROM datasets WHERE id=?", (dataset_id,)).fetchone()
        videos = db.execute("SELECT * FROM videos WHERE dataset_id=? ORDER BY created_at", (dataset_id,)).fetchall()
        if not row or not videos:
            return
        interval = row["interval_sec"]
        db.execute("UPDATE datasets SET status='processing',progress=0,processing_phase='preparing',stage_current=0,stage_total=0,error=NULL,updated_at=? WHERE id=?", (now_iso(), dataset_id))
    try:
        total = len(videos)
        prepared = []
        estimated_total = 0
        for video in videos:
            source = root / "uploads" / video["stored_name"]
            meta = probe(source)
            estimated = max(1, ceil(meta["duration"] / interval))
            estimated_total += estimated
            prepared.append((video, source, meta, estimated))
            with connect() as db:
                db.execute("UPDATE videos SET duration_sec=?,width=?,height=? WHERE id=?", (meta["duration"], meta["width"], meta["height"], video["id"]))
        completed_frames = 0
        for video_position, (video, source, meta, estimated) in enumerate(prepared):
            with connect() as db:
                db.execute("UPDATE videos SET status='processing' WHERE id=?", (video["id"],))
            prefix = video["id"]
            full_pattern = frames_dir / f"{prefix}_%08d.jpg"
            ffmpeg = ffmpeg_binary()
            def extraction_progress(fraction, current):
                overall = (video_position + fraction * 0.7) / total
                update_progress(dataset_id, overall, "extracting", completed_frames + current, estimated_total)
            extract_with_progress(ffmpeg, source, full_pattern, interval, meta["duration"], extraction_progress)
            extracted = sorted(frames_dir.glob(f"{prefix}_*.jpg"))
            for idx, frame_path in enumerate(extracted):
                thumb_path = thumbs_dir / frame_path.name
                thumb = run([ffmpeg, "-hide_banner", "-loglevel", "error", "-i", str(frame_path), "-vf", "scale=240:-2", "-q:v", "5", "-y", str(thumb_path)])
                if thumb.returncode:
                    raise RuntimeError("FFmpeg could not generate thumbnails")
                frame_id = uuid.uuid4().hex
                with connect() as db:
                    db.execute("INSERT OR IGNORE INTO frames(id,dataset_id,video_id,frame_index,filename,thumb_filename,timestamp_sec,updated_at) VALUES(?,?,?,?,?,?,?,?)", (frame_id, dataset_id, video["id"], idx, frame_path.name, thumb_path.name, idx * interval, now_iso()))
                if idx == len(extracted) - 1 or idx % 4 == 0:
                    overall = (video_position + 0.7 + 0.3 * ((idx + 1) / max(len(extracted), 1))) / total
                    update_progress(dataset_id, overall, "thumbnails", completed_frames + idx + 1, estimated_total)
            completed_frames += len(extracted)
            with connect() as db:
                db.execute("UPDATE videos SET status='ready' WHERE id=?", (video["id"],))
        with connect() as db:
            delete_after = (datetime.now(timezone.utc) + timedelta(seconds=settings.retention_seconds)).isoformat() if row["owner_type"] == "demo" else None
            db.execute("UPDATE datasets SET status='ready',progress=1,processing_phase='complete',stage_current=?,stage_total=?,delete_after=COALESCE(delete_after,?),updated_at=? WHERE id=?", (completed_frames, completed_frames, delete_after, now_iso(), dataset_id))
        if row["owner_type"] == "demo":
            consume_demo_reservation(row["owner_id"])
    except Exception as exc:
        with connect() as db:
            db.execute("UPDATE datasets SET status='error',error=?,updated_at=? WHERE id=?", (str(exc)[:300], now_iso(), dataset_id))
        if row and row["owner_type"] == "demo":
            release_demo_after_processing_error(row["owner_id"])


async def cleanup_loop():
    while True:
        try:
            with connect() as db:
                due = db.execute("""SELECT id,owner_type,owner_id FROM datasets
                    WHERE delete_after IS NOT NULL AND delete_after <= ? AND status != 'processing'
                    AND NOT (kind='item_transition' AND status IN ('uploading','queued'))""", (now_iso(),)).fetchall()
            for row in due:
                if row["id"] in active_downloads:
                    continue
                root = settings.data_dir / "datasets" / row["id"]
                shutil.rmtree(root, ignore_errors=True)
                with connect() as db:
                    db.execute("DELETE FROM label_history WHERE dataset_id=?", (row["id"],))
                    db.execute("DELETE FROM preference_history WHERE dataset_id=?", (row["id"],))
                    db.execute("DELETE FROM datasets WHERE id=?", (row["id"],))
                    if row["owner_type"] == "demo":
                        db.execute("DELETE FROM demo_sessions WHERE id=?", (row["owner_id"],))
        except Exception:
            pass
        await asyncio.sleep(60)
