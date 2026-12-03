import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from .config import settings


DB_PATH = settings.data_dir / "dataswipe.sqlite3"


def now_iso():
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def connect():
    db = sqlite3.connect(DB_PATH, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA journal_mode=WAL")
    try:
        yield db
        db.commit()
    finally:
        db.close()


def init_db():
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS datasets (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, interval_sec REAL NOT NULL,
            kind TEXT NOT NULL DEFAULT 'video' CHECK(kind IN ('video','preference','response','classification')),
            status TEXT NOT NULL DEFAULT 'draft', progress REAL NOT NULL DEFAULT 0,
            processing_phase TEXT, stage_current INTEGER NOT NULL DEFAULT 0,
            stage_total INTEGER NOT NULL DEFAULT 0,
            owner_type TEXT NOT NULL DEFAULT 'owner',
            owner_id TEXT NOT NULL DEFAULT 'owner',
            error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            delete_after TEXT, left_category TEXT, right_category TEXT
        );
        CREATE TABLE IF NOT EXISTS videos (
            id TEXT PRIMARY KEY, dataset_id TEXT NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
            original_name TEXT NOT NULL, stored_name TEXT NOT NULL, duration_sec REAL,
            width INTEGER, height INTEGER, size_bytes INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'uploaded',
            error TEXT, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS frames (
            id TEXT PRIMARY KEY, dataset_id TEXT NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
            video_id TEXT NOT NULL REFERENCES videos(id) ON DELETE CASCADE, frame_index INTEGER NOT NULL,
            filename TEXT NOT NULL, thumb_filename TEXT NOT NULL, timestamp_sec REAL NOT NULL,
            label TEXT NOT NULL DEFAULT 'UNLABELED', updated_at TEXT NOT NULL,
            UNIQUE(video_id, frame_index)
        );
        CREATE INDEX IF NOT EXISTS idx_frames_dataset ON frames(dataset_id, video_id, frame_index);
        CREATE TABLE IF NOT EXISTS label_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT, dataset_id TEXT NOT NULL,
            frame_id TEXT NOT NULL, previous_label TEXT NOT NULL, new_label TEXT NOT NULL,
            action_id TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS preferences (
            id TEXT PRIMARY KEY, dataset_id TEXT NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
            position INTEGER NOT NULL, prompt TEXT NOT NULL, response_a TEXT NOT NULL,
            response_b TEXT NOT NULL, choice TEXT NOT NULL DEFAULT 'UNLABELED'
                CHECK(choice IN ('A','B','SKIP','UNLABELED')),
            updated_at TEXT NOT NULL, UNIQUE(dataset_id, position)
        );
        CREATE INDEX IF NOT EXISTS idx_preferences_dataset ON preferences(dataset_id, position);
        CREATE TABLE IF NOT EXISTS preference_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT, dataset_id TEXT NOT NULL,
            preference_id TEXT NOT NULL, previous_choice TEXT NOT NULL,
            new_choice TEXT NOT NULL, action_id TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS demo_sessions (
            id TEXT PRIMARY KEY, ip_hash TEXT NOT NULL, created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS demo_ip_usage (
            ip_hash TEXT PRIMARY KEY, state TEXT NOT NULL CHECK(state IN ('reserved','uploaded','consumed')),
            session_id TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        """)
        columns = {row["name"] for row in db.execute("PRAGMA table_info(datasets)")}
        if "kind" not in columns:
            db.execute("ALTER TABLE datasets ADD COLUMN kind TEXT NOT NULL DEFAULT 'video'")
        if "processing_phase" not in columns:
            db.execute("ALTER TABLE datasets ADD COLUMN processing_phase TEXT")
        if "stage_current" not in columns:
            db.execute("ALTER TABLE datasets ADD COLUMN stage_current INTEGER NOT NULL DEFAULT 0")
        if "stage_total" not in columns:
            db.execute("ALTER TABLE datasets ADD COLUMN stage_total INTEGER NOT NULL DEFAULT 0")
        if "owner_type" not in columns:
            db.execute("ALTER TABLE datasets ADD COLUMN owner_type TEXT NOT NULL DEFAULT 'owner'")
        if "owner_id" not in columns:
            db.execute("ALTER TABLE datasets ADD COLUMN owner_id TEXT NOT NULL DEFAULT 'owner'")
        if "left_category" not in columns:
            db.execute("ALTER TABLE datasets ADD COLUMN left_category TEXT")
        if "right_category" not in columns:
            db.execute("ALTER TABLE datasets ADD COLUMN right_category TEXT")
        db.execute("CREATE INDEX IF NOT EXISTS idx_datasets_owner ON datasets(owner_type,owner_id,updated_at)")
        usage_sql = db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='demo_ip_usage'").fetchone()[0]
        if "'uploaded'" not in usage_sql:
            db.executescript("""
            ALTER TABLE demo_ip_usage RENAME TO demo_ip_usage_old;
            CREATE TABLE demo_ip_usage (
                ip_hash TEXT PRIMARY KEY, state TEXT NOT NULL CHECK(state IN ('reserved','uploaded','consumed')),
                session_id TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
            );
            INSERT INTO demo_ip_usage SELECT * FROM demo_ip_usage_old;
            DROP TABLE demo_ip_usage_old;
            """)
    # Existing databases have a CHECK constraint that predates response labeling.
    with sqlite3.connect(DB_PATH, timeout=30) as db:
        schema = db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='datasets'").fetchone()[0]
        if "'classification'" not in schema and "CHECK(kind IN" in schema:
            db.execute("PRAGMA foreign_keys=OFF")
            db.execute("BEGIN IMMEDIATE")
            try:
                columns = [row[1] for row in db.execute("PRAGMA table_info(datasets)")]
                column_list = ",".join(columns)
                expanded = schema.replace("'video','preference','response'", "'video','preference','response','classification'", 1) if "'response'" in schema else schema.replace("'video','preference'", "'video','preference','response','classification'", 1)
                db.execute(expanded.replace("CREATE TABLE datasets", "CREATE TABLE datasets_new", 1))
                db.execute(f"INSERT INTO datasets_new ({column_list}) SELECT {column_list} FROM datasets")
                db.execute("DROP TABLE datasets")
                db.execute("ALTER TABLE datasets_new RENAME TO datasets")
                db.execute("CREATE INDEX idx_datasets_owner ON datasets(owner_type,owner_id,updated_at)")
                if db.execute("PRAGMA foreign_key_check").fetchone():
                    raise sqlite3.IntegrityError("Foreign key check failed after datasets migration")
                db.commit()
            except Exception:
                db.rollback()
                raise
