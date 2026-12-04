import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from _bootstrap import setup_astrbot_path  # noqa: E402

setup_astrbot_path()

from astrbot_plugin_manwa.services.history import HistoryService  # noqa: E402


class HistoryServiceTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.path = Path(self.temp_dir.name) / "history.json"
        self.service = HistoryService(
            SimpleNamespace(data_dir=Path(self.temp_dir.name), history_max=200)
        )

    def test_non_dict_history_file_is_treated_as_empty(self):
        self.path.write_text(json.dumps([1, 2, 3]), encoding="utf-8")

        self.assertEqual(self.service.load(), {})
        self.assertEqual(self.service.list("1"), [])

    def test_invalid_json_is_treated_as_empty(self):
        self.path.write_text("{not json", encoding="utf-8")

        self.assertEqual(self.service.load(), {})
        self.assertEqual(self.service.list("1"), [])


if __name__ == "__main__":
    unittest.main()
