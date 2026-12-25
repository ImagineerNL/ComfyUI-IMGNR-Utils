# IMGNR-Utils/linked_filenames.py
# Fills in %Node.widget% and %date:...% for the save nodes of ComfyUI, if their filename_prefix is linked.
# ComfyUI does this in the browser, and only for text that is typed into the save node itself.

from server import PromptServer

from . import IMGNR_constants as C
from .save_utils import OWN_SAVE_NODES, UnknownValue, fill_in_node_values, format_date_vars, get_input_value, is_link

def fill_in_linked_filenames(json_data):
    """
    Runs for every queued prompt. Replaces the link by the finished text, only if there was something to fill in.
    ComfyUI then sees a changed filename as a change of the save node only, so nothing else runs again.
    """
    prompt = json_data.get("prompt")
    if not isinstance(prompt, dict):
        return json_data
    workflow = ((json_data.get("extra_data") or {}).get("extra_pnginfo") or {}).get("workflow")

    for node_id, node in prompt.items():
        if not isinstance(node, dict) or node.get("class_type") in OWN_SAVE_NODES:
            continue
        inputs = node.get("inputs") or {}
        if not is_link(inputs.get("filename_prefix")):
            continue
        try:
            text = get_input_value(prompt, node_id, "filename_prefix")
            if isinstance(text, str) and "%" in text:
                filled_in = fill_in_node_values(format_date_vars(text), prompt, workflow)
                if filled_in != text:
                    inputs["filename_prefix"] = filled_in
        except UnknownValue:
            pass
        except Exception as e:
            print(f"{C.WARN_PREFIX} [Filenames] Could not fill in the filename of node {node_id}: {e}")
    return json_data

PromptServer.instance.add_on_prompt_handler(fill_in_linked_filenames)
