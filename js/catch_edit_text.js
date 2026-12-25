// IMGNR-Utils/js/catch_edit_text.js
// Version: Status Color + Toggle 
// Support Soft + Hard Mute
// Fix: Disabled native tooltip popup on text widget
// NEW: Bypass/Mute visual handling (Opacity toggle and invisible Glass Pane to block clicks)
// FIXED: Zooming (Scroll) passthrough to LiteGraph canvas over text widgets

import { app } from "../../../scripts/app.js";
import { getAllNodes, getInputLink, isFromOtherWorkflow } from "./IMGNR_utils.js";

const NODE_NAME = "CatchEditTextNode";
const BLOCK = "use_edit_block_inputnode";
const MODE_ACTIVE = 0;
const MODE_MUTED = 2; // LiteGraph.NEVER

const getAction = (node) => node.widgets?.find(w => w.name === "action");
const getTextInputIndex = (node) => node.inputs?.findIndex(i => i.name === "input_text") ?? -1;

function getConnectedNode(node) {
    const index = getTextInputIndex(node);
    const link = index === -1 ? null : getInputLink(node, index);
    return link ? node.graph?.getNodeById(link.origin_id) ?? null : null;
}

function updateTitleColor(node) {
    const mode = getAction(node)?.value ?? "use_input";
    const useColor = node.widgets?.find(w => w.name === "use_status_color")?.value ?? true;

    if (!useColor) node.color = undefined; // Default theme color
    else if (mode === "use_input") node.color = "#2d4a2d"; // Forest Green
    else if (mode === BLOCK) node.color = "#5e2424"; // Muted Red
    else node.color = "#5e5e24"; // Muted Gold/Olive

    node.setDirtyCanvas(true, true);
}

/**
 * 'Block' mutes the connected node. Its own mode is remembered in the workflow and restored afterwards.
 * Only call this after a change by the user, never while loading.
 */
function updateBlockedNode(node, previousAction) {
    const isBlocking = getAction(node)?.value === BLOCK;
    const connected = getConnectedNode(node);
    let remembered = node.properties.imgnr_blocked_node;
    if (remembered && String(remembered.owner) !== String(node.id)) {
        // This node is a copy. The remembered node belongs to the original.
        delete node.properties.imgnr_blocked_node;
        remembered = undefined;
    }

    if (remembered && (!isBlocking || String(connected?.id) !== String(remembered.id))) {
        const blocked = node.graph?.getNodeById(remembered.id);
        if (blocked?.mode === MODE_MUTED) blocked.mode = remembered.mode;
        delete node.properties.imgnr_blocked_node;
    } else if (!remembered && !isBlocking && previousAction === BLOCK && connected?.mode === MODE_MUTED) {
        // Older workflows did not remember the mode
        connected.mode = MODE_ACTIVE;
    }

    if (isBlocking && connected && !node.properties.imgnr_blocked_node) {
        node.properties.imgnr_blocked_node = { owner: node.id, id: connected.id, mode: connected.mode };
        connected.mode = MODE_MUTED;
    }
}

/** Only nodes from older workflows that use 'block' still show it. */
function updateActionList(node) {
    const action = getAction(node);
    if (!action?.options || !Array.isArray(action.options.values)) return;
    action.options.values = action.options.values.filter(v => v !== BLOCK);
    if (node.imgnrShowBlock) action.options.values.push(BLOCK);
}

app.registerExtension({
    name: "Comfy.CatchEditTextNode.JS", 

    // Pressing R gives all dropdowns their full list again
    refreshComboInNodes() {
        for (const node of getAllNodes()) {
            if (node.type === NODE_NAME) updateActionList(node);
        }
    },

    async beforeRegisterNodeDef(nodeType, nodeData, app) {
        if (nodeData.name === NODE_NAME) {

            const onNodeCreated = nodeType.prototype.onNodeCreated;
            nodeType.prototype.onNodeCreated = function () {
                const r = onNodeCreated ? onNodeCreated.apply(this, arguments) : undefined;
                
                const node = this;
                const actionWidget = getAction(node);
                const colorToggleWidget = node.widgets.find(w => w.name === "use_status_color");

                // ---  DISABLE NATIVE BROWSER TOOLTIP ---
                // Prevents the full text content from popping up when hovering
                const textWidget = node.widgets.find(w => w.name === "editable_text_widget");
                if (textWidget && textWidget.inputEl) {
                    textWidget.inputEl.title = "";
                    Object.defineProperty(textWidget.inputEl, "title", {
                        get() { return ""; },
                        set(_) { }
                    });
                }
                // -------------------------------------------

                updateActionList(node);

                // --- WIDGET CALLBACKS ---
                
                // 1. Action Dropdown Callback
                if (actionWidget) {
                    const originalCallback = actionWidget.callback;
                    actionWidget.callback = function (value) {
                        const previousAction = node.imgnrAction;
                        node.imgnrAction = actionWidget.value;
                        updateBlockedNode(node, previousAction);
                        updateTitleColor(node);
                        if (originalCallback) {
                            return originalCallback.apply(this, arguments);
                        }
                    };
                }

                // 2. Color Toggle Callback
                if (colorToggleWidget) {
                    const originalCallback = colorToggleWidget.callback;
                    colorToggleWidget.callback = function (value) {
                        updateTitleColor(node);
                        if (originalCallback) {
                            return originalCallback.apply(this, arguments);
                        }
                    };
                }
                    
                // Trigger once on startup. Only the color: the connected node keeps the mode it was saved with.
                setTimeout(() => updateTitleColor(node), 100);

                // --- NEW: Scroll Passthrough & Glass Pane Setup ---
                requestAnimationFrame(() => {
                    if (node.widgets) {
                        for (let w of node.widgets) {
                            if (w.inputEl && !w.glassPane) {
                                // 1. Scroll Passthrough for Active State
                                w.inputEl.addEventListener("wheel", (e) => {
                                    e.preventDefault();
                                    e.stopPropagation();
                                    app.canvas.canvas.dispatchEvent(new WheelEvent(e.type, e));
                                });

                                // 2. Glass Pane for Muted/Bypassed State
                                const glassPane = document.createElement("div");
                                Object.assign(glassPane.style, {
                                    position: "absolute", top: "0", left: "0", width: "100%", height: "100%",
                                    zIndex: "9999", display: "none"
                                });
                                
                                glassPane.addEventListener("wheel", (e) => {
                                    e.preventDefault();
                                    e.stopPropagation();
                                    app.canvas.canvas.dispatchEvent(new WheelEvent(e.type, e));
                                });

                                if (w.inputEl.parentElement) {
                                    w.inputEl.parentElement.appendChild(glassPane);
                                    w.glassPane = glassPane;
                                }
                            }
                        }
                    }
                });

                return r;
            };

            // --- LOADING ---
            // ComfyUI also reports all connections while loading. Those must not change any modes.
            const configure = nodeType.prototype.configure;
            nodeType.prototype.configure = function (info) {
                this.imgnrIsLoading = true;
                try {
                    return configure.apply(this, arguments);
                } finally {
                    this.imgnrIsLoading = false;
                    this.imgnrAction = getAction(this)?.value;
                    this.imgnrShowBlock = this.imgnrAction === BLOCK;
                    updateActionList(this);
                }
            };

            // --- AUTO-SWITCH ON CONNECT ---
            const onConnectionsChange = nodeType.prototype.onConnectionsChange;
            nodeType.prototype.onConnectionsChange = function (type, index, connected, link_info, ioSlot) {
                if (onConnectionsChange) onConnectionsChange.apply(this, arguments);
                if (this.imgnrIsLoading || type !== 1 || index !== getTextInputIndex(this)) return;

                const actionWidget = getAction(this);
                if (connected && actionWidget && actionWidget.value !== "use_input") {
                    // A new connection switches to "use_input"
                    actionWidget.value = "use_input";
                    if (actionWidget.callback) actionWidget.callback("use_input");
                } else {
                    // Release a blocked node when its link is removed
                    updateBlockedNode(this, this.imgnrAction);
                }
            };

            // --- UPDATE TEXT ON EXECUTE ---
            const onExecuted = nodeType.prototype.onExecuted;
            nodeType.prototype.onExecuted = function (message) {
                onExecuted?.apply(this, arguments);
                if (isFromOtherWorkflow(message?.workflow_id?.[0])) return;
                if (message?.text && Array.isArray(message.text) && message.text.length > 0) {
                    const newText = message.text[0];
                    const targetWidget = this.widgets.find(w => w.name === "editable_text_widget");
                    if (targetWidget && targetWidget.value !== newText) {
                        targetWidget.value = newText;
                    }
                }
            };

            // --- NEW: HANDLE BYPASS/MUTE STATE VISUALS ---
            const onDrawBackground = nodeType.prototype.onDrawBackground;
            nodeType.prototype.onDrawBackground = function (ctx) {
                if (onDrawBackground) onDrawBackground.apply(this, arguments);

                if (this.lastMode !== this.mode) {
                    this.lastMode = this.mode;
                    // LiteGraph.NEVER = 2 (Mute), LiteGraph.BYPASS = 4 (Bypass)
                    const isInactive = (this.mode === 2 || this.mode === 4);
                    
                    if (this.widgets) {
                        for (let w of this.widgets) {
                            if (w.inputEl) {
                                w.inputEl.style.opacity = isInactive ? "0.5" : "1";
                            }
                            if (w.glassPane) {
                                w.glassPane.style.display = isInactive ? "block" : "none";
                            }
                        }
                    }
                }
            };
        } 
    }, 
});