import json
import tempfile
import unittest
from pathlib import Path

from production.config_store import (
    CalendarConfigStoreError, load_calendar_config, save_calendar_config
)


class CalendarConfigStoreTests(unittest.TestCase):
    def test_missing_config_is_not_fabricated(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertIsNone(load_calendar_config(Path(directory) / "calendar.json"))

    def test_save_and_load_round_trip_unicode(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "calendar.json"
            data = {"plant": "НЭВЗ", "shifts": {"6": [{"name": "Ночная"}]}}
            save_calendar_config(path, data)
            self.assertEqual(data, load_calendar_config(path))

    def test_oversized_and_invalid_json_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "calendar.json"
            path.write_text("{" + (" " * (1024 * 1024)), encoding="utf-8")
            with self.assertRaises(CalendarConfigStoreError):
                load_calendar_config(path)
            path.write_text("not json", encoding="utf-8")
            with self.assertRaises(CalendarConfigStoreError):
                load_calendar_config(path)

    def test_non_json_values_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(CalendarConfigStoreError):
                save_calendar_config(Path(directory) / "calendar.json", {"bad": float("nan")})


if __name__ == "__main__":
    unittest.main()
