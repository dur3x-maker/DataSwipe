from getpass import getpass

from argon2 import PasswordHasher


password = getpass("Owner password: ")
confirmation = getpass("Repeat owner password: ")

if not password:
    raise SystemExit("Password cannot be empty")
if password != confirmation:
    raise SystemExit("Passwords do not match")

print(PasswordHasher().hash(password))
