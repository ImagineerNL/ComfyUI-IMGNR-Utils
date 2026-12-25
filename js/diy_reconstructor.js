// IMGNR-Utils/DIY Reconstructor
// Detects missing dynamic nodes and offers to repair them.

import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";
import { getAllNodes, onWorkflowOpened } from "./IMGNR_utils.js";

app.registerExtension({
    name: "IMGNR.DIYReconstructor",

    async setup() {
        // Not after undo/redo or when switching between open workflows
        onWorkflowOpened(() => setTimeout(checkForMissingNodes, 1000));
    }
});

/** DIY_My_File_txt -> My_File.txt. The server also looks for 'My File.txt'. */
function getFilename(nodeType) {
    // A file with almost the same name as another one has a short code at the end (DIY_My_File_txt_1a2b3c)
    const name = nodeType.replace(/^DIY_/, "").replace(/_txt_[0-9a-f]{6}$/, "_txt");
    return name.endsWith("_txt") ? name.slice(0, -4) + ".txt" : name + ".txt";
}

function checkForMissingNodes() {
    const missingNodes = new Map(); // One entry per type, also if the node is used more than once
    let legacyTxt2ComboFound = false;

    for (const node of getAllNodes()) {
        const type = String(node.type ?? "");
        if (LiteGraph.registered_node_types[type]) continue;

        if (type.startsWith("Txt2Combo_")) {
            legacyTxt2ComboFound = true;
        } else if (type.startsWith("DIY_") && !missingNodes.has(type)) {
            missingNodes.set(type, {
                type,
                filename: getFilename(type),
                headers: node.outputs?.length ? node.outputs.map(o => o.name) : ["Column1"]
            });
        }
    }

    if (legacyTxt2ComboFound || missingNodes.size > 0) {
        console.log(`[DIY Nodes] Missing DIY nodes: ${[...missingNodes.keys()].join(", ") || "legacy Txt2Combo nodes"}`);
        showRecoveryDialog([...missingNodes.values()], legacyTxt2ComboFound);
    }
}

// --- DIALOG ---

// Names come from the workflow, so they are only added as text, never as HTML
function addElement(parent, tag, text = "", style = {}) {
    const element = document.createElement(tag);
    element.textContent = text;
    Object.assign(element.style, style);
    parent.appendChild(element);
    return element;
}

function addButton(parent, text, color, onClick) {
    const btn = addElement(parent, "button", text, {
        padding: "8px 12px", cursor: "pointer", backgroundColor: color,
        border: "none", color: "#fff", borderRadius: "4px", flex: "1"
    });
    btn.onclick = onClick;
    return btn;
}

let openDialog = null;

function showRecoveryDialog(missingNodes, legacyTxt2ComboFound) {
    // Never two dialogs on top of each other
    openDialog?.remove();

    const dialog = document.createElement("dialog");
    openDialog = dialog;
    Object.assign(dialog.style, {
        border: "1px solid #555", backgroundColor: "#222", color: "#ddd",
        padding: "20px", borderRadius: "8px", position: "fixed",
        top: "50%", left: "50%", transform: "translate(-50%, -50%)", margin: "0",
        zIndex: 10000, display: "flex", flexDirection: "column", gap: "10px",
        fontFamily: "Arial, sans-serif", maxWidth: "500px", maxHeight: "80vh", overflowY: "auto",
        boxShadow: "0 0 20px #000"
    });

    if (legacyTxt2ComboFound) {
        addElement(dialog, "h3", "IMGNR Txt2Combo Legacy Nodes Detected", { margin: "0", color: "#ffcc00" });
        addElement(dialog, "p", "Txt2Combo nodes are now DIY Nodes. Definitions have been moved to user/IMGNR_Utils/DIY-nodes. Please update your workflow.",
            { margin: "0", lineHeight: "1.5" });
    }

    if (missingNodes.length > 0) {
        addElement(dialog, "h3", missingNodes.length === 1 ? "Missing DIY Node" : `${missingNodes.length} Missing DIY Nodes`,
            { margin: "0", color: "#ff6666" });
        for (const nodeInfo of missingNodes) addNodeSection(dialog, nodeInfo);
    }

    const footer = addElement(dialog, "div", "", { display: "flex", marginTop: "5px" });
    addButton(footer, "Close", "#444", () => {
        dialog.remove();
        if (openDialog === dialog) openDialog = null;
    });

    document.body.appendChild(dialog);
}

async function addNodeSection(dialog, nodeInfo) {
    const section = addElement(dialog, "div", "", {
        borderTop: "1px solid #444", paddingTop: "10px", display: "flex", flexDirection: "column", gap: "8px"
    });
    const title = addElement(section, "b", nodeInfo.filename);
    const text = addElement(section, "div", "Looking for the file...", { lineHeight: "1.5", whiteSpace: "pre-line" });
    const buttons = addElement(section, "div", "", { display: "flex", gap: "10px", flexWrap: "wrap" });

    // 1. Check if the file exists locally (User Folder or Library)
    // The backend checks for variations (Spaces vs Underscores)
    let found = {};
    try {
        const resp = await api.fetchApi("/imgnr/diy/check_local_file", {
            method: "POST", body: JSON.stringify({ filename: nodeInfo.filename })
        });
        found = await resp.json();
    } catch (e) { console.error("[DIY Nodes] Local check failed", e); }

    const info = { ...nodeInfo, filename: found.filename || nodeInfo.filename };
    title.textContent = info.filename;
    const ui = { title, text, buttons };

    if (found.exists_user) {
        title.style.color = "#ffcc00";
        text.textContent = `This file exists in '${found.user_path}', but the node is not loaded.\n` +
            "Restart ComfyUI first. If this message comes back, the file may be damaged.\n" +
            "The buttons below replace the file. The old file is kept as a .bak file.";
        addButton(buttons, "Replace from Library (GitHub)", "#2a6", () => downloadFromGitHub(info, ui));
        addButton(buttons, "Replace with Placeholder", "#d84", () => performReconstruction("create", info, ui));
    } else if (found.exists_lib) {
        title.style.color = "#44ff44";
        text.textContent = "The file was found in your installed DIY-node-library. Would you like to restore it?";
        addButton(buttons, "Restore from Local Library", "#2a6", () => performReconstruction("restore_local", info, ui));
    } else {
        title.style.color = "#ff6666";
        text.textContent = "The file is not in your library. Would you like to check GitHub?";
        addButton(buttons, "Check Library (GitHub)", "#2a6", () => downloadFromGitHub(info, ui));
        addButton(buttons, "Create Placeholder", "#d84", () => performReconstruction("create", info, ui));
    }
}

// --- ACTIONS ---

/** Runs an action with the buttons switched off. The buttons always come back, also after an error. */
async function withBusyButtons(ui, busyText, action) {
    const buttons = [...ui.buttons.children];
    buttons.forEach(b => { b.disabled = true; b.style.opacity = "0.5"; });
    ui.text.textContent = busyText;
    try {
        await action();
    } catch (e) {
        ui.text.textContent = `Error: ${e.message ?? e}`;
    } finally {
        buttons.forEach(b => { b.disabled = false; b.style.opacity = "1"; });
    }
}

async function post(path, data) {
    const resp = await api.fetchApi(path, { method: "POST", body: JSON.stringify(data) });
    if (!resp.ok) throw new Error(`Server error ${resp.status}`);
    return await resp.json();
}

function downloadFromGitHub(info, ui) {
    return withBusyButtons(ui, "Checking GitHub...", async () => {
        const check = await post("/imgnr/diy/reconstruct_check", { filename: info.filename });
        if (check.error) throw new Error(check.error);
        if (!check.exists) throw new Error("File not found in the GitHub library. Nothing was changed.");

        // GitHub may have a variant of the name (e.g. Space vs Underscore)
        ui.text.textContent = "Downloading...";
        await restore("download", { ...info, filename: check.found_name || info.filename }, ui);
    });
}

function performReconstruction(action, info, ui) {
    return withBusyButtons(ui, "Working...", () => restore(action, info, ui));
}

async function restore(action, info, ui) {
    const result = await post("/imgnr/diy/reconstruct_do", {
        action, filename: info.filename, headers: info.headers
    });
    if (!result.success) throw new Error(result.message);

    let next = "Restart ComfyUI to load the node.";
    if (result.loaded) {
        next = "Open the workflow again to use the node.";
        try { await app.refreshComboInNodes(); }
        catch (e) { next = "Press R and open the workflow again to use the node."; }
    }
    ui.title.style.color = "#44ff44";
    ui.text.textContent = `${result.message}\n${next}\nValues and sections can still differ from what the maker of the workflow used.`;
    ui.buttons.replaceChildren();
}
