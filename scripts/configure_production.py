import os
from getpass import getpass
from pathlib import Path

from argon2 import PasswordHasher


config_dir = Path("/config")
env_path = config_dir / ".env"
if not env_path.exists():
    env_path = Path(__file__).resolve().parents[1] / ".env"

login = input("Owner login: ").strip()
if not login or any(character in login for character in "=\r\n"):
    raise SystemExit("Login cannot be empty or contain '=', CR, or LF")

password = getpass("Owner password: ")
confirmation = getpass("Repeat owner password: ")
if not password:
    raise SystemExit("Password cannot be empty")
if password != confirmation:
    raise SystemExit("Passwords do not match")

password_hash = PasswordHasher().hash(password)
replacements = {
    "DATASWIPE_OWNER_LOGIN": login,
    "DATASWIPE_PASSWORD_HASH": f"'{password_hash}'",
}

lines = env_path.read_text(encoding="utf-8").splitlines()
seen: set[str] = set()
updated: list[str] = []
for line in lines:
    key = line.split("=", 1)[0] if "=" in line else ""
    if key in replacements:
        updated.append(f"{key}={replacements[key]}")
        seen.add(key)
    else:
        updated.append(line)

for key, value in replacements.items():
    if key not in seen:
        updated.append(f"{key}={value}")

temporary_path = env_path.with_suffix(".tmp")
temporary_path.write_text("\n".join(updated) + "\n", encoding="utf-8")
os.chmod(temporary_path, 0o600)
os.replace(temporary_path, env_path)

print(f"Owner credentials saved to {env_path}; plaintext password was not stored.")
