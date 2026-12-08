"""Isolated API regression for response labeling and existing text/video exports."""
import csv
import io
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient


class ResponseApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        os.environ['DATASWIPE_DATA_DIR'] = cls.tmp.name
        os.environ['DATASWIPE_PASSWORD'] = 'test-password'
        from backend.app.main import app
        cls.client_context = TestClient(app)
        cls.client = cls.client_context.__enter__()
        token = cls.client.post('/api/login', json={'username': 'owner', 'password': 'test-password'}).json()['token']
        cls.headers = {'Authorization': f'Bearer {token}'}

    @classmethod
    def tearDownClass(cls):
        cls.client_context.__exit__(None, None, None)
        cls.tmp.cleanup()

    def create(self, kind):
        response = self.client.post('/api/datasets', json={'name': 'Test', 'kind': kind}, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()['id']

    def upload(self, dataset, name, content):
        return self.client.post(f'/api/datasets/{dataset}/preferences/import', files={'file': (name, content)}, headers=self.headers)

    def test_library_delete_uses_dataset_cleanup_for_every_kind(self):
        for kind in ("video", "item_transition", "preference", "response", "classification"):
            with self.subTest(kind=kind):
                payload = {"name": "To remove", "kind": kind}
                if kind == "classification":
                    payload.update(left_category="Left", right_category="Right")
                created = self.client.post("/api/datasets", json=payload, headers=self.headers)
                self.assertEqual(created.status_code, 200, created.text)
                dataset_id = created.json()["id"]
                url = f"/api/datasets/{dataset_id}"
                root = Path(self.tmp.name) / "datasets" / dataset_id
                file = root / "uploads" / "fixture"
                file.parent.mkdir(exist_ok=True)
                file.write_bytes(b"fixture")
                with sqlite3.connect(Path(self.tmp.name) / "dataswipe.sqlite3") as db:
                    for status in ("uploading", "queued", "processing"):
                        db.execute("UPDATE datasets SET status=? WHERE id=?", (status, dataset_id))
                        db.commit()
                        self.assertEqual(self.client.delete(url, headers=self.headers).status_code, 409)
                        self.assertTrue(file.is_file())
                    db.execute("UPDATE datasets SET status='draft' WHERE id=?", (dataset_id,))
                self.assertEqual(self.client.delete(url, headers=self.headers).status_code, 200)
                self.assertEqual(self.client.get(url, headers=self.headers).status_code, 404)
                self.assertFalse(root.exists())

    def test_response_import_decisions_export_undo(self):
        dataset = self.create('response')
        self.assertEqual(self.upload(dataset, 'bad.csv', b'prompt,wrong\nx,y\n').status_code, 400)
        self.assertEqual(self.upload(dataset, 'bad.jsonl', b'\xff').status_code, 400)
        self.assertEqual(self.upload(dataset, 'missing.jsonl', b'{"prompt":"P"}\n').status_code, 400)
        self.assertEqual(self.upload(dataset, 'empty.jsonl', b'\n').status_code, 400)
        records = [
            {'prompt': 'Почему небо голубое?', 'completion': 'Из-за рассеяния света.'},
            {'prompt': 'Two', 'completion': 'No'},
            {'prompt': 'Three', 'completion': 'Skip'},
            {'prompt': 'Four', 'completion': 'Unlabeled'},
        ]
        content = ''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in records).encode()
        self.assertEqual(self.upload(dataset, 'sample.jsonl', content).status_code, 200)
        self.assertEqual(self.upload(dataset, 'again.jsonl', content).status_code, 409)
        items = self.client.get(f'/api/datasets/{dataset}/preferences', headers=self.headers).json()
        self.assertEqual(len(items), 4)
        for item, choice, action in zip(items[:3], ['B', 'A', 'SKIP'], ['response-1', 'response-2', 'response-3']):
            path = f'/api/datasets/{dataset}/preferences/{item["id"]}/choice'
            result = self.client.put(path, json={'choice': choice, 'action_id': action}, headers=self.headers)
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(self.client.put(path, json={'choice': choice, 'action_id': action}, headers=self.headers).status_code, 200)
        jsonl = self.client.get(f'/api/datasets/{dataset}/export.jsonl', headers=self.headers)
        self.assertEqual(jsonl.status_code, 200)
        self.assertEqual(jsonl.headers['content-type'].split(';')[0], 'application/jsonl')
        self.assertEqual([json.loads(line) for line in jsonl.text.splitlines()], [
            {'prompt': records[0]['prompt'], 'completion': records[0]['completion'], 'label': True},
            {'prompt': 'Two', 'completion': 'No', 'label': False},
        ])
        rows = list(csv.DictReader(io.StringIO(self.client.get(f'/api/datasets/{dataset}/export.csv', headers=self.headers).text)))
        self.assertEqual(list(rows[0]), ['prompt', 'completion', 'label'])
        self.assertEqual([row['label'] for row in rows], ['true', 'false'])
        self.assertEqual(self.client.post(f'/api/datasets/{dataset}/undo', headers=self.headers).json()['choice'], 'UNLABELED')
        self.assertEqual(self.client.post(f'/api/datasets/{dataset}/undo', headers=self.headers).json()['choice'], 'UNLABELED')
        self.assertEqual(len(self.client.get(f'/api/datasets/{dataset}/export.jsonl', headers=self.headers).text.splitlines()), 1)
        self.assertEqual(self.client.get(f'/api/datasets/{dataset}', headers=self.headers).json()['stats']['b'], 1)

    def test_classification_import_export_and_undo(self):
        for left, right in [('', 'POSITIVE'), ('same', 'same')]:
            result = self.client.post('/api/datasets', json={'name': 'Invalid', 'kind': 'classification', 'left_category': left, 'right_category': right}, headers=self.headers)
            self.assertEqual(result.status_code, 422)
        created = self.client.post('/api/datasets', json={'name': 'Texts', 'kind': 'classification', 'left_category': 'НЕГАТИВ', 'right_category': 'ПОЗИТИВ'}, headers=self.headers)
        self.assertEqual(created.status_code, 200, created.text)
        dataset = created.json()['id']
        self.assertEqual(created.json()['left_category'], 'НЕГАТИВ')
        self.assertEqual(self.upload(dataset, 'bad.csv', b'wrong\nx\n').status_code, 400)
        self.assertEqual(self.upload(dataset, 'bad.jsonl', b'{"text":" "}\n').status_code, 400)
        self.assertEqual(self.upload(dataset, 'bad.jsonl', b'\xff').status_code, 400)
        texts = ['  Отличный сервис, рекомендую!  ', 'Ужасное качество обслуживания.', 'Skip', 'Unlabeled']
        content = ''.join(json.dumps({'text': text}, ensure_ascii=False) + '\n' for text in texts).encode()
        self.assertEqual(self.upload(dataset, 'texts.jsonl', content).status_code, 200)
        self.assertEqual(self.upload(dataset, 'again.jsonl', content).status_code, 409)
        items = self.client.get(f'/api/datasets/{dataset}/preferences', headers=self.headers).json()
        for item, choice, action in zip(items[:3], ['B', 'A', 'SKIP'], ['classification-1', 'classification-2', 'classification-3']):
            path = f'/api/datasets/{dataset}/preferences/{item["id"]}/choice'
            self.assertEqual(self.client.put(path, json={'choice': choice, 'action_id': action}, headers=self.headers).status_code, 200)
        expected = [{'text': texts[0], 'label': 'ПОЗИТИВ'}, {'text': texts[1], 'label': 'НЕГАТИВ'}]
        exported = self.client.get(f'/api/datasets/{dataset}/export.jsonl', headers=self.headers)
        self.assertEqual([json.loads(line) for line in exported.text.splitlines()], expected)
        csv_rows = list(csv.DictReader(io.StringIO(self.client.get(f'/api/datasets/{dataset}/export.csv', headers=self.headers).text)))
        self.assertEqual(csv_rows, expected)
        self.assertEqual(self.client.post(f'/api/datasets/{dataset}/undo', headers=self.headers).json()['choice'], 'UNLABELED')
        self.assertEqual(self.client.post(f'/api/datasets/{dataset}/undo', headers=self.headers).json()['choice'], 'UNLABELED')
        self.assertEqual(len(self.client.get(f'/api/datasets/{dataset}/export.jsonl', headers=self.headers).text.splitlines()), 1)
        item = items[0]
        self.assertEqual(self.client.put(f'/api/datasets/{dataset}/preferences/{item["id"]}/choice', json={'choice': 'A', 'action_id': 'classification-review'}, headers=self.headers).status_code, 200)
        self.assertEqual(json.loads(self.client.get(f'/api/datasets/{dataset}/export.jsonl', headers=self.headers).text)['label'], 'НЕГАТИВ')
        csv_dataset = self.client.post('/api/datasets', json={'name': 'CSV', 'kind': 'classification', 'left_category': 'лево', 'right_category': 'право'}, headers=self.headers).json()['id']
        self.assertEqual(self.upload(csv_dataset, 'texts.csv', '\ufefftext\nПривет мир\n'.encode()).status_code, 200)

    def test_csv_import_and_existing_modes(self):
        response = self.create('response')
        self.assertEqual(self.upload(response, 'input.csv', '\ufeffprompt,completion\nПривет,Здравствуйте\n'.encode()).status_code, 200)
        preference = self.create('preference')
        self.assertEqual(self.upload(preference, 'input.csv', b'prompt,response_a,response_b\nQuestion,Yes,No\n').status_code, 200)
        item = self.client.get(f'/api/datasets/{preference}/preferences', headers=self.headers).json()[0]
        self.client.put(f'/api/datasets/{preference}/preferences/{item["id"]}/choice', json={'choice': 'A', 'action_id': 'preference-1'}, headers=self.headers)
        exported = json.loads(self.client.get(f'/api/datasets/{preference}/export.jsonl', headers=self.headers).text)
        self.assertEqual(exported, {'prompt': 'Question', 'chosen': 'Yes', 'rejected': 'No'})
        video = self.create('video')
        self.assertEqual(self.client.get(f'/api/datasets/{video}/export.csv', headers=self.headers).text.splitlines()[0], 'frame_id,filename,video_id,timestamp_sec,label')
        self.assertEqual(self.client.get(f'/api/datasets/{video}/export.jsonl', headers=self.headers).status_code, 400)

    def test_existing_database_migration_preserves_rows(self):
        from backend.app import db as database
        original_path = database.DB_PATH
        database.DB_PATH = Path(self.tmp.name) / 'legacy.sqlite3'
        try:
            with sqlite3.connect(database.DB_PATH) as connection:
                connection.executescript("""
                    CREATE TABLE datasets (
                        id TEXT PRIMARY KEY, name TEXT NOT NULL, interval_sec REAL NOT NULL,
                        kind TEXT NOT NULL DEFAULT 'video' CHECK(kind IN ('video','preference')),
                        status TEXT NOT NULL DEFAULT 'draft', progress REAL NOT NULL DEFAULT 0,
                        processing_phase TEXT, stage_current INTEGER NOT NULL DEFAULT 0,
                        stage_total INTEGER NOT NULL DEFAULT 0, owner_type TEXT NOT NULL DEFAULT 'owner',
                        owner_id TEXT NOT NULL DEFAULT 'owner', error TEXT,
                        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, delete_after TEXT
                    );
                    CREATE TABLE preferences (
                        id TEXT PRIMARY KEY, dataset_id TEXT NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
                        position INTEGER NOT NULL, prompt TEXT NOT NULL, response_a TEXT NOT NULL,
                        response_b TEXT NOT NULL, choice TEXT NOT NULL DEFAULT 'UNLABELED',
                        updated_at TEXT NOT NULL, UNIQUE(dataset_id,position)
                    );
                    INSERT INTO datasets(id,name,interval_sec,kind,created_at,updated_at)
                        VALUES('legacy','Old preference',2,'preference','then','then');
                    INSERT INTO preferences(id,dataset_id,position,prompt,response_a,response_b,updated_at)
                        VALUES('old-pair','legacy',0,'P','A','B','then');
                """)
            database.init_db()
            with database.connect() as connection:
                self.assertEqual(connection.execute("SELECT kind FROM datasets WHERE id='legacy'").fetchone()[0], 'preference')
                self.assertEqual(connection.execute("SELECT prompt FROM preferences WHERE id='old-pair'").fetchone()[0], 'P')
                connection.execute("INSERT INTO datasets(id,name,interval_sec,kind,created_at,updated_at) VALUES('new','Response',2,'response','now','now')")
                self.assertEqual(connection.execute('PRAGMA foreign_key_check').fetchall(), [])
            database.init_db()
        finally:
            database.DB_PATH = original_path

    def test_response_schema_migration_to_classification(self):
        from backend.app import db as database
        original_path = database.DB_PATH
        database.DB_PATH = Path(self.tmp.name) / 'response-schema.sqlite3'
        try:
            with sqlite3.connect(database.DB_PATH) as connection:
                connection.executescript("""
                    CREATE TABLE datasets (
                        id TEXT PRIMARY KEY, name TEXT NOT NULL, interval_sec REAL NOT NULL,
                        kind TEXT NOT NULL DEFAULT 'video' CHECK(kind IN ('video','preference','response')),
                        status TEXT NOT NULL DEFAULT 'draft', progress REAL NOT NULL DEFAULT 0,
                        processing_phase TEXT, stage_current INTEGER NOT NULL DEFAULT 0,
                        stage_total INTEGER NOT NULL DEFAULT 0, owner_type TEXT NOT NULL DEFAULT 'owner',
                        owner_id TEXT NOT NULL DEFAULT 'owner', error TEXT,
                        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, delete_after TEXT
                    );
                    INSERT INTO datasets(id,name,interval_sec,kind,created_at,updated_at)
                        VALUES('kto','Existing response',2,'response','then','then');
                """)
            database.init_db()
            with database.connect() as connection:
                self.assertEqual(connection.execute("SELECT kind FROM datasets WHERE id='kto'").fetchone()[0], 'response')
                self.assertEqual(connection.execute("SELECT left_category FROM datasets WHERE id='kto'").fetchone()[0], None)
                connection.execute("INSERT INTO datasets(id,name,interval_sec,kind,created_at,updated_at,left_category,right_category) VALUES('new','Classification',2,'classification','now','now','ЛЕВО','ПРАВО')")
                self.assertEqual(connection.execute('PRAGMA foreign_key_check').fetchall(), [])
            database.init_db()
        finally:
            database.DB_PATH = original_path

    def test_demo_one_successful_response_import(self):
        with patch('backend.app.auth.client_ip', return_value='198.51.100.40'):
            started = self.client.post('/api/demo/start')
            self.assertEqual(started.status_code, 200, started.text)
            headers = {'Authorization': f'Bearer {started.json()["token"]}'}
            dataset = self.client.post('/api/datasets', json={'name': 'Demo KTO', 'kind': 'response'}, headers=headers)
            self.assertEqual(dataset.status_code, 200, dataset.text)
            dataset_id = dataset.json()['id']
            imported = self.client.post(f'/api/datasets/{dataset_id}/preferences/import', files={'file': ('demo.csv', b'prompt,completion\nP,C\n')}, headers=headers)
            self.assertEqual(imported.status_code, 200, imported.text)
            self.assertIsNotNone(self.client.get(f'/api/datasets/{dataset_id}', headers=headers).json()['delete_after'])
            self.assertEqual(self.client.post('/api/datasets', json={'name': 'Second', 'kind': 'response'}, headers=headers).status_code, 409)
            self.assertEqual(self.client.post('/api/demo/start').status_code, 429)


if __name__ == '__main__':
    unittest.main()
