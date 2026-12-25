# IMGNR-Utils/filename_from_node.py
# Gives the name of the file that a connected node loads, and passes on the data unchanged.

import os
import re

import nodes
from aiohttp import web
from server import PromptServer

from . import IMGNR_constants as C
from .save_utils import VALUE_RESOLVERS, UnknownValue, get_input_value, is_link

NODE_TYPE = "IMGNR_FilenameFromNode"

FILE_TYPES = {
    ".safetensors", ".ckpt", ".pt", ".pt2", ".pth", ".bin", ".pkl", ".sft", ".gguf", ".onnx", ".latent",
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".avif", ".heic", ".exr", ".hdr", ".svg",
    ".mp4", ".webm", ".mov", ".mkv", ".avi", ".m4v",
    ".wav", ".mp3", ".flac", ".ogg", ".opus", ".m4a", ".aac",
    ".glb", ".gltf", ".obj", ".fbx", ".stl", ".ply", ".splat", ".ksplat", ".spz",
    ".txt", ".csv", ".json",
}

class AnyType(str):
    """Can be connected to every type."""
    def __ne__(self, other):
        return False

ANY_TYPE = AnyType("*")

# --- FINDING THE FILE ---

def get_texts(value):
    """All texts in a field. Some LoRA nodes keep a list of files in one field, each with an on/off switch."""
    if isinstance(value, str):
        # ComfyUI adds the folder to some files: 'image.png [output]'
        yield re.sub(r"\s*\[(input|output|temp)\]$", "", value.strip())
    elif isinstance(value, dict):
        if value.get("on") is not False:
            for item in value.values():
                yield from get_texts(item)
    elif isinstance(value, list):
        for item in value:
            yield from get_texts(item)

def is_known_file(text):
    return "\n" not in text and os.path.splitext(text)[1].lower() in FILE_TYPES

def has_extension(text):
    return bool(re.search(r"[^\\/]\.[A-Za-z][A-Za-z0-9]{1,11}$", text))

def get_input_types(class_type):
    """{field: type} of a node. Dropdowns are 'COMBO'."""
    try:
        groups = nodes.NODE_CLASS_MAPPINGS[class_type].INPUT_TYPES()
        specs = {**groups.get("required", {}), **groups.get("optional", {})}
        return {name: "COMBO" if isinstance(spec[0], (list, tuple)) else str(spec[0]) for name, spec in specs.items()}
    except Exception: # Not our node, so anything can go wrong. The names of the files can still be recognized
        return {}

def get_output_type(class_type, slot):
    try:
        output_type = nodes.NODE_CLASS_MAPPINGS[class_type].RETURN_TYPES[slot]
        return "COMBO" if isinstance(output_type, (list, tuple)) else str(output_type)
    except Exception:
        return None

def find_files(prompt, node_id, slot, seen=()):
    """
    The files that a node loads. If it loads none, looks at the nodes before it that the same type of data comes from.
    Raises UnknownValue if the file is chosen by a node that has to run first.
    """
    if node_id not in prompt or node_id in seen:
        return []
    seen = (*seen, node_id)
    class_type = prompt[node_id].get("class_type", "")
    inputs = prompt[node_id].get("inputs", {})
    types = get_input_types(class_type)

    # 1. Fields of the node itself
    values = {}
    for name, value in inputs.items():
        if is_link(value):
            if types.get(name) not in ("COMBO", "STRING"):
                continue
            try:
                value = get_input_value(prompt, node_id, name)
            except UnknownValue:
                if types[name] == "COMBO":
                    raise # Looking further would give the name of another file
                continue
        values[name] = value
    files = [text for value in values.values() for text in get_texts(value) if is_known_file(text)]
    if not files:
        files = [text for name, value in values.items() if types.get(name) == "COMBO" for text in get_texts(value) if has_extension(text)]
    if files:
        return list(dict.fromkeys(files))

    # 2. Nodes before it, for example a node that changes the settings of a model
    output_type = get_output_type(class_type, slot)
    links = [value for name, value in inputs.items() if is_link(value) and types.get(name) == output_type]
    if output_type is None or ((output_type == "*" or output_type.startswith("COMFY_")) and len(links) > 1):
        return [] # Any type, such as a switch: which input is used is not known
    for source_id, source_slot in links:
        files += find_files(prompt, str(source_id), source_slot, seen)
    return list(dict.fromkeys(files))

def format_name(path, include_path, include_extension):
    path = path.replace("\\", "/")
    if not include_path:
        path = path.rsplit("/", 1)[-1]
    return path if include_extension else os.path.splitext(path)[0]

def get_filename(prompt, node_id, include_path=None, include_extension=None):
    """The text of our node, from the queued prompt. Raises UnknownValue if that needs a run."""
    link = prompt.get(node_id, {}).get("inputs", {}).get("any")
    if not is_link(link):
        raise UnknownValue()
    if include_path is None:
        include_path = get_input_value(prompt, node_id, "include_path")
    if include_extension is None:
        include_extension = get_input_value(prompt, node_id, "include_extension")
    files = find_files(prompt, str(link[0]), link[1])
    return ", ".join(format_name(f, include_path, include_extension) for f in files)

# --- FOR FILENAMES OF SAVE NODES ---

def resolve_output(prompt, node_id, slot):
    if slot != 1:
        raise UnknownValue()
    return get_filename(prompt, node_id)

VALUE_RESOLVERS[NODE_TYPE] = resolve_output

@PromptServer.instance.routes.post("/imgnr/filename_from_node")
async def imgnr_filename_from_node(request):
    """Used by Save Now: the file of the run that made the image, with the current switches."""
    data = await request.json()
    try:
        text = get_filename(data["prompt"], str(data["node_id"]), bool(data["include_path"]), bool(data["include_extension"]))
        return web.json_response({"success": True, "text": text})
    except Exception as e:
        return web.json_response({"success": False, "message": str(e) or type(e).__name__})

# --- NODE ---

class FilenameFromNode:
    DESCRIPTION = """
    Gives the name of the file that the connected node loads: a model, LoRA, VAE, image, video, etc.
    The data itself is passed on unchanged, so the node can be placed between two other nodes.
    If the connected node loads no file, the nodes before it are checked.
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "any": (ANY_TYPE, {"tooltip": "Any output of a node that loads a file"}),
                "include_path": ("BOOLEAN", {"default": False, "tooltip": "Add the folder, as shown in the loader: sdxl/style/name"}),
                "include_extension": ("BOOLEAN", {"default": False, "tooltip": "Add the extension: name.safetensors"}),
            },
            "hidden": {"prompt": "PROMPT", "unique_id": "UNIQUE_ID"},
        }

    RETURN_TYPES = (ANY_TYPE, "STRING")
    RETURN_NAMES = ("any", "filename")
    OUTPUT_TOOLTIPS = ("The same data as the input", "Name of the file. If there are more, they are separated by a comma")
    FUNCTION = "run"
    CATEGORY = "IMGNR"

    def run(self, any, include_path, include_extension, prompt=None, unique_id=None):
        filename = ""
        try:
            filename = get_filename(prompt or {}, str(unique_id), include_path, include_extension)
            if not filename:
                print(f"{C.WARN_PREFIX} [Filename from Node] No file found in the node that is connected to node {unique_id}.")
        except UnknownValue:
            print(f"{C.WARN_PREFIX} [Filename from Node] Node {unique_id}: the file is chosen by another node during the run, so its name can't be read.")
        except Exception as e: # The data must always be passed on
            print(f"{C.WARN_PREFIX} [Filename from Node] Node {unique_id}: {e}")
        return (any, filename)


NODE_CLASS_MAPPINGS = {NODE_TYPE: FilenameFromNode}
NODE_DISPLAY_NAME_MAPPINGS = {NODE_TYPE: "Filename from Node (IMGNR)"}
