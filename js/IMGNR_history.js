// IMGNR-Utils/js/IMGNR_history.js
// The list of earlier images in the Ad-Hoc Save and Compare nodes.
// The images stay in server memory. The browser only keeps the thumbnails, the shown image and the reference.

import { api } from "../../scripts/api.js";

const HISTORY_SIZE = 10;

export function toDataUri(blob) {
    return new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result);
        reader.onerror = () => reject(reader.error);
        reader.readAsDataURL(blob);
    });
}

async function fetchDataUri(path) {
    const response = await api.fetchApi(path);
    return response.ok ? await toDataUri(await response.blob()) : null;
}

/** Gets the image from server memory, if the browser does not have it. Returns false if it is no longer there. */
export async function loadImage(image) {
    if (!image.uri) image.uri = await fetchDataUri(`/imgnr/preview/${image.token}`);
    return !!image.uri;
}

export async function loadThumbnail(image) {
    image.thumbnail = await fetchDataUri(`/imgnr/preview_thumbnail/${image.token}`);
}

/** Adds the images of a run at the end. The oldest ones are dropped, but all images of the run stay. */
export function addToHistory(history, images) {
    return [...(history ?? []), ...images].slice(-Math.max(HISTORY_SIZE, images.length));
}

/** Frees the memory of images that are not on screen. They can be loaded again. */
export function releaseImages(history, imagesInUse) {
    for (const image of history ?? []) {
        if (!imagesInUse.includes(image)) image.uri = null;
    }
}

/** The part of the list that is still in server memory. */
export async function getAvailable(history) {
    const response = await api.fetchApi("/imgnr/preview_exists", {
        method: "POST", body: JSON.stringify({ tokens: history.map(image => image.token) })
    });
    if (!response.ok) return history;
    const { tokens } = await response.json();
    return history.filter(image => tokens.includes(image.token));
}

// --- THUMBNAILS ---

function getTooltip(image, canSetReference) {
    const lines = [`${image.width}x${image.height}${image.batchSize > 1 ? `, image ${image.batchIndex} of ${image.batchSize}` : ""}`];
    lines.push(image.savedFilename ? `Saved: ${image.savedFilename}` : "Not saved");
    lines.push(canSetReference ? "Click: show\nShift+click: use as reference" : "Click: show");
    return lines.join("\n");
}

function addBadge(parent, text, style) {
    const badge = document.createElement("span");
    badge.textContent = text;
    Object.assign(badge.style, {
        position: "absolute", fontSize: "9px", fontWeight: "bold", lineHeight: "12px", padding: "0 2px",
        color: "#fff", borderRadius: "2px", pointerEvents: "none"
    }, style);
    parent.appendChild(badge);
}

/**
 * Creates the thumbnail strip. Call update() of the result after every change.
 * getState: returns { history, current, reference, isHidden, isOff }
 */
export function createHistoryStrip({ canSetReference, getState, onShow, onSetReference, onTurnOnOff, onToggle, onClear }) {
    const element = document.createElement("div");
    Object.assign(element.style, {
        width: "100%", flexShrink: "0", padding: "2px 4px 4px", boxSizing: "border-box",
        fontSize: "var(--comfy-textarea-font-size)", fontFamily: "Inter, Arial, sans-serif", color: "var(--input-text)"
    });

    const header = document.createElement("div");
    Object.assign(header.style, { display: "flex", alignItems: "center", gap: "5px" });
    const title = document.createElement("span");
    title.style.flex = "1";
    header.appendChild(title);
    const addButton = (text, tooltip, onClick) => {
        const button = document.createElement("button");
        button.textContent = text;
        button.title = tooltip;
        Object.assign(button.style, {
            cursor: "pointer", borderRadius: "4px", padding: "2px 8px", font: "inherit", color: "var(--input-text)",
            background: "var(--component-node-widget-background)", border: "1px solid var(--component-node-border)"
        });
        button.onclick = onClick;
        header.appendChild(button);
        return button;
    };
    const onOffButton = addButton("Turn off", "", onTurnOnOff);
    const toggleButton = addButton("Hide", "Show or hide the thumbnails", onToggle);
    const clearButton = addButton("Clear", "Empties the list. The shown image and the reference stay.", onClear);
    element.appendChild(header);

    const strip = document.createElement("div");
    Object.assign(strip.style, { display: "grid", gridTemplateColumns: "repeat(auto-fill, 38px)", gap: "4px", marginTop: "4px" });
    element.appendChild(strip);

    const update = () => {
        const { history, current, reference, isHidden, isOff } = getState();
        const hasList = !isOff && history.length > 0;
        title.textContent = `History: ${isOff ? "off" : history.length}`;
        onOffButton.textContent = isOff ? "Turn on" : "Turn off";
        onOffButton.title = isOff ? "Add new images to the list again. Earlier images come back too."
            : "Stop adding new images to the list. Images that are in it are kept.";
        toggleButton.style.display = clearButton.style.display = hasList ? "" : "none";
        toggleButton.textContent = isHidden ? "Show" : "Hide";
        strip.style.display = hasList && !isHidden ? "grid" : "none";

        strip.replaceChildren();
        if (!hasList) return;
        for (const image of history) {
            const button = document.createElement("button");
            button.title = getTooltip(image, canSetReference);
            Object.assign(button.style, {
                position: "relative", width: "38px", height: "38px", padding: "0", overflow: "hidden", cursor: "pointer",
                borderRadius: "4px", background: "var(--component-node-widget-background)",
                border: `2px solid ${image === current ? "var(--input-text)" : "transparent"}`
            });
            if (image.thumbnail) {
                const img = document.createElement("img");
                img.src = image.thumbnail;
                img.draggable = false;
                Object.assign(img.style, { width: "100%", height: "100%", objectFit: "cover", display: "block" });
                button.appendChild(img);
            }
            if (canSetReference && image === reference) addBadge(button, "REF", { left: "0", top: "0", background: "#1d7a33" });
            if (image.savedFilename) addBadge(button, "\u2713", { right: "0", bottom: "0", background: "#0b6b3a" });
            button.onclick = (e) => {
                if (canSetReference && e.shiftKey) onSetReference(image);
                else onShow(image);
            };
            strip.appendChild(button);
        }
    };
    update(); // The button to turn it off is there before the first run
    return { element, update };
}
