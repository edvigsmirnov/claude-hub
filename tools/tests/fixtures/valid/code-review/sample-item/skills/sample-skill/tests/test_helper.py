import importlib.util
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "helper.py"
spec = importlib.util.spec_from_file_location("helper", SCRIPT)
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)


class HelperTest(unittest.TestCase):
    def test_greeting(self):
        self.assertEqual(helper.get_greeting(), "hello")
