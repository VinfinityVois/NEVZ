import sys

print("Python:", sys.version)
print("Executable:", sys.executable)

modules = [
    "fastapi",
    "uvicorn",
    "pydantic",
    "numpy",
    "pandas",
    "sklearn",
    "networkx",
    "xgboost",
    "lightgbm",
    "catboost",
    "ortools",
    "shap",
    "dotenv",
    "sqlalchemy",
]

failed = []

for module in modules:
    try:
        imported = __import__(module)
        version = getattr(imported, "__version__", "OK")
        print(f"[OK] {module}: {version}")
    except Exception as exc:
        failed.append((module, str(exc)))
        print(f"[FAIL] {module}: {exc}")

if failed:
    print("\nFAILED IMPORTS:")
    for module, error in failed:
        print(module, error)
    sys.exit(1)

print("\nALL IMPORTS SUCCESSFUL")
