#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Read-only diagnostic for existing NEVZ ML model artifacts.

This utility only locates and loads the configured artifacts. It never trains,
saves, replaces, renames or deletes any model file and does not access SQLite.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from ai.predictor import HAS_SKLEARN, SKLEARN_IMPORT_ERROR, Predictor, resolve_model_dir  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Проверить существующие ML-артефакты NEVZ без обучения")
    parser.add_argument("--model-dir", help="Каталог с delay_model.joblib и anomaly_model.joblib")
    args = parser.parse_args()

    if args.model_dir:
        os.environ["NEVZ_MODEL_DIR"] = str(Path(args.model_dir).expanduser())

    model_dir = resolve_model_dir()
    delay_path = model_dir / "delay_model.joblib"
    anomaly_path = model_dir / "anomaly_model.joblib"
    print("NEVZ ML artifact diagnostic (read-only)")
    print(f"Python: {sys.version.split()[0]}")
    print(f"NumPy: {__import__('numpy').__version__}")
    print(f"scikit-learn available: {HAS_SKLEARN}")
    if not HAS_SKLEARN:
        print(f"scikit-learn error: {SKLEARN_IMPORT_ERROR}")
    print(f"Model directory: {model_dir}")
    print(f"Directory exists: {model_dir.is_dir()}")
    for label, path in (("delay_model", delay_path), ("anomaly_model", anomaly_path)):
        print(f"{label} artifact exists: {path.is_file()}")
        if path.is_file():
            stat = path.stat()
            print(f"{label} artifact size: {stat.st_size} bytes")

    predictor = Predictor(config={"model_dir": str(model_dir)})
    delay_loaded = predictor.delay_model is not None
    anomaly_loaded = predictor.anomaly_model is not None
    print(f"Delay model loaded: {delay_loaded}")
    print(f"Anomaly model loaded: {anomaly_loaded}")
    for name, error in (predictor._model_load_errors or {}).items():
        if error:
            print(f"{name} load error: {error}")
    if predictor._delay_meta_load_error:
        print(f"Delay metadata error: {predictor._delay_meta_load_error}")
    return 0 if delay_loaded else 2


if __name__ == "__main__":
    raise SystemExit(main())
