"""Regression tests for ML training manager safety guarantees."""
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from ai.training_manager import MLTrainingManager


class MLTrainingManagerSafetyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = self.root / "manufacturing.db"
        self.models = self.root / "models"
        self.models.mkdir()
        with sqlite3.connect(self.db) as conn:
            conn.execute("CREATE TABLE operations (id INTEGER PRIMARY KEY, op_number INTEGER, status TEXT, actual_end TEXT, end_date TEXT, duration REAL, labor_hours REAL, people_count INTEGER, priority TEXT, prev_ops TEXT, next_ops TEXT, time_reserve REAL, post INTEGER)")
            conn.execute("CREATE TABLE ml_training_state (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            conn.execute("CREATE TABLE ml_training_runs (id INTEGER PRIMARY KEY AUTOINCREMENT, started_at TEXT NOT NULL, finished_at TEXT, status TEXT NOT NULL, dataset_kind TEXT NOT NULL, samples_total INTEGER NOT NULL DEFAULT 0, samples_train INTEGER NOT NULL DEFAULT 0, samples_validation INTEGER NOT NULL DEFAULT 0, candidate_mae REAL, active_mae REAL, promoted INTEGER NOT NULL DEFAULT 0, model_version TEXT, message TEXT)")
            conn.execute("CREATE TABLE ml_model_versions (version TEXT PRIMARY KEY, created_at TEXT NOT NULL, status TEXT NOT NULL, dataset_kind TEXT NOT NULL, samples_total INTEGER NOT NULL, validation_mae REAL, validation_baseline_mae REAL, artifact_dir TEXT NOT NULL, metrics_json TEXT NOT NULL)")

    def tearDown(self):
        self.temp.cleanup()

    def test_demo_database_is_classified_as_synthetic(self):
        demo_db = self.root / "data" / "demo" / "manufacturing_demo.db"
        demo_db.parent.mkdir(parents=True)
        sqlite3.connect(demo_db).close()
        manager = MLTrainingManager(str(demo_db), str(self.models))
        self.assertEqual(manager._dataset_kind(), "synthetic_demo")

    def test_status_exposes_empty_registry(self):
        manager = MLTrainingManager(str(self.db), str(self.models))
        status = manager.status()
        self.assertEqual(status["dataset_kind"], "production")
        self.assertIsNone(status["active_version"])
        self.assertEqual(status["versions"], [])

    def test_rollback_rejects_demo_database(self):
        demo_db = self.root / "data" / "demo" / "manufacturing_demo.db"
        demo_db.parent.mkdir(parents=True)
        sqlite3.connect(demo_db).close()
        manager = MLTrainingManager(str(demo_db), str(self.models))
        with self.assertRaises(ValueError):
            manager.rollback("v20261218T020000Z-r1")


if __name__ == "__main__":
    unittest.main()
