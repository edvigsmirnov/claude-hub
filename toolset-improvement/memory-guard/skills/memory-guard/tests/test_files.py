import errno
import os
import sys
import unittest
from unittest import mock

from memory_case import MemoryCase
from memory_guard import files


class WriteWholeFileTest(MemoryCase):
    def setUp(self):
        super().setUp()
        self.path = self.home / "folder" / "settings.json"

    def list_folder(self):
        return sorted(path.name for path in self.path.parent.iterdir())

    def test_the_text_replaces_the_earlier_one_in_a_new_folder(self):
        files.write_whole_file(self.path, "first, longer\n")
        files.write_whole_file(self.path, "ü\n")
        self.assertEqual(self.path.read_bytes(), "ü\n".encode())
        self.assertEqual(self.list_folder(), ["settings.json"])

    def test_a_full_disk_leaves_the_earlier_text_and_no_other_file(self):
        files.write_whole_file(self.path, "earlier")
        with mock.patch.object(files.os, "fsync", side_effect=OSError(errno.ENOSPC, "No space left on device")):
            with self.assertRaises(OSError):
                files.write_whole_file(self.path, "later")
        self.assertEqual(self.path.read_text(encoding="utf-8"), "earlier")
        self.assertEqual(self.list_folder(), ["settings.json"])

    def test_a_file_that_is_being_read_is_replaced_once_it_is_free(self):
        replace = os.replace
        refusals = [PermissionError(), PermissionError()]

        def replace_when_free(source, target):
            if refusals:
                raise refusals.pop()
            replace(source, target)
        with mock.patch.object(files.os, "replace", replace_when_free), mock.patch.object(files.time, "sleep"):
            files.write_whole_file(self.path, "later")
        self.assertEqual(self.path.read_text(encoding="utf-8"), "later")

    @unittest.skipIf(sys.platform == "win32", "Windows has no such permissions, and links need special rights there")
    def test_permissions_and_links_stay(self):
        files.write_whole_file(self.path, "private")
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.path.chmod(0o640)
        link = self.home / "link.json"
        link.symlink_to(self.path)
        files.write_whole_file(link, "through the link")
        self.assertTrue(link.is_symlink())
        self.assertEqual(self.path.read_text(encoding="utf-8"), "through the link")
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o640)


if __name__ == "__main__":
    unittest.main()
