"""%Node.widget% in filenames that are linked to the save nodes of ComfyUI."""
import contextlib
import copy
import io
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from comfy_stubs import PACK_DIR, load

SIZE = "%Empty Latent Image.width%x%Empty Latent Image.height%"
DIY_FILE = f"""[Folder];[Path]
Size;{SIZE}/image
Plain;plain/image
Date;%date:yyyy%/%width%
[Name]
[concat=File];"{SIZE}/";[Name]
"""


def node(class_type, title=None, **inputs):
    return {"class_type": class_type, "inputs": inputs, "_meta": {"title": title or class_type}}


class LinkedFilenames(unittest.TestCase):
    def setUp(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.module = load("linked_filenames", {"paths.txt": DIY_FILE})
        diy = sys.modules["imgnr_pack_under_test.diy_nodes"]
        self.outputs = list(diy.NODE_CLASS_MAPPINGS["DIY_paths_txt"].RETURN_NAMES)

    def prompt(self, output="Path", folder="Size", name="cat", **others):
        return {
            "5": node("EmptyLatentImage", "Empty Latent Image", width=832, height=1216),
            "8": node("DIY_paths_txt", Folder=folder, Name=name),
            "9": node("SaveImage", "Save Image", images=["3", 0], filename_prefix=["8", self.outputs.index(output)]),
            **others}

    def queue(self, prompt, workflow=None, node_id="9"):
        data = {"prompt": prompt, "extra_data": {"extra_pnginfo": {"workflow": workflow}} if workflow else {}}
        self.printed = io.StringIO()
        with contextlib.redirect_stdout(self.printed):
            return self.module.fill_in_linked_filenames(data)["prompt"][node_id]["inputs"]["filename_prefix"]

    def test_text_from_a_diy_node(self):
        self.assertEqual(self.queue(self.prompt()), "832x1216/image")
        self.assertEqual(self.queue(self.prompt("File")), "832x1216/cat")
        self.assertRegex(self.queue(self.prompt(folder="Date")), r"^\d{4}/%width%$") # ComfyUI fills in %width% when saving

    def test_nothing_to_fill_in_keeps_the_link(self):
        for prompt in (self.prompt(folder="Plain"), self.prompt("Name", name="100% wool, 50% silk"), self.prompt("Name", name="%Nope.x%")):
            before = copy.deepcopy(prompt)
            self.queue(prompt)
            self.assertEqual(prompt, before)

    def test_only_the_save_node_changes(self):
        prompt = self.prompt()
        before = copy.deepcopy(prompt)
        self.queue(prompt)
        before["9"]["inputs"]["filename_prefix"] = "832x1216/image"
        self.assertEqual(prompt, before)

    def test_primitive_nodes_and_linked_fields(self):
        prompt = self.prompt("File", name=["20", 0], **{"20": node("PrimitiveString", value="dog"), "21": node("PrimitiveInt", value=640)})
        prompt["5"]["inputs"]["width"] = ["21", 0]
        self.assertEqual(self.queue(prompt), "640x1216/dog")
        prompt["9"]["inputs"]["filename_prefix"] = ["20", 0]
        prompt["20"]["inputs"]["value"] = "%PrimitiveInt.value%"
        self.assertEqual(self.queue(prompt), "640")

    def test_value_that_needs_a_run(self):
        prompt = self.prompt()
        prompt["5"]["inputs"]["width"] = ["30", 0]
        prompt["30"] = node("SomeMath", a=1)
        self.assertEqual(self.queue(prompt), "%Empty Latent Image.width%x1216/image")
        prompt["9"]["inputs"]["filename_prefix"] = ["30", 0]
        self.assertEqual(self.queue(prompt), ["30", 0])

    def test_own_save_nodes(self):
        prompt = self.prompt(**{"10": node("PreviewImageAdHocSaveNode", filename_prefix=["8", 0])})
        prompt["9"]["inputs"]["filename_prefix"] = ["10", 2]
        slot = self.outputs.index("Path")
        prompt["10"]["inputs"]["filename_prefix"] = ["8", slot]
        self.assertEqual(self.queue(prompt), "832x1216/image")
        self.assertEqual(prompt["10"]["inputs"]["filename_prefix"], ["8", slot]) # Does it by itself, when it runs

    def test_which_node_is_used(self):
        prompt = self.prompt("Name", name="%KSampler.seed%_%Refiner.seed%_%main.seed%",
                             **{"1": node("KSampler", "Refiner", seed=1), "2": node("KSampler", seed=2), "2:7": node("Other", "main", seed=7)})
        self.assertEqual(self.queue(copy.deepcopy(prompt)), "1_1_7")
        workflow = {"nodes": [{"id": 2, "properties": {"Node name for S&R": "KSampler"}}, {"id": 1, "properties": {"Node name for S&R": "main"}}]}
        self.assertEqual(self.queue(prompt, workflow), "2_1_1")

    def test_values_cannot_add_folders(self):
        prompt = self.prompt("Name", name="%Loader.name%/x", **{"1": node("Loader", name="..\\sdxl/model:1")})
        self.assertEqual(self.queue(prompt), ".._sdxl_model_1/x")

    def test_example_from_the_library(self):
        with open(os.path.join(PACK_DIR, "DIY-node-library", "Save_Filename.txt"), encoding="utf-8") as f:
            with contextlib.redirect_stdout(io.StringIO()):
                self.module = load("linked_filenames", {"Save_Filename.txt": f.read()})
        cls = sys.modules["imgnr_pack_under_test.diy_nodes"].NODE_CLASS_MAPPINGS["DIY_Save_Filename_txt"]
        slot = cls.RETURN_NAMES.index("filename_prefix")

        def queue(**fields):
            return self.queue({
                "1": node("CheckpointLoaderSimple", "Load Checkpoint", ckpt_name="sdxl.safetensors"),
                "2": node("UNETLoader", "Load Diffusion Model", unet_name="flux.safetensors"),
                "3": node("KSampler", seed=42, steps=20, cfg=7.5, sampler_name="euler", scheduler="simple"),
                "8": node("DIY_Save_Filename_txt", **{"Folder": "None", "Model": "None", "Details": "None", "Name": "image", **fields}),
                "9": node("SaveImage", filename_prefix=["8", slot])})

        self.assertRegex(queue(Folder="Date", Details="Seed"), r"^\d{4}-\d\d-\d\d/image_42$")
        self.assertRegex(queue(Folder="Year and month", Model="Checkpoint"), r"^\d{4}/\d\d/image_sdxl.safetensors$")
        self.assertEqual(queue(Folder="Size", Model="Diffusion model", Details="Sampler"), "%width%x%height%/image_flux.safetensors_euler_simple")
        self.assertEqual(queue(Details="Steps and CFG"), "image_20steps_cfg7.5")

    def test_problems_do_not_stop_the_queue(self):
        prompt = self.prompt(folder="Gone")
        self.assertIsInstance(self.queue(prompt), list)
        self.assertIn("not in the list", self.printed.getvalue())
        loop = {"1": node("PrimitiveString", value=["1", 0]), "9": node("SaveImage", filename_prefix=["1", 0])}
        self.assertEqual(self.queue(loop), ["1", 0])
        for data in ({}, {"prompt": None}, {"prompt": {"1": None}}):
            self.assertEqual(self.module.fill_in_linked_filenames(copy.deepcopy(data)), data)


if __name__ == "__main__":
    unittest.main()
