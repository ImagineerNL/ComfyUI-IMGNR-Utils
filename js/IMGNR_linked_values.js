// IMGNR-Utils/js/IMGNR_linked_values.js
// Finds the current value of a field, also if it is linked from another node. Used by Save Now and for the next filename.

import { api } from "../../scripts/api.js";
import { getInputLink } from "./IMGNR_utils.js";

const UNKNOWN = { known: false, value: undefined };
const known = (value) => ({ known: true, value });

const getWidget = (node, name) => node.widgets?.find(w => w.name === name);

// Nodes that only pass on one of their own fields: { node type: name of the field }
// Don't add nodes that change the value. For all other nodes, the value of the last run is used.
const VALUE_NODES = {
    PrimitiveString: "value",
    PrimitiveStringMultiline: "value",
    PrimitiveInt: "value",
    PrimitiveFloat: "value",
    PrimitiveBoolean: "value"
};
const SAVE_NODES = ["PreviewImageAdHocSaveNode", "PreviewImageCompareNode"];
const FILENAME_NODE = "IMGNR_FilenameFromNode";

/**
 * Current value of a field. Returns { known, value }.
 * run: { prompt, idPrefix, diyResults, isNextRun } of the run that made the shown image.
 */
async function getFieldValue(node, name, run) {
    const index = node.inputs?.findIndex(input => input.name === name) ?? -1;
    const link = index === -1 ? null : getInputLink(node, index);
    if (link) return getOutputValue(node.graph?.getNodeById(link.origin_id), link.origin_slot, run);

    const widget = getWidget(node, name);
    return widget ? known(widget.value) : UNKNOWN;
}

async function getOutputValue(node, slot, run) {
    // No node: the link comes from outside the subgraph. Mode 2 is muted, 4 is bypassed.
    if (!node || node.mode === 2 || node.mode === 4) return UNKNOWN;
    const type = node.type ?? "";

    if (type.startsWith("DIY_")) return getDIYValue(node, slot, run);
    if (type === FILENAME_NODE && slot === 1) return getFilenameValue(node, run);
    if (type === "PrimitiveNode") return node.widgets?.length ? known(node.widgets[0].value) : UNKNOWN;
    if (type in VALUE_NODES) return getFieldValue(node, VALUE_NODES[type], run);
    if (type === "Reroute") {
        const link = getInputLink(node, 0);
        return link ? getOutputValue(node.graph?.getNodeById(link.origin_id), link.origin_slot, run) : UNKNOWN;
    }
    if (SAVE_NODES.includes(type) && node.outputs?.[slot]?.name === "filename_prefix") {
        return getFieldValue(node, "filename_prefix", run);
    }
    return UNKNOWN;
}

/** The file that was loaded for the shown image, with the current switches. Before a run it is not known. */
async function getFilenameValue(node, run) {
    const nodeId = `${run.idPrefix}${node.id}`;
    if (run.isNextRun || !run.prompt?.[nodeId]) return UNKNOWN;
    const switches = {};
    for (const name of ["include_path", "include_extension"]) {
        const current = await getFieldValue(node, name, run);
        if (!current.known) return UNKNOWN;
        switches[name] = current.value;
    }
    const response = await api.fetchApi("/imgnr/filename_from_node", {
        method: "POST",
        body: JSON.stringify({ prompt: run.prompt, node_id: nodeId, ...switches })
    });
    if (!response.ok) return UNKNOWN;
    const result = await response.json();
    return result.success ? known(result.text) : UNKNOWN;
}

/** The server calculates the outputs of a DIY node, with the same code as in a normal run. */
async function getDIYValue(node, slot, run) {
    if (!run.diyResults.has(node)) run.diyResults.set(node, resolveDIYNode(node, run));
    const outputs = await run.diyResults.get(node);
    return outputs && slot < outputs.length ? known(outputs[slot]) : UNKNOWN;
}

async function resolveDIYNode(node, run) {
    // The fields that set 'next' or 'random' belong to a dropdown and are not fields of the node itself
    const helpers = new Set((node.widgets ?? []).flatMap(w => w.linkedWidgets ?? []));
    const values = {};
    for (const widget of node.widgets ?? []) {
        if (helpers.has(widget)) continue;

        let result = await getFieldValue(node, widget.name, run);
        const control = widget.linkedWidgets?.[0];
        if (control && !run.isNextRun && control.value !== "fixed" && !isLinked(node, widget.name)) {
            // ComfyUI has already picked the item for the next run, so use the one that made the shown image
            const usedValue = run.prompt?.[`${run.idPrefix}${node.id}`]?.inputs?.[widget.name];
            result = usedValue === undefined ? UNKNOWN : known(usedValue);
        }
        if (!result.known) return null;
        values[widget.name] = result.value;
    }

    const response = await api.fetchApi("/imgnr/diy/resolve", {
        method: "POST",
        body: JSON.stringify({ class_name: node.type, values })
    });
    if (!response.ok) throw new Error(`Could not read '${node.title || node.type}' (server error ${response.status})`);
    const result = await response.json();
    if (!result.success) throw new Error(`Could not read '${node.title || node.type}': ${result.message}`);
    return result.outputs;
}

export function isLinked(node, name) {
    const index = node.inputs?.findIndex(input => input.name === name) ?? -1;
    return index !== -1 && !!getInputLink(node, index);
}

/**
 * The values to save the shown image with: { values, fromLastRun }.
 * fromLastRun has the names of linked fields for which no current value could be found.
 * Throws an error if a linked DIY node gives one, so that nothing is saved under an old name.
 * isNextRun: the values for the next run instead of the shown image.
 */
export async function getSaveValues(node, names, image, isNextRun = false) {
    const run = {
        isNextRun,
        prompt: image.meta?.prompt,
        idPrefix: String(image.nodeId ?? "").replace(/[^:]*$/, ""), // '5:3' -> '5:'
        diyResults: new Map()
    };
    const values = {};
    const fromLastRun = [];
    for (const name of names) {
        const current = await getFieldValue(node, name, run);
        if (current.known) {
            values[name] = current.value;
        } else {
            values[name] = image.params?.[name] ?? getWidget(node, name)?.value;
            fromLastRun.push(name);
        }
    }
    return { values, fromLastRun };
}

/** Text that changes if one of the fields changes, also if a node that it is linked from changes. */
export function getFieldsState(node, names) {
    const seen = new Set();
    const readNode = (current) => {
        if (!current) return null;
        if (seen.has(current)) return current.id;
        seen.add(current);
        const type = current.type ?? "";
        const isReadable = type.startsWith("DIY_") || type === "PrimitiveNode" || type === "Reroute" || type === FILENAME_NODE ||
            type in VALUE_NODES || SAVE_NODES.includes(type);
        if (!isReadable) return current.id; // Save Now uses the value of the last run
        // A save node only passes on its prefix
        const fields = SAVE_NODES.includes(type) ? ["filename_prefix"] : (current.widgets ?? []).map(w => w.name);
        const linked = (current.inputs ?? []).map(input => input.name).filter(name => type === "Reroute" && !fields.includes(name));
        return [current.id, current.mode, [...fields, ...linked].map(name => readField(current, name)),
            (current.widgets ?? []).map(w => w.linkedWidgets?.[0]?.value)];
    };
    const readField = (current, name) => {
        const index = current.inputs?.findIndex(input => input.name === name) ?? -1;
        const link = index === -1 ? null : getInputLink(current, index);
        if (link) return [link.origin_id, link.origin_slot, readNode(current.graph?.getNodeById(link.origin_id))];
        return getWidget(current, name)?.value;
    };
    return JSON.stringify(names.map(name => readField(node, name)));
}
