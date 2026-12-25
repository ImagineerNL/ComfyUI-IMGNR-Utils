"""Saving and preview memory. Uses stand-ins for PIL, numpy and torch, so image content itself is not tested."""
import asyncio
import contextlib
import io
import os
import re
import sys
import threading
import types
import unittest
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from comfy_stubs import Request, load


class FakeImage:
    mode = "RGB"

    def __init__(self, content, width=64, height=32):
        self.content, self.width, self.height = content, width, height
        self.size = (width, height)

    def tobytes(self):
        return self.content.encode()

    def load(self):
        pass

    def copy(self):
        return FakeImage(self.content, self.width, self.height)

    def thumbnail(self, size):
        self.content = "small " + self.content

    def save(self, target, **options):
        if isinstance(target, io.BytesIO):
            target.write(self.tobytes())
        else:
            with open(target, "wb") as f:
                f.write(self.tobytes())


class FakeBatch(list):
    ndim = 4

    @property
    def shape(self):
        return (len(self), 32, 64, 3)


class SavingTestCase(unittest.TestCase):
    def setUp(self):
        pil = types.ModuleType("PIL")
        pil.Image = types.SimpleNamespace(open=lambda data: FakeImage(data.read().decode()))
        png = types.ModuleType("PIL.PngImagePlugin")
        png.PngInfo = lambda: types.SimpleNamespace(add_text=lambda *a: None)
        sys.modules.update({"PIL": pil, "PIL.PngImagePlugin": png,
                            "numpy": types.ModuleType("numpy"), "torch": types.ModuleType("torch")})
        self.module = load("preview_image_base64")
        self.utils = self.module.save_utils
        folder_paths = sys.modules["folder_paths"]
        self.output = folder_paths.get_output_directory()
        self.job = "job1"
        self.utils.get_executing_context = lambda: types.SimpleNamespace(prompt_id=self.job)

        server = sys.modules["server"].PromptServer.instance
        server.prompt_queue = types.SimpleNamespace(mutex=threading.RLock(), history={}, currently_running={})
        server.queue_updated = lambda: None
        self.queue = server.prompt_queue

    def run_node(self, *contents, workflow="w1", node="7", prompt=None, **fields):
        node_class = self.module.PreviewImageAdHocSaveNode()
        node_class.prepare_rgba = lambda images, mask: (images, None)
        node_class.tensor_to_pil = lambda images, index=0: images[index]
        values = {"filename_prefix": "ComfyUI", "counter": 5, "add_counter": True, "filename_extras": "", "autosave": True,
                  "embed_workflow": True, "overwrite": False, **fields}
        with contextlib.redirect_stdout(io.StringIO()):
            result = node_class.run(images=FakeBatch(FakeImage(c) for c in contents), unique_id=node,
                                    prompt=prompt or {}, extra_pnginfo={"workflow": {"id": workflow}}, **values)
        return result["ui"], result["ui"]["imgnr_b64_previews"][0], result["result"]

    def save_now(self, **fields):
        values = {"filename_prefix": "ComfyUI", "counter": 5, "add_counter": True, "filename_extras": "", "embed_workflow": True,
                  "overwrite": False, **fields}

        async def save():
            result = await self.module.imgnr_save_manual(Request(values))
            await asyncio.gather(*self.module.BACKGROUND_TASKS)
            return result
        with contextlib.redirect_stdout(io.StringIO()):
            return asyncio.run(save())

    def files(self):
        return sorted(os.path.relpath(os.path.join(folder, name), self.output).replace("\\", "/")
                      for folder, _, names in os.walk(self.output) for name in names)


class Filenames(SavingTestCase):
    def test_single_image(self):
        self.run_node("a")
        self.run_node("b", counter=6, filename_extras="upscaled v2")
        self.run_node("c", add_counter=False, filename_prefix="sub/name")
        self.assertEqual(self.files(), ["ComfyUI_00005.png", "ComfyUI_00006_upscaled v2.png", "sub/name.png"])

    def test_batch(self):
        ui, info, result = self.run_node("a", "b", "c", filename_extras="x", filename_prefix="sub/n")
        self.run_node("d", "e", add_counter=False)
        self.assertEqual(self.files(), ["ComfyUI_01.png", "ComfyUI_02.png",
                                        "sub/n_00005_01_x.png", "sub/n_00005_02_x.png", "sub/n_00005_03_x.png"])
        self.assertEqual((info["batch_size"], info["current_counter"], result[3], result[4]), (3, 6, 6, "sub/n_00005_01_x"))
        self.assertEqual(ui["images"][1], {"filename": "n_00005_02_x.png", "subfolder": "sub", "type": "output"})

    def test_large_batch_sorts_correctly(self):
        self.assertEqual([self.utils.get_image_number(i, 100) for i in (0, 98, 99)], ["001", "099", "100"])

    def test_overwrite(self):
        for overwrite, expected in ((False, "saved_as"), (True, "overwritten")):
            self.run_node("a", "b", node="1")
            _, info, _ = self.run_node("c", f"d{overwrite}", node="2", overwrite=overwrite)
            self.assertEqual(info["save_status"], expected)
        self.assertIn("ComfyUI_00005_01_001.png", self.files())

    def test_extras_stay_in_the_output_folder(self):
        for extras in ("/../../x", "..\\..\\x", "C:\\x", "a\nb"):
            with self.subTest(extras):
                _, info, _ = self.run_node("a" + extras, filename_extras=extras)
                self.assertEqual(info["save_error"], "")
        self.assertEqual(len(self.files()), 4)
        self.assertTrue(all("/" not in name for name in self.files()), self.files())

    def test_prefix_outside_the_output_folder(self):
        ui, info, _ = self.run_node("a", filename_prefix="../../x")
        self.assertEqual(info["save_status"], "error")
        self.assertIn("outside the output folder", info["save_error"])
        self.assertNotIn("images", ui)

    def test_dates(self):
        now = datetime(2026, 2, 3, 4, 5, 6)
        for text, expected in {"yyyy-MM-dd_hhmmss": "2026-02-03_040506", "yyyy-MM-dd_HHmmss": "2026-02-03_040506",
                               "d.M.yy h:m:s": "3.2.26 4:5:6"}.items():
            self.assertEqual(self.utils.format_date(text, now), expected)

    def test_node_values(self):
        prompt = {"3": {"class_type": "KSampler", "inputs": {"seed": 42}}}
        self.assertEqual(self.utils.format_comfy_string("a_%KSampler.seed%_%Nope.x%", prompt), "a_42_%Nope.x%")
        self.assertEqual(self.utils.format_comfy_string("%date:yyyy%", prompt, dates=False), "%date:yyyy%")

    def test_standard_node_title(self):
        prompt = {"5": {"class_type": "EmptyLatentImage", "inputs": {"width": 832, "height": 1216}, "_meta": {"title": "Empty Latent Image"}}}
        workflow = {"workflow": {"nodes": [{"id": 5, "type": "EmptyLatentImage"}]}} # Without a title: it was not changed
        text = "%Empty Latent Image.width%x%EmptyLatentImage.height%/image"
        self.assertEqual(self.utils.format_comfy_string(text, prompt, workflow), "832x1216/image")

    def test_same_rules_as_comfyui(self):
        """https://blenderneko.github.io/ComfyUI-docs/Interface/SaveFileFormatting/"""
        def fill_in(text):
            return self.utils.format_comfy_string(text, prompt, {"workflow": workflow})

        prompt = {
            "1": {"class_type": "KSampler", "inputs": {"seed": 1, "cfg": 8.0, "ok": True}, "_meta": {"title": "KSampler"}},
            "2": {"class_type": "KSampler", "inputs": {"seed": 2}, "_meta": {"title": "Refiner"}},
            "3": {"class_type": "Loader", "inputs": {"name": "sdxl\\a/b:c.safetensors", "size": ["9", 0]}, "_meta": {"title": "Refiner"}},
            "5:3": {"class_type": "KSampler", "inputs": {"seed": 53}, "_meta": {"title": "KSampler"}},
            "9": {"class_type": "SomeMath", "inputs": {"a": 640, "b": 2}},
        }
        workflow = {
            "nodes": [
                {"id": 1, "type": "KSampler", "properties": {"Node name for S&R": "KSampler"}},
                {"id": 2, "type": "KSampler", "title": "Refiner", "properties": {"Node name for S&R": "second"}},
                {"id": 3, "type": "Loader", "title": "Refiner"},
                {"id": 5, "type": "sub-1", "properties": {}}],
            "definitions": {"subgraphs": [{"id": "sub-1", "nodes": [
                {"id": 3, "type": "KSampler", "properties": {"Node name for S&R": "inner"}}, {"id": 4, "type": "sub-1"}]}]}
        }
        self.assertEqual(fill_in("%second.seed%_%inner.seed%"), "2_53") # Names set in the properties
        self.assertEqual(fill_in("%KSampler.seed%_%Refiner.seed%"), "1_2") # The first one, not the last one
        workflow["nodes"][2]["properties"] = {"Node name for S&R": "KSampler"}
        self.assertEqual(fill_in("%KSampler.seed%"), "1")
        self.assertEqual(fill_in("%Loader.name%/x"), "sdxl_a_b_c.safetensors/x") # Values can't add folders
        self.assertEqual(fill_in("%KSampler.cfg%_%KSampler.ok%_%Loader.size%"), "8_true_640")


    def test_image_variables(self):
        self.run_node("a", filename_prefix="%width%x%height%/n")
        self.assertEqual(self.files(), ["64x32/n_00005.png"])


class NameBeforeSaving(SavingTestCase):
    def next_name(self, **fields):
        values = {"filename_prefix": "sub/n", "counter": 5, "add_counter": True, "filename_extras": "", "overwrite": False,
                  "autosave": False, "batch_size": 1, "width": 64, "height": 32, **fields}
        return asyncio.run(self.module.imgnr_next_filename(Request(values)))

    def test_same_name_as_saving(self):
        prompt = {"3": {"class_type": "KSampler", "inputs": {"seed": 42}}}
        _, info, _ = self.run_node("a", autosave=False, prompt=prompt)
        for fields in ({}, {}, {"overwrite": True}, {"add_counter": False}, {"filename_extras": "x/y"},
                       {"filename_prefix": "%date:yyyy%/%width%_%KSampler.seed%"}, {"filename_prefix": ""}):
            with self.subTest(fields):
                fields = {"filename_prefix": "sub/n", **fields}
                expected = self.next_name(token=info["token"], **fields)
                saved = self.save_now(token=info["token"], **fields)
                self.assertEqual((expected["path"], expected["status"]), (saved["relative_path"], saved["save_status"]))

    def test_same_names_as_autosave(self):
        for _ in range(2):
            expected = self.next_name(autosave=True, batch_size=3)
            ui, info, _ = self.run_node("a", "b", str(_), filename_prefix="sub/n")
            self.assertEqual((expected["path"], expected["status"]), (info["saved_filename"], info["save_status"]))
            self.assertEqual(expected["last_name"], ui["images"][-1]["filename"])

    def test_writes_nothing(self):
        self.next_name(filename_prefix="new/folder/n")
        self.assertFalse(os.path.exists(self.output))

    def test_outside_the_output_folder(self):
        result = self.next_name(filename_prefix="../n")
        self.assertFalse(result["success"])
        self.assertIn("outside the output folder", result["message"])

    def test_values_that_are_not_known_yet(self):
        prompt = {"3": {"class_type": "KSampler", "inputs": {"seed": 42}}}
        _, info, _ = self.run_node("a", autosave=False, prompt=prompt)
        for fields, expected in (({}, ("%KSampler.seed%_00005.png", True)), ({"token": info["token"]}, ("42_00005.png", False)),
                                 ({"token": info["token"], "autosave": True}, ("%KSampler.seed%_00005.png", True))):
            result = self.next_name(filename_prefix="%KSampler.seed%", **fields)
            self.assertEqual((result["path"], result["is_pending"]), expected)

    def test_expired_preview(self):
        self.assertTrue(self.next_name(token="gone")["expired"])
        self.assertTrue(self.next_name(token="gone", prompt=None)["success"])


class Autosave(SavingTestCase):
    def test_same_image_is_saved_once(self):
        self.run_node("a", "b")
        ui, info, result = self.run_node("a", "b", counter=6)
        self.assertEqual((info["save_status"], info["current_counter"], result[4]), ("already_saved", 7, "ComfyUI_00005_01"))
        self.assertNotIn("images", ui)
        self.assertEqual(len(self.files()), 2)

        os.remove(os.path.join(self.output, "ComfyUI_00005_02.png"))
        self.run_node("a", "b", counter=7)
        self.assertEqual(self.files(), ["ComfyUI_00005_01.png", "ComfyUI_00007_01.png", "ComfyUI_00007_02.png"])

    def test_any_change_is_saved(self):
        self.run_node("a")
        for change in ({"filename_prefix": "other"}, {"filename_extras": "x"}, {"embed_workflow": False}, {"add_counter": False},
                       {"workflow": "w2"}, {"node": "8"}):
            _, info, _ = self.run_node("a", **change)
            self.assertNotEqual(info["save_status"], "already_saved", change)
            self.run_node("a")
        self.run_node("b", counter=9)
        self.assertIn("ComfyUI_00009.png", self.files())

    def test_failed_save(self):
        def fail(*args, **kwargs):
            raise PermissionError("read-only folder")
        original, FakeImage.save = FakeImage.save, lambda self, target, **kw: (
            original(self, target, **kw) if isinstance(target, io.BytesIO) else fail())
        self.addCleanup(setattr, FakeImage, "save", original)
        ui, info, result = self.run_node("a")
        self.assertEqual((info["save_status"], info["save_error"], info["current_counter"]), ("error", "read-only folder", 5))
        self.assertEqual(result[4], "ComfyUI_00005")
        self.assertEqual(self.save_now(token=info["token"])["message"], "read-only folder")


class SaveNow(SavingTestCase):
    def test_saves_the_shown_image_without_number(self):
        _, info, _ = self.run_node("a", "b", autosave=False)
        self.assertEqual((self.files(), info["save_status"], info["current_counter"]), ([], None, 5))
        result = self.save_now(token=info["token"], filename_prefix="new", filename_extras="x")
        self.assertTrue(result["success"])
        self.assertEqual((result["relative_path"], result["new_counter"]), ("new_00005_x.png", 6))
        self.save_now(token=info["token"], filename_prefix="new", add_counter=False)
        self.assertEqual(self.files(), ["new.png", "new_00005_x.png"])

    def test_expired_preview(self):
        self.assertTrue(self.save_now(token="gone")["expired"])
        self.assertTrue(self.save_now(token="gone", image="data:image/png;base64,YQ==")["success"])
        self.assertIn("Could not read", self.save_now(image="data:image/png;base64,/w==")["message"])

    def test_file_is_added_to_the_job(self):
        node_output = {"imgnr_b64_previews": ["x"]}
        outputs = {"7": node_output, "8": {}}
        self.queue.history["job1"] = {"outputs": outputs}
        _, info, _ = self.run_node("a", autosave=False)
        for overwrite in (False, True, False):
            self.save_now(token=info["token"], overwrite=overwrite)
        added = self.queue.history["job1"]["outputs"]["7"]
        self.assertEqual([i["filename"] for i in added["images"]], ["ComfyUI_00005.png", "ComfyUI_00005_001.png"])
        self.assertEqual(added["imgnr_b64_previews"], ["x"])
        self.assertEqual((outputs["7"], node_output), ({"imgnr_b64_previews": ["x"]},) * 2) # The originals are unchanged

    def test_job_that_is_still_running(self):
        _, info, _ = self.run_node("a", autosave=False)
        self.queue.currently_running[0] = (0, "job1")
        original_sleep = asyncio.sleep

        async def finish_job(seconds):
            self.queue.currently_running.clear()
            self.queue.history["job1"] = {"outputs": {}}
            await original_sleep(0)
        self.utils.asyncio = types.SimpleNamespace(sleep=finish_job, to_thread=asyncio.to_thread)
        self.save_now(token=info["token"])
        self.assertIn("7", self.queue.history["job1"]["outputs"])

    def test_problems_with_history_do_not_block_saving(self):
        _, info, _ = self.run_node("a", autosave=False)
        self.assertTrue(self.save_now(token=info["token"])["success"]) # Job not in history
        del self.queue.history
        self.assertTrue(self.save_now(token=info["token"])["success"])


class History(SavingTestCase):
    def get(self, function, token):
        return asyncio.run(function(types.SimpleNamespace(match_info={"token": token})))

    def test_every_image_of_a_batch(self):
        ui, _, _ = self.run_node("a", "b", "c")
        entries = ui["imgnr_b64_previews"]
        self.assertEqual([(e["batch_index"], e["batch_size"], e["saved_filename"]) for e in entries],
                         [(1, 3, "ComfyUI_00005_01.png"), (2, 3, "ComfyUI_00005_02.png"), (3, 3, "ComfyUI_00005_03.png")])
        self.assertEqual([self.get(self.module.imgnr_preview_image, e["token"])["body"] for e in entries], [b"a", b"b", b"c"])
        self.assertEqual(self.get(self.module.imgnr_preview_thumbnail, entries[1]["token"])["body"], b"small b")
        self.save_now(token=entries[2]["token"], filename_prefix="third")
        with open(os.path.join(self.output, "third_00005.png"), "rb") as f:
            self.assertEqual(f.read(), b"c")

    def test_first_image_stays_if_memory_is_full(self):
        self.module.PREVIEWS.max_bytes = 1
        ui, info, _ = self.run_node("a", "b", "c", autosave=False)
        tokens = [e["token"] for e in ui["imgnr_b64_previews"]]
        self.assertEqual(asyncio.run(self.module.imgnr_preview_exists(Request({"tokens": tokens}))), {"tokens": [info["token"]]})

    def test_very_large_batch(self):
        ui, _, _ = self.run_node(*map(str, range(60)))
        self.assertEqual((len(ui["imgnr_b64_previews"]), len(self.files())), (50, 60))

    def test_no_save_node_only_keeps_the_first_image(self):
        node = self.module.PreviewImageBase64Node()
        node.prepare_rgba = lambda images, mask: (images, None)
        node.tensor_to_pil = lambda images, index=0: images[index]
        entries = node.run(FakeBatch([FakeImage("a"), FakeImage("b")]))["ui"]["imgnr_b64_previews"]
        self.assertEqual((len(entries), entries[0]["has_history"], entries[0]["batch_size"]), (1, False, 2))


class Memory(SavingTestCase):
    def test_limit(self):
        store = self.utils.PreviewStore(max_bytes=100)
        tokens = [store.add(b"x" * 30, prompt=None) for _ in range(10)]
        self.assertLessEqual(store.total, 100)
        self.assertEqual(store.total, sum(e["size"] for e in store.entries.values()))
        self.assertIsNone(store.get(tokens[0]))
        self.assertIsNotNone(store.get(tokens[-1]))
        big = store.add(b"x" * 1000)
        self.assertEqual(list(store.entries), [big])

    def test_output_has_no_image(self):
        ui, info, _ = self.run_node("a")
        self.assertNotIn("data:image", str(ui))
        self.assertTrue(re.fullmatch(r"[0-9a-f]{32}", info["token"]))
        self.assertEqual((info["workflow_id"], info["node_id"], info["params"]["counter"]), ("w1", "7", 5))


if __name__ == "__main__":
    unittest.main()
