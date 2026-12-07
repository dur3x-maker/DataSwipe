"""Item Transition round trips with real FFmpeg extraction and media delivery."""
import csv
import hashlib
import io
import json
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient


@unittest.skipUnless(shutil.which("ffprobe"), "FFprobe is required for transition media tests")
class TransitionApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from backend.app import db
        from backend.app.config import settings
        from backend.app.main import app
        from backend.app.worker import ffmpeg_binary

        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        root = Path(temp.name)
        data = root / "data"
        data.mkdir()
        for target, attribute, value in ((settings, "data_dir", data), (db, "DB_PATH", data / "test.sqlite3"),
                                         (settings, "legacy_password", "test-password"), (settings, "password_hash", "")):
            override = patch.object(target, attribute, value)
            override.start()
            cls.addClassCleanup(override.stop)
        fixture = root / "sample.mp4"
        cls.ffmpeg = ffmpeg_binary()
        subprocess.run([cls.ffmpeg, "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=160x96:r=25",
                        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100", "-t", "12",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(fixture)], check=True)
        cls.video = fixture.read_bytes()
        client = TestClient(app)
        cls.client = client.__enter__()
        cls.addClassCleanup(client.__exit__, None, None, None)
        response = cls.client.post("/api/login", json={"username": "owner", "password": "test-password"})
        cls.headers = {"Authorization": f"Bearer {response.json()['token']}"}

    def create(self, name="Обзор.mp4", video=None, mime="video/mp4", headers=None):
        auth = self.headers if headers is None else headers
        response = self.client.post("/api/datasets", headers=auth,
                                    json={"kind": "item_transition", "name": "Переходы"})
        self.assertEqual(response.status_code, 200, response.text)
        path = "/api/datasets/" + response.json()["id"]
        upload = self.client.post(path + "/videos", headers=auth, files={"files": (name, video or self.video, mime)})
        self.assertEqual(upload.status_code, 200, upload.text)
        return path

    def prepare(self, path, manifest=None, headers=None):
        auth = self.headers if headers is None else headers
        response = self.client.post(path + "/transitions/process", headers=auth,
                                    files={"manifest": manifest} if manifest else None)
        self.assertEqual(response.status_code, 200, response.text)
        dataset = self.client.get(path, headers=auth).json()
        self.assertEqual(dataset["status"], "ready", dataset)
        return self.client.get(path + "/transitions", headers=auth).json()

    def test_auto_review_range_and_export(self):
        path = self.create()
        cards = self.prepare(path)
        self.assertEqual([card["candidate_ms"] for card in cards], [1000, 3000, 5000, 7000, 9000, 11000])
        self.assertEqual([f["timestamp_ms"] for f in cards[1]["before"]], [0, 1000, 2000])
        self.assertEqual([f["timestamp_ms"] for f in cards[1]["after"]], [4000, 5000, 6000])
        self.assertEqual(cards[0]["after"][2]["path"], cards[1]["after"][0]["path"])
        self.assertEqual(cards[0]["clip_start_ms"], 0)
        self.assertEqual(cards[-1]["clip_end_ms"], 12000)
        self.assertFalse(cards[-1]["after"])

        media = path + "/videos/" + cards[0]["video_id"] + "/playback"
        response = self.client.get(media, headers={**self.headers, "Range": "bytes=0-31"})
        self.assertEqual(response.status_code, 206, response.text)
        self.assertEqual(response.content, self.video[:32])
        self.assertIn("bytes", response.headers["content-range"])
        self.assertEqual(self.client.head(media, headers=self.headers).status_code, 200)
        self.assertEqual(self.client.get(media).status_code, 401)

        for i, label in enumerate(["NEW_ITEM", "SAME_ITEM", "NO_PRODUCT", "UNCERTAIN", "SKIP"]):
            url = path + f"/transitions/{cards[i]['id']}/decision"
            payload = {"label": label, "refined_ms": 1300 if i == 0 else None, "action_id": f"decision-{i}"}
            self.assertEqual(self.client.put(url, headers=self.headers, json=payload).status_code, 200)
        first = path + f"/transitions/{cards[0]['id']}/decision"
        invalid = {"label": "SAME_ITEM", "refined_ms": 1400, "action_id": "invalid-boundary"}
        self.assertEqual(self.client.put(first, headers=self.headers, json=invalid).status_code, 422)
        revised = {"label": "SAME_ITEM", "refined_ms": None, "action_id": "reviewed-first"}
        self.assertEqual(self.client.put(first, headers=self.headers, json=revised).status_code, 200)
        undo = self.client.post(path + "/undo", headers=self.headers).json()
        self.assertEqual((undo["label"], undo["refined_ms"]), ("NEW_ITEM", 1300))
        self.assertEqual(self.client.put(first, headers=self.headers, json=revised).status_code, 200)
        persisted = self.client.get(path + "/transitions", headers=self.headers).json()
        self.assertEqual((persisted[0]["label"], persisted[0]["refined_ms"]), ("NEW_ITEM", 1300))
        stats = self.client.get(path, headers=self.headers).json()["stats"]
        self.assertEqual(stats, {"total": 6, "unlabeled": 1, "skipped": 1})

        export = self.client.get(path + "/export.zip", headers=self.headers)
        self.assertEqual(export.status_code, 200, export.text[:200])
        with zipfile.ZipFile(io.BytesIO(export.content)) as bundle:
            manifest = json.loads(bundle.read("manifest.json"))
            rows = list(csv.DictReader(io.StringIO(bundle.read("labels.csv").decode())))
            self.assertEqual((manifest["schema_version"], manifest["time_unit"]), (1, "ms"))
            classes = ["NEW_ITEM", "SAME_ITEM", "NO_PRODUCT", "UNCERTAIN"]
            self.assertEqual([row["label"] for row in rows], classes)
            self.assertEqual([card["label"] for card in manifest["cards"]], classes)
            self.assertEqual(rows[0]["refined_ms"], "1300")
            self.assertEqual(rows[0]["video_sha256"], hashlib.sha256(self.video).hexdigest())
            self.assertEqual(rows[0]["video_name"], "Обзор.mp4")
            paths = [frame["path"] for card in manifest["cards"] for side in ("before","after") for frame in card[side]]
            self.assertEqual(set(paths), set(bundle.namelist()) - {"manifest.json", "labels.csv"})
            self.assertLess(len(set(paths)), len(paths))
        self.assertIsNotNone(self.client.get(path, headers=self.headers).json()["delete_after"])

    def test_manifest_json_and_csv(self):
        path = self.create()
        candidate = {"video_id": "Обзор.mp4", "candidate_ms": 4550, "external_candidate_id": "shf-1",
                     "source": "shf", "transcript": "Следующая вещь, жакет"}
        invalid = json.dumps([candidate, candidate]).encode()
        response = self.client.post(path + "/transitions/process", headers=self.headers,
                                    files={"manifest": ("bad.json", invalid)})
        self.assertEqual(response.status_code, 400, response.text)
        wrong_video = json.dumps([dict(candidate, video_id="missing.mp4")]).encode()
        self.client.post(path + "/transitions/process", headers=self.headers,
                         files={"manifest": ("missing.json", wrong_video)})
        self.assertIn("uploaded filename", self.client.get(path, headers=self.headers).json()["error"])
        data = json.dumps({"schema_version": 1, "candidates": [candidate]}, ensure_ascii=False).encode()
        card, = self.prepare(path, ("candidates.json", data))
        self.assertEqual(card["external_candidate_id"], "shf-1")
        self.assertEqual(card["candidate_ms"], 4550)
        self.assertEqual(card["transcript"], candidate["transcript"])
        self.assertEqual([f["timestamp_ms"] for f in card["before"]], [1560, 2560, 3560])

        csv_path = self.create()
        data = ('\ufeffvideo_id,candidate_ms,external_candidate_id,source,transcript\n'
                'Обзор.mp4,11999,shf-edge,shf,"Жакет, затем юбка"\n').encode()
        edge, = self.prepare(csv_path, ("candidates.csv", data))
        self.assertEqual(edge["candidate_ms"], 11999)
        self.assertEqual(edge["clip_start_ms"], 4000)
        self.assertEqual(edge["transcript"], "Жакет, затем юбка")

    def test_incompatible_source_preserves_audio_in_playback(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "sample.webm"
            subprocess.run([self.ffmpeg, "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=160x96:r=25",
                            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000", "-t", "4",
                            "-c:v", "libvpx-vp9", "-c:a", "libopus", str(source)], check=True)
            path = self.create(source.name, source.read_bytes(), "video/webm")
            cards = self.prepare(path)
            response = self.client.get(path + "/videos/" + cards[0]["video_id"] + "/playback", headers=self.headers)
            self.assertEqual(response.status_code, 200, response.text[:200])
            output = Path(tmp) / "playback.mp4"
            output.write_bytes(response.content)
            from backend.app.transitions import video_info
            video, audio, _ = video_info(output)
            self.assertEqual((video["codec_name"], audio["codec_name"]), ("h264", "aac"))

    def test_migrates_previously_renamed_datasets_table(self):
        from backend.app import db

        with db.connect() as connection:
            schema = connection.execute("SELECT sql FROM sqlite_master WHERE name='datasets'").fetchone()[0]
        previous = 'CREATE TABLE "datasets" ' + schema[schema.index("("):].replace(",'item_transition'", "")
        with tempfile.TemporaryDirectory() as tmp, patch.object(db, "DB_PATH", Path(tmp) / "old.sqlite3"):
            with sqlite3.connect(db.DB_PATH) as connection:
                connection.execute(previous)
                connection.execute("""INSERT INTO datasets(id,name,kind,interval_sec,created_at,updated_at)
                    VALUES('old','Existing classification','classification',2,'now','now')""")
            db.init_db()
            db.init_db()
            with db.connect() as connection:
                self.assertEqual(connection.execute("SELECT kind FROM datasets WHERE id='old'").fetchone()[0],
                                 "classification")
                connection.execute("""INSERT INTO datasets(id,name,kind,interval_sec,created_at,updated_at)
                    VALUES('new','Transitions','item_transition',2,'now','now')""")
                self.assertFalse(connection.execute("PRAGMA foreign_key_check").fetchall())

    @patch("backend.app.auth.client_ip", return_value="198.51.100.41")
    def test_demo_preserves_single_file_and_expiration(self, _client_ip):
        demo = self.client.post("/api/demo/start")
        self.assertEqual(demo.status_code, 200, demo.text)
        headers = {"Authorization": "Bearer " + demo.json()["token"]}
        path = self.create(headers=headers)
        manifest = self.client.post(path + "/transitions/process", headers=headers,
                                    files={"manifest": ("empty.json", b"[]")})
        self.assertEqual(manifest.status_code, 403)
        self.prepare(path, headers=headers)
        self.assertIsNotNone(self.client.get(path, headers=headers).json()["delete_after"])
        self.assertEqual(self.client.post("/api/demo/start").status_code, 429)
