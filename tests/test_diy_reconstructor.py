import asyncio
import contextlib
import io
import os
import sys
import unittest
import urllib.error

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from comfy_stubs import Request, load


class Restore(unittest.TestCase):
    def setUp(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.module = load("diy_reconstructor", {"mine.txt": "[A]\nold\n"})
        self.downloads = {}
        self.module.fetch_library_file = self.fetch

    def fetch(self, filename):
        result = self.downloads.get(filename)
        if isinstance(result, Exception):
            raise result
        return result

    def restore(self, action, filename="mine.txt", headers=("A", "B")):
        with contextlib.redirect_stdout(io.StringIO()):
            return asyncio.run(self.module.reconstruct_do(Request({"action": action, "filename": filename, "headers": list(headers)})))

    def files(self):
        result = {}
        for name in os.listdir(self.module.TARGET_DIR):
            if name != "example.txt":
                with open(os.path.join(self.module.TARGET_DIR, name), encoding="utf-8") as f:
                    result[name] = f.read()
        return result

    def test_existing_file_is_backed_up(self):
        self.downloads["mine.txt"] = "[A]\nnew"
        for action in ("create", "download"):
            before = self.files()
            result = self.restore(action)
            self.assertTrue(result["success"], result)
            after = self.files()
            backup = (set(after) - set(before)).pop()
            self.assertTrue(backup.startswith("mine.txt.") and backup.endswith(".bak"))
            self.assertEqual(after[backup], before["mine.txt"])
            self.assertIn(backup, result["message"])
        self.assertEqual(after["mine.txt"], "[A]\nnew")

    def test_failed_download_changes_nothing(self):
        before = self.files()
        for problem in (urllib.error.URLError("no internet"), TimeoutError("timed out"), None, "[]\nnot valid"):
            self.downloads["mine.txt"] = problem
            result = self.restore("download")
            self.assertFalse(result["success"])
            self.assertIn("othing was changed", result["message"])
            self.assertEqual(self.files(), before)

    def test_check(self):
        check = lambda name: asyncio.run(self.module.reconstruct_check(Request({"filename": name})))
        self.downloads["My File.txt"] = "[A]\nx"
        self.assertEqual(check("My_File"), {"exists": True, "found_name": "My File.txt"})
        self.assertEqual(check("other"), {"exists": False})
        self.downloads["offline.txt"] = urllib.error.URLError("no internet")
        self.assertIn("no internet", check("offline")["error"])

    def test_restored_node_is_loaded(self):
        result = self.restore("restore_local", "ImageSizes.txt")
        self.assertTrue(result["loaded"])
        self.assertIn("DIY_ImageSizes_txt", self.module.diy_nodes.nodes.NODE_CLASS_MAPPINGS)

    def test_placeholder_is_a_valid_file(self):
        self.restore("create", "new.txt", ["Style", "a;b[c]", "", "<b>"])
        text = self.files()["new.txt"]
        self.assertEqual(self.module.diy_nodes.validate_text_content(text), (True, []))


if __name__ == "__main__":
    unittest.main()
