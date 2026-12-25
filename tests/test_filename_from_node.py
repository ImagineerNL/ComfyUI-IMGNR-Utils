"""Filename from Node: finding the file, and use in filenames of save nodes."""
import asyncio
import contextlib
import importlib
import io
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from comfy_stubs import Request, load

FILES = ["a.safetensors"]
CLASSES = {
    "CheckpointLoaderSimple": ({"ckpt_name": (FILES,)}, ("MODEL", "CLIP", "VAE")),
    "CheckpointLoader": ({"config_name": (["v1.yaml"],), "ckpt_name": (FILES,)}, ("MODEL", "CLIP", "VAE")),
    "LoraLoader": ({"model": ("MODEL",), "clip": ("CLIP",), "lora_name": ("COMBO", {"options": FILES}), "strength_model": ("FLOAT",)}, ("MODEL", "CLIP")),
    "DualCLIPLoader": ({"clip_name1": (FILES,), "clip_name2": (FILES,), "type": (["sdxl"],)}, ("CLIP",)),
    "ModelSampling": ({"model": ("MODEL",), "shift": ("FLOAT",)}, ("MODEL",)),
    "ModelMerge": ({"model1": ("MODEL",), "model2": ("MODEL",)}, ("MODEL",)),
    "KSampler": ({"model": ("MODEL",), "latent_image": ("LATENT",), "sampler_name": (["euler"],)}, ("LATENT",)),
    "LoadImage": ({"image": (["x.png"],)}, ("IMAGE", "MASK")),
    "OddLoader": ({"model": (["net.foo"],), "note": ("STRING",)}, ("MODEL",)),
    "Switch": ({"a": ("*",), "b": ("*",)}, ("*",)),
    "PowerLora": ({"model": ("MODEL",)}, ("MODEL",)),
    "RandomName": ({}, (FILES,)),
}


def node(class_type, **inputs):
    return {"class_type": class_type, "inputs": inputs}


class FilenameFromNode(unittest.TestCase):
    def setUp(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.module = load("filename_from_node", {"name.txt": "[Name]\n[concat=File];\"%date:yyyy%/\";[Name]\n", "lora.txt": "[Lora]\nx/diy.safetensors\n"})
        sys.modules["nodes"].NODE_CLASS_MAPPINGS.update({
            name: type(name, (), {"INPUT_TYPES": classmethod(lambda cls, i=inputs: {"required": i}), "RETURN_TYPES": outputs})
            for name, (inputs, outputs) in CLASSES.items()})
        sys.modules["nodes"].NODE_CLASS_MAPPINGS.update(self.module.NODE_CLASS_MAPPINGS)

    def name(self, prompt, source="1", slot=0, path=False, extension=False):
        """Runs our node behind node 'source'."""
        data = object()
        prompt["99"] = node(self.module.NODE_TYPE, any=[source, slot], include_path=path, include_extension=extension)
        self.printed = io.StringIO()
        with contextlib.redirect_stdout(self.printed):
            passed_on, filename = self.module.FilenameFromNode().run(data, path, extension, prompt=prompt, unique_id="99")
        self.assertIs(passed_on, data)
        return filename

    def test_switches(self):
        prompt = {"1": node("CheckpointLoaderSimple", ckpt_name="sdxl\\style/my.model v1.5.safetensors")}
        self.assertEqual(self.name(prompt), "my.model v1.5")
        self.assertEqual(self.name(prompt, extension=True), "my.model v1.5.safetensors")
        self.assertEqual(self.name(prompt, path=True), "sdxl/style/my.model v1.5")
        self.assertEqual(self.name(prompt, path=True, extension=True), "sdxl/style/my.model v1.5.safetensors")

    def test_the_nearest_file(self):
        prompt = {
            "1": node("CheckpointLoaderSimple", ckpt_name="base.safetensors"),
            "2": node("LoraLoader", model=["1", 0], clip=["1", 1], lora_name="x/style.safetensors", strength_model=1.0),
            "3": node("ModelSampling", model=["2", 0], shift=3.0),
            "4": node("ModelMerge", model1=["3", 0], model2=["1", 0]),
            "5": node("KSampler", model=["3", 0], latent_image=["6", 0], sampler_name="euler"),
            "7": node(self.module.NODE_TYPE, any=["2", 0], include_path=True, include_extension=True),
        }
        for source, expected in {"1": "base", "2": "style", "3": "style", "4": "style, base", "5": "", "7": "style"}.items():
            with self.subTest(source):
                self.assertEqual(self.name(prompt, source), expected)
        self.assertEqual(self.name(prompt, "2", 1), "style")
        self.assertEqual(self.name(prompt, "5"), "")
        self.assertIn("No file found", self.printed.getvalue())

    def test_kinds_of_loaders(self):
        for source, expected in (
                (node("CheckpointLoader", config_name="v1.yaml", ckpt_name="a.ckpt"), "a.ckpt"),
                (node("DualCLIPLoader", clip_name1="l.safetensors", clip_name2="g.safetensors", type="sdxl"), "l.safetensors, g.safetensors"),
                (node("LoadImage", image="sub/cat.png [output]"), "cat.png"),
                (node("OddLoader", model="net.foo", note="see page.foo"), "net.foo"),
                (node("NotInstalled", file="C:\\clips\\a.mp4"), "a.mp4"),
                (node("PowerLora", header={"type": "x"}, lora_1={"on": True, "lora": "one.safetensors", "strength": 1},
                      lora_2={"on": False, "lora": "two.safetensors"}, lora_3={"on": True, "lora": "None"}), "one.safetensors")):
            with self.subTest(source["class_type"]):
                self.assertEqual(self.name({"1": source}, extension=True), expected)

    def test_file_chosen_by_another_node(self):
        prompt = {
            "1": node("CheckpointLoaderSimple", ckpt_name="base.safetensors"),
            "2": node("LoraLoader", model=["1", 0], lora_name=["3", 0]),
            "3": node("DIY_lora_txt", Lora="x/diy.safetensors"),
        }
        self.assertEqual(self.name(prompt, "2"), "diy")
        prompt["3"] = node("RandomName")
        self.assertEqual(self.name(prompt, "2"), "") # Not 'base'
        self.assertIn("during the run", self.printed.getvalue())

    def test_switch_nodes_are_not_guessed(self):
        prompt = {"1": node("CheckpointLoaderSimple", ckpt_name="a.ckpt"), "2": node("Switch", a=["1", 0]), "3": node("Switch", a=["1", 0], b=["2", 0])}
        self.assertEqual(self.name(prompt, "2"), "a")
        self.assertEqual(self.name(prompt, "3"), "")

    def test_problems_do_not_stop_the_run(self):
        self.assertEqual(self.name({"1": node("Switch", a=["1", 0])}), "") # Loop
        self.assertEqual(self.name({}, "8"), "")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(self.module.FilenameFromNode().run(5, False, False)[0], 5)

    def test_in_a_filename(self):
        """Through a DIY node to a ComfyUI save node: the filename is made when the workflow is queued."""
        linked = importlib.import_module("imgnr_pack_under_test.linked_filenames")
        prompt = {
            "1": node("LoraLoader", lora_name="x/style.safetensors"),
            "2": node(self.module.NODE_TYPE, any=["1", 0], include_path=False, include_extension=False),
            "3": node("DIY_name_txt", Name=["2", 1]),
            "4": node("SaveImage", filename_prefix=["3", 1]),
        }
        linked.fill_in_linked_filenames({"prompt": prompt})
        self.assertRegex(prompt["4"]["inputs"]["filename_prefix"], r"^\d{4}/style$")

    def test_route_for_save_now(self):
        prompt = {"1": node("LoraLoader", lora_name="x/style.safetensors"), "2": node(self.module.NODE_TYPE, any=["1", 0], include_path=False, include_extension=False)}
        def call(**data):
            return asyncio.run(self.module.imgnr_filename_from_node(Request({"prompt": prompt, "node_id": "2", "include_path": True, "include_extension": False, **data})))
        self.assertEqual(call(), {"success": True, "text": "x/style"})
        self.assertFalse(call(node_id="9")["success"])


if __name__ == "__main__":
    unittest.main()
