import os
from pathlib import Path
from getpass import getpass
from dotenv import load_dotenv

from password_security import verify_password

env_path = Path(".env")

print("=== ENVIRONMENT ===")
print(".env exists:", env_path.exists())

load_dotenv(env_path, override=True)

password_hash = os.getenv("NEVZ_ADMIN_PASSWORD_HASH", "")
plain_password = os.getenv("NEVZ_ADMIN_PASSWORD", "")

print("HASH configured:", bool(password_hash))
print("Plain password configured:", bool(plain_password))
print("HASH prefix valid:", password_hash.startswith("pbkdf2_sha256$600000$"))
print("HASH length:", len(password_hash))

if password_hash:
    password = getpass("Enter admin password for local verification: ")
    try:
        result = verify_password(password, password_hash)
        print("HASH SELF-TEST:", "PASS" if result else "FAIL")
    except Exception as exc:
        print("HASH SELF-TEST ERROR:", type(exc).__name__, str(exc))
else:
    print("HASH SELF-TEST: SKIPPED  HASH is missing")
