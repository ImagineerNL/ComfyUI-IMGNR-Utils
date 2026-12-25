"""Tests for ABBA Switch, Catch and Edit Text and the Node Matcher. Run from the main folder of the pack with: python -m unittest discover tests"""
import json
import os
import sys
import types
import unittest
from unittest import mock

import comfy_stubs


class AbbaSwitch(unittest.TestCase):
    def setUp(self):
        self.switch = comfy_stubs.load("abba_switch").IMGNR_ABBASwitch().switch

    def test_whole_and_decimal_number(self):
        a, b = self.switch(1, 2.5, True)
        self.assertEqual((a, b), (2.5, 1))
        self.assertEqual((type(a), type(b)), (float, int))  # Not converted

    def test_other_types_are_refused(self):
        for a, b in ((True, 1), (1.0, False), ("1", 1), (None, 1)):
            with self.subTest(a=a, b=b), self.assertRaises(TypeError):
                self.switch(a, b, False)


class CatchEditText(unittest.TestCase):
    def setUp(self):
        self.node = comfy_stubs.load("catch_edit_text").CatchEditTextNode()

    def run_node(self, action, **kwargs):
        with mock.patch("builtins.print"):
            return self.node.process_text(["box"], [action], [True], unique_id=["1"], **kwargs)

    def test_input_is_lazy(self):
        self.assertTrue(self.node.INPUT_TYPES()["optional"]["input_text"][1]["lazy"])

    def test_connected_node_only_runs_when_needed(self):
        status = self.node.check_lazy_status
        self.assertEqual(status(action=["use_input"], input_text=(None,)), ["input_text"])
        self.assertEqual(status(action=["use_input"]), [])  # Nothing connected
        self.assertEqual(status(action=["use_edit_mute_input"], input_text=(None,)), [])
        self.assertEqual(status(action=["use_edit_block_inputnode"], input_text=(None,)), [])

    def test_result(self):
        self.assertEqual(self.run_node("use_input", input_text=["new"])["result"], ("new",))
        self.assertEqual(self.run_node("use_input", input_text=[""])["result"], ("",))
        self.assertEqual(self.run_node("use_input")["result"], ("box",))  # Nothing connected
        self.assertEqual(self.run_node("use_edit_mute_input", input_text=[None])["result"], ("box",))

    def test_workflow_id(self):
        info = [{"workflow": {"id": "abc", "nodes": []}}]
        self.assertEqual(self.run_node("use_input", input_text=["x"], workflow_info=info)["ui"]["workflow_id"], ["abc"])
        self.assertNotIn("workflow_id", self.run_node("use_input", input_text=["x"], workflow_info=[None])["ui"])


def node_class(inputs, outputs):
    return type("Node", (), {"INPUT_TYPES": classmethod(lambda cls: {"required": inputs}), "RETURN_TYPES": outputs})


class NodeMatcher(unittest.TestCase):
    def setUp(self):
        self.module = comfy_stubs.load("umhanft_logic")
        self.installed = sys.modules["nodes"].NODE_CLASS_MAPPINGS
        self.installed.update({
            "LoadThing": node_class({"image": ("IMAGE",)}, ("IMAGE",)),
            "OtherThing": node_class({"image": ("IMAGE",)}, ("IMAGE",)),
            "Broken": types.SimpleNamespace(),  # Can't be scanned
        })
        self.addCleanup(mock.patch.stopall)
        mock.patch("builtins.print").start()

    def matcher(self):
        """A new matcher, as after a restart, that counts its scans."""
        matcher = self.module.UMHANFT_Logic()
        matcher.scan_all = mock.Mock(wraps=matcher.scan_all)
        return matcher

    def find(self, matcher):
        return [a["name"] for a in matcher.find_alternatives("LoadThing")]

    def test_scans_once(self):
        matcher = self.matcher()
        self.assertEqual(matcher.scan_all.call_count, 0)  # Not while ComfyUI starts
        for _ in range(3):
            self.assertEqual(self.find(matcher), ["OtherThing"])
        self.assertEqual(matcher.scan_all.call_count, 1)

        restarted = self.matcher()
        self.assertEqual(self.find(restarted), ["OtherThing"])
        self.assertEqual(restarted.scan_all.call_count, 0)

    def test_scans_when_other_nodes_are_installed(self):
        self.find(self.matcher())
        # The same number of nodes, but a different one
        del self.installed["OtherThing"]
        self.installed["NewThing"] = node_class({"image": ("IMAGE",)}, ("IMAGE",))
        matcher = self.matcher()
        self.assertEqual(self.find(matcher), ["NewThing"])
        self.assertEqual(matcher.scan_all.call_count, 1)

    def test_unreadable_or_old_file(self):
        path = self.module.logic_instance.user_db_path
        os.makedirs(os.path.dirname(path), exist_ok=True)
        for text in ("{", json.dumps({"LoadThing": {}}), "[]"):
            with self.subTest(text=text):
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text)
                self.assertEqual(self.find(self.matcher()), ["OtherThing"])


if __name__ == "__main__":
    unittest.main()
