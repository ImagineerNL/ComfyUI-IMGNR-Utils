// IMGNR-Utils/DIY Nodes
// Due to heavy inspiration of code in the String Outputlist node by https://github.com/geroldmeisinger/ComfyUI-outputlists-combiner,
// the DIY Nodes (formerly Txt2Combo Node) and code is licensed under the GPL-3.0 license 
// Extended to support Lookup Tables, Reverse Inspection, Direct Save Button, and Validation

import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";
import { isFromOtherWorkflow } from "./IMGNR_utils.js";

// --- MAIN EXTENSION ---

// Helper: Recursively search for a list of strings in the definition object
function findValuesList(obj) {
    if (!obj) return null;
    if (Array.isArray(obj)) {
        if (obj.length > 0 && typeof obj[0] === "string" && obj[0] !== "COMBO") return obj;
        for (let item of obj) {
            let found = findValuesList(item);
            if (found) return found;
        }
    }
    if (typeof obj === "object") {
        if (obj.values && Array.isArray(obj.values)) return obj.values;
        if (obj.options && Array.isArray(obj.options)) return obj.options;
        for (let key in obj) {
            if (typeof obj[key] === "object") {
                let found = findValuesList(obj[key]);
                if (found) return found;
            }
        }
    }
    return null;
}

app.registerExtension({
    name: "IMGNR.DIYNodeWriter",

    // 1. Populate Mode / Execution Status (Backend -> Frontend)
    async beforeRegisterNodeDef(nodeType, nodeData, app) {
        if (nodeData.name === "DIYNodeWriter") {
            const onExecuted = nodeType.prototype.onExecuted;
            nodeType.prototype.onExecuted = function (message) {
                onExecuted?.apply(this, arguments);
                
                if (isFromOtherWorkflow(message?.workflow_id?.[0])) return;

                // Handle Content Update (Populate Mode)
                if (message?.text && Array.isArray(message.text) && message.text.length > 0) {
                    const targetWidget = this.widgets.find(w => w.name === "content");
                    if (targetWidget && targetWidget.value !== message.text[0]) {
                        targetWidget.value = message.text[0];
                        this.onResize?.(this.size); 
                    }
                }

                // Handle Status Update (the node never writes files when the workflow runs)
                const status = message?.status?.[0];
                if (status) {
                    // The status label is inside the 'writeButton' DOM widget, first child of the container
                    const writeWidget = this.widgets?.find(w => w.name === "writeButton");
                    const statusLabel = writeWidget?.element?.children?.[0];
                    if (statusLabel) {
                        statusLabel.textContent = status.text || "";
                        statusLabel.style.color = status.color || "var(--input-text)";
                        statusLabel.title = status.title || "";
                    }
                }
            };
        }
    },

    // 2. JS Logic (Inspect + Save Button)
    async nodeCreated(node) {
        // DIY dropdowns with 'control=true': start on "fixed" instead of ComfyUI's "randomize".
        // Loading a workflow sets the saved value after this.
        if (node.comfyClass?.startsWith("DIY_")) {
            for (const widget of node.widgets || []) {
                const control = widget.linkedWidgets?.[0];
                if (control?.name?.endsWith("control_after_generate")) control.value = "fixed";
            }
        }

        if (node.comfyClass === "DIYNodeWriter") {
            
            // --- A. INSPECT LOGIC ---
            const inspectSlot = node.outputs.findIndex(o => o.name === "inspect");
            if (inspectSlot !== -1) {
                node.onConnectionsChange = async function (type, index, isConnected, linkInfo, self) {
                    if (index !== inspectSlot || !isConnected || !linkInfo) return;

                    // node.graph is the subgraph if the node is inside one
                    const graph = node.graph || app.graph;
                    const targetNode = graph.getNodeById(linkInfo.target_id);
                    if (!targetNode) return;

                    graph.removeLink(linkInfo.id);

                    const targetType = targetNode.type || targetNode.comfyClass || "";
                    console.log(`[DIY Nodes] Inspecting Node Type: ${targetType}`);

                    // Reverse Load
                    if (targetType.startsWith("DIY_")) {
                        try {
                            const response = await api.fetchApi(`/imgnr/diy/get_node_data?class_name=${encodeURIComponent(targetType)}`);
                            if (response.ok) {
                                const data = await response.json();
                                const filenameWidget = node.widgets.find(w => w.name === "filename");
                                const contentWidget = node.widgets.find(w => w.name === "content");
                                if (filenameWidget) filenameWidget.value = data.filename;
                                if (contentWidget) contentWidget.value = data.content;
                                console.log(`[DIY Nodes] Loaded content from ${data.filename}`);
                            }
                        } catch (e) { console.error(e); }
                        return;
                    }

                    // Standard Inspect
                    const targetInputSlot = targetNode.inputs[linkInfo.target_slot];
                    const targetInputName = targetInputSlot.name;
                    if (targetInputName === "inspect") return;

                    try {
                        const info = await api.fetchApi(`/object_info/${encodeURIComponent(targetType)}`);
                        const json = await info.json();
                        let inputDef = json[targetType]?.input?.required?.[targetInputName] || json[targetType]?.input?.optional?.[targetInputName];
                        
                        if (inputDef) {
                            let values = findValuesList(inputDef);
                            if (values && values.length > 0) {
                                const contentWidget = node.widgets.find(w => w.name === "content");
                                if (contentWidget) contentWidget.value = values.map(String).join("\n");
                            }
                        }
                    } catch (e) { console.error(e); }
                };
            }

            // --- B. SAVE BUTTON ---
            const footerHeight = 60;
            const footerHeight_padded = 75; 
            const container = document.createElement("div");
            container.className = "imgnr-diy-controls";
            Object.assign(container.style, {
                width: "100%", 
                height: `${footerHeight}px`,  
                padding: "10px 5px 6px 5px",  
                display: "flex", 
                flexDirection: "column", 
                alignItems: "center", 
                justifyContent: "space-between",
                gap: "2px",
                background: "var(--component-node-widget-background)", 
                borderTop: "1px solid var(--input-text)",
                boxSizing: "border-box",      
                overflow: "hidden"            
            });

            // Status Label
            const statusLabel = document.createElement("div");
            Object.assign(statusLabel.style, {
                fontSize: "10px", fontWeight: "bold",
                color: "#888", 
                textAlign: "center", width: "100%", 
                whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis",
                height: "14px", lineHeight: "14px"
            });
            statusLabel.textContent = "READY TO SAVE"; 
            container.appendChild(statusLabel);

            // Buttons
            const buttonRow = document.createElement("div");
            Object.assign(buttonRow.style, { display: "flex", gap: "4px", width: "90%", marginTop: "2px" });
            const addButton = (text, title, flex) => {
                const btn = document.createElement("button");
                btn.textContent = text;
                btn.title = title;
                Object.assign(btn.style, {
                    cursor: "pointer", fontSize: "12px", padding: "4px 6px", height: "26px",
                    flex, minWidth: "0", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis"
                });
                buttonRow.appendChild(btn);
                return btn;
            };
            const saveBtn = addButton("Write File", "Write the text above to the selected file.", "2");
            const loadBtn = addButton("Load New", "Look for new files that were copied into the DIY-nodes folder, and add their nodes.", "1");
            container.appendChild(buttonRow);

            const setStatus = (text, title, color = "var(--input-text)") => {
                statusLabel.textContent = text;
                statusLabel.title = title;
                statusLabel.style.color = color;
            };
            // Same as pressing R: lets the browser know about new nodes and changed lists
            const refreshNodes = async () => {
                try { await app.refreshComboInNodes(); }
                catch (e) { console.warn("[DIY Nodes] Could not refresh the node list, press R to refresh.", e); }
            };

            loadBtn.onclick = async () => {
                loadBtn.disabled = true;
                try {
                    const resp = await api.fetchApi("/imgnr/diy/load_new", { method: "POST" });
                    const result = await resp.json();
                    if (result.added.length) await refreshNodes();
                    const text = result.added.length ? `Added: ${result.added.join(", ")}` : "No new files found";
                    if (result.errors.length) {
                        setStatus(`${text} (${result.errors.length} skipped, see tooltip)`, result.errors.join("\n"), "red");
                    } else {
                        setStatus(text, text);
                    }
                } catch (e) {
                    setStatus("API Error", String(e), "red");
                    console.error(e);
                }
                loadBtn.disabled = false;
            };

            // Click Handler
            saveBtn.onclick = async () => {
                const getVal = (n) => node.widgets.find(w => w.name === n)?.value;
                const contentVal = getVal("content") || "";
                
                const payload = {
                    filename: getVal("filename") || getVal("select_file"),
                    content: contentVal,
                    mode: getVal("mode")
                };
                const selectFileVal = getVal("select_file");
                if (selectFileVal && !selectFileVal.startsWith("Create New")) {
                    payload.filename = selectFileVal;
                } else {
                    payload.filename = getVal("filename");
                }

                saveBtn.textContent = "Processing..."; 
                saveBtn.disabled = true;

                try {
                    const resp = await api.fetchApi("/imgnr/diy/save", { 
                        method: "POST", 
                        body: JSON.stringify(payload) 
                    });
                    const result = await resp.json();

                    if (result.success) {
                        saveBtn.textContent = "Success";
                        
                        if (result.load_error) {
                            setStatus("Written, but not loaded: see tooltip", result.load_error, "red");
                        } else if (result.loaded) {
                            await refreshNodes();
                            setStatus(`Created: ${result.filename}`, "The new node can be used right away.");
                        } else if (result.needs_restart) {
                            setStatus(`Updated: ${result.filename} (Restart Required)`,
                                "The sections or outputs have changed. Restart ComfyUI to update the node.");
                        } else {
                            setStatus(`Updated: ${result.filename} (Refresh Node)`,
                                `File updated. Press (r) on DIY: ${result.filename} node to refresh values.`);
                        }

                    } else {
                        // SERVER VALIDATION ERROR
                        saveBtn.textContent = "Not Written";
                        setStatus("Check Tooltip/Console", result.message, "red");
                    }
                } catch (e) {
                    saveBtn.textContent = "API Error";
                    console.error(e);
                }

                setTimeout(() => { 
                    saveBtn.disabled = false; 
                    saveBtn.textContent = "Write File"; 
                }, 2000);
            };

            const widget = node.addDOMWidget("writeButton", "div", container, {
                serialize: false,
                hideOnZoom: false
            });

            widget.computeSize = function(width) {
                return [width, footerHeight_padded];
            };

            requestAnimationFrame(() => {
                const minHeight = 240; 
                if (node.size[1] < minHeight) {
                    node.setSize([node.size[0], minHeight]);
                }
            });
        }
    }
});