# IMGNR-Utils/save_utils.py
# Filenames, caches and reporting for the preview/save nodes. Needs no image libraries.

import asyncio
import copy
import json
import os
import re
import threading
import uuid
from collections import OrderedDict
from datetime import datetime

import folder_paths
from server import PromptServer

from . import IMGNR_constants as C
from .diy_nodes import resolve_outputs

try:
    from comfy_execution.utils import get_executing_context
except ImportError:
    get_executing_context = lambda: None

LOG = "[IMGNR_Preview]"

# --- FILENAMES ---

def format_date(fmt, now):
    """Same codes as ComfyUI (d, M, yy, yyyy, h, m, s), plus HH."""
    parts = {"d": now.day, "M": now.month, "h": now.hour, "H": now.hour, "m": now.minute, "s": now.second}

    def replace(match):
        code = match.group(0)
        if code == "yy": return f"{now.year}"[2:]
        if code == "yyyy": return f"{now.year}"
        if code[0] in parts: return str(parts[code[0]]).zfill(len(code))
        return code

    # One pass, so that filled-in text is not replaced again
    return re.sub(r"dd?|MM?|hh?|HH|mm?|ss?|yyy?y?", replace, fmt)

def format_date_vars(text):
    """Fills in %date:...%."""
    now = datetime.now()
    return re.sub(r"%date:(.*?)%", lambda match: format_date(match.group(1), now), text)

def format_comfy_string(text, prompt=None, extra_pnginfo=None, dates=True):
    """Fills in %date:...% and %Node.widget%. With dates=False, dates stay as they are."""
    if not isinstance(text, str):
        return text
    if dates:
        text = format_date_vars(text)
    if prompt:
        text = fill_in_node_values(text, prompt, (extra_pnginfo or {}).get("workflow"), guess_linked=True)
    return text

# --- VALUES OF OTHER NODES (%Node.widget%) ---

# These fill in the values when they run
OWN_SAVE_NODES = ("PreviewImageAdHocSaveNode", "PreviewImageCompareNode")
# Nodes that only pass on their 'value' field
VALUE_NODES = ("PrimitiveString", "PrimitiveStringMultiline", "PrimitiveInt", "PrimitiveFloat", "PrimitiveBoolean")

# Other nodes of this pack add themselves here: { node type: function(prompt, node_id, slot) }
VALUE_RESOLVERS = {}

class UnknownValue(Exception):
    """The value is only known after the workflow has run."""

def is_link(value):
    return isinstance(value, list) and len(value) == 2

def get_input_value(prompt, node_id, name, seen=(), guess_linked=False):
    """
    Value of a field, also if it is linked. Raises UnknownValue if that needs a run.
    guess_linked: in that case, use the first value of the linked node.
    """
    inputs = prompt[node_id].get("inputs", {})
    if name not in inputs:
        raise UnknownValue()
    value = inputs[name]
    if not is_link(value):
        return value

    source_id, slot = str(value[0]), value[1]
    if source_id not in prompt or source_id in seen:
        raise UnknownValue()
    seen = (*seen, source_id)
    class_type = prompt[source_id].get("class_type", "")
    source_inputs = prompt[source_id].get("inputs", {})

    if class_type in VALUE_NODES:
        return get_input_value(prompt, source_id, "value", seen, guess_linked)
    if class_type in OWN_SAVE_NODES and slot == 2: # filename_prefix
        return get_input_value(prompt, source_id, "filename_prefix", seen, guess_linked)
    if class_type in VALUE_RESOLVERS:
        return VALUE_RESOLVERS[class_type](prompt, source_id, slot)
    if class_type.startswith("DIY_"):
        names = [n for n in source_inputs if n != "inspect"]
        return resolve_outputs(class_type, {n: get_input_value(prompt, source_id, n, seen, guess_linked) for n in names})[slot]
    if guess_linked:
        for source_value in source_inputs.values():
            if not isinstance(source_value, list):
                return source_value
    raise UnknownValue()

def list_workflow_nodes(workflow):
    """All nodes as {ID in the prompt: node}, in the order that ComfyUI searches them. A subgraph comes before its own node."""
    subgraphs = {s.get("id"): s for s in ((workflow or {}).get("definitions") or {}).get("subgraphs") or []}
    result = {}

    def add(graph, id_prefix, parents):
        for node in graph.get("nodes") or []:
            node_id = f"{id_prefix}{node.get('id')}"
            subgraph_id = node.get("type")
            if subgraph_id in subgraphs and subgraph_id not in parents:
                add(subgraphs[subgraph_id], f"{node_id}:", (*parents, subgraph_id))
            result[node_id] = node

    add(workflow or {}, "", ())
    return result

def find_node(name, prompt, workflow):
    """
    Same rules as ComfyUI: 'Node name for S&R' first, then the title. The first match counts.
    The type of the node also works, if nothing else has that name.
    """
    workflow_nodes = list_workflow_nodes(workflow)
    node_ids = [i for i in workflow_nodes if i in prompt] + [i for i in prompt if i not in workflow_nodes]

    def get_type(node_id):
        return prompt[node_id].get("class_type")

    def get_search_name(node_id):
        properties = workflow_nodes.get(node_id, {}).get("properties") or {}
        return properties.get("Node name for S&R") or get_type(node_id)

    def get_title(node_id):
        # The workflow only has titles that were changed. The prompt also has the standard ones, such as 'Empty Latent Image'
        return (prompt[node_id].get("_meta") or {}).get("title") or workflow_nodes.get(node_id, {}).get("title")

    for get_name in (get_search_name, get_title, get_type):
        for node_id in node_ids:
            if get_name(node_id) == name:
                return node_id
    return None

def value_to_text(value):
    """Same as ComfyUI: 'true' instead of 'True', 8 instead of 8.0, and a value can't add folders."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return re.sub(r'[/?<>\\:*|"\x00-\x1F\x7F]', "_", str(value))

def fill_in_node_values(text, prompt, workflow, guess_linked=False):
    """Fills in %Node.widget%. Names that can't be found stay as they are."""
    def replace(match):
        node_name, _, widget_name = match.group(1).rpartition(".")
        node_id = find_node(node_name, prompt, workflow) if node_name else None
        if node_id is None:
            return match.group(0)
        try:
            return value_to_text(get_input_value(prompt, node_id, widget_name, guess_linked=guess_linked))
        except UnknownValue:
            return match.group(0)
        except ValueError as e: # From a DIY node
            print(f"{C.WARN_PREFIX} {LOG} Could not fill in {match.group(0)}: {e}")
            return match.group(0)

    return re.sub(r"%([^%]+)%", replace, text)

# --- PATHS ---

def clean_extras(extras):
    """The extras are part of the filename, so characters for folders and drives are replaced."""
    extras = "" if extras is None else str(extras)
    if not extras.strip():
        return ""
    return re.sub(r'[/\\:*?"<>|\x00-\x1f\x7f]', "_", extras)

def get_image_number(index, batch_size):
    """'01' for the first image of a batch, '' for a single image."""
    if batch_size <= 1:
        return ""
    return str(index + 1).zfill(max(2, len(str(batch_size))))

def fill_in_image_vars(prefix, width, height):
    """The variables that ComfyUI itself fills in when saving, such as %width% and %year%."""
    now = datetime.now()
    values = {"width": width or "%width%", "height": height or "%height%", "year": now.year, "month": f"{now.month:02d}", "day": f"{now.day:02d}",
              "hour": f"{now.hour:02d}", "minute": f"{now.minute:02d}", "second": f"{now.second:02d}"}
    for name, value in values.items():
        prefix = prefix.replace(f"%{name}%", str(value))
    return prefix

class OutputPath:
    """
    Where an image is saved: <output>/<subfolder>/<name>.png
    Same rules as get_save_image_path() of ComfyUI. That function is not used, because it also creates the folder.
    """
    def __init__(self, prefix, counter, add_counter, extras, width, height, image_number=""):
        """The prefix must be filled in already (format_comfy_string). Raises an error if the path is not allowed."""
        self.output_dir = folder_paths.get_output_directory()
        self.subfolder, name = os.path.split(os.path.normpath(fill_in_image_vars(str(prefix or "ComfyUI"), width, height)))
        self.folder = os.path.join(self.output_dir, self.subfolder)

        # The image number comes after the counter, so that sorting by name keeps a batch together
        parts = [name]
        if add_counter: parts.append(f"{int(counter):05d}")
        if image_number: parts.append(image_number)
        extras = clean_extras(extras)
        if extras: parts.append(extras)
        self.name = "_".join(parts)

        root = os.path.abspath(self.output_dir)
        try:
            is_inside = os.path.commonpath([root, os.path.abspath(self.file_path)]) == root
            # Newer ComfyUI versions also refuse links to folders outside the output folder
            if is_inside and hasattr(folder_paths, "is_within_directory"):
                is_inside = folder_paths.is_within_directory(self.output_dir, self.folder)
        except ValueError: # Another drive
            is_inside = False
        if not is_inside:
            raise ValueError("Saving outside the output folder is not allowed.")

    @property
    def file_path(self):
        return os.path.join(self.folder, self.name + ".png")

    @property
    def relative_path(self):
        return os.path.relpath(self.file_path, self.output_dir)

    @property
    def full_filename(self):
        """Subfolder and name without extension, for the 'full_filename' output."""
        return f"{self.subfolder}/{self.name}".replace("\\", "/") if self.subfolder else self.name

    def avoid_existing(self, overwrite):
        """Adds _001 if the file exists and may not be replaced. Returns the save status."""
        if not os.path.exists(self.file_path):
            return "new"
        if overwrite:
            return "overwritten"
        base_name = self.name
        nr = 1
        while os.path.exists(self.file_path):
            self.name = f"{base_name}_{nr:03d}"
            nr += 1
        return "saved_as"

def plan_files(prefix, counter, add_counter, extras, overwrite, sizes):
    """
    The files that a save would write, one for each (width, height). Used for saving and for showing the name before saving,
    so that both always give the same names. Writes nothing. Returns (list of OutputPath, save status).
    """
    paths, statuses = [], {"new"}
    for index, (width, height) in enumerate(sizes):
        path = OutputPath(prefix, counter, add_counter, extras, width, height, get_image_number(index, len(sizes)))
        statuses.add(path.avoid_existing(overwrite))
        paths.append(path)
    return paths, next(s for s in ("overwritten", "saved_as", "new") if s in statuses)

# --- PREVIEWS IN MEMORY ---

class PreviewStore:
    """
    Keeps the preview images in server memory, oldest removed first. Nothing is written to disk.
    ComfyUI remembers the output of many runs, so the output only contains a token.
    """
    def __init__(self, max_bytes=256 * 1024 * 1024):
        self.max_bytes = max_bytes
        self.entries = OrderedDict()
        self.total = 0
        self.lock = threading.Lock()

    def add(self, png, **data):
        """data: thumbnail, prompt, extra_pnginfo, job_id, node_id. Returns the token."""
        token = uuid.uuid4().hex
        try: size = len(png) + len(data.get("thumbnail") or b"") + len(json.dumps([data.get("prompt"), data.get("extra_pnginfo")]))
        except (TypeError, ValueError): size = len(png)
        with self.lock:
            self.entries[token] = {"png": png, "size": size, **data}
            self.total += size
            # Always keep the newest one, even if it is larger than the limit
            while self.total > self.max_bytes and len(self.entries) > 1:
                _, oldest = self.entries.popitem(last=False)
                self.total -= oldest["size"]
        return token

    def get(self, token):
        with self.lock:
            return self.entries.get(token)

class LastSaved:
    """Remembers the last autosave per node, so that the same image is not saved twice."""
    MAX_NODES = 500

    def __init__(self):
        self.entries = OrderedDict()

    def find(self, key, content_hash):
        """Returns the earlier result, if nothing changed and all files still exist."""
        entry = self.entries.get(key)
        if entry and entry["hash"] == content_hash and all(os.path.exists(p) for p in entry["result"]["paths"]):
            return entry["result"]
        return None

    def remember(self, key, content_hash, result):
        self.entries[key] = {"hash": content_hash, "result": result}
        self.entries.move_to_end(key)
        while len(self.entries) > self.MAX_NODES:
            self.entries.popitem(last=False)

def get_workflow_id(extra_pnginfo):
    try: return str(extra_pnginfo["workflow"]["id"] or "")
    except (KeyError, TypeError): return ""

def get_job_id():
    context = get_executing_context()
    return context.prompt_id if context else None

# --- REPORT SAVED FILES TO COMFYUI (Assets > Generated) ---
# These functions use ComfyUI internals that can change, so a failure is logged and never blocks saving.

def add_to_history(job_id, node_id, images):
    """Adds files to the outputs of a finished job. Returns False if the job is not in the history."""
    queue = PromptServer.instance.prompt_queue
    with queue.mutex:
        entry = queue.history.get(job_id)
        if entry is None:
            return False
        # Work on copies: the originals can be shared with ComfyUI's cached node outputs
        outputs = dict(entry.get("outputs") or {})
        node_output = dict(outputs.get(node_id) or {})
        existing = list(node_output.get("images") or [])
        node_output["images"] = existing + [image for image in images if image not in existing]
        outputs[node_id] = node_output
        entry["outputs"] = outputs
    PromptServer.instance.queue_updated() # Lets an open Assets tab reload
    return True

def is_job_running(job_id):
    queue = PromptServer.instance.prompt_queue
    with queue.mutex:
        return any(item[1] == job_id for item in queue.currently_running.values())

def register_assets(paths, job_id):
    """For ComfyUI versions with an assets database, if it is switched on."""
    # Newer versions
    manager = getattr(PromptServer.instance, "asset_manager", None)
    if manager is not None:
        if manager.enabled:
            for path in paths: manager.register_executed_output(path, job_id)
        return
    # Older versions
    try:
        from app.assets.seeder import asset_seeder
        from app.assets.services.ingest import register_output_files
    except ImportError:
        return
    if not asset_seeder.is_disabled():
        register_output_files(paths, job_id=job_id)

async def report_saved_files(job_id, node_id, result):
    """Reports files that were saved with the button, after the node has run."""
    if not job_id:
        return
    try:
        # The rest of the workflow may still be running. The job is added to the history when it is done.
        while is_job_running(job_id):
            await asyncio.sleep(1)
        add_to_history(job_id, node_id, copy.deepcopy(result["images"]))
        await asyncio.to_thread(register_assets, result["paths"], job_id)
    except Exception as e:
        print(f"{C.WARN_PREFIX} {LOG} The image was saved, but could not be added to Assets: {e}")
