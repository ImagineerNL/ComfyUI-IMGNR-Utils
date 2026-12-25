// IMGNR-Utils/js/IMGNR_next_filename.js
// Shows the name that Save Now or the next autosave will use, in the Ad-Hoc Save and Compare nodes.

import { api } from "../../scripts/api.js";
import { getAllNodes } from "./IMGNR_utils.js";
import { getFieldsState, getSaveValues } from "./IMGNR_linked_values.js";

const FIELDS = ["filename_prefix", "counter", "add_counter", "filename_extras", "overwrite"];
const CHECK_INTERVAL = 400;
const COLORS = { normal: "var(--input-text)", exists: "#d9952b", error: "#d25a5a" };

let savedFiles = 0; // Raised after every save, because another node can use the same name

/** Call this after files were saved, so that all nodes check their next name again. */
export function onFilesSaved() {
    savedFiles++;
}

/** Text for the node: { label, path, note, color, isBlocked }. */
function describe(result, { isAutosave, isSaved, hasRun, fromLastRun }) {
    if (!result.success) return { label: "Can't save", path: result.message, note: "", color: COLORS.error, isBlocked: true };

    let label = isAutosave ? "Next run saves" : isSaved ? "Next" : "Will save as";
    if (result.status === "overwritten") label = "File exists, will be replaced";
    if (result.status === "saved_as") label = "File exists, will save as";

    const notes = [];
    if (result.is_pending) notes.push("values are filled in when the workflow runs");
    if (fromLastRun.length) notes.push(`${fromLastRun.join(", ")} ${hasRun ? "from last run" : "known after the first run"}`);
    return {
        label,
        path: result.last_name ? `${result.path} to ${result.last_name}` : result.path,
        note: notes.length ? `(${notes.join("; ")})` : "",
        color: result.status === "new" ? COLORS.normal : COLORS.exists,
        isBlocked: false
    };
}

async function getNextFilename(node) {
    const image = node.persistedImageData;
    const isAutosave = !!node.widgets.find(w => w.name === "autosave")?.value;
    const { values, fromLastRun } = await getSaveValues(node, FIELDS, image ?? {}, isAutosave);
    const post = async (extra) => {
        const response = await api.fetchApi("/imgnr/next_filename", {
            method: "POST",
            body: JSON.stringify({
                ...values, autosave: isAutosave, batch_size: image?.batchSize ?? 1,
                width: image?.width ?? 0, height: image?.height ?? 0, ...extra
            })
        });
        if (!response.ok) throw new Error(`Server error ${response.status}`);
        return await response.json();
    };
    let result = await post(image?.token ? { token: image.token } : {});
    if (result.expired) result = await post({ token: image.token, prompt: image.meta?.prompt ?? null });
    return describe(result, { isAutosave, isSaved: !!image?.savedFilename, hasRun: !!image?.params, fromLastRun });
}

async function update(node, display) {
    const request = display.request = (display.request ?? 0) + 1;
    let next;
    try {
        next = await getNextFilename(node);
    } catch (e) {
        // For example a DIY file with an error. Save Now gives the same message.
        next = { label: "Can't read the filename", path: e.message || String(e), note: "", color: COLORS.error, isBlocked: false };
    }
    if (request === display.request) display.show(next); // Otherwise a newer request is on its way
}

/** Everything that can change the name, without asking the server. */
function getState(node) {
    const image = node.persistedImageData;
    const fields = getFieldsState(node, [...FIELDS, "autosave"]);
    const minute = fields.includes("%date:") || /%(year|month|day|hour|minute|second)%/.test(fields) ? Math.floor(Date.now() / 60000) : 0;
    return JSON.stringify([fields, image?.token, image?.savedFilename, image?.width, image?.batchSize, savedFiles, minute]);
}

/**
 * Checks the save nodes for changes, also in linked nodes. Those give no signal to our node when they change.
 * Waits until nothing has changed between two checks, so that the server is not asked for every key press.
 */
export function checkFilenames() {
    if (document.hidden) return;
    for (const node of getAllNodes()) {
        const display = node.imgnrFilenameDisplay;
        if (!display) continue;
        const state = getState(node);
        if (state === display.shownState) {
            display.lastState = state;
        } else if (state !== display.lastState) {
            display.lastState = state;
        } else {
            display.shownState = state;
            update(node, display);
        }
    }
}

export function startFilenameChecks() {
    setInterval(checkFilenames, CHECK_INTERVAL);
}

/** Creates the lines for the node. onChange is called with the text after each change. */
export function createFilenameDisplay(onChange) {
    const element = document.createElement("div");
    Object.assign(element.style, {
        width: "100%", textAlign: "center", fontSize: "var(--comfy-textarea-font-size)", fontFamily: "Inter, Arial, sans-serif",
        color: "var(--input-text)", lineHeight: "1.3", minHeight: "39px"
    });
    const show = (next) => {
        element.replaceChildren();
        element.title = [next.path, next.note].filter(Boolean).join("\n");
        for (const [text, style] of [[next.label, { color: next.color, fontWeight: "bold" }], [next.path, {}], [next.note, { opacity: "0.8" }]]) {
            if (!text) continue;
            const line = document.createElement("div");
            line.textContent = text;
            Object.assign(line.style, { overflowWrap: "anywhere", display: "-webkit-box", webkitBoxOrient: "vertical", webkitLineClamp: "2", overflow: "hidden" }, style);
            element.appendChild(line);
        }
        onChange(next);
    };
    return { element, show };
}
