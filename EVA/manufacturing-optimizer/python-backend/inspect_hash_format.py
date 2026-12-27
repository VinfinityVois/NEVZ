import os
from dotenv import load_dotenv
from password_security import is_password_hash

load_dotenv(".env", override=True)

value = os.getenv("NEVZ_ADMIN_PASSWORD_HASH", "")

print("HASH exists:", bool(value))
print("HASH valid:", is_password_hash(value))

if value:
    parts = value.split("$")
    print("Parts count:", len(parts))
    print("Algorithm:", parts[0] if len(parts) == 4 else "INVALID")
    print("Iterations:", parts[1] if len(parts) == 4 else "INVALID")
    print("Salt length:", len(parts[2]) if len(parts) == 4 else 0)
    print("Digest length:", len(parts[3]) if len(parts) == 4 else 0)
