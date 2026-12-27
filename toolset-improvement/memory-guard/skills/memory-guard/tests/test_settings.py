import json
import unittest

from memory_case import MemoryCase
from memory_guard.settings import (
    GIGABYTE, Settings, SettingsError, get_settings_path, load_settings, propose_settings, save_settings,
)


class ProposeSettingsTest(unittest.TestCase):
    def test_limits_follow_the_memory_of_the_computer(self):
        cases = {8: (4, 2, 3), 16: (9, 2, 6), 32: (19, 4, 14), 64: (38, 8, 28)}
        for total_gb, expected in cases.items():
            with self.subTest(total_gb=total_gb):
                proposed = propose_settings(total_gb * GIGABYTE)
                self.assertEqual((proposed.jobs_gb, proposed.free_gb, proposed.command_gb), expected)

    def test_a_tiny_computer_still_gets_valid_limits(self):
        proposed = propose_settings(GIGABYTE)
        self.assertEqual((proposed.jobs_gb, proposed.command_gb), (1, 1))


class LoadSettingsTest(MemoryCase):
    def test_without_a_file_the_proposed_limits_hold(self):
        self.assertEqual(load_settings(16 * GIGABYTE), propose_settings(16 * GIGABYTE))

    def test_saved_settings_come_back(self):
        settings = Settings(jobs_gb=8, free_gb=2, command_gb=6, swap_gb=6, cpu_list="2-7,14-19")
        save_settings(settings)
        self.assertEqual(load_settings(16 * GIGABYTE), settings)

    def write_file(self, text):
        path = get_settings_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_a_missing_value_is_the_proposed_one(self):
        self.write_file(json.dumps({"jobs_gb": 5}))
        settings = load_settings(16 * GIGABYTE)
        self.assertEqual((settings.jobs_gb, settings.free_gb), (5, 2))

    def test_a_file_that_cannot_be_used_is_named_with_the_reason(self):
        cases = {
            "{": "is not valid JSON",
            "[1]": "holds no JSON object",
            '{"jobs": 5}': "unknown names: jobs",
            '{"jobs_gb": 0}': "jobs_gb is a whole number from 1, not 0",
            '{"jobs_gb": true}': "jobs_gb is a whole number from 1, not True",
            '{"free_gb": "2"}': "free_gb is a whole number from 0, not '2'",
            '{"cpu_list": 3}': "cpu_list is a text",
        }
        for text, reason in cases.items():
            with self.subTest(text=text):
                self.write_file(text)
                with self.assertRaises(SettingsError) as caught:
                    load_settings(16 * GIGABYTE)
                self.assertIn(str(get_settings_path()), str(caught.exception))
                self.assertIn(reason, str(caught.exception))


if __name__ == "__main__":
    unittest.main()
