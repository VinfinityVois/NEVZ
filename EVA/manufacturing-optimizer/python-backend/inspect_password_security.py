import inspect
import password_security

print("MODULE:", password_security.__file__)
print("\n=== VERIFY FUNCTION ===")
print(inspect.getsource(password_security.verify_password))

for name in ("hash_password", "create_password_hash", "generate_password_hash"):
    if hasattr(password_security, name):
        print(f"\n=== {name} ===")
        print(inspect.getsource(getattr(password_security, name)))
