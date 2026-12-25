# IMGNR-Utils/preview_image_base64
# Fixes: Transparant (RGBA) images (+ mask in/out)
# Fixes: Widget background now same as template node color
# Fixes: Zero size widget on spawn due to no image (using placeholder)
# New: Adhoc Save Node
# Updated: Renamed Sequence to Counter & Added Toggle
# Updated: Added Metadata Diff & Comparison Payload
# Fixed: JSON Serialization error (NaN)
# Fixed: Preview Node now correctly passes metadata for diffing
# Updated: Renamed Preview Ad-hoc Save - LastGen Compare (IMGNR)
# FINAL: Split into 3 distinct nodes (No Save, Ad-Hoc Save, Compare)
# FIXED: Workflow not embedded when triggering ad-hoc manual save outside execution loop

import asyncio
import base64
import hashlib
import io
import json
import math
import os
import re
import torch
import numpy as np
from PIL import Image
from PIL.PngImagePlugin import PngInfo
from server import PromptServer
from aiohttp import web
from . import IMGNR_constants as C
from . import save_utils
from .save_utils import OutputPath, format_comfy_string, plan_files

# --- MEMORY ---
PREVIEWS = save_utils.PreviewStore()  # token -> image, prompt and workflow of a run
LAST_SAVED = save_utils.LastSaved()   # (workflow ID, node ID) -> last autosave

# --- UTILITY: SAVE FUNCTION ---
def save_images(images, filename_prefix, counter, add_counter, filename_extras, overwrite, embed_workflow=False, prompt=None, extra_pnginfo=None):
    """
    Saves one or more images (PIL) in the output folder. Used by autosave and Save Now.
    All images share the counter. An image number is added if there is more than one.
    """
    result = {
        "success": False, "error": "", "save_status": "error", "next_counter": counter,
        "relative_path": "", "full_filename": "", # Of the first image
        "paths": [], "relative_paths": [], "images": [], # Of all saved images. 'images' is what ComfyUI uses to find files
    }
    try:
        # 1. Metadata (Workflow)
        metadata = PngInfo()
        if embed_workflow:
            if prompt is not None:
                metadata.add_text("prompt", json.dumps(prompt))
            if extra_pnginfo is not None:
                for x in extra_pnginfo:
                    metadata.add_text(x, json.dumps(extra_pnginfo[x]))

        # 2. Filename. Filled in once, so that all images of a batch get the same date and time
        prefix = format_comfy_string(filename_prefix, prompt, extra_pnginfo)

        # 3. Save
        paths, save_status = plan_files(prefix, counter, add_counter, filename_extras, overwrite, [(img.width, img.height) for img in images])
        for img, path in zip(images, paths):
            os.makedirs(path.folder, exist_ok=True)
            img.save(path.file_path, pnginfo=metadata, compress_level=4)

            if not result["paths"]:
                result["relative_path"] = path.relative_path
                result["full_filename"] = path.full_filename
            result["paths"].append(path.file_path)
            result["relative_paths"].append(path.relative_path)
            result["images"].append({"filename": path.name + ".png", "subfolder": path.subfolder, "type": "output"})
            # Increment counter ONLY if add_counter was active
            result["next_counter"] = int(counter) + 1 if add_counter else int(counter)

        result["success"] = True
        result["save_status"] = save_status

    except Exception as e:
        saved = f" ({len(result['paths'])} of {len(images)} images were saved)" if result["paths"] else ""
        result["error"] = f"{e or type(e).__name__}{saved}"
        print(f"{C.ERR_PREFIX} Save Error: {result['error']}")
    return result

# --- API: PREVIEW ---
@PromptServer.instance.routes.get("/imgnr/preview/{token}")
async def imgnr_preview_image(request):
    entry = PREVIEWS.get(request.match_info["token"])
    if not entry:
        return web.Response(status=404, text="This preview is no longer in memory")
    return web.Response(body=entry["png"], content_type="image/png")

@PromptServer.instance.routes.get("/imgnr/preview_thumbnail/{token}")
async def imgnr_preview_thumbnail(request):
    entry = PREVIEWS.get(request.match_info["token"])
    if not entry or not entry.get("thumbnail"):
        return web.Response(status=404, text="This preview is no longer in memory")
    return web.Response(body=entry["thumbnail"], content_type="image/png")

@PromptServer.instance.routes.post("/imgnr/preview_exists")
async def imgnr_preview_exists(request):
    """Which of these previews are still in memory. The history removes the others."""
    data = await request.json()
    return web.json_response({"tokens": [token for token in data.get("tokens", []) if PREVIEWS.get(token)]})

@PromptServer.instance.routes.get("/imgnr/preview_prompt/{token}")
async def imgnr_preview_prompt(request):
    """The prompt of the run that made the image, for the list of changes and for Save Now."""
    entry = PREVIEWS.get(request.match_info["token"])
    if not entry:
        return web.Response(status=404, text="This preview is no longer in memory")
    return web.json_response(clean_json(entry["prompt"]))

# --- API: FILENAME BEFORE SAVING ---
@PromptServer.instance.routes.post("/imgnr/next_filename")
async def imgnr_next_filename(request):
    """The name that Save Now or the next autosave will use. Writes nothing and creates no folders."""
    data = await request.json()
    autosave = bool(data.get("autosave"))
    prompt = extra_pnginfo = None
    # Autosave uses the values of the next run, and those are not known yet
    if not autosave:
        entry = PREVIEWS.get(data["token"]) if data.get("token") else None
        if entry:
            prompt, extra_pnginfo = entry["prompt"], entry["extra_pnginfo"]
        elif data.get("token") and "prompt" not in data:
            return web.json_response({"success": False, "expired": True})
        else:
            prompt = data.get("prompt")

    try:
        count = max(1, int(data.get("batch_size") or 1)) if autosave else 1
        size = (int(data.get("width") or 0), int(data.get("height") or 0))
        paths, status = plan_files(
            format_comfy_string(data.get("filename_prefix"), prompt, extra_pnginfo),
            data.get("counter"), data.get("add_counter"), data.get("filename_extras"), data.get("overwrite"), [size] * count)
    except Exception as e:
        return web.json_response({"success": False, "message": str(e) or type(e).__name__})

    first = paths[0].relative_path
    return web.json_response({
        "success": True,
        "path": first,
        "last_name": paths[-1].name + ".png" if count > 1 else "",
        "status": status,
        # %Node.widget%, or %width% before the first run: can only be filled in when the workflow runs
        "is_pending": prompt is None and bool(re.search(r"%(width|height|[^%]+\.[^%]+)%", first))
    })

# --- API: MANUAL SAVE ---
@PromptServer.instance.routes.post("/imgnr/save_manual")
async def imgnr_save_manual(request):
    data = await request.json()
    token = data.get("token")
    entry = PREVIEWS.get(token) if token else None

    try:
        if entry:
            png = entry["png"]
        elif data.get("image"):
            # The preview is no longer in memory, so the browser sent the image and the prompt
            png = base64.b64decode(data["image"].split(",")[-1])
            entry = {"prompt": data.get("prompt"), "extra_pnginfo": None, "job_id": None, "node_id": None}
        else:
            return web.json_response({"success": False, "expired": True, "message": "This preview is no longer in memory"})
        img = Image.open(io.BytesIO(png))
        img.load()
    except Exception as e:
        return web.json_response({"success": False, "message": f"Could not read the image: {e}"})

    result = save_images(
        [img],
        filename_prefix=data.get("filename_prefix"),
        counter=data.get("counter"),
        add_counter=data.get("add_counter"),
        filename_extras=data.get("filename_extras"),
        overwrite=data.get("overwrite"),
        embed_workflow=data.get("embed_workflow", True),
        prompt=entry["prompt"],
        extra_pnginfo=entry["extra_pnginfo"]
    )
    if result["success"]:
        # Not awaited: the job can still be running
        task = asyncio.create_task(save_utils.report_saved_files(entry["job_id"], entry["node_id"], result))
        BACKGROUND_TASKS.add(task)
        task.add_done_callback(BACKGROUND_TASKS.discard)

    return web.json_response({
        "success": result["success"],
        "message": result["error"],
        "relative_path": result["relative_path"],
        "new_counter": result["next_counter"],
        "save_status": result["save_status"]
    })

BACKGROUND_TASKS = set() # asyncio only keeps a weak reference to tasks

# Helper to recursively sanitize JSON (convert NaN/Inf to None)
def clean_json(data):
    if isinstance(data, dict):
        return {k: clean_json(v) for k, v in data.items()}
    elif isinstance(data, list):
        return [clean_json(v) for v in data]
    elif isinstance(data, float):
        if math.isnan(data) or math.isinf(data):
            return None
    return data


# --- BASE CLASS LOGIC ---
class IMGNR_Preview_Base:
    HAS_REFERENCE = False # The Compare node keeps the previous image
    HAS_HISTORY = True    # The browser keeps a list of earlier images
    NEEDS_PROMPT = True   # For the list of changes and for Save Now
    MAX_LISTED = 50       # Images of one batch that can be shown
    THUMBNAIL_SIZE = 96

    def tensor_to_pil(self, img_tensor, index=0):
        if img_tensor.ndim == 3: img_tensor = img_tensor.unsqueeze(0)
        arr = np.clip(255. * img_tensor[index].cpu().numpy(), 0, 255).astype(np.uint8)
        
        # Explicitly enforce RGBA mode to prevent PIL from auto-stripping the alpha channel
        if arr.shape[-1] == 4:
            return Image.fromarray(arr, mode="RGBA")
        return Image.fromarray(arr, mode="RGB")

    def prepare_rgba(self, images, mask=None):
        output_images = images
        output_mask = None

        if mask is not None:
             if mask.ndim == 2: mask = mask.unsqueeze(0)
             if mask.shape[0] == 1 and images.shape[0] > 1:
                 mask = mask.repeat(images.shape[0], 1, 1)
             if mask.shape[1:] != images.shape[1:3]:
                 mask = torch.nn.functional.interpolate(
                     mask.unsqueeze(1), size=images.shape[1:3], mode='nearest'
                 ).squeeze(1)
             alpha = 1.0 - mask
             output_images = torch.cat((images[..., :3], alpha.unsqueeze(-1)), dim=-1)
             output_mask = mask

        elif images.shape[-1] == 4:
             output_images = images
             output_mask = 1.0 - images[..., 3]
        else:
             output_mask = torch.zeros((images.shape[0], images.shape[1], images.shape[2]), dtype=torch.float32, device=images.device)
        
        return output_images, output_mask

    def keep_preview(self, img, prompt, extra_pnginfo, node_id):
        """Puts an image in server memory. Returns the token that the browser needs to get it."""
        def to_png(image):
            buffer = io.BytesIO()
            image.save(buffer, format="PNG", compress_level=4)
            return buffer.getvalue()

        thumbnail = None
        if self.HAS_HISTORY:
            small = img.copy()
            small.thumbnail((self.THUMBNAIL_SIZE, self.THUMBNAIL_SIZE))
            thumbnail = to_png(small)
        return PREVIEWS.add(to_png(img), thumbnail=thumbnail, prompt=prompt, extra_pnginfo=extra_pnginfo,
                            job_id=save_utils.get_job_id(), node_id=node_id)

    def autosave_images(self, images, filename_prefix, counter, add_counter, filename_extras, overwrite, embed_workflow, prompt, extra_pnginfo, node_id):
        """Saves all images of the batch, unless exactly these were already saved by the previous run."""
        # The counter is not part of the hash, because it changes with every run.
        # Dates are not filled in, but node values are: those give a filename that the user expects to change.
        content = hashlib.sha256(json.dumps([
            format_comfy_string(filename_prefix, prompt, extra_pnginfo, dates=False),
            str(filename_extras), bool(add_counter), bool(embed_workflow)
        ]).encode("utf-8"))
        for img in images:
            content.update(f"{img.mode}{img.size}".encode("utf-8"))
            content.update(img.tobytes())
        content_hash = content.hexdigest()
        key = (save_utils.get_workflow_id(extra_pnginfo), node_id)

        earlier = LAST_SAVED.find(key, content_hash)
        if earlier:
            # The browser already raised the counter for this run, so this leaves a gap in the numbers
            next_counter = int(counter) + 1 if add_counter else int(counter)
            return {**earlier, "save_status": "already_saved", "next_counter": next_counter, "images": []}

        result = save_images(images, filename_prefix, counter, add_counter, filename_extras, overwrite, embed_workflow, prompt, extra_pnginfo)
        if result["success"]:
            LAST_SAVED.remember(key, content_hash, result)
        return result

    # Fixed signature: Now includes unique_id=None to handle ComfyUI's hidden inputs without crashing
    def process_image(self, images, mask=None, filename_prefix="ComfyUI", counter=1, add_counter=True, filename_extras="", autosave=False, embed_workflow=True, overwrite=False, prompt=None, extra_pnginfo=None, unique_id=None):
        node_id = str(unique_id[0]) if isinstance(unique_id, list) else str(unique_id or "")
        rgba_images, output_mask = self.prepare_rgba(images, mask)
        batch_size = rgba_images.shape[0] if rgba_images.ndim == 4 else 1
        ui = {"imgnr_b64_previews": []}
        full_filename = ""
        next_counter = counter

        try:
            shown_count = min(batch_size, self.MAX_LISTED) if self.HAS_HISTORY else 1
            all_images = [self.tensor_to_pil(rgba_images, i) for i in range(batch_size if autosave else shown_count)]
            pil_img = all_images[0]

            # The name that this run would get. Also used if saving fails
            try:
                full_filename = OutputPath(format_comfy_string(filename_prefix, prompt, extra_pnginfo), counter, add_counter, filename_extras,
                                           pil_img.width, pil_img.height).full_filename
            except Exception as e:
                print(f"{C.WARN_PREFIX} [IMGNR_Preview] {e}")

            saved = {}
            if autosave:
                saved = self.autosave_images(all_images, filename_prefix, counter, add_counter, filename_extras, overwrite,
                                             embed_workflow, prompt, extra_pnginfo, node_id)
                next_counter = saved["next_counter"]
                # Overwrite the default string with the exact full saved final name (including _001 overrides)
                full_filename = saved["full_filename"] or full_filename
                # Tells ComfyUI which files were made, for Assets > Generated
                if saved["images"]:
                    ui["images"] = saved["images"]

            # What the node received, for Save Now with linked inputs
            params = clean_json({
                "filename_prefix": filename_prefix,
                "counter": counter,
                "filename_extras": filename_extras,
                "add_counter": add_counter,
                "overwrite": overwrite,
                "embed_workflow": embed_workflow
            })
            saved_paths = saved.get("relative_paths", [])

            # Last image first: if memory is full, the oldest ones are removed, and the first image is the one that is shown
            for index in reversed(range(shown_count)):
                ui["imgnr_b64_previews"].insert(0, {
                    "token": self.keep_preview(all_images[index], prompt, extra_pnginfo, node_id),
                    "width": all_images[index].width,
                    "height": all_images[index].height,
                    "batch_size": batch_size,
                    "batch_index": index + 1,
                    "workflow_id": save_utils.get_workflow_id(extra_pnginfo),
                    "node_id": node_id,
                    "has_reference": self.HAS_REFERENCE,
                    "has_history": self.HAS_HISTORY,
                    "needs_prompt": self.NEEDS_PROMPT,
                    "current_counter": next_counter,
                    "saved_filename": saved_paths[index] if index < len(saved_paths) else None,
                    "save_status": saved.get("save_status"),
                    "save_error": saved.get("error", ""),
                    "params": params
                })

        except Exception as e:
            print(f"{C.ERR_PREFIX} [IMGNR_Preview] Error: {e}")
        
        return {
            "ui": ui, 
            "result": (rgba_images, output_mask, filename_prefix, next_counter, full_filename)
        }


COUNTER_TOOLTIP = ("Goes up by 1 for every queued run if autosave and add_counter are on, and after Save Now.\n"
                   "Cancelled, failed or skipped runs leave gaps.\n"
                   "If linked: set the number node to 'increment' for the same result.")

# --- NODE 1: PREVIEW ONLY (NO SAVE) ---
class PreviewImageBase64Node(IMGNR_Preview_Base):
    DESCRIPTION = "Displays input images without saving to disk."
    HAS_HISTORY = False
    NEEDS_PROMPT = False
    
    @classmethod
    def INPUT_TYPES(s):
        return {
            "required": { "images": ("IMAGE",) },
            "optional": { "mask": ("MASK",) },
            "hidden": {"prompt": "PROMPT", "extra_pnginfo": "EXTRA_PNGINFO", "unique_id": "UNIQUE_ID"},
        }
    
    RETURN_TYPES = ("IMAGE", "MASK")
    RETURN_NAMES = ("image", "mask")
    FUNCTION = "run"
    OUTPUT_NODE = True 
    CATEGORY = "IMGNR"

    def run(self, images, mask=None, prompt=None, extra_pnginfo=None, unique_id=None):
        res = self.process_image(images, mask, prompt=prompt, extra_pnginfo=extra_pnginfo, unique_id=unique_id)
        return {"ui": res["ui"], "result": (res["result"][0], res["result"][1])}


# --- NODE 2: AD-HOC SAVE (NO COMPARE) ---
class PreviewImageAdHocSaveNode(IMGNR_Preview_Base):
    DESCRIPTION = """
    Displays input images and allows Auto saving or Manual saving _after_ image generation.
    Autosave saves all images of a batch. Save Now saves the image that is shown.
    """

    @classmethod
    def INPUT_TYPES(s):
        return {
            "required": {
                "images": ("IMAGE", ),
                "filename_prefix": ("STRING", {"default": "ComfyUI", "tooltip": "The prefix for the file to save. This may include formatting information such as %date:yyyy-MM-dd% or %Empty Latent Image.width% to include values from nodes."}),
                "counter": ("INT", {"default": 1, "min": 0, "max": 999999, "step": 1, "tooltip": COUNTER_TOOLTIP}),
                "add_counter": ("BOOLEAN", {"default": True}),
                "filename_extras": ("STRING", {"default": "", "tooltip": "Text to add after the counter.(no formatting)"}),
                "autosave": ("BOOLEAN", {"default": False, "tooltip": "Save every run. All images of a batch are saved: ComfyUI_00005_01.png, ComfyUI_00005_02.png, ..."}),
                "embed_workflow": ("BOOLEAN", {"default": True}), 
                "overwrite": ("BOOLEAN", {"default": False, "tooltip": "On: replaces an existing file with the same name. To replace image 5, set the counter back to 5.\nOff: adds _001 to the name."}),
            },
            "optional": {
                "mask": ("MASK", ),
            },
            "hidden": {"prompt": "PROMPT", "extra_pnginfo": "EXTRA_PNGINFO", "unique_id": "UNIQUE_ID"},
        }

    RETURN_TYPES = ("IMAGE", "MASK", "STRING", "INT", "STRING")
    RETURN_NAMES = ("image", "mask", "filename_prefix", "counter_out", "full_filename")
    FUNCTION = "run"
    OUTPUT_NODE = True 
    CATEGORY = "IMGNR"

    def run(self, **kwargs):
        res = self.process_image(**kwargs)
        return {"ui": res["ui"], "result": res["result"]}


# --- NODE 3: COMPARE NODE (SAVE + COMPARE) ---
class PreviewImageCompareNode(IMGNR_Preview_Base):
    HAS_REFERENCE = True
    DESCRIPTION = """
    Displays input images and allows Auto saving or Manual saving _after_ image generation.
    Includes LastGen Comparison tools in the UI (Always On).
    """

    @classmethod
    def INPUT_TYPES(s):
        return {
            "required": {
                "images": ("IMAGE", ),
                "filename_prefix": ("STRING", {"default": "ComfyUI", "tooltip": "The prefix for the file to save. This may include formatting information such as %date:yyyy-MM-dd% or %Empty Latent Image.width% to include values from nodes."}),
                "counter": ("INT", {"default": 1, "min": 0, "max": 999999, "step": 1, "tooltip": COUNTER_TOOLTIP}),
                "add_counter": ("BOOLEAN", {"default": True}),
                "filename_extras": ("STRING", {"default": "", "tooltip": "Text to add after the counter. (no formatting)"}),
                "autosave": ("BOOLEAN", {"default": False, "tooltip": "Save every run. All images of a batch are saved: ComfyUI_00005_01.png, ComfyUI_00005_02.png, ..."}),
                "embed_workflow": ("BOOLEAN", {"default": True}), 
                "overwrite": ("BOOLEAN", {"default": False, "tooltip": "On: replaces an existing file with the same name. To replace image 5, set the counter back to 5.\nOff: adds _001 to the name."}),
            },
            "optional": {
                "mask": ("MASK", ),
            },
            "hidden": {"prompt": "PROMPT", "extra_pnginfo": "EXTRA_PNGINFO", "unique_id": "UNIQUE_ID"},
        }

    RETURN_TYPES = ("IMAGE", "MASK", "STRING", "INT", "STRING")
    RETURN_NAMES = ("image", "mask", "filename_prefix", "counter_out", "full_filename")
    FUNCTION = "run"
    OUTPUT_NODE = True 
    CATEGORY = "IMGNR"

    def run(self, **kwargs):
        res = self.process_image(**kwargs)
        return {"ui": res["ui"], "result": res["result"]}


# --- REGISTER NODES ---
NODE_CLASS_MAPPINGS = {
    "PreviewImageBase64Node": PreviewImageBase64Node,
    "PreviewImageAdHocSaveNode": PreviewImageAdHocSaveNode,
    "PreviewImageCompareNode": PreviewImageCompareNode
}
NODE_DISPLAY_NAME_MAPPINGS = {
    "PreviewImageBase64Node": "Preview Image - No Save (IMGNR)",
    "PreviewImageAdHocSaveNode": "Preview Image - Ad-hoc Save (IMGNR)",
    "PreviewImageCompareNode": "Preview Compare LastGen (IMGNR)"
}