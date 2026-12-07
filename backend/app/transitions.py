import csv
import io
import json
import re
import shutil
import subprocess
import tempfile
import unicodedata
import uuid
import zipfile
from bisect import bisect_right
from datetime import datetime, timedelta, timezone
from math import isfinite
from pathlib import Path

from .auth import consume_demo_reservation, release_demo_after_processing_error
from .config import settings
from .db import connect, now_iso
from .worker import ffmpeg_binary, run, update_progress

CLASSES = ("NEW_ITEM", "SAME_ITEM", "NO_PRODUCT", "UNCERTAIN")
MAX_CARDS = 10_000
MAX_MANIFEST_BYTES = 10 * 1024 * 1024
CLIP_MS = 8000
FRAME_OFFSETS = (-3000, -2000, -1000, 1000, 2000, 3000)


def source_key(filename):
    return unicodedata.normalize("NFC", filename)


def parse_manifest(filename, content):
    try:
        text = content.decode("utf-8-sig")
        extension = Path(filename).suffix.lower()
        if extension == ".json":
            document = json.loads(text)
            if isinstance(document, dict):
                if document.get("schema_version", 1) != 1:
                    raise ValueError("Unsupported manifest schema_version")
                document = document.get("candidates")
            if not isinstance(document, list):
                raise ValueError("JSON must contain a candidates array")
            records = document
        elif extension == ".csv":
            reader = csv.DictReader(io.StringIO(text), strict=True)
            required = {"video_id", "candidate_ms", "external_candidate_id", "source"}
            if not reader.fieldnames or not required.issubset(reader.fieldnames):
                raise ValueError("CSV requires video_id, candidate_ms, external_candidate_id, source")
            records = reader
        else:
            raise ValueError("Choose a JSON or CSV candidate manifest")

        result, seen = [], set()
        for number, row in enumerate(records, 1):
            if number > MAX_CARDS:
                raise ValueError(f"Manifest exceeds {MAX_CARDS:,} candidates")
            if not isinstance(row, dict) or None in row:
                raise ValueError(f"Invalid candidate #{number}")
            fields = {}
            for name in ("video_id", "external_candidate_id", "source"):
                value = row.get(name)
                if not isinstance(value, str) or not value.strip() or len(value) > 250:
                    raise ValueError(f"Candidate #{number} requires a valid {name}")
                fields[name] = value.strip() if name != "video_id" else source_key(value)
            timestamp = row.get("candidate_ms")
            if extension == ".csv" and isinstance(timestamp, str) and re.fullmatch(r"[0-9]{1,14}", timestamp):
                timestamp = int(timestamp)
            if type(timestamp) is not int or timestamp < 0:
                raise ValueError(f"Candidate #{number} requires a nonnegative integer candidate_ms")
            if fields["external_candidate_id"] in seen:
                raise ValueError(f"Duplicate candidate ID at candidate #{number}")
            seen.add(fields["external_candidate_id"])
            transcript = row.get("transcript")
            if transcript is not None and (not isinstance(transcript, str) or len(transcript) > 16_000):
                raise ValueError(f"Invalid transcript at candidate #{number}")
            result.append(dict(fields, candidate_ms=timestamp, transcript=transcript or None))
        if not result:
            raise ValueError("The manifest contains no candidates")
        return result
    except (UnicodeDecodeError, csv.Error, json.JSONDecodeError) as exc:
        raise ValueError("Invalid UTF-8 JSON or CSV candidate manifest") from exc


def video_info(path):
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise RuntimeError("FFprobe is required for Item Transition")
    result = run([ffprobe, "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)])
    if result.returncode:
        raise RuntimeError("The uploaded file is not a readable video")
    info = json.loads(result.stdout)
    video = next((s for s in info["streams"] if s["codec_type"] == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    audio = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
    duration = float(info.get("format", {}).get("duration") or 0)
    if not video or not isfinite(duration) or duration < 0.001:
        raise RuntimeError("The file has no video stream or usable duration")
    return video, audio, int(duration * 1000)


def check_disk(root):
    used = 0
    for path in settings.data_dir.rglob("*"):
        try:
            if path.is_file():
                used += path.stat().st_size
        except FileNotFoundError:
            continue
    if used >= settings.max_disk_bytes or shutil.disk_usage(root).free < 64 * 1024**2:
        raise RuntimeError("Server storage limit reached")


def run_media(command, root):
    check_disk(root)
    with tempfile.TemporaryFile(mode="w+t", dir=root) as log:
        with subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=log) as process:
            try:
                while True:
                    try:
                        process.wait(timeout=2)
                        break
                    except subprocess.TimeoutExpired:
                        check_disk(root)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
        log.seek(0)
        if process.returncode:
            log.seek(max(0, log.seek(0, 2) - 4096))
            raise RuntimeError("FFmpeg could not prepare media: " + log.read()[-220:])
        check_disk(root)
        return log.read()


def prepare_playback(source, output, video, audio, root):
    compatible_video = video["codec_name"] == "h264" and video.get("pix_fmt") == "yuv420p"
    compatible_audio = audio is None or audio["codec_name"] == "aac"
    if source.suffix in {".mp4", ".m4v"} and compatible_video and compatible_audio:
        return source
    command = [ffmpeg_binary(), "-nostdin", "-v", "error", "-i", str(source),
               "-map", f"0:{video['index']}"]
    if audio:
        command += ["-map", f"0:{audio['index']}", "-c:a", "copy" if compatible_audio else "aac"]
    if compatible_video:
        command += ["-c:v", "copy"]
    else:
        command += ["-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-threads", "2",
                    "-vf", "scale=w='min(720,iw)':h='min(720,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2"]
    run_media(command + ["-movflags", "+faststart", "-y", str(output)], root)
    return output


def time_rank(targets, time, low, high):
    """FFmpeg expression for how many target times have passed (binary search)."""
    if low == high:
        return str(low)
    middle = (low + high) // 2
    return (f"if(lt({time},{targets[middle] / 1000:.3f}),"
            f"{time_rank(targets, time, low, middle)},{time_rank(targets, time, middle + 1, high)})")


def extract_context(source, stream_index, targets, output, prefix, root):
    if not targets:
        return {}
    # Emit one JPEG when the next decoded frame crosses one or more requested times.
    current = time_rank(targets, "t", 0, len(targets))
    previous = time_rank(targets, "prev_selected_t", 0, len(targets))
    filter_path = output / "select.txt"
    filter_path.write_text(
        f"select='gt({current},if(isnan(prev_selected_t),0,{previous}))',showinfo,"
        "scale=w='min(640,iw)':h='min(640,ih)':force_original_aspect_ratio=decrease",
        encoding="utf-8",
    )
    log = run_media([ffmpeg_binary(), "-nostdin", "-hide_banner", "-loglevel", "info",
                     "-i", str(source), "-map", f"0:{stream_index}", "-filter_threads", "1",
                     "-filter_script:v", str(filter_path), "-vsync", "0", "-q:v", "4", "-threads", "1",
                     "-y", str(output / f"{prefix}_%08d.jpg")], root)
    filter_path.unlink()
    frames = {}
    covered = 0
    for number, pts in enumerate(re.findall(r"\bn:\s*\d+\s+pts:\s*-?\d+\s+pts_time:(\S+)", log), 1):
        actual = float(pts) * 1000
        end = bisect_right(targets, actual)
        filename = f"{prefix}_{number:08d}.jpg"
        if end > covered and not (output / filename).is_file():
            raise RuntimeError("FFmpeg frame timestamps and image files do not match")
        for target in targets[covered:end]:
            frames[target] = {"timestamp_ms": round(actual), "path": f"frames/{filename}"}
        covered = max(covered, end)
    return frames


def group_frames(center, duration, extracted):
    groups = {"before": [], "after": []}
    seen = set()
    for offset in FRAME_OFFSETS:
        frame = extracted.get(center + offset)
        if not frame or frame["path"] in seen or not 0 <= frame["timestamp_ms"] < duration:
            continue
        if offset < 0 and frame["timestamp_ms"] >= center:
            continue
        groups["before" if offset < 0 else "after"].append(frame)
        seen.add(frame["path"])
    return groups


def prepare_dataset(dataset_id, manifest):
    root = settings.data_dir / "datasets" / dataset_id
    images, playbacks = root / "transition-frames", root / "playback"
    with connect() as db:
        dataset = db.execute("SELECT * FROM datasets WHERE id=? AND status='queued'", (dataset_id,)).fetchone()
        if not dataset:
            return
        videos = db.execute("SELECT * FROM videos WHERE dataset_id=? ORDER BY created_at,id", (dataset_id,)).fetchall()
        db.execute("UPDATE datasets SET status='processing',progress=0,processing_phase='preparing' WHERE id=?",
                   (dataset_id,))
    demo = dataset["owner_type"] == "demo"
    try:
        for folder in (images, playbacks):
            shutil.rmtree(folder, ignore_errors=True)
            folder.mkdir()
        sources = {}
        by_filename = {}
        for video in videos:
            path = root / "uploads" / video["stored_name"]
            stream, audio, duration = video_info(path)
            sources[video["id"]] = (path, stream, audio, duration)
            by_filename.setdefault(source_key(video["original_name"]), []).append(video["id"])

        candidates = []
        if manifest is not None:
            for candidate in manifest:
                matches = by_filename.get(candidate["video_id"], [])
                if len(matches) != 1:
                    raise RuntimeError(f"Manifest video_id must match one uploaded filename: {candidate['video_id']}")
                video_id = matches[0]
                if candidate["candidate_ms"] >= sources[video_id][3]:
                    raise RuntimeError(f"Candidate {candidate['external_candidate_id']} is outside its video")
                candidates.append(dict(candidate, video_id=video_id))
        else:
            step = round(dataset["interval_sec"] * 1000)
            for video_id, (_, _, _, duration) in sources.items():
                for start in range(0, duration, step):
                    if len(candidates) >= MAX_CARDS:
                        raise RuntimeError(f"More than {MAX_CARDS:,} candidates. Choose a larger step.")
                    center = (start + min(start + step, duration)) // 2
                    candidates.append(dict(video_id=video_id, candidate_ms=center, external_candidate_id=None,
                                           source="uniform_grid", transcript=None))

        positions = {}
        for position, candidate in enumerate(candidates):
            positions.setdefault(candidate["video_id"], []).append((position, candidate))
        rows, video_updates = [], []
        for video_id, entries in positions.items():
            source, stream, audio, duration = sources[video_id]
            playback = prepare_playback(source, playbacks / f"{video_id}.mp4", stream, audio, root)
            # Sample the original video. A playback conversion is only for the browser.
            targets = sorted({entry["candidate_ms"] + delta for _, entry in entries for delta in FRAME_OFFSETS
                              if 0 <= entry["candidate_ms"] + delta < duration})
            frames = extract_context(source, stream["index"], targets, images, video_id, root)
            for position, candidate in entries:
                center = candidate["candidate_ms"]
                clip_start = max(0, min(center - CLIP_MS // 2, duration - CLIP_MS))
                clip_end = min(clip_start + CLIP_MS, duration)
                context = group_frames(center, duration, frames)
                rows.append((uuid.uuid4().hex, dataset_id, video_id, position, candidate["external_candidate_id"],
                             candidate["source"], candidate["transcript"], center, clip_start, clip_end,
                             json.dumps(context)))
            video_updates.append((duration / 1000, stream["width"], stream["height"], playback.name, video_id))
            done = len(rows)
            update_progress(dataset_id, done / len(candidates), "extracting", done, len(candidates))

        with connect() as db:
            db.executemany("UPDATE videos SET duration_sec=?,width=?,height=?,playback_name=?,status='ready' WHERE id=?",
                           video_updates)
            db.executemany("""INSERT INTO transition_cards
                (id,dataset_id,video_id,position,external_candidate_id,source,transcript,candidate_ms,
                 clip_start_ms,clip_end_ms,context_frames) VALUES(?,?,?,?,?,?,?,?,?,?,?)""", rows)
            deadline = (datetime.now(timezone.utc) + timedelta(seconds=settings.retention_seconds)).isoformat() if demo else None
            db.execute("""UPDATE datasets SET status='ready',progress=1,processing_phase='complete',
                stage_current=?,stage_total=?,delete_after=COALESCE(delete_after,?),updated_at=? WHERE id=?""",
                       (len(rows), len(rows), deadline, now_iso(), dataset_id))
    except Exception as exc:
        for folder in (images, playbacks):
            shutil.rmtree(folder, ignore_errors=True)
        with connect() as db:
            db.execute("UPDATE datasets SET status='error',error=?,updated_at=? WHERE id=?",
                       (str(exc)[:300], now_iso(), dataset_id))
        if demo:
            release_demo_after_processing_error(dataset["owner_id"])
    else:
        if demo:
            consume_demo_reservation(dataset["owner_id"])


def card_rows(db, dataset_id, training_only=False):
    query = """SELECT c.id,c.external_candidate_id,c.video_id,v.original_name video_name,
               v.sha256 video_sha256,c.candidate_ms,c.refined_ms,c.clip_start_ms,c.clip_end_ms,
               c.label,c.transcript,c.source,c.context_frames
               FROM transition_cards c JOIN videos v ON v.id=c.video_id WHERE c.dataset_id=?"""
    if training_only:
        query += " AND c.label IN ('NEW_ITEM','SAME_ITEM','NO_PRODUCT','UNCERTAIN')"
    cards = []
    for row in db.execute(query + " ORDER BY c.position", (dataset_id,)):
        card = dict(row)
        card.update(json.loads(card.pop("context_frames")))
        cards.append(card)
    return cards


def export_archive(archive, images, dataset_id, cards):
    fields = ["schema_version", "id", "external_candidate_id", "video_id", "video_name", "video_sha256",
              "candidate_ms", "refined_ms", "clip_start_ms", "clip_end_ms", "label", "transcript", "source",
              "before", "after"]
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=fields)
    writer.writeheader()
    paths = set()
    for card in cards:
        row = dict(card, schema_version=1)
        for side in ("before", "after"):
            paths.update(frame["path"] for frame in card[side])
            row[side] = json.dumps(card[side], ensure_ascii=False)
        writer.writerow(row)
    manifest = {"schema_version": 1, "time_unit": "ms", "dataset_id": dataset_id, "cards": cards}
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("labels.csv", output.getvalue(), compress_type=zipfile.ZIP_DEFLATED)
        bundle.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False), compress_type=zipfile.ZIP_DEFLATED)
        for path in sorted(paths):
            bundle.write(images / Path(path).name, path)
