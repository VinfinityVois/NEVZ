"""Пересобрать модели задержек и аномалий в текущем окружении Python.

Нужно, когда сохранённый .joblib создан другими версиями NumPy/scikit-learn
и не загружается. Старые файлы сохраняются рядом с расширением .bak.

    python scripts/rebuild_delay_model.py --db путь/к/базе.db
"""
import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ai.predictor import Predictor, resolve_model_dir  # noqa: E402
from ai.training_data_pipeline import build_samples_from_rows, load_operations_from_db  # noqa: E402

FILES = ("delay_model.joblib", "delay_train_meta.json", "anomaly_model.joblib")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", required=True, help="SQLite-база с завершёнными операциями")
    parser.add_argument("--allow-demo", action="store_true", help="разрешить обучение на демо-базе")
    args = parser.parse_args()

    db = Path(args.db).resolve()
    if not db.is_file():
        print(f"База не найдена: {db}")
        return 1
    if "demo" in db.as_posix().lower() and not args.allow_demo:
        print("Это демо-база с выдуманными данными. Для показа добавьте --allow-demo.")
        return 1

    samples, _ = build_samples_from_rows(load_operations_from_db(str(db)))
    print(f"Пригодных завершённых операций: {len(samples)}")
    if len(samples) < 20:
        print("Мало данных (нужно не меньше 20). Старые файлы не изменены.")
        return 1

    model_dir = resolve_model_dir(None)
    for name in FILES:
        source = model_dir / name
        if source.is_file():
            shutil.copy2(source, source.with_name(name + ".bak"))

    result = Predictor().train_delay_model(samples, save=True)
    check = Predictor()
    if not result.get("success") or check.delay_model is None:
        print("Не удалось пересобрать модель:", result.get("message"))
        return 1
    print(f"Готово: {model_dir}")
    print(f"R² на обучающих данных: {result['r2_train']} (это не точность на новых данных)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
