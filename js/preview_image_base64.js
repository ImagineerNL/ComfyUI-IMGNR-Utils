// IMGNR-Utils/js/preview_image_base64.js
// Fixes: Transparant (RGBA) images (+ mask in/out)
// Fixes: Widget background now same as template node color
// Fixes: Zero size widget on spawn due to no image (using placeholder)
// Fixes: Manual Save now prioritizes Connected Inputs over Widgets
// New: Adhoc Save Node
// Updated: Renamed Sequence to Counter
// NEW: A/B Comparison (Slider, Blink, Pin) and Metadata Diff
// NEW: Info Bar (Dimensions)
// FIXED: Save Button styling 
// Updated: Renamed Preview Ad-hoc Save - LastGen Compare (IMGNR)
// FINAL: Adhoc Save Node & Compare Node explicitly separated into 3 independent nodes
// FIXED: Flexbox resizing squish and dynamic onResize node clamp
// FIXED: Node Top Offset (+20px) and forced onResize layout update immediately after generation
// NEW: Session Cache for disposable previews. Reference automatically locks to JSON when Pinned Right.
// FIXED: Reference image remains visible on page reload (clipped with placeholder)
// FIXED: Reference image and Current image alignment (1px overbleed matched)
// FIXED: full_filename output missed overwrite counter
// FIXED: Slider Value resets on tab changes / reloads
// FIXED: Workflow metadata missing when clicking Manual Save Button
// NEW: History strip, and the filename is shown before saving
// NEW: Bypass/Mute visual handling (Opacity toggle and invisible Glass Pane to block clicks)


import { app } from "../../../scripts/app.js";
import { api } from "../../../scripts/api.js";
import { getAllNodes, getExecutionIds, getRootGraph, getWorkflowId, isFromOtherWorkflow } from "./IMGNR_utils.js";
import { getSaveValues, isLinked } from "./IMGNR_linked_values.js";
import { addToHistory, createHistoryStrip, getAvailable, loadImage, loadThumbnail, releaseImages, toDataUri } from "./IMGNR_history.js";
import { createFilenameDisplay, onFilesSaved, startFilenameChecks } from "./IMGNR_next_filename.js";

const PREVIEW_NODES = ["PreviewImageBase64Node", "PreviewImageAdHocSaveNode", "PreviewImageCompareNode"];

// --- GLOBAL SESSION CACHE ---
// Survives tab switching, dies on browser refresh.
// 'workflow ID|node ID' -> { current, ref, history, added, lastToken }
// 'added' has the images that came in while another workflow was open. Only the node knows if its history is on.
// ComfyUI makes a new workflow ID for a copy of a workflow, so a copy never shows the images of the original.
const sessionImageCache = new Map();

function getCacheKey(node) {
    // Node IDs inside a subgraph can also exist outside of it
    const isInSubgraph = node.graph && node.graph !== getRootGraph();
    return `${getWorkflowId()}|${isInSubgraph ? `${node.graph.id}:` : ""}${node.id}`;
}

function storeImages(node) {
    if (!node.persistedImageData && !node.persistedRefData) return;
    const history = node.imgnrHistory ?? [];
    releaseImages(history, [node.persistedImageData, node.persistedRefData]);
    sessionImageCache.set(getCacheKey(node), {
        current: node.persistedImageData, ref: node.persistedRefData, history, lastToken: node.imgnrLastToken
    });
}

function restoreImages(node) {
    const key = getCacheKey(node);
    // Results that came in while another workflow was open are stored under the ID that the server uses
    for (const id of getExecutionIds(node)) {
        const serverKey = `${getWorkflowId()}|${id}`;
        if (serverKey !== key && sessionImageCache.has(serverKey)) {
            sessionImageCache.set(key, sessionImageCache.get(serverKey));
            sessionImageCache.delete(serverKey);
        }
    }
    const cached = sessionImageCache.get(key);
    if (!cached) return;
    if (cached.current) node.persistedImageData = cached.current;
    if (cached.added?.length && !node.properties.imgnr_history_off) cached.history = addToHistory(cached.history, cached.added);
    cached.added = [];
    node.imgnrHistory = cached.history;
    node.imgnrLastToken = cached.lastToken;
    // Only load session reference if we aren't already pinned/locked, or if it is the same image (the list then knows which one it is)
    if (cached.ref && (!node.isPinned || cached.ref.uri === node.persistedRefData?.uri)) node.persistedRefData = cached.ref;
}

// --- RECEIVING RESULTS ---

function toImage(info) {
    return {
        token: info.token,
        uri: null,
        width: info.width || 0,
        height: info.height || 0,
        batchSize: info.batch_size || 1,
        batchIndex: info.batch_index || 1,
        nodeId: info.node_id,
        params: info.params || {},
        savedFilename: info.saved_filename || null,
        saveStatus: info.save_status || null,
        saveError: info.save_error || ""
    };
}

/** Gets the images of a run from the server memory. The first one is shown. Returns null if that one is no longer there. */
async function fetchRun(infos) {
    const images = infos.map(toImage);
    if (!(await loadImage(images[0]))) return null;
    if (infos[0].needs_prompt) {
        const response = await api.fetchApi(`/imgnr/preview_prompt/${infos[0].token}`);
        if (response.ok) {
            const meta = { prompt: await response.json() }; // The same for all images of a run
            for (const image of images) image.meta = meta;
        }
    }
    if (infos[0].has_history) await Promise.all(images.map(loadThumbnail));
    return images;
}

const receiving = new Map(); // Cache key -> promise, to handle results in the order they came in

function receiveResult(key, infos) {
    const previous = receiving.get(key) ?? Promise.resolve();
    const task = previous
        .then(() => handleResult(key, infos))
        .catch(e => console.error("[IMGNR Preview] Could not show the result", e))
        .finally(() => { if (receiving.get(key) === task) receiving.delete(key); });
    receiving.set(key, task);
}

async function handleResult(key, infos) {
    const [info] = infos;
    const findNode = () => getAllNodes().find(n => PREVIEW_NODES.includes(n.type) && getCacheKey(n) === key);
    // ComfyUI sends the same result again if nothing has changed. The user can be looking at an older image then.
    const openNode = findNode();
    const cached = sessionImageCache.get(key);
    const lastToken = openNode?.persistedImageData ? openNode.imgnrLastToken : cached?.lastToken;
    if (lastToken === info.token) return;

    const images = await fetchRun(infos);
    if (!images) return; // Keep the current picture
    if (info.saved_filename) onFilesSaved();

    // Look for the node again: the user may have switched to another workflow or pressed Ctrl+Z meanwhile
    const node = findNode();
    if (node?.imgnrShowRun) {
        node.imgnrShowRun(images, info);
    } else {
        const old = sessionImageCache.get(key);
        const ref = info.has_reference ? old?.current ?? old?.ref : null;
        const history = old?.history ?? [];
        const added = info.has_history ? addToHistory(old?.added, images) : [];
        releaseImages([...history, ...added], [images[0], ref]);
        sessionImageCache.set(key, { current: images[0], ref, history, added, lastToken: info.token });
    }
}

// Results for a workflow that is not open now. They show up after switching back.
api.addEventListener("executed", ({ detail }) => {
    const info = detail?.output?.imgnr_b64_previews?.[0];
    if (info?.token && isFromOtherWorkflow(info.workflow_id)) {
        receiveResult(`${info.workflow_id}|${info.node_id}`, detail.output.imgnr_b64_previews);
    }
});

// --- COUNTER ---

/** Never lowers the counter: more runs can be queued already, and those have the next numbers. */
function raiseCounter(node, value) {
    const widget = node.widgets?.find(w => w.name === "counter");
    if (widget && !isLinked(node, "counter") && value > widget.value) widget.value = value;
}

/** ComfyUI calls 'afterQueued' for every queued run, so each run gets its own number. */
function countQueuedRuns(node) {
    const getValue = (name) => node.widgets.find(w => w.name === name)?.value;
    const counterWidget = node.widgets.find(w => w.name === "counter");
    if (!counterWidget) return;
    const afterQueued = counterWidget.afterQueued;
    counterWidget.afterQueued = function () {
        afterQueued?.apply(this, arguments);
        const isInactive = node.mode === 2 || node.mode === 4; // Muted or bypassed
        if (!isInactive && getValue("autosave") && getValue("add_counter")) raiseCounter(node, counterWidget.value + 1);
    };
}

// --- LIST OF CHANGES (Compare) ---

function shortenText(text) {
    return text.length > 40 ? text.slice(0, 15) + "..." + text.slice(-15) : text;
}

/** Leaves out the part at the start and the end that is the same. */
function getChangedPart(newText, oldText) {
    let start = 0;
    while (start < newText.length && start < oldText.length && newText[start] === oldText[start]) start++;
    let newEnd = newText.length;
    let oldEnd = oldText.length;
    while (newEnd > start && oldEnd > start && newText[newEnd - 1] === oldText[oldEnd - 1]) { newEnd--; oldEnd--; }
    return { oldValue: shortenText(oldText.slice(start, oldEnd)), newValue: shortenText(newText.slice(start, newEnd)) };
}

/** Compares all settings of two runs. Returns a list of { label, oldValue, newValue }, as plain text. */
export function getChanges(current, reference) {
    const changes = [];
    for (const [nodeId, node] of Object.entries(current?.prompt ?? {})) {
        const oldInputs = reference?.prompt?.[nodeId]?.inputs;
        if (!oldInputs) continue;
        for (const [name, newValue] of Object.entries(node.inputs ?? {})) {
            const oldValue = oldInputs[name];
            const isSetting = (value) => value !== undefined && value !== null && typeof value !== "object"; // No links
            if (!isSetting(newValue) || !isSetting(oldValue) || newValue == oldValue) continue;

            const label = `${node._meta?.title || node.class_type || nodeId} - ${name}`;
            if (typeof newValue === "string" && typeof oldValue === "string" && newValue.length > 20) {
                changes.push({ label, ...getChangedPart(newValue, oldValue) });
            } else {
                changes.push({ label, oldValue: String(oldValue), newValue: String(newValue) });
            }
        }
    }
    return changes;
}

/** Only uses textContent: prompts can contain text that looks like HTML, such as <lora:name:1>. */
function showChanges(box, changes) {
    const add = (parent, tag, text, style = {}) => {
        const element = document.createElement(tag);
        element.textContent = text;
        Object.assign(element.style, style);
        parent.appendChild(element);
    };
    box.replaceChildren();
    for (const { label, oldValue, newValue } of changes) {
        const line = document.createElement("div");
        add(line, "b", label, { color: "var(--component-node-border)" });
        add(line, "span", ": ");
        if (oldValue) add(line, "span", oldValue, { color: "#b24747", textDecoration: "line-through" });
        else add(line, "span", "(added)");
        add(line, "span", " \u2192 ");
        if (newValue) add(line, "span", newValue, { color: "#47b247" });
        else add(line, "span", "(deleted)");
        box.appendChild(line);
    }
}

function showMessage(box, text) {
    const span = document.createElement("span");
    span.textContent = text;
    span.style.opacity = "0.5";
    box.replaceChildren(span);
}

app.registerExtension({
    name: "Comfy.PreviewImageBase64Node.JS",

    setup() {
        startFilenameChecks();
    },

    async beforeRegisterNodeDef(nodeType, nodeData, app) {
        
        const isPreviewNode = nodeData.name === "PreviewImageBase64Node";
        const isSaveNode = nodeData.name === "PreviewImageAdHocSaveNode";
        const isCompareNode = nodeData.name === "PreviewImageCompareNode";
        
        const hasSaveControls = isSaveNode || isCompareNode;
        const hasCompareControls = isCompareNode;

        if (isPreviewNode || hasSaveControls) {

            // --- 1. VISUALIZATION MANAGER ---
            function ensureImageExists(node) {
                if (!node.previewContainerElement) return;
                const imgHolder = node.previewContainerElement.querySelector(".imgnr-img-holder");
                if (!imgHolder) return;

                const currentData = node.persistedImageData; 
                const refData = node.persistedRefData; 
                const hasCurrent = !!(currentData && currentData.uri);
                const hasRef = !!(refData && refData.uri);

                // Update Dimensions Label
                if (node.dimsLabel) {
                     if (hasCurrent && currentData.width) {
                         const batch = currentData.batchSize > 1 ? ` (${currentData.batchIndex ?? 1} of ${currentData.batchSize})` : "";
                         node.dimsLabel.textContent = `${currentData.width}x${currentData.height}${batch}`;
                     } else if (hasRef && refData.width) {
                         node.dimsLabel.textContent = `${refData.width}x${refData.height}`;
                     } else {
                         node.dimsLabel.textContent = "";
                     }
                }

                node.imgnrHistoryStrip?.update();

                // Force visual updates of UI elements regardless of state
                if (hasCompareControls) {
                    if (node.updatePinVisual) node.updatePinVisual();
                }

                // 1. Placeholder logic (when completely empty)
                if (!hasCurrent && !hasRef) {
                    imgHolder.innerHTML = "";
                    const img = document.createElement("img");
                    img.src = new URL("./placeholder.png", import.meta.url).href;
                    Object.assign(img.style, {
                        maxWidth: "100%", maxHeight: "100%", width: "auto", height: "auto",
                        objectFit: "contain", display: "block"
                    });
                    imgHolder.appendChild(img);
                    
                    if (node.infoBar) node.infoBar.style.display = "none";
                    
                    if (hasCompareControls && node.slider) {
                        node.compOverlay.style.display = "block";
                    }
                    
                    node.onResize?.(node.size);
                    node.setDirtyCanvas(true, true);
                    return;
                }

                // Show Info Bar
                if (node.infoBar) node.infoBar.style.display = "block"; 
                
                // 2. Render Images
                imgHolder.innerHTML = ""; 
                const layerContainer = document.createElement("div");
                Object.assign(layerContainer.style, {
                    position: "relative", width: "100%", height: "100%",
                    display: "flex", justifyContent: "center", alignItems: "center"
                });

                const isComparisonActive = hasCompareControls && hasRef;

                // Reference (Background)
                if (isComparisonActive) {
                    const imgRef = document.createElement("img");
                    imgRef.src = refData.uri;
                    imgRef.className = "imgnr-ref-layer";
                    Object.assign(imgRef.style, {
                        position: "absolute", top: "-1px", left: "-1px",
                        width: "calc(100% + 2px)", height: "calc(100% + 2px)", objectFit: "contain",
                        display: "block",
                        zIndex: "0" 
                    });
                    layerContainer.appendChild(imgRef);
                }

                // Current (Foreground) - Uses placeholder if no current image exists
                const imgCur = document.createElement("img");
                imgCur.src = hasCurrent ? currentData.uri : new URL("./placeholder.png", import.meta.url).href;
                imgCur.className = "imgnr-cur-layer";
                Object.assign(imgCur.style, {
                    position: isComparisonActive ? "absolute" : "relative",
                    top: "-1px", left: "-1px", background: "var(--component-node-widget-background)",
                    width: "calc(100% + 2px)", height: "calc(100% + 2px)", objectFit: "contain",
                    display: "block",
                    zIndex: "10"
                });
                
                // Slider Clipping
                if (isComparisonActive && node.sliderVal !== undefined) {
                    const pct = node.sliderVal; 
                    imgCur.style.clipPath = `inset(0 ${100 - pct}% 0 0)`;
                } else {
                    imgCur.style.clipPath = "none";
                }
                
                layerContainer.appendChild(imgCur);
                imgHolder.appendChild(layerContainer);

                // 3. Update Compare Drawer State 
                if (hasCompareControls && node.comparisonWrapper) {
                    if (!hasRef) {
                        node.compOverlay.style.display = "block";
                        node.pinLeftBtn.style.border = "1px solid var(--input-text)";
                        node.blinkBtn.style.border = "1px solid var(--input-text)";
                        node.pinRightBtn.style.border = "1px solid var(--input-text)";
                        node.blinkBtn.style.color = "var(--input-text)";
                        showMessage(node.diffBox, "Nothing to compare...");
                    } else {
                        node.compOverlay.style.display = "none";
                        node.pinLeftBtn.style.border = "1px solid var(--component-node-border)";
                        node.blinkBtn.style.border = "1px solid var(--component-node-border)";
                        node.pinRightBtn.style.border = "1px solid var(--component-node-border)";
                        node.blinkBtn.style.color = "var(--component-node-border)";
 
                        if (node.diffBox) {
                            if (hasCurrent) {
                                const changes = getChanges(currentData.meta, refData.meta);
                                if (changes.length) showChanges(node.diffBox, changes);
                                else showMessage(node.diffBox, "No Input Changes");
                            } else {
                                showMessage(node.diffBox, "Waiting for new generation...");
                            }
                        }
                    }
                }
                
                node.onResize?.(node.size);
                node.setDirtyCanvas(true, true);
            }

            // --- 2. AUTO-RESIZE NODE ---
            function setNodeSizeToImage(node) {
                if (!node.previewContainerElement) return;
                const resizeMode = node.widgets?.find(w => w.name === "Resize Behavior")?.value;
                if (resizeMode !== "Resize Node to Image") {
                    node.onResize?.(node.size);
                    node.setDirtyCanvas(true, true);
                    return;
                }

                // Fallback to Reference Image dimensions if Current is missing
                let data = node.persistedImageData;
                if (!data || data.width === 0) {
                    data = node.persistedRefData;
                }
                
                if (!data || data.width === 0) return;

                const widthPadding = 20;
                let baseH = hasSaveControls ? 336 : 80; 
                
                if (node.infoBar && node.infoBar.style.display !== 'none') baseH += 25;
                if (hasCompareControls && node.comparisonWrapper && node.comparisonWrapper.style.display !== 'none') {
                    baseH += node.comparisonWrapper.offsetHeight + 60;
                }
                if (hasSaveControls) baseH += 110 + (node.imgnrHistoryStrip?.element.offsetHeight || 0);

                const targetWidth = data.width + widthPadding;
                const targetHeight = data.height + baseH;

                if (Math.abs(node.size[0] - targetWidth) > 5 || Math.abs(node.size[1] - targetHeight) > 5) {
                    node.setSize([targetWidth, targetHeight]);
                }
                
                node.onResize?.(node.size);
                node.setDirtyCanvas(true, true);
            }

            // --- 3. SETUP ---
            const onNodeCreated = nodeType.prototype.onNodeCreated;
            nodeType.prototype.onNodeCreated = function () {
                onNodeCreated?.apply(this, arguments);
                
                this.previewContainerElement = null;
                if (!this.properties) this.properties = {};
                
                // Saved files are also reported to ComfyUI. Keep it from drawing its own preview next to ours.
                this.hideOutputImages = true;
                Object.defineProperty(this, "imgs", { get: () => undefined, set: () => {}, configurable: true });
                
                if (this.properties.imgnr_slider_val !== undefined) {
                    this.sliderVal = this.properties.imgnr_slider_val;
                } else {
                    this.sliderVal = 50; 
                }

                this.isPinned = false; 

                const startHeight = hasSaveControls ? 460 : 320;
                this.size = [this.size[0], startHeight];

                const existingWidget = this.widgets?.find(w => w.name === "Resize Behavior");
                if (!existingWidget) {
                    this.addWidget("combo", "Resize Behavior", "Fit Image to Node", (v) => {
                        if (v === "Resize Node to Image") setNodeSizeToImage(this);
                    }, { values: ["Fit Image to Node", "Resize Node to Image"] });
                }

                const previewContainer = document.createElement("div");
                previewContainer.className = "imgnr-preview-widget-container";
                Object.assign(previewContainer.style, {
                    width: "100%", position: "relative", display: "flex", flexDirection: "column",
                    alignItems: "center", justifyContent: "center", marginTop: "4px", marginBottom: "4px",
                    background: "transparent",
                    transition: "opacity 0.2s ease" // Smooth transition for bypass toggling
                });

                // --- NEW: PASSTHROUGH ZOOM SCROLLING ---
                // Forwards wheel events from the DOM widget straight to the LiteGraph canvas
                previewContainer.addEventListener("wheel", (e) => {
                    e.preventDefault();
                    e.stopPropagation();
                    app.canvas.canvas.dispatchEvent(new WheelEvent(e.type, e));
                });

                const imgHolder = document.createElement("div");
                imgHolder.className = "imgnr-img-holder";
                Object.assign(imgHolder.style, {
                    display:"flex", alignItems:"center", justifyContent:"center", 
                    width:"100%", height:"100%", overflow:"hidden", border: "1px solid var(--component-node-widget-background)",
                    flexGrow: "1", flexShrink: "1", minHeight: "256px", minWidth: "256px", background: "rgba(0,0,0,0.2)",
                    position: "relative"
                });
                previewContainer.appendChild(imgHolder);
                this.previewContainerElement = previewContainer;

                // --- INFO BAR ---
                const infoBar = document.createElement("div");
                Object.assign(infoBar.style, {
                    width: "100%", height: "24px", minHeight: "24px", flexShrink: "0",
                    position: "relative", display: "none",
                    background: "transparent", fontSize: "var(--comfy-textarea-font-size)",
                    color: "var(--border-color)", fontFamily: "Inter, Arial, sans-serif",
                });

                const dimsLabel = document.createElement("span");
                dimsLabel.textContent = "";
                Object.assign(dimsLabel.style, {
                    position: "absolute", left: "50%", top: "50%", transform: "translate(-50%, -50%)", whiteSpace: "nowrap"
                });
                this.dimsLabel = dimsLabel;

                infoBar.appendChild(dimsLabel);
                this.infoBar = infoBar;
                previewContainer.appendChild(infoBar);

                // --- HISTORY ---
                if (hasSaveControls) {
                    this.imgnrHistoryStrip = createHistoryStrip({
                        canSetReference: hasCompareControls,
                        getState: () => ({
                            history: this.imgnrHistory ?? [], current: this.persistedImageData, reference: this.persistedRefData,
                            isHidden: !!this.properties.imgnr_history_hidden, isOff: !!this.properties.imgnr_history_off
                        }),
                        onShow: (image) => this.imgnrUseFromHistory(image, false),
                        onSetReference: (image) => this.imgnrUseFromHistory(image, true),
                        onTurnOnOff: () => {
                            this.properties.imgnr_history_off = !this.properties.imgnr_history_off;
                            ensureImageExists(this);
                        },
                        onToggle: () => {
                            this.properties.imgnr_history_hidden = !this.properties.imgnr_history_hidden;
                            ensureImageExists(this);
                        },
                        onClear: () => {
                            this.imgnrHistory = [];
                            this.imgnrRefresh();
                        }
                    });
                    previewContainer.appendChild(this.imgnrHistoryStrip.element);
                }

                // --- COMPARISON WRAPPER ---
                if (hasCompareControls) {

                    const compOverlay = document.createElement("div");
                    Object.assign(compOverlay.style, { 
                        background: "transparent", position: "absolute", left: "0", width: "100%", height: "80px"                        
                    });
                    compOverlay.title = "Comparison Tools currently unavailable";

                    const compWrapper = document.createElement("div");
                    Object.assign(compWrapper.style, { 
                        width: "100%", display: "flex", flexDirection: "column", flexShrink: "0",
                        background: "transparent"
                    });
                    
                    const compControls = document.createElement("div");
                    Object.assign(compControls.style, {
                        width: "100%", padding: "4px 6px", height: "35px", flexShrink: "0",
                        display: "flex", flexDirection: "row", alignItems: "center", 
                        justifyContent: "space-between", gap: "5px"
                    });
                    
                    this.updatePinVisual = () => {
                        const hasRef = (this.persistedRefData && this.persistedRefData.uri);
                        
                        // 1. Dynamic Background for Pin Right button
                        if (!hasRef) {
                            this.pinRightBtn.style.background = "var(--node-icon-disabled)";
                        } else {
                            this.pinRightBtn.style.background = "var(--component-node-widget-background)";
                        }

                        // 2. Sync basic pinned state
                        this.properties["imgnr_is_pinned"] = this.isPinned;

                        // 3. Automatically Lock/Unlock to JSON based on Pin state
                        if (this.isPinned && hasRef) {
                            const { uri, width, height, params, meta } = this.persistedRefData;
                            this.properties["imgnr_locked_ref_data"] = { uri, width, height, params, meta };
                        } else {
                            delete this.properties["imgnr_locked_ref_data"];
                        }

                        if (this.isPinned) {
                            this.pinRightBtn.style.color = "#47b247";          
                            this.pinRightBtn.textContent = "REFERENCE ♺";
                            this.pinRightBtn.title = "Right Image is Locked to JSON. \nClick to set Left Image as NEW Reference";
                            this.pinLeftBtn.style.color = "#b24747";
                            this.pinLeftBtn.textContent = "✘ CURRENT";
                            this.pinLeftBtn.title = "Left Image will be dropped. \nClick to set Left Image as NEW Reference";
                        } else {
                            this.pinRightBtn.style.color = "#b24747";
                            this.pinRightBtn.textContent = "REFERENCE ✘";
                            this.pinRightBtn.title = "Right Image is disposable. \nClick to lock Right Image to Workflow JSON";
                            this.pinLeftBtn.style.color = "#47b247";          
                            this.pinLeftBtn.textContent = "↪ CURRENT";
                            this.pinLeftBtn.title = "Left Image will become NEW Reference. \nClick to keep Right Image as Reference";                            
                        }
                    };

                    // Pin LEFT
                    const pinLeftBtn = document.createElement("button");
                    pinLeftBtn.textContent = "↪ CURRENT";
                    Object.assign(pinLeftBtn.style, { 
                        cursor: "pointer", borderRadius: "4px", padding: "0px 5px", background: "var(--component-node-widget-background)",
                        fontSize: "var(--comfy-textarea-font-size)", color: "#47b247", border: "1px solid var(--input-text)", 
                        textAlign: "center", width: "100px",  height: "100%", fontFamily: "Inter, Arial, sans-serif", transition: "all 0.1s"
                    });
                    pinLeftBtn.onclick = () => {
                        if (this.persistedRefData && this.persistedRefData.uri) {
                            this.isPinned = !this.isPinned;
                            this.updatePinVisual();
                        }
                    };
                    this.pinLeftBtn = pinLeftBtn;

                    // Blink Button
                    const blinkBtn = document.createElement("button");
                    blinkBtn.textContent = "◩";
                    blinkBtn.title = "Hold to see Reference Image";
                    Object.assign(blinkBtn.style, { 
                        cursor: "pointer", borderRadius: "4px", padding: "0px 5px", background: "var(--component-node-widget-background)",
                        border: "1px solid var(--input-text)", fontSize: "20px", color: "var(--input-text)",
                        textAlign: "center", width: "auto",  height: "100%", transition: "all 0.1s"
                    });
                    const setOpacity = (val) => {
                        const curImg = imgHolder.querySelector(".imgnr-cur-layer");
                        if (curImg) curImg.style.opacity = val;
                        if (val == 0) {
                            this.blinkBtn.textContent = "◪";
                        } else {
                            this.blinkBtn.textContent = "◩"
                        }
                    };
                    blinkBtn.onmousedown = () => setOpacity("0");
                    blinkBtn.onmouseup = () => setOpacity("1");
                    blinkBtn.onmouseleave = () => setOpacity("1");
                    this.blinkBtn = blinkBtn;

                    // Pin RIGHT
                    const pinRightBtn = document.createElement("button");
                    pinRightBtn.textContent = "REFERENCE ✘";
                    Object.assign(pinRightBtn.style, { 
                        cursor: "pointer", borderRadius: "4px", padding: "0px 5px", background: "var(--component-node-widget-background)",
                        fontSize: "var(--comfy-textarea-font-size)", color: "#b24747", border: "1px solid var(--input-text)", 
                        textAlign: "center", width: "100px", height: "100%", fontFamily: "Inter, Arial, sans-serif", wordBreak: "break-word",
                        transition: "all 0.1s"
                    });
                    pinRightBtn.onclick = () => {
                        if (this.persistedRefData && this.persistedRefData.uri) {
                            this.isPinned = !this.isPinned;
                            this.updatePinVisual();
                        }
                    };
                    this.pinRightBtn = pinRightBtn;

                    compControls.appendChild(pinLeftBtn);
                    compControls.appendChild(blinkBtn);
                    compControls.appendChild(pinRightBtn);

                    const compSliders = document.createElement("div");
                    Object.assign(compSliders.style, {
                        width: "100%", padding: "4px", height: "20px", flexShrink: "0",
                        display: "flex", flexDirection: "row", alignItems: "center", 
                        justifyContent: "space-between", gap: "5px"
                    });
     
                    const slider = document.createElement("input");
                    slider.type = "range"; slider.min = "0"; slider.max = "100"; slider.value = this.sliderVal;
                    Object.assign(slider.style, { flexGrow: "1", cursor: "ew-resize", pointerEvents: "auto", accentColor: "var(--component-node-widget-advanced)" });
                    slider.oninput = (e) => {
                        this.sliderVal = e.target.value;
                        this.properties["imgnr_slider_val"] = this.sliderVal;
                        const curImg = imgHolder.querySelector(".imgnr-cur-layer");
                        if (curImg) {
                            curImg.style.clipPath = `inset(0 ${100 - this.sliderVal}% 0 0)`;
                        }
                    };
                    this.slider = slider;
                    
                    compSliders.appendChild(slider);
                    
                    const diffBox = document.createElement("div");
                    Object.assign(diffBox.style, {
                        width: "100%", fontSize: "10px", color: "var(--input-text)", flexShrink: "0",
                        textAlign: "left", padding: "6px", background: "transparent", 
                        whiteSpace: "normal", wordBreak: "break-word", lineHeight: "1.3"
                    });
                    
                    compWrapper.appendChild(compSliders);
                    compWrapper.appendChild(compControls);
                    compWrapper.appendChild(diffBox);
                    compWrapper.appendChild(compOverlay);
                    this.comparisonWrapper = compWrapper;
                    this.diffBox = diffBox;
                    this.compOverlay = compOverlay;
                                        
                    previewContainer.appendChild(compWrapper);
                }

                // --- SAVE CONTROLS ---
                if (hasSaveControls) {
                    const controls = document.createElement("div");
                    Object.assign(controls.style, {
                        width: "100%", padding: "6px 5px", flexShrink: "0",
                        display: "flex", flexDirection: "column", alignItems: "center", gap: "5px",
                        background: "transparent"                        
                    });

                    const statusLabel = document.createElement("div");
                    Object.assign(statusLabel.style, {
                        marginBottom: "2px", textAlign: "center", width: "100%", 
                        fontSize: "var(--comfy-textarea-font-size)", color: "var(--input-text)", fontWeight: "bold", fontFamily: "Inter, Arial, sans-serif",
                        whiteSpace: "normal"
                    });
                    statusLabel.textContent = "IMAGE NOT SAVED"; 
                    controls.appendChild(statusLabel);

                    // The name for Save Now or the next autosave
                    this.imgnrFilenameDisplay = createFilenameDisplay((next) => {
                        this.imgnrIsSaveBlocked = next.isBlocked;
                        this.updateUIState?.();
                        this.onResize?.(this.size);
                    });
                    controls.appendChild(this.imgnrFilenameDisplay.element);

                    const saveBtn = document.createElement("button");
                    saveBtn.textContent = "SAVE NOW"; 
                    saveBtn.title = "Direct Save Image outside of workflow with current settings.\nSaves the image that is shown, without an image number.\nLinked fields use the current value of the linked node, if it can be read.";
                    Object.assign(saveBtn.style, { 
                        cursor: "pointer", fontSize: "var(--comfy-textarea-font-size)", padding: "4px 15px", width: "auto",
                        background: "var(--component-node-widget-background)", color: "var(--component-node-foreground)", fontWeight: "bold", fontFamily: "Inter, Arial, sans-serif",
                        border: "1px solid var(--component-node-border)", borderRadius: "4px"
                    });
                    controls.appendChild(saveBtn);
                    previewContainer.appendChild(controls);

                    let isSaving = false; // Until the text on the button is back to normal
                    const updateUIState = () => {
                        const autosave = this.widgets.find(w => w.name === "autosave")?.value;
                        const image = this.persistedImageData;
                        statusLabel.style.color = "var(--input-text)"; 
                        statusLabel.title = "";
                        if (image?.saveStatus === "error") {
                            statusLabel.textContent = "SAVE FAILED";
                            statusLabel.style.color = "#b24747";
                            statusLabel.title = image.saveError || "Unknown error, see the console of ComfyUI";
                        } else if (image?.savedFilename) {
                            const prefixes = {
                                overwritten: "File Exists, SAVED OVER:",
                                saved_as: "File Exists, SAVED AS:",
                                already_saved: "ALREADY SAVED:"
                            };
                            statusLabel.textContent = prefixes[image.saveStatus] || "SAVED:";
                            for (const text of [image.savedFilename, image.saveNote]) {
                                if (!text) continue;
                                const line = document.createElement("div");
                                line.textContent = text;
                                Object.assign(line.style, { fontWeight: "normal", fontSize: "9px" });
                                statusLabel.appendChild(line);
                            }
                            statusLabel.title = image.savedFilename; 
                        } else {
                            statusLabel.textContent = autosave ? "AUTOSAVE" : "IMAGE NOT SAVED";
                        }
                        const isOff = !!autosave || !image?.uri || this.imgnrIsSaveBlocked;
                        saveBtn.disabled = isOff || isSaving;
                        saveBtn.style.opacity = isOff ? "0.5" : "1";
                        saveBtn.style.cursor = isOff ? "default" : "pointer";
                    };
                    
                    const autosaveWidget = this.widgets.find(w => w.name === "autosave");
                    if (autosaveWidget) {
                        const cb = autosaveWidget.callback;
                        autosaveWidget.callback = (v) => { updateUIState(); if (cb) cb(v); };
                    }
                    
                    saveBtn.onclick = async () => {
                        const image = this.persistedImageData;
                        if (!image || !image.uri) return;
                        const { uri } = image; // Another image can be selected while this one is being saved
                        isSaving = true;
                        saveBtn.textContent = "Saving..."; saveBtn.disabled = true;

                        const post = async (payload) => {
                            const resp = await api.fetchApi("/imgnr/save_manual", { method: "POST", body: JSON.stringify(payload) });
                            if (!resp.ok) throw new Error(`Server error ${resp.status}`);
                            return await resp.json();
                        };

                        let buttonText = "Saved!";
                        try {
                            const { values, fromLastRun } = await getSaveValues(this,
                                ["filename_prefix", "counter", "add_counter", "filename_extras", "overwrite", "embed_workflow"], image);

                            let result = image.token ? await post({ ...values, token: image.token }) : { expired: true };
                            if (result.expired) {
                                // No longer in the memory of the server, so send the image itself
                                const data = uri.startsWith("data:") ? uri : await toDataUri(await (await fetch(uri)).blob());
                                result = await post({ ...values, image: data, prompt: image.meta?.prompt });
                            }
                            if (!result.success) throw new Error(result.message || "Unknown error");

                            raiseCounter(this, result.new_counter);
                            image.savedFilename = result.relative_path;
                            image.saveStatus = result.save_status;
                            onFilesSaved();
                            image.saveNote = fromLastRun.length ? `(${fromLastRun.join(", ")} from last run)` : "";
                        } catch (e) {
                            buttonText = "Error";
                            image.saveStatus = "error";
                            image.saveError = e.message || String(e);
                            alert("Save Failed: " + image.saveError);
                        }

                        updateUIState();
                        this.imgnrHistoryStrip.update(); // Shows that it is saved
                        saveBtn.textContent = buttonText;
                        setTimeout(() => {
                            isSaving = false;
                            saveBtn.textContent = "SAVE NOW";
                            updateUIState(); // Also switches the button on again, unless autosave is on
                        }, 2000);
                    };

                    countQueuedRuns(this);
                    requestAnimationFrame(() => updateUIState());
                    this.updateUIState = updateUIState; 
                }

                // --- NEW: GLASS PANE (Physical shield to block clicks when disabled) ---
                const glassPane = document.createElement("div");
                Object.assign(glassPane.style, {
                    position: "absolute", top: "0", left: "0", width: "100%", height: "100%",
                    zIndex: "9999", display: "none"
                });
                this.glassPane = glassPane;
                previewContainer.appendChild(glassPane);

                this.previewWidget = this.addDOMWidget("base64Preview", "div", previewContainer, {});
                requestAnimationFrame(() => ensureImageExists(this));
            };

            // --- 4. PREVENT OVER-SQUISHING ON RESIZE ---
            const onResize = nodeType.prototype.onResize;
            nodeType.prototype.onResize = function (size) {
                onResize?.apply(this, arguments);
                let baseNodeOffset = hasSaveControls ? 336 : 100;
                let minH = baseNodeOffset + 256; 
                
                if (this.infoBar && this.infoBar.style.display !== 'none') minH += 25;
                if (hasCompareControls && this.comparisonWrapper && this.comparisonWrapper.style.display !== 'none') {
                    minH += this.comparisonWrapper.offsetHeight || 110; 
                }
                if (hasSaveControls) minH += 110 + (this.imgnrHistoryStrip?.element.offsetHeight || 0);

                if (size[1] < minH) size[1] = minH;
                if (size[0] < 276) size[0] = 276;
            };

            // --- 5. CLEANUP MEMORY ON DELETE ---
            const onRemoved = nodeType.prototype.onRemoved;
            nodeType.prototype.onRemoved = function () {
                onRemoved?.apply(this, arguments);
            };

            // --- 6. CONFIGURE (RELOAD FROM TABS OR JSON) ---
            const onConfigure = nodeType.prototype.onConfigure;
            nodeType.prototype.onConfigure = function () {
                onConfigure?.apply(this, arguments);
                
                // 1. Restore locked Pin State
                if (this.properties?.imgnr_is_pinned !== undefined) {
                    this.isPinned = this.properties.imgnr_is_pinned;
                }

                // 2. Restore locked Reference Image (Only if it was pinned)
                if (this.properties?.imgnr_locked_ref_data) {
                    this.persistedRefData = this.properties.imgnr_locked_ref_data;
                }

                // 3. Restore slider value
                if (this.properties?.imgnr_slider_val !== undefined) {
                    this.sliderVal = this.properties.imgnr_slider_val;
                    if (this.slider) this.slider.value = this.sliderVal;
                }

                // 4. Clean up properties from older versions. A copy of a workflow also got a copy of this ID.
                delete this.properties?.imgnr_session_id;
                delete this.properties?.imgnr_persist_data;
                
                // 5. Restore session images (Survives Tab Switching ONLY). The workflow ID is known by then.
                requestAnimationFrame(() => {
                    restoreImages(this);
                    this.updateUIState?.();
                    ensureImageExists(this);
                    setNodeSizeToImage(this);
                });
            };

            // --- 7. EXECUTED (NEW IMAGE GENERATED) ---
            const onExecuted = nodeType.prototype.onExecuted;
            nodeType.prototype.onExecuted = function (message) {
                const info = message?.imgnr_b64_previews?.[0];
                // Results from another workflow are handled by the 'executed' listener at the top
                if (info?.token && !isFromOtherWorkflow(info.workflow_id)) receiveResult(getCacheKey(this), message.imgnr_b64_previews);
            };

            nodeType.prototype.imgnrShowRun = function (images, info) {
                this.imgnrRequest = (this.imgnrRequest ?? 0) + 1; // An older image that is still loading is not shown anymore
                if (!hasCompareControls) {
                    this.persistedRefData = null;
                } else if (!this.isPinned && this.persistedImageData) {
                    this.persistedRefData = this.persistedImageData;
                }
                this.persistedImageData = images[0];
                this.imgnrLastToken = images[0].token;
                if (hasSaveControls) {
                    if (!this.properties.imgnr_history_off) this.imgnrHistory = addToHistory(this.imgnrHistory, images);
                    raiseCounter(this, info.current_counter);
                }
                storeImages(this);

                this.updateUIState?.();
                ensureImageExists(this);
                setNodeSizeToImage(this);
                if (this.imgnrHistory?.length) removeExpiredImages(this);
            };

            /** The server memory has a limit, so it can drop images before the list is full. */
            async function removeExpiredImages(node) {
                try {
                    const checked = node.imgnrHistory;
                    const available = await getAvailable(checked);
                    if (available.length === checked.length) return;
                    // The list can have changed while waiting
                    node.imgnrHistory = node.imgnrHistory.filter(image => available.includes(image) || !checked.includes(image));
                    storeImages(node);
                    ensureImageExists(node);
                } catch (e) {
                    console.warn("[IMGNR Preview] Could not check the history", e);
                }
            }

            /** Shows an image of the history, or uses it as the reference. */
            nodeType.prototype.imgnrUseFromHistory = async function (image, asReference) {
                const request = this.imgnrRequest = (this.imgnrRequest ?? 0) + 1;
                let isLoaded = false;
                try { isLoaded = await loadImage(image); }
                catch (e) {
                    console.error("[IMGNR Preview] Could not load the image", e);
                    return; // The server may be back later, so keep it in the list
                }
                if (request !== this.imgnrRequest) return storeImages(this); // Something else was chosen meanwhile

                if (!isLoaded) {
                    this.imgnrHistory = this.imgnrHistory.filter(i => i !== image);
                    this.imgnrRefresh();
                    if (this.dimsLabel) this.dimsLabel.textContent = "That image is no longer in memory";
                    return;
                }
                if (asReference) {
                    this.persistedRefData = image;
                    this.isPinned = true; // Otherwise the next run replaces it
                } else {
                    this.persistedImageData = image;
                }
                this.imgnrRefresh();
                setNodeSizeToImage(this);
            };

            /** Call this after setting persistedImageData from outside, for example after swapping nodes. */
            nodeType.prototype.imgnrRefresh = function () {
                storeImages(this);
                this.updateUIState?.();
                ensureImageExists(this);
            };

            // --- 8. HANDLE BYPASS/MUTE STATE VISUALS ---
            const onDrawBackground = nodeType.prototype.onDrawBackground;
            nodeType.prototype.onDrawBackground = function (ctx) {
                onDrawBackground?.apply(this, arguments);

                if (this.previewContainerElement) {
                    if (this.lastMode !== this.mode) {
                        this.lastMode = this.mode;
                        // LiteGraph.NEVER = 2 (Mute), LiteGraph.BYPASS = 4 (Bypass)
                        if (this.mode === 2 || this.mode === 4) {
                            this.previewContainerElement.style.opacity = "0.5";
                            if (this.glassPane) this.glassPane.style.display = "block";
                        } else {
                            this.previewContainerElement.style.opacity = "1";
                            if (this.glassPane) this.glassPane.style.display = "none";
                        }
                    }
                }
            };
        }
    },
});