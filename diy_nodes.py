# IMGNR-Utils/diy_nodes.py
# # Due to heavy inspiration of code in the String Outputlist node by https://github.com/geroldmeisinger/ComfyUI-outputlists-combiner,
# the DIY Nodes (formerly Txt2Combo) and code is node is licensed under the GPL-3.0 license 
# New: Multiple combos per node
# New: Extended with Lookup Table functionality & Security Fixes & Save Button

import os
import hashlib
import folder_paths
import re
import json
import nodes
from server import PromptServer
from aiohttp import web
from . import IMGNR_constants as C

# --- SETUP PATHS ---
comfy_user_dir = folder_paths.get_user_directory()
target_dir = os.path.join(comfy_user_dir, "IMGNR_Utils", "DIY-nodes")

if not os.path.exists(target_dir):
    try:
        os.makedirs(target_dir, exist_ok=True)
    except Exception as e:
        print(f"{C.ERR_PREFIX} [DIY Nodes] Error creating directory: {e}")

# --- GLOBAL REGISTRY FOR API SECURITY ---
CLASS_TO_FILE_MAP = {} # internal class name -> filename
DIY_CLASSES = {}       # internal class name -> generated class

# --- UTILITY: THE "ALWAYS VALID" WILDCARD ---
class AnyType(str):
    def __ne__(self, __value: object) -> bool:
        return False
    def __eq__(self, __value: object) -> bool:
        return True
    def __str__(self):
        return "*"

ANY = AnyType("*")

# --- HELPER: PARSING & VALIDATION ---

def split_line_respecting_brackets(line):
    parts = []
    buffer = ""
    balance_sq = 0 # []
    balance_cur = 0 # {}
    for char in line:
        if char == "[": balance_sq += 1
        elif char == "]": balance_sq -= 1
        elif char == "{": balance_cur += 1
        elif char == "}": balance_cur -= 1
        
        if char == ";" and balance_sq == 0 and balance_cur == 0:
            if buffer.strip(): parts.append(buffer.strip())
            buffer = ""
        else:
            buffer += char
    if buffer.strip(): parts.append(buffer.strip())
    return parts

def validate_text_content(content):
    """
    Strict validation of the configuration text.
    Returns (True, []) if valid, or (False, [errors]) if invalid.
    """
    lines = content.splitlines()
    errors = []
    
    VALID_TYPES = {"string", "int", "float", "bool", "textbox"}
    VALID_ATTRS = {"output", "default", "control"}
    VALID_BOOLS = {"true", "false", "yes", "no", "0", "1", "on", "off"}
    
    defined_names = {} # name -> number of times it is defined
    
    def define(name):
        if name: defined_names[name] = defined_names.get(name, 0) + 1

    def check_reference(line_nr, ref):
        if defined_names.get(ref, 0) > 1:
            errors.append(f"Line {line_nr}: '{ref}' in concat is defined more than once. Give each column its own name.")
    
    # --- PASS 1: Harvest Names ---
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#"): continue

        if line.startswith("["):
            parts = split_line_respecting_brackets(line)
            # Check Concat
            if parts[0].lower().startswith("[concat="):
                try:
                    def_str = parts[0][1:-1] # remove []
                    _, name = def_str.split("=", 1)
                    define(name.strip())
                except: pass
            # Check Sections
            elif parts[0].startswith("["):
                for p in parts:
                    clean = p.strip()
                    if clean.startswith("[") and clean.endswith("]"):
                        clean = clean[1:-1]
                    # definition is before first semicolon
                    definition = clean.split(";")[0]
                    define(definition.split("=")[0].strip())

    # --- PASS 2: Detail Validation ---
    current_section_cols = 0
    inside_section = False
    section_names = set()
    # First column of the current section, checked once all of its rows are known
    section = None

    def finish_section():
        if not section: return
        if section["control"] and not section["rows"]:
            errors.append(f"Line {section['line']}: 'control' only works for a section with a list of items.")
        if section["default"] and section["rows"] and section["default"] not in section["rows"]:
            errors.append(f"Line {section['line']}: Default '{section['default']}' is not in the list of '{section['name']}'.")
    
    for i, line in enumerate(lines):
        line = line.strip()
        if not line or line.startswith("#"): continue
        
        # A. HEADERS
        if line.startswith("["):
            finish_section()
            section = None
            # Bracket Balance (Basic check)
            if line.count("[") != line.count("]"):
                errors.append(f"Line {i+1}: Unbalanced square brackets.")
                continue
                
            parts = split_line_respecting_brackets(line)
            
            # 1. CONCAT
            if parts[0].lower().startswith("[concat="):
                for k in range(1, len(parts)):
                    p = parts[k].strip()
                    if p.startswith("{") and p.endswith("}"):
                        # Conditional Block - Just rudimentary check for now
                        if p.count("[") != p.count("]"):
                             errors.append(f"Line {i+1}: Unbalanced brackets inside conditional block '{p}'.")
                        for ref in re.findall(r'\[([^\[\]]*)\]', re.sub(r'"[^"]*"', "", p)):
                            check_reference(i+1, ref.strip())
                    elif p.startswith("[") and p.endswith("]"):
                        ref = p[1:-1].strip()
                        if ref not in defined_names:
                            errors.append(f"Line {i+1}: Unknown reference '{ref}' in concat.")
                        check_reference(i+1, ref)
                    elif not (p.startswith('"') and p.endswith('"')):
                        errors.append(f"Line {i+1}: Invalid concat part '{p}'. Must be [Ref], {{Conditional}} or \"Text\".")
                inside_section = False
                continue
            
            # 2. SECTION
            inside_section = True
            current_section_cols = len(parts)
            
            for part_index, part in enumerate(parts):
                clean = part.strip()
                if clean.startswith("[") and clean.endswith("]"):
                    clean = clean[1:-1]
                
                sub_parts = [s.strip() for s in clean.split(";") if s.strip()]
                
                # Check Name
                main_def = sub_parts[0] if sub_parts else ""
                col_name = main_def.split("=", 1)[0].strip()
                if not col_name:
                    errors.append(f"Line {i+1}: Empty column name.")
                    continue

                if part_index == 0:
                    if col_name in section_names:
                        errors.append(f"Line {i+1}: Section '{col_name}' is defined more than once.")
                    section_names.add(col_name)
                    section = {"line": i+1, "name": col_name, "rows": [], "default": "", "control": False}

                # Check Type
                col_type = "string"
                if "=" in main_def:
                    _, type_str = main_def.split("=", 1)
                    col_type = type_str.lower().strip()
                
                if col_type not in VALID_TYPES:
                    errors.append(f"Line {i+1}: Invalid type '{col_type}'. Valid: {', '.join(VALID_TYPES)}")
                
                # Check Attributes
                for attr in sub_parts[1:]:
                    if "=" not in attr:
                        errors.append(f"Line {i+1}: Invalid attribute format '{attr}'. Use key=value.")
                        continue
                    k, v = attr.split("=", 1)
                    k = k.lower().strip()
                    v = v.strip()
                    
                    if k not in VALID_ATTRS:
                        errors.append(f"Line {i+1}: Unknown attribute '{k}'.")
                    elif k in ("output", "control"):
                        if v.lower() not in VALID_BOOLS:
                            errors.append(f"Line {i+1}: Invalid boolean '{v}' for {k}.")
                        elif k == "control" and v.lower() in TRUE_WORDS:
                            if part_index == 0: section["control"] = True
                            else: errors.append(f"Line {i+1}: 'control' only works on the first column of a section.")
                    elif k == "default":
                        if not value_fits_type(v, col_type):
                            errors.append(f"Line {i+1}: Default '{v}' is not a valid {col_type}.")
                        elif part_index == 0:
                            section["default"] = v

            continue

        # B. DATA ROWS
        if inside_section:
            cols = line.split(";")
            if section: section["rows"].append(cols[0].strip())
            if len(cols) > current_section_cols:
                errors.append(f"Line {i+1}: Too many values. Expected {current_section_cols}, found {len(cols)}.")

    finish_section()
    return (len(errors) == 0, errors)

# --- HELPER: TYPE CONVERSION ---
TRUE_WORDS = ("true", "1", "yes", "on")
FALSE_WORDS = ("false", "0", "no", "off")

def value_fits_type(value, type_name):
    """Checks a text value for a type as written in the file (int, float, bool, ...)."""
    if type_name in ("int", "float"):
        try:
            float(clean_val_float(value))
            return True
        except ValueError:
            return False
    if type_name == "bool":
        return value.lower() in TRUE_WORDS + FALSE_WORDS
    return True

def parse_type_def(header_part):
    """Returns the definition of one column, or None if it has no name."""
    clean_part = header_part.strip()
    
    # Remove surrounding brackets if present for processing
    if clean_part.startswith("[") and clean_part.endswith("]"):
        clean_part = clean_part[1:-1]

    # Split by semicolon to find attributes (e.g. Name=int;output=false)
    sub_parts = [s.strip() for s in clean_part.split(";") if s.strip()]
    
    # The first part is always "Name" or "Name=Type"
    main_def = sub_parts[0] if sub_parts else ""
    if not main_def.split("=", 1)[0].strip():
        return None
    
    col_name = main_def
    col_type = "STRING"
    default_val = ""
    visible = True
    default_text = "" # The default as written in the file
    control = False   # Let ComfyUI pick the next or a random item for each run

    if "=" in main_def:
        name_str, type_str = main_def.split("=", 1)
        col_name = name_str.strip()
        type_str = type_str.strip().lower()

        if type_str == "int":
            col_type = "INT"
            default_val = 0
        elif type_str == "float":
            col_type = "FLOAT"
            default_val = 0.0
        elif type_str == "bool":
            col_type = "BOOLEAN"
            default_val = False
        elif type_str == "textbox":
            col_type = "TEXTBOX" # Special internal flag
            default_val = ""

    # Process additional attributes (output=false, etc)
    for attr in sub_parts[1:]:
        if "=" in attr:
            k, v = attr.split("=", 1)
            k = k.strip().lower()
            v = v.strip()
            if k == "output" and v.lower() in FALSE_WORDS:
                visible = False
            elif k == "control" and v.lower() in TRUE_WORDS:
                control = True
            elif k == "default":
                default_text = v
                default_val = convert_value(v, "STRING" if col_type == "TEXTBOX" else col_type)

    return {
        "name": col_name, 
        "type": col_type, 
        "default": default_val, 
        "default_text": default_text,
        "control": control,
        "visible": visible
    }

def convert_value(value_str, target_type):
    # Real numbers (from a number field) have no thousands separators to interpret
    if target_type in ("INT", "FLOAT") and isinstance(value_str, (int, float)):
        try: return int(value_str) if target_type == "INT" else float(value_str)
        except (ValueError, OverflowError): return 0 if target_type == "INT" else 0.0

    value_str = str(value_str).strip() # Ensure string
    if target_type == "INT":
        # 1,920 or 1.234.567: thousands separators
        if re.fullmatch(r"[+-]?[1-9]\d{0,2}([.,])\d{3}(\1\d{3})*", value_str):
            return int(value_str.replace(",", "").replace(".", ""))
        try:
            return int(float(value_str.replace(",", "."))) 
        except:
            try: return int(float(clean_val_float(value_str)))
            except: return 0
    elif target_type == "FLOAT":
        try: return float(clean_val_float(value_str))
        except: return 0.0
    elif target_type == "BOOLEAN":
        val = value_str.lower()
        if val in TRUE_WORDS: return True
        return False
    return value_str

def clean_val_float(val):
    val = val.replace(",", ".")
    if val.count(".") > 1:
        parts = val.split(".")
        whole = "".join(parts[:-1])
        decimal = parts[-1]
        return f"{whole}.{decimal}"
    return val

# --- HELPER: FILE DEFAULTS ---
def create_or_update_example(filename, content_list):
    file_path = os.path.join(target_dir, filename)
    try:
        with open(file_path, 'w', encoding='utf-8') as f:
            f.write("\n".join(content_list))
    except Exception as e:
        print(f"{C.ERR_PREFIX} [DIY Nodes] Error writing example file {filename}: {e}")

create_or_update_example("example.txt", [
    "# Example node!! Will reset on launch!!",
    "# Scroll down below list for more information",
    "[Resolution]; [Width=int]; [Height=int]; [Ratio=float]",
    "FullHD; 1920; 1080; 1.7778",
    "4K; 3840; 2160; 1.7778",
    "Square1080; 1080; 1080; 1.0",
    "",
    "[Format]",
    "PNG",
    "JPG",
    "[Boolean=bool]",
    "true",
    "false",
    "[Prefered Samplers]; [sampler]; [scheduler]",
    "EulerSimple; euler; simple",
    "EulerBeta; euler; beta",
    "dpmpp_2m; dpmpp_2m; karras",
    "lcm; lcm; normal",
    "",
    "# creates a textbox with the name 'Prompt'",
    "[Prompt=Textbox]",
    "# Creates 2 string and 1 int inputfield and does not send them to an output",
    "[firstname=string;output=false]",
    "[lastname=string;output=false]",
    "# default= sets the start value of a field, or the selected item of a list",
    "[number=int;output=false;default=1]",
    "",
    "# creates an output 'fullname' which sends the content of the inputfields", 
    "[concat=fullname];[firstname];\" \";[lastname];\"_nr\";[number]",
    "# Conditional concat: The part inside {} is only added if [lastname] is not empty",
    "[concat=conditional_example];[firstname];{ \"_\"; [lastname] }",
    "# ",
    "# USAGE:",    
    "# Files are stored in User>IMGNR-Utils>DIY-nodes",
    "# Example Table: [Name=string]; [Width=int]; [Ratio=float]",
    "# Default is String, Filename is DIY Node name",
    "# - First column is used for the dropdown.",
    "# - Use ; to separate columns. Use [Section] for new sections in node",
    "# - All columns become outputs",
    "# - Supports =int, =float, =bool, =string (default)",
    "# - Use default= for a start value: [Steps=int;default=20], or [Style;default=Oil] for a list",
    "# - Use control=true to pick the next or a random item for each run: [Style;control=true]",
    "#   This adds fields to the node. Adding it to an existing file can shift the values in saved workflows.",
    "# - Comments start with #",
    "# ",
    "# NOTES:",
    "# New files written with the DIY Node Writer can be used right away.",
    "# Adding [Sections] or columns to an existing file requires a Server Restart to update the node output slots.",
    "# Editing items inside existing sections only requires a Refresh (R).",
    "# You can find more examples in custom_nodes/ComfyUI-IMGNR-Utils/DIY-node-library.",
    "# Copy them to User/IMGNR-Utils/DIY-nodes to edit and use."
])

# --- API ENDPOINTS ---

@PromptServer.instance.routes.get("/imgnr/diy/get_node_data")
async def get_node_data(request):
    class_name = request.rel_url.query.get("class_name", "")
    if class_name in CLASS_TO_FILE_MAP:
        filename = CLASS_TO_FILE_MAP[class_name]
        full_path = os.path.join(target_dir, filename)
        if os.path.exists(full_path):
            try:
                with open(full_path, "r", encoding="utf-8") as f:
                    content = f.read()
                return web.json_response({"filename": filename, "content": content})
            except Exception as e:
                return web.Response(status=500, text=str(e))
    return web.Response(status=404, text="Node config not found")

@PromptServer.instance.routes.post("/imgnr/diy/save")
async def save_diy_node(request):
    try:
        data = await request.json()
        filename = data.get("filename", "").strip()
        content = data.get("content", "")
        mode = data.get("mode", "populate") 
        
        # 1. VALIDATION (Backend Side)
        is_valid, errors = validate_text_content(content)
        if not is_valid:
            error_msg = "\n".join(errors)
            print(f"\n{C.ERR_PREFIX} [DIY Nodes] Validation Failed:\n{error_msg}\n", flush=True)
            return web.json_response({"success": False, "message": error_msg})

        # 2. Sanitize
        final_filename = re.sub(r'[^\w\-. ]', '', filename)
        if not final_filename: 
            print(f"\n{C.ERR_PREFIX} [DIY Nodes] Write Failed: Invalid Filename", flush=True)
            return web.json_response({"success": False, "message": "Write Failed: Invalid filename"})
            
        if not final_filename.lower().endswith(".txt"):
            final_filename += ".txt"

        full_path = os.path.abspath(os.path.join(target_dir, final_filename))
        if not full_path.startswith(os.path.abspath(target_dir)):
            print(f"\n{C.ERR_PREFIX} [DIY Nodes] Write Failed: Unwanted Path traversal detected", flush=True)
            return web.json_response({"success": False, "message": "Unwanted Path traversal detected"})

        # 3. Check Existing
        is_new_file = not os.path.exists(full_path)
        
        # SAFETY CHECK
        if not is_new_file and mode == "populate":
            print(f"\n{C.ERR_PREFIX} [DIY Nodes] Write Failed: File exists. Change filename or use Overwrite/Append.", flush=True)
            return web.json_response({
                "success": False, 
                "message": "Write Failed: File exists. Change filename or use Overwrite/Append."
            })
        
        clash = find_name_clash(final_filename) if is_new_file else None
        if clash:
            return web.json_response({
                "success": False,
                "message": f"Write Failed: '{final_filename}' and the existing '{clash}' would become the same node. Choose another filename."
            })

        # 4. Write
        write_mode = "w"
        if mode == "append" and not is_new_file:
            write_mode = "a"
            
        new_lines = [line.strip() for line in content.splitlines() if line.strip()]
        text_to_write = "\n".join(new_lines)
        
        prefix = ""
        if write_mode == "a":
            # Check for newline need
            with open(full_path, "r", encoding="utf-8") as f:
                old = f.read()
            if old and not old.endswith("\n"): prefix = "\n"

        with open(full_path, write_mode, encoding="utf-8") as f:
            f.write(prefix + text_to_write)

        # 5. Make the node available right away
        added, errors = register_new_files() if is_new_file else ([], [])
            
        return web.json_response({
            "success": True, 
            "is_new": is_new_file, 
            "loaded": final_filename in added,
            "needs_restart": needs_restart(final_filename),
            "load_error": "\n".join(e for e in errors if e.startswith(final_filename)),
            "filename": final_filename,
            "mode_used": "Append" if write_mode == "a" else "Overwrite"
        })

    except Exception as e:
        return web.json_response({"success": False, "message": str(e)})

@PromptServer.instance.routes.post("/imgnr/diy/load_new")
async def load_new_diy_nodes(request):
    """Adds nodes for files that were copied into the folder by hand."""
    added, errors = register_new_files()
    return web.json_response({"added": added, "errors": errors})

def resolve_outputs(class_name, values):
    """
    Calculates the outputs of a DIY node for the given field values, without running a workflow.
    Raises ValueError if that is not possible.
    """
    cls = DIY_CLASSES.get(class_name)
    if not cls:
        raise ValueError(f"Unknown DIY node '{class_name}'.")
    for key, spec in cls.INPUT_TYPES()["required"].items():
        if key not in values:
            raise ValueError(f"No value for '{key}'.")
        if isinstance(spec[0], list) and values[key] not in spec[0]:
            raise ValueError(f"'{values[key]}' is not in the list of '{key}'.")
    return list(cls().select_item(**values))

@PromptServer.instance.routes.post("/imgnr/diy/resolve")
async def resolve_diy_node(request):
    """Used by Save Now, to get the current output of a linked DIY node."""
    data = await request.json()
    try:
        outputs = resolve_outputs(data.get("class_name", ""), data.get("values") or {})
        return web.json_response({"success": True, "outputs": outputs})
    except Exception as e:
        return web.json_response({"success": False, "message": str(e)})

# --- WRITER NODE ---
class DIYNodeWriter:
    DESCRIPTION = """Manage text definitions for DIY Nodes.
    Files are only written with the 'Write File' button. Running the workflow never changes a file.
    In 'populate' mode, running loads the selected file into the text box."""
    
    def __init__(self):
        pass
    
    @classmethod
    def INPUT_TYPES(s):
        existing_files = ["Create New > Use Filename Below"]
        if os.path.exists(target_dir):
            existing_files.extend(list_diy_files())

        return {
            "required": {
                "select_file": (existing_files, {
                    "default": existing_files[0],
                    "tooltip": ""
                }),
                "filename": ("STRING", {
                    "default": "my_diy_node", 
                    "multiline": False,
                }),
                "mode": (["overwrite", "append", "populate"], {
                    "default": "populate",
                }),
                "content": ("STRING", {
                    "default": "", 
                    "multiline": True, 
                    "dynamicPrompts": False,
                    "tooltip": "Use ; to separate columns. Use [Section] for new tables."
                }),
            },
            "hidden": {"prompt": "PROMPT", "extra_pnginfo": "EXTRA_PNGINFO"},
        }

    RETURN_TYPES = (ANY,)
    RETURN_NAMES = ("inspect",)
    OUTPUT_TOOLTIPS = ("Connect to a DIY Node or ANY combobox to populate widget below",)
    FUNCTION = "process_file"
    CATEGORY = "IMGNR/DIY nodes"
    OUTPUT_NODE = True

    def process_file(self, select_file, filename, content, mode, prompt=None, extra_pnginfo=None):
        output = self._process_file(select_file, filename, content, mode)
        # Lets the browser ignore the text if another workflow is open, with the same type of node under the same ID
        try: output["ui"]["workflow_id"] = [str(extra_pnginfo["workflow"]["id"])]
        except (KeyError, TypeError): pass
        return output

    def _process_file(self, select_file, filename, content, mode):
        # Runs with the workflow. It only reads: files are written with the button (save_diy_node),
        # so that a leftover node or someone else's workflow can't change your files.
        if mode != "populate":
            return {
                "ui": {"status": [{
                    "text": "Not written: press Write File",
                    "color": "var(--input-text)",
                    "title": "Running the workflow does not write files."
                }]},
                "result": ("*",)
            }

        if select_file != "Create New > Use Filename Below":
            final_filename = select_file
        else:
            final_filename = filename.strip()
            final_filename = re.sub(r'[^\w\-. ]', '', final_filename)
            if not final_filename.lower().endswith(".txt"):
                final_filename += ".txt"

        full_path = os.path.abspath(os.path.join(target_dir, final_filename))
        
        if not full_path.startswith(os.path.abspath(target_dir)):
             return {"ui": {"text": [""]}, "result": ("*",)}

        file_content = ""
        if os.path.exists(full_path):
            try:
                with open(full_path, "r", encoding="utf-8") as f:
                    file_content = f.read()
            except Exception as e:
                print(f"{C.ERR_PREFIX} [DIY Nodes] Could not read {full_path}: {e}")
        return {"ui": {"text": [file_content]}, "result": ("*",)}


# --- DYNAMIC READER NODE LOGIC ---

class DIYNodeBase:
    FUNCTION = "select_item"
    CATEGORY = "IMGNR/DIY nodes"

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        # Run again when the text file was edited, even if the inputs are the same
        file_path = os.path.join(target_dir, CLASS_TO_FILE_MAP.get(cls.__name__, ""))
        try:
            with open(file_path, "rb") as f:
                return hashlib.sha256(f.read()).hexdigest()
        except OSError:
            return "file not found"

    def select_item(self, **kwargs):
        # 1. LIVE RELOAD: Parse the file again to get latest values
        # We use the internal filename mapped to this class
        filename_with_ext = CLASS_TO_FILE_MAP.get(self.__class__.__name__, "")
        file_path = os.path.join(target_dir, filename_with_ext)
        
        # Parse the latest data
        # Note: We can only update values. Structure (input/output slots) is fixed at startup.
        # We will use the 'current_data' to look up values, but rely on self.section_order for the "slots".
        current_data = parse_file_to_sections(file_path)
        sections = current_data.get("sections", {})
        concats = current_data.get("concats", [])
        
        # 'context' holds the resolved values by name, for use in concats (even hidden ones)
        context = {} 
        # 'slot_values' holds the same values by position, so that two sections can use the same column name
        slot_values = {}

        # 2. Process Standard Inputs (Combos & Fields)
        for section_key in self.section_order:
            # We look for the section in the LATEST parsed data
            section_info = sections.get(section_key)
            
            # Fallback if section was deleted in text file but node expects it: 
            # use defaults from startup config or empty
            if not section_info: 
                # Try to fallback to initial startup data if available, else skip
                section_info = self.node_data.get("sections", {}).get(section_key)
                if not section_info: continue

            columns = section_info['columns']
            column_keys = get_column_keys(section_key, columns)
            
            # Determine if this section is a Combo (has rows) or Widget (no rows)
            if len(section_info['data_rows']) > 0:
                # --- Combo Logic ---
                selected_value = kwargs.get(section_key, "")
                found_row = None
                for row in section_info['data_rows']:
                    if row[0] == selected_value:
                        found_row = row
                        break
                
                for i, col_def in enumerate(columns):
                    col_type = col_def['type'].replace("TEXTBOX", "STRING") # Treat textbox as string
                    val = col_def['default']
                    if found_row and i < len(found_row):
                        val = found_row[i]
                    
                    val = convert_value(val, col_type)
                    context[col_def['name']] = val
                    slot_values[column_keys[i]] = val
            else:
                # --- Widget Logic ---
                # For sections with no rows, we expect the User Input to provide the value
                # The input name corresponds to the section key (first column name)
                input_val = kwargs.get(section_key, "")
                
                # Store the primary input value
                primary_col = columns[0]
                val = convert_value(input_val, primary_col['type'].replace("TEXTBOX", "STRING"))
                context[primary_col['name']] = val
                slot_values[column_keys[0]] = val

        # 3. Process Concatenations
        # Use latest concat definitions from file (formulas can change without restart)
        # However, we must map them to the OUTPUT NAMES fixed at startup.
        
        # Create a map of {output_name: concat_def} from the NEW data
        new_concat_map = {c['name']: c for c in concats}
        
        # We iterate over the output names expected by the Node (self.output_names_ordered)
        # to ensure we don't break the return tuple order.
        # But we fill context using the new formulas.
        
        # First, ensure all new concat definitions are processed into context
        for cat in concats:
            parts = cat['parts']
            final_str = ""
            for p in parts:
                p = p.strip()
                
                # --- BLOCK A: Conditional { ... } ---
                if p.startswith("{") and p.endswith("}"):
                    # Strip { }
                    block_content = p[1:-1]
                    # Split inner content by semicolon
                    # We reuse split_line... but essentially we just need parts
                    # For simplicity assuming no nested brackets inside the condition block for now
                    block_parts = [s.strip() for s in block_content.split(";") if s.strip()]
                    
                    block_result_str = ""
                    include_block = True
                    
                    for sub in block_parts:
                        sub_val = ""
                        if sub.startswith('"') and sub.endswith('"'):
                            sub_val = sub[1:-1]
                        elif sub.startswith("[") and sub.endswith("]"):
                            ref_name = sub[1:-1]
                            val = context.get(ref_name, "")
                            sub_val = str(val)
                            # CRITICAL CHECK: If any variable in the block is empty string, ABORT block
                            if sub_val == "":
                                include_block = False
                                break
                        
                        block_result_str += sub_val
                    
                    if include_block:
                        final_str += block_result_str

                # --- BLOCK B: Standard String "..." ---
                elif p.startswith('"') and p.endswith('"'):
                    final_str += p[1:-1]
                
                # --- BLOCK C: Standard Variable [...] ---
                elif p.startswith("[") and p.endswith("]"):
                    ref_name = p[1:-1]
                    if ref_name in context:
                        final_str += str(context[ref_name])
                
                # ignore other formats as per instruction
            context[cat['name']] = final_str
            slot_values[("concat", cat['name'])] = final_str

        # 4. Map Context to Outputs
        # We must return values in the exact order of RETURN_NAMES defined at startup
        results = []
        for name, key in zip(self.output_names_ordered, self.output_keys):
            results.append(slot_values.get(key, context.get(name, "")))
            
        return tuple(results)

def get_column_keys(section_key, columns):
    """Unique key per column: section, column name, and how often that name was used before in the section."""
    keys = []
    for i, col in enumerate(columns):
        nth = sum(1 for c in columns[:i] if c['name'] == col['name'])
        keys.append(("column", section_key, col['name'], nth))
    return keys

def parse_file_to_sections(file_path):
    parsed = { 
        "order": [], # Order of sections (widgets)
        "sections": {}, 
        "concats": [] 
    }
    if not os.path.exists(file_path): return parsed

    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            lines = f.readlines()
    except: return parsed

    current_section_name = None
    column_positions = [0]
    default_section = "text"
    
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#"): continue

        if line.startswith("["):
            parts = split_line_respecting_brackets(line)
            
            # CHECK FOR CONCAT: [concat=Name]
            first_part_lower = parts[0].lower()
            if first_part_lower.startswith("[concat="):
                # Parse Concat Definition
                def_str = parts[0][1:-1] # remove []
                _, name = def_str.split("=", 1)
                name = name.strip()
                
                parsed["concats"].append({
                    "name": name,
                    "parts": parts[1:], # remaining parts are the concat elements
                    "visible": True
                })
                current_section_name = None # Reset context
                continue

            # CHECK FOR SECTION
            # It is a section header. Parse columns.
            if parts[0].startswith("[") and parts[0].endswith("]"):
                all_defs = [parse_type_def(p) for p in parts]
                # Columns without a name are skipped, together with their values in the rows
                column_positions = [i for i, d in enumerate(all_defs) if d]
                cols_defs = [all_defs[i] for i in column_positions]
                if not cols_defs:
                    current_section_name = None
                    continue
                
                current_section_name = cols_defs[0]['name']
                parsed["order"].append(current_section_name)
                parsed["sections"][current_section_name] = {
                    "columns": cols_defs,
                    "dropdown_options": [],
                    "data_rows": []
                }
                continue

        # DATA ROWS
        if current_section_name:
            row_values = [v.strip() for v in line.split(";")]
            row_values = [row_values[i] for i in column_positions if i < len(row_values)]
            if row_values:
                parsed["sections"][current_section_name]["dropdown_options"].append(row_values[0])
                parsed["sections"][current_section_name]["data_rows"].append(row_values)
        elif not parsed["order"] and not parsed["concats"]:
            # Fallback for files without headers (legacy support/robustness)
            current_section_name = default_section
            column_positions = [0]
            parsed["order"].append(current_section_name)
            parsed["sections"][current_section_name] = {
                "columns": [parse_type_def(default_section)],
                "dropdown_options": [], "data_rows": []
            }
            row_values = [v.strip() for v in line.split(";")]
            parsed["sections"][current_section_name]["dropdown_options"].append(row_values[0])
            parsed["sections"][current_section_name]["data_rows"].append(row_values)

    return parsed


def get_class_name(filename_with_ext):
    safe_name = filename_with_ext.replace(".", "_").replace(" ", "_")
    return f"DIY_{safe_name}"

def find_name_clash(filename_with_ext):
    """Returns the existing file that would become the same node, such as 'My_File.txt' for 'My File.txt'."""
    for other in list_diy_files():
        if other != filename_with_ext and get_class_name(other) == get_class_name(filename_with_ext):
            return other
    return None

def list_diy_files():
    if not os.path.exists(target_dir): return []
    # Sorted, so that the result is the same after every restart
    return sorted(f for f in os.listdir(target_dir) if f.endswith('.txt'))

def create_dynamic_node(filename_with_ext):
    file_path = os.path.join(target_dir, filename_with_ext)
    parsed_data = parse_file_to_sections(file_path)
    
    # Validation / Default
    if not parsed_data["order"] and not parsed_data["concats"]:
        parsed_data = {
            "order": ["Error"],
            "sections": {
                "Error": {
                    "columns": [parse_type_def("Error")],
                    "dropdown_options": ["File Empty or Invalid"],
                    "data_rows": [["File Empty or Invalid"]]
                }
            },
            "concats": []
        }

    all_return_types = []
    all_return_names = []
    output_keys = []
    real_types_for_desc = []
    
    # 1. Build Outputs from Sections
    for section_key in parsed_data["order"]:
        sec = parsed_data["sections"][section_key]
        for col, key in zip(sec["columns"], get_column_keys(section_key, sec["columns"])):
            if col['visible']:
                all_return_names.append(col['name'])
                output_keys.append(key)
                all_return_types.append(ANY)
                real_types_for_desc.append(col['type'])

    # 2. Build Outputs from Concats
    for cat in parsed_data["concats"]:
        if cat['visible']:
            all_return_names.append(cat['name'])
            output_keys.append(("concat", cat['name']))
            all_return_types.append(ANY)
            real_types_for_desc.append("STRING")

    def input_types_method(cls):
        current_data = parse_file_to_sections(file_path)
        if not current_data["order"] and not current_data["concats"]:
             return {"required": {"Error": (["Reload Node"],)}}
        
        inputs = {"required": {}}
        
        for key in current_data["order"]:
            sec = current_data["sections"][key]
            
            # CHECK: Combo vs Widget
            if len(sec["data_rows"]) > 0:
                # COMBO MODE
                opts = sec["dropdown_options"]
                if not opts: opts = ["None"]
                first_col = sec["columns"][0]
                default = first_col["default_text"] if first_col["default_text"] in opts else opts[0]
                options = {"default": default}
                if first_col["control"]:
                    options["control_after_generate"] = True
                    options["control_prefix"] = key # Unique field names, also with several of these sections
                inputs["required"][key] = (opts, options)
            else:
                # WIDGET MODE (Input Fields)
                # Use the definition of the first column for the widget type
                col_def = sec["columns"][0]
                t = col_def["type"]
                d = col_def["default"]

                if t == "INT":
                    val = int(d) if d else 0
                    inputs["required"][key] = ("INT", {"default": val, "display": "number"})
                elif t == "FLOAT":
                    val = float(d) if d else 0.0
                    inputs["required"][key] = ("FLOAT", {"default": val, "display": "number"})
                elif t == "BOOLEAN":
                    val = (str(d).lower() == "true")
                    inputs["required"][key] = ("BOOLEAN", {"default": val})
                elif t == "TEXTBOX":
                    inputs["required"][key] = ("STRING", {"multiline": True, "default": str(d)})
                else:
                    inputs["required"][key] = ("STRING", {"multiline": False, "default": str(d)})
        
        inputs["optional"] = {"inspect": (ANY, {"tooltip": "Connect DIY Node Writer"})}
        return inputs

    internal_class_name = get_class_name(filename_with_ext)
    if CLASS_TO_FILE_MAP.get(internal_class_name, filename_with_ext) != filename_with_ext:
        # The first file keeps the plain name, because workflows use it
        print(f"{C.WARN_PREFIX} [DIY Nodes] '{filename_with_ext}' and '{CLASS_TO_FILE_MAP[internal_class_name]}' "
              f"would become the same node. '{filename_with_ext}' gets a different internal name. Better rename one of them.")
        internal_class_name += "_" + hashlib.sha256(filename_with_ext.encode("utf-8")).hexdigest()[:6]
    CLASS_TO_FILE_MAP[internal_class_name] = filename_with_ext

    DynamicClass = type(
        internal_class_name,
        (DIYNodeBase,), 
        {
            "INPUT_TYPES": classmethod(input_types_method),
            "RETURN_TYPES": tuple(all_return_types) if all_return_types else (ANY,),
            "RETURN_NAMES": tuple(all_return_names) if all_return_names else ("none",),
            "OUTPUT_TOOLTIPS": tuple([f"{n} ({t})" for n, t in zip(all_return_names, real_types_for_desc)]),
            "node_data": parsed_data,
            "section_order": parsed_data["order"],
            "output_names_ordered": all_return_names,
            "output_keys": output_keys
        }
    )
    DIY_CLASSES[internal_class_name] = DynamicClass
    return DynamicClass, internal_class_name


NODE_CLASS_MAPPINGS = {"DIYNodeWriter": DIYNodeWriter}
NODE_DISPLAY_NAME_MAPPINGS = {"DIYNodeWriter": "DIY Node Writer (IMGNR)"}

def get_display_name(filename):
    return f"DIY: {os.path.splitext(filename)[0]} (IMGNR)"

def register_new_files():
    """
    Adds nodes for files that have none yet, so that no restart is needed.
    Only call this from a route. Routes don't run at the same time as /object_info,
    which would fail if the list of nodes changes while it is being read.
    Returns (added filenames, error messages).
    """
    added, errors = [], []
    known_files = set(CLASS_TO_FILE_MAP.values())
    for filename in list_diy_files():
        if filename in known_files: continue
        clash = find_name_clash(filename)
        if clash:
            errors.append(f"{filename}: almost the same name as {clash}. Rename one of them.")
            continue
        try:
            NodeClass, internal_name = create_dynamic_node(filename)
            # ComfyUI sets this at startup, to show which pack a node comes from
            if hasattr(DIYNodeWriter, "RELATIVE_PYTHON_MODULE"):
                NodeClass.RELATIVE_PYTHON_MODULE = DIYNodeWriter.RELATIVE_PYTHON_MODULE
            nodes.NODE_CLASS_MAPPINGS[internal_name] = NodeClass
            nodes.NODE_DISPLAY_NAME_MAPPINGS[internal_name] = get_display_name(filename)
            added.append(filename)
        except Exception as e:
            errors.append(f"{filename}: {e}")
    return added, errors

def needs_restart(filename):
    """True if the inputs or outputs in the file no longer match the node that was made from it."""
    for class_name, known_file in CLASS_TO_FILE_MAP.items():
        if known_file != filename: continue
        data = parse_file_to_sections(os.path.join(target_dir, filename))
        cls = DIY_CLASSES[class_name]
        return get_structure(data) != get_structure(cls.node_data)
    return False

def get_structure(data):
    sections = [(key, [(c['name'], c['type'], c['visible'], c['control']) for c in data["sections"][key]["columns"]],
                 len(data["sections"][key]["data_rows"]) > 0) for key in data["order"]]
    return sections, [c['name'] for c in data["concats"]]

for filename in list_diy_files():
    # One bad file must not stop the other nodes from loading
    try:
        NodeClass, internal_name = create_dynamic_node(filename)
        NODE_CLASS_MAPPINGS[internal_name] = NodeClass
        NODE_DISPLAY_NAME_MAPPINGS[internal_name] = get_display_name(filename)
    except Exception as e:
        print(f"{C.ERR_PREFIX} [DIY Nodes] '{filename}' was skipped: {e}")
