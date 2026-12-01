from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import ipaddress
import uuid
from typing import Optional

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from fastapi import Depends, HTTPException, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import settings
from .db import connect, now_iso


bearer = HTTPBearer(auto_error=False)
password_hasher = PasswordHasher()


@dataclass(frozen=True)
class AuthContext:
    role: str
    subject: str

    @property
    def is_owner(self) -> bool:
        return self.role == "owner"


def _token(role: str, subject: str, hours: int) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {"sub": subject, "role": role, "iat": now, "exp": now + timedelta(hours=hours)},
        settings.secret,
        algorithm="HS256",
    )


def login(username: str, password: str) -> str:
    login_ok = hmac.compare_digest(username.encode(), settings.owner_login.encode())
    password_ok = False
    if settings.password_hash:
        try:
            password_ok = password_hasher.verify(settings.password_hash, password)
        except (VerifyMismatchError, InvalidHashError):
            password_ok = False
    elif settings.legacy_password:
        # Development compatibility only. Production uses DATASWIPE_PASSWORD_HASH.
        password_ok = hmac.compare_digest(password.encode(), settings.legacy_password.encode())
    if not (login_ok and password_ok):
        raise HTTPException(401, "Incorrect login or password")
    return _token("owner", "owner", settings.token_hours)


def client_ip(request: Request) -> str:
    peer_text = request.client.host if request.client else ""
    try:
        peer = ipaddress.ip_address(peer_text)
    except ValueError:
        raise HTTPException(400, "Unable to verify network address")
    trusted = any(peer in ipaddress.ip_network(network) for network in settings.trusted_proxy_networks)
    forwarded = request.headers.get(settings.client_ip_header) if trusted else None
    candidate = forwarded.strip() if forwarded else peer_text
    try:
        return ipaddress.ip_address(candidate).compressed
    except ValueError:
        raise HTTPException(400, "Unable to verify network address")


def ip_fingerprint(request: Request) -> str:
    return hmac.new(settings.secret.encode(), client_ip(request).encode(), hashlib.sha256).hexdigest()


def start_demo(request: Request) -> str:
    fingerprint = ip_fingerprint(request)
    now = datetime.now(timezone.utc)
    reservation_cutoff = (now - timedelta(minutes=settings.demo_reservation_minutes)).isoformat()
    session_id = uuid.uuid4().hex
    expires_at = (now + timedelta(hours=settings.demo_token_hours)).isoformat()
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        usage = db.execute("SELECT * FROM demo_ip_usage WHERE ip_hash=?", (fingerprint,)).fetchone()
        if usage and usage["state"] in {"uploaded", "consumed"}:
            raise HTTPException(429, "Demo has already been used from this network")
        if usage and usage["state"] == "reserved" and usage["updated_at"] > reservation_cutoff:
            raise HTTPException(409, "A demo session is already active for this network")
        db.execute("DELETE FROM demo_ip_usage WHERE ip_hash=?", (fingerprint,))
        db.execute(
            "INSERT INTO demo_sessions(id,ip_hash,created_at,expires_at) VALUES(?,?,?,?)",
            (session_id, fingerprint, now.isoformat(), expires_at),
        )
        db.execute(
            "INSERT INTO demo_ip_usage(ip_hash,state,session_id,created_at,updated_at) VALUES(?,?,?,?,?)",
            (fingerprint, "reserved", session_id, now.isoformat(), now.isoformat()),
        )
    return _token("demo", session_id, settings.demo_token_hours)


def release_demo_reservation(session_id: str) -> None:
    with connect() as db:
        db.execute("DELETE FROM demo_ip_usage WHERE session_id=? AND state='reserved'", (session_id,))


def release_demo_after_processing_error(session_id: str) -> None:
    with connect() as db:
        db.execute("DELETE FROM demo_ip_usage WHERE session_id=? AND state IN ('reserved','uploaded')", (session_id,))


def mark_demo_uploaded(session_id: str) -> None:
    with connect() as db:
        db.execute("UPDATE demo_ip_usage SET state='uploaded',updated_at=? WHERE session_id=? AND state='reserved'", (now_iso(), session_id))


def ensure_demo_reservation(session_id: str) -> None:
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        session = db.execute("SELECT ip_hash FROM demo_sessions WHERE id=?", (session_id,)).fetchone()
        if not session:
            raise HTTPException(401, "Demo session expired")
        usage = db.execute("SELECT state,session_id FROM demo_ip_usage WHERE ip_hash=?", (session["ip_hash"],)).fetchone()
        if usage and usage["state"] == "consumed":
            raise HTTPException(429, "Demo has already been used from this network")
        if usage and usage["state"] == "uploaded" and usage["session_id"] == session_id:
            return
        if usage and usage["state"] == "uploaded":
            raise HTTPException(429, "Demo has already been used from this network")
        if usage and usage["session_id"] != session_id:
            raise HTTPException(409, "A demo session is already active for this network")
        if not usage:
            now = now_iso()
            db.execute("INSERT INTO demo_ip_usage(ip_hash,state,session_id,created_at,updated_at) VALUES(?,?,?,?,?)", (session["ip_hash"], "reserved", session_id, now, now))


def consume_demo_reservation(session_id: str) -> None:
    with connect() as db:
        db.execute(
            "UPDATE demo_ip_usage SET state='consumed',updated_at=? WHERE session_id=? AND state IN ('reserved','uploaded')",
            (now_iso(), session_id),
        )


def require_auth(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
    token: Optional[str] = Query(default=None),
) -> AuthContext:
    raw_token = credentials.credentials if credentials else token
    if not raw_token:
        raise HTTPException(401, "Authentication required")
    try:
        payload = jwt.decode(raw_token, settings.secret, algorithms=["HS256"])
        role = payload.get("role")
        subject = payload.get("sub")
        if role not in {"owner", "demo"} or not subject:
            raise ValueError()
    except Exception:
        raise HTTPException(401, "Session expired")
    if role == "demo":
        fingerprint = ip_fingerprint(request)
        with connect() as db:
            session = db.execute(
                "SELECT ip_hash,expires_at FROM demo_sessions WHERE id=?", (subject,)
            ).fetchone()
        if not session or session["ip_hash"] != fingerprint or session["expires_at"] <= now_iso():
            raise HTTPException(401, "Demo session expired")
    return AuthContext(role=role, subject=subject)
