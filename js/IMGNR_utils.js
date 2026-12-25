// IMGNR-Utils/js/IMGNR_utils.js
// Helpers shared by the other files. Adds no features by itself.

import { app } from "../../scripts/app.js";

/** The main workflow, also when a subgraph is open. */
export function getRootGraph() {
    return app.rootGraph ?? app.graph?.rootGraph ?? app.graph;
}

/** The ID of the open workflow. ComfyUI makes a new one for Save As and Duplicate. */
export function getWorkflowId() {
    return getRootGraph()?.id ?? "";
}

/** All nodes of the open workflow, including those inside subgraphs. */
export function getAllNodes() {
    const root = getRootGraph();
    if (!root) return [];
    const graphs = [root, ...(root.subgraphs?.values?.() ?? [])];
    return graphs.flatMap(graph => graph.nodes ?? graph._nodes ?? []);
}

// --- WORKFLOW LOADED ---

const loadListeners = [];
const openedWorkflows = new Set();

/**
 * Calls the listener when a workflow is opened, but not after undo or redo (they also reload the workflow),
 * and not when switching back to a workflow that was already open.
 */
export function onWorkflowOpened(listener) {
    loadListeners.push(listener);
    if (loadListeners.length > 1) return;

    const originalLoadGraphData = app.loadGraphData;
    app.loadGraphData = async function (graphData, clean, restoreView, workflow) {
        const result = await originalLoadGraphData.apply(this, arguments);

        // Undo and redo are the only ones that pass 'false'
        if (clean === false) return result;

        // An existing tab passes its workflow object. A file that is opened passes a name or nothing.
        const isTab = typeof workflow === "object" && workflow !== null;
        const id = getWorkflowId();
        const wasOpen = isTab && openedWorkflows.has(id);
        openedWorkflows.add(id);
        if (wasOpen) return result;

        for (const callback of loadListeners) {
            try { callback(); }
            catch (e) { console.error("[IMGNR Utils]", e); }
        }
        return result;
    };
}

// --- LINKS ---

/** The link of an input, or null. Works on old and new versions of ComfyUI. */
export function getInputLink(node, index) {
    if (node.getInputLink) return node.getInputLink(index) ?? null;
    const id = node.inputs?.[index]?.link;
    return id == null ? null : node.graph?.links?.[id] ?? null;
}

/** All links of an output. */
export function getOutputLinks(node, index) {
    const graph = node.graph;
    return (node.outputs?.[index]?.links ?? [])
        .map(id => graph.getLink?.(id) ?? graph.links[id])
        .filter(Boolean);
}

/** Connects an input to the same source as an existing link, also if that source is the input of the subgraph. */
export function connectFromSource(link, node, inputIndex) {
    const graph = node.graph;
    const origin = graph.getNodeById(link.origin_id);
    if (origin) origin.connect(link.origin_slot, node, inputIndex);
    else if (graph.inputNode?.id === link.origin_id) graph.inputs?.[link.origin_slot]?.connect(node.inputs[inputIndex], node);
}

/** Connects an output to the same target as an existing link, also if that target is the output of the subgraph. */
export function connectToTarget(link, node, outputIndex) {
    const graph = node.graph;
    const target = graph.getNodeById(link.target_id);
    if (target) node.connect(outputIndex, target, link.target_slot);
    else if (graph.outputNode?.id === link.target_id) graph.outputs?.[link.target_slot]?.connect(node.outputs[outputIndex], node);
}

// --- NODE IDS ---

/** The IDs that the server uses for a node. Inside a subgraph: '5:3', one for each time the subgraph is used. */
export function getExecutionIds(node) {
    if (!node.graph || node.graph === getRootGraph()) return [String(node.id)];
    return getAllNodes()
        .filter(parent => parent.subgraph === node.graph)
        .flatMap(parent => getExecutionIds(parent).map(id => `${id}:${node.id}`));
}

/** The server adds the workflow ID to its results, because a node with the same ID can exist in the open workflow. */
export function isFromOtherWorkflow(workflowId) {
    return !!workflowId && workflowId !== getWorkflowId();
}
