// IMGNR-Utils/js/IMGNR_replace_node.js
// Replaces a node with another type, for the Node Matcher. The old node stays in the workflow, muted,
// so that its values can be checked and copied over.

import { app } from "../../scripts/app.js";
import { connectFromSource, connectToTarget, getInputLink, getOutputLinks } from "./IMGNR_utils.js";

const TITLE_SUFFIX = " (replaced)";
const MUTED = 2;
const isWidgetInput = (slot) => !!slot.widget;
const sameName = (a, b) => String(a.name).toLowerCase() === String(b.name).toLowerCase();
const isMissing = (node) => !LiteGraph.registered_node_types[node.type];

/**
 * Finds the slot of the new node for each linked slot of the old one. Returns a Map: old index -> new index.
 * First by name. Then by type, but only if one slot of that type is left on both sides.
 */
export function matchSlots(oldSlots, linkedIndexes, newSlots, canConnect) {
    const matches = new Map();
    const free = new Set(newSlots.map((_, j) => j));
    for (const i of linkedIndexes) {
        const target = [...free].find(j => sameName(oldSlots[i], newSlots[j]) && canConnect(oldSlots[i], newSlots[j]));
        if (target === undefined) continue;
        matches.set(i, target);
        free.delete(target);
    }
    const left = linkedIndexes.filter(i => !matches.has(i));
    for (const i of left) {
        // Not to fields: a number that is left over could be anything
        const targets = [...free].filter(j => !isWidgetInput(newSlots[j]) && newSlots[j].type === oldSlots[i].type);
        const rivals = left.filter(k => oldSlots[k].type === oldSlots[i].type);
        if (targets.length === 1 && rivals.length === 1) matches.set(i, targets[0]);
    }
    return matches;
}

function isValidValue(widget, value) {
    if (typeof value !== typeof widget.value) return false;
    const { values, min, max } = widget.options ?? {};
    if (widget.type === "combo") {
        const list = typeof values === "function" ? values(widget) : values;
        return !list || (Array.isArray(list) ? list.includes(value) : value in list);
    }
    if (typeof value === "number") return Number.isFinite(value) && value >= (min ?? -Infinity) && value <= (max ?? Infinity);
    return true;
}

const hasValue = (widget) => widget.type !== "button" && widget.serialize !== false && widget.value !== undefined && typeof widget.value !== "object";

/** Copies the values with the same name. Returns { copied, notCopied } with names. */
function copyValues(oldNode, newNode) {
    const report = { copied: [], notCopied: [] };
    const isLinkedField = (name) => (oldNode.inputs ?? []).some((input, i) => input.name === name && getInputLink(oldNode, i));

    for (const widget of (oldNode.widgets ?? []).filter(hasValue)) {
        // The fields of a missing node have no real names
        const target = isMissing(oldNode) ? null : newNode.widgets?.find(w => w.name === widget.name && hasValue(w));
        if (isLinkedField(widget.name)) continue; // The value is not used
        if (target && isValidValue(target, widget.value)) {
            target.value = widget.value;
            target.callback?.(target.value, app.canvas, newNode);
            report.copied.push(widget.name);
        } else {
            report.notCopied.push(isMissing(oldNode) ? String(widget.value) : `${widget.label || widget.name}: ${widget.value}`);
        }
    }
    return report;
}

/** A free place next to the old node: right, below, left or above. Below if none of them is free. */
function getFreePosition(oldNode, newNode) {
    const GAP = 40;
    const TITLE = LiteGraph.NODE_TITLE_HEIGHT || 30;
    const [x, y] = oldNode.pos;
    const [width, height] = oldNode.size;
    const [newWidth, newHeight] = newNode.size;
    const below = [x, y + height + TITLE + GAP];
    const places = [[x + width + GAP, y], below, [x - newWidth - GAP, y], [x, y - newHeight - TITLE - GAP]];
    const nodes = oldNode.graph.nodes ?? oldNode.graph._nodes;
    const isFree = ([left, top]) => nodes.every(n => n === newNode ||
        left >= n.pos[0] + n.size[0] || left + newWidth <= n.pos[0] ||
        top - TITLE >= n.pos[1] + n.size[1] || top + newHeight <= n.pos[1] - TITLE);
    return places.find(isFree) ?? below;
}

/** ComfyUI saves a missing node as it was loaded, so changes must also be made in that copy. */
function updateSavedCopy(node) {
    const saved = node.last_serialization;
    if (!saved || !isMissing(node)) return;
    node.last_serialization = {
        ...saved,
        title: node.title,
        outputs: saved.outputs?.map((output, i) => ({ ...output, links: getOutputLinks(node, i).map(link => link.id) }))
    };
}

/** Returns a report of what was moved and what was not, or null if the new node could not be made. */
export function replaceNode(oldNode, newType) {
    const graph = oldNode.graph;
    const newNode = LiteGraph.createNode(newType);
    if (!newNode) return null;

    // Everything between these two is one step for Ctrl+Z
    app.canvas.emitBeforeChange?.();
    try {
        newNode.pos = getFreePosition(oldNode, newNode);
        graph.add(newNode);
        const report = { title: newNode.title || newType, isMissing: isMissing(oldNode), inputs: [], outputs: [], notConnected: [] };

        // Values first: some nodes change their inputs when a value changes
        Object.assign(report, copyValues(oldNode, newNode));

        // Inputs: the old node keeps its links too
        const oldInputs = oldNode.inputs ?? [];
        const newInputs = newNode.inputs ?? [];
        const linkedInputs = oldInputs.map((_, i) => i).filter(i => getInputLink(oldNode, i));
        const inputMatches = matchSlots(oldInputs, linkedInputs, newInputs, (a, b) => LiteGraph.isValidConnection(a.type, b.type));
        for (const i of linkedInputs) {
            const target = inputMatches.get(i);
            if (target !== undefined) connectFromSource(getInputLink(oldNode, i), newNode, target);
            const isConnected = target !== undefined && getInputLink(newNode, target);
            if (isConnected) report.inputs.push(oldInputs[i].name);
            else report.notConnected.push(`Input ${oldInputs[i].name}`);
        }

        // Outputs: an input can have one link, so the link of the old node is replaced
        const oldOutputs = oldNode.outputs ?? [];
        const newOutputs = newNode.outputs ?? [];
        const linkedOutputs = oldOutputs.map((_, i) => i).filter(i => getOutputLinks(oldNode, i).length);
        const outputMatches = matchSlots(oldOutputs, linkedOutputs, newOutputs, (a, b) => LiteGraph.isValidConnection(b.type, a.type));
        for (const i of linkedOutputs) {
            const target = outputMatches.get(i);
            if (target !== undefined) {
                for (const link of getOutputLinks(oldNode, i)) connectToTarget(link, newNode, target);
            }
            if (getOutputLinks(oldNode, i).length) report.notConnected.push(`Output ${oldOutputs[i].name}`);
            else report.outputs.push(oldOutputs[i].name);
        }

        oldNode.mode = MUTED;
        if (!String(oldNode.title).endsWith(TITLE_SUFFIX)) oldNode.title = `${oldNode.title || oldNode.type}${TITLE_SUFFIX}`;
        updateSavedCopy(oldNode);
        return report;
    } finally {
        app.canvas.emitAfterChange?.();
        app.canvas.setDirty(true, true);
    }
}

// --- RESULT LIST ---

let closeOpenReport = null;

/** Shows the report near the mouse, until the user clicks outside of it. */
export function showReport(report, event) {
    closeOpenReport?.();

    const box = document.createElement("div");
    Object.assign(box.style, {
        position: "fixed", zIndex: "10000", width: "340px", maxWidth: "calc(100vw - 20px)", maxHeight: "70vh", overflowY: "auto",
        boxSizing: "border-box", padding: "12px", borderRadius: "6px", fontSize: "13px", lineHeight: "1.4", fontFamily: "Inter, Arial, sans-serif",
        background: "var(--comfy-menu-bg, #353535)", color: "var(--input-text, #ddd)", border: "1px solid var(--border-color, #4e4e4e)",
        boxShadow: "0 8px 24px rgba(0,0,0,.5)", userSelect: "text"
    });
    // Names and values come from the workflow, so they are only added as text
    const add = (text, style = {}) => {
        const element = document.createElement("div");
        element.textContent = text;
        Object.assign(element.style, { overflowWrap: "anywhere" }, style);
        box.appendChild(element);
    };
    const addSection = (heading, lines, color) => {
        if (!lines.length) return;
        add(heading, { fontWeight: "bold", marginTop: "8px", color });
        for (const line of lines) add(line.length > 200 ? `${line.slice(0, 200)}...` : line);
    };
    const TODO_COLOR = "#d9952b";

    add(`Replaced with ${report.title}`, { fontWeight: "bold", fontSize: "14px" });
    addSection("Moved", [
        report.inputs.length && `Inputs: ${report.inputs.join(", ")}`,
        report.outputs.length && `Outputs: ${report.outputs.join(", ")}`,
        report.copied.length && `Values: ${report.copied.join(", ")}`
    ].filter(Boolean), "");
    addSection("Connect by hand", report.notConnected, TODO_COLOR);
    addSection("Copy by hand", report.notCopied, TODO_COLOR);
    if (report.isMissing && report.notCopied.length) add("A missing node has no names for its values.", { opacity: "0.8" });
    add("The old node is still there, muted. Ctrl+Z restores everything.", { opacity: "0.8", marginTop: "8px" });

    document.body.appendChild(box);
    const left = Math.min(event?.clientX ?? 100, window.innerWidth - box.offsetWidth - 10);
    const top = Math.min(event?.clientY ?? 100, window.innerHeight - box.offsetHeight - 10);
    box.style.left = `${Math.max(10, left)}px`;
    box.style.top = `${Math.max(10, top)}px`;

    const onPointerDown = (e) => { if (!box.contains(e.target)) close(); };
    const close = () => {
        document.removeEventListener("pointerdown", onPointerDown, true);
        box.remove();
        if (closeOpenReport === close) closeOpenReport = null;
    };
    closeOpenReport = close;
    document.addEventListener("pointerdown", onPointerDown, true);
}
