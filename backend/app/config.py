import os
from pathlib import Path


class Settings:
    data_dir = Path(os.getenv("DATASWIPE_DATA_DIR", "./data")).resolve()
    owner_login = os.getenv("DATASWIPE_OWNER_LOGIN", "owner")
    password_hash = os.getenv("DATASWIPE_PASSWORD_HASH", "")
    legacy_password = os.getenv("DATASWIPE_PASSWORD", "")
    secret = os.getenv("DATASWIPE_SECRET", "dev-only-change-me")
    max_upload_bytes = int(os.getenv("DATASWIPE_MAX_UPLOAD_MB", "4096")) * 1024 * 1024
    max_disk_bytes = int(os.getenv("DATASWIPE_MAX_DISK_GB", "100")) * 1024**3
    max_jobs = max(1, int(os.getenv("DATASWIPE_MAX_JOBS", "1")))
    retention_seconds = int(os.getenv("DATASWIPE_RETENTION_SECONDS", str(3 * 60 * 60)))
    token_hours = 24 * 30
    demo_token_hours = 6
    demo_max_upload_bytes = 250 * 1024 * 1024
    demo_reservation_minutes = 30
    client_ip_header = os.getenv("DATASWIPE_CLIENT_IP_HEADER", "X-DataSwipe-Client-IP")
    trusted_proxy_networks = tuple(x.strip() for x in os.getenv("DATASWIPE_TRUSTED_PROXY_NETWORKS", "127.0.0.1/32,::1/128,172.16.0.0/12").split(",") if x.strip())


settings = Settings()
settings.data_dir.mkdir(parents=True, exist_ok=True)
