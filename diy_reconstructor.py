# IMGNR-Utils/diy_reconstructor.py
# Handles recovery of missing DIY files via Placeholder creation or GitHub download.

import asyncio
import os
import folder_paths
import urllib.error
import urllib.parse
import urllib.request
import re
from datetime import datetime
from server import PromptServer
from aiohttp import web
import shutil
from . import IMGNR_constants as C
from . import diy_nodes

# --- CONSTANTS ---
GITHUB_RAW_BASE = "https://raw.githubusercontent.com/ImagineerNL/ComfyUI-IMGNR-Utils/main/DIY-node-library/"
DOWNLOAD_TIMEOUT = 10 # seconds
TARGET_DIR = os.path.join(folder_paths.get_user_directory(), "IMGNR_Utils", "DIY-nodes")

# Define the local library path (inside the custom node folder)
CURRENT_NODE_DIR = os.path.dirname(os.path.abspath(__file__))
LOCAL_LIBRARY_DIR = os.path.join(CURRENT_NODE_DIR, "DIY-node-library")

# --- UTILS ---
def sanitize_filename(filename):
    # Strictly allow only Alphanumeric, Underscore, Dash, Dot, Space
    return re.sub(r'[^\w\-. ]', '', filename)

def create_placeholder(filename, headers):
    """Returns the text of a placeholder file with the given column names."""
    safe_headers = [h for h in (sanitize_filename(str(h)).strip() for h in headers) if h] or ["Column1"]
    header_str = "; ".join([f"[{h}]" for h in safe_headers])
    data_str = "; ".join(["Default"] * len(safe_headers))
    return f"# Auto-Reconstructed Placeholder\n{header_str}\n{data_str}"

def fetch_library_file(filename):
    """
    Returns the text of a file in the GitHub library, or None if it does not exist there.
    Raises an error if GitHub can't be reached. Blocks, so run it in a thread.
    """
    url = GITHUB_RAW_BASE + urllib.parse.quote(filename)
    try:
        with urllib.request.urlopen(url, timeout=DOWNLOAD_TIMEOUT) as response:
            return response.read().decode('utf-8')
    except urllib.error.HTTPError as e:
        if e.code == 404: return None
        raise

def backup_file(file_path):
    """Copies an existing file to <name>.txt.<date-time>.bak. Returns the name of the backup, or None."""
    if not os.path.exists(file_path): return None
    base = f"{file_path}.{datetime.now():%Y%m%d-%H%M%S}"
    backup_path = f"{base}.bak"
    nr = 1
    while os.path.exists(backup_path):
        backup_path = f"{base}_{nr}.bak"
        nr += 1
    shutil.copyfile(file_path, backup_path)
    return os.path.basename(backup_path)

def get_possible_filenames(base_name):
    """
    Returns a list of possible filenames to check.
    e.g. 'My_File.txt' -> ['My_File.txt', 'My File.txt']
    """
    candidates = [base_name]
    if "_" in base_name:
        candidates.append(base_name.replace("_", " "))
    return candidates

# --- API ENDPOINTS ---

@PromptServer.instance.routes.post("/imgnr/diy/check_local_file")
async def check_local_file(request):
    """
    Checks if the file physically exists on the server disk (User folder OR Local Library).
    Smart check: Looks for 'Name_Name.txt' AND 'Name Name.txt'
    """
    data = await request.json()
    raw_filename = data.get("filename", "")
    raw_filename = sanitize_filename(raw_filename)
    
    if not raw_filename: return web.json_response({"exists": False})
    if not raw_filename.endswith(".txt"): raw_filename += ".txt"
    
    # Check candidates (Underscore vs Space)
    candidates = get_possible_filenames(raw_filename)
    
    found_filename = raw_filename # Default to requested
    exists_in_user = False
    exists_in_library = False
    
    # 1. Check User Directory
    for cand in candidates:
        if os.path.exists(os.path.join(TARGET_DIR, cand)):
            found_filename = cand
            exists_in_user = True
            break
            
    # 2. Check Local Library Directory (if not found in user)
    if not exists_in_user:
        for cand in candidates:
            if os.path.exists(os.path.join(LOCAL_LIBRARY_DIR, cand)):
                found_filename = cand
                exists_in_library = True
                break
    
    return web.json_response({
        "exists_user": exists_in_user, 
        "exists_lib": exists_in_library,
        "user_path": TARGET_DIR,
        "filename": found_filename  # Return the ACTUAL found name
    })

@PromptServer.instance.routes.post("/imgnr/diy/reconstruct_check")
async def reconstruct_check(request):
    data = await request.json()
    raw_filename = data.get("filename", "")
    
    raw_filename = sanitize_filename(raw_filename)
    if not raw_filename: return web.json_response({"exists": False})
    if not raw_filename.endswith(".txt"): raw_filename += ".txt"

    try:
        for cand in get_possible_filenames(raw_filename):
            if await asyncio.to_thread(fetch_library_file, cand) is not None:
                # Tell frontend which one worked
                return web.json_response({"exists": True, "found_name": cand})
    except Exception as e:
        return web.json_response({"exists": False, "error": f"GitHub could not be reached: {e}"})

    return web.json_response({"exists": False})

@PromptServer.instance.routes.post("/imgnr/diy/reconstruct_do")
async def reconstruct_do(request):
    data = await request.json()
    action = data.get("action") 
    filename = data.get("filename", "") # This should be the CORRECTED filename from check
    headers = data.get("headers", []) 
    
    filename = sanitize_filename(filename)
    if not filename: return web.json_response({"success": False, "message": "Invalid Filename"})
    if not filename.endswith(".txt"): filename += ".txt"
    
    file_path = os.path.join(TARGET_DIR, filename)

    # 1. GET THE NEW TEXT (nothing is changed yet)
    try:
        if action == "restore_local":
            source_path = os.path.join(LOCAL_LIBRARY_DIR, filename)
            if not os.path.exists(source_path):
                return web.json_response({"success": False, "message": f"File {filename} not found in local library."})
            with open(source_path, "r", encoding="utf-8") as f:
                content = f.read()
            done = f"Restored '{filename}' from the local library."

        elif action == "download":
            content = await asyncio.to_thread(fetch_library_file, filename)
            if content is None:
                return web.json_response({"success": False, "message": f"File {filename} not found on GitHub. Nothing was changed."})
            is_valid, errors = diy_nodes.validate_text_content(content)
            if not is_valid:
                return web.json_response({"success": False, "message": "The downloaded file is not valid. Nothing was changed.\n" + "\n".join(errors)})
            done = f"Downloaded '{filename}' from GitHub."

        elif action == "create":
            content = create_placeholder(filename, headers)
            done = f"Created a placeholder for '{filename}'. Edit it with the DIY Node Writer."

        else:
            return web.json_response({"success": False, "message": "Invalid Action"})
    except Exception as e:
        return web.json_response({"success": False, "message": f"Failed, nothing was changed: {e}"})

    # 2. BACKUP AND WRITE
    try:
        backup = backup_file(file_path)
    except Exception as e:
        return web.json_response({"success": False, "message": f"Could not back up the existing file, so nothing was changed: {e}"})
    try:
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(content)
    except Exception as e:
        return web.json_response({"success": False, "message": f"Could not write '{filename}': {e}"})
    if backup:
        done += f" The old file was saved as '{backup}'."

    # 3. LOAD THE NODE
    added, _ = diy_nodes.register_new_files()
    loaded = filename in added

    print(f"{C.LOG_PREFIX} [DIY Nodes] {done}")
    return web.json_response({"success": True, "message": done, "loaded": loaded})

NODE_CLASS_MAPPINGS = {}
NODE_DISPLAY_NAME_MAPPINGS = {}