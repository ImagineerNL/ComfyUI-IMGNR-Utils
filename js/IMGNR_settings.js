// IMGNR-Utils/js/IMGNR_settings.js

import { app } from "../../scripts/app.js";

const PREFIX = "IMGNR";

// Helper to trigger live update
const triggerRefresh = () => {
    if (window.IMGNR_REFRESH_SPLIT_SCREEN) {
        window.IMGNR_REFRESH_SPLIT_SCREEN();
    }
};

app.registerExtension({
    name: "IMGNR.Settings",
    // ComfyUI adds these while loading this file, so before any setup() of the other files reads them
    settings: [

        // =========================================================
        // HEADER 
        // =========================================================

        {
            id: `${PREFIX}.IMGNR.2`,
            name: "Howto / Suggestions / Issues:",
            type: (name, setter, value) => {
                const tr = document.createElement("tr");
                tr.innerHTML = `
                    <td colspan="2">
                        <div style="display: flex; justify-content: space-between; align-items: right; width: 100%;">
                            <a href="https://github.com/ImagineerNL/ComfyUI-IMGNR-Utils" target="_blank" style="color: #08B5A7; text-decoration: underline;">GitHub Repository</a>
                        </div>
                    </td>
                `;
                return tr;
            },
        },

        {
            id: `${PREFIX}.IMGNR.1`,
            name: "Included Nodes:",
            type: (name, setter, value) => {
                const tr = document.createElement("tr");
                tr.innerHTML = `
                    <td colspan="2">
                        <div style="display: flex; justify-content: space-between; align-items: start; width: 100%;text-align: right; color: #08B5A7;">
                            Split Screen View<br>
                            Catch and Edit Text<br>
                            Preview Image (No Save)<br>
                            Preview Image (Ad-Hoc Save)<br>
                            Preview Compare Lastgen<br>
                            Node Matcher (U Might Have A Node For That)<br>
                            DIY Nodes and DIY Node Writer<br>
                            ABBA Switch<br>
                            Filename from Node
                        </div>
                    </td>
                `;
                return tr;
            },
        },

        // =========================================================
        // SECTION: SPLIT SCREEN
        // =========================================================

        {
            id: `${PREFIX}.SplitScreen.EnableInteraction`,
            name: "Enable Right Pane Interaction",
            tooltip: "Enables interacting with the right pane, same as left pane (Experimental, needs re-opening SplitScreen)",
            type: "boolean",
            defaultValue: false,
            onChange: triggerRefresh
        },

        {
            id: `${PREFIX}.SplitScreen.CloneBgColor`,
            name: "Right Pane Background (Hex)",
            tooltip: "Background Tint for the Right Pane (needs re-opening SplitScreen)",
            type: "text",
            defaultValue: "#141414",
            onChange: triggerRefresh
        },

        {
            id: `${PREFIX}.SplitScreen.LabelColor`,
            name: "Bottom Label Color (Hex)",
            tooltip: "Bottom Label Color (needs re-opening SplitScreen)",
            type: "text",
            defaultValue: "#ceff00",
            onChange: triggerRefresh
        },

        {
            id: `${PREFIX}.SplitScreen.LabelSize`,
            name: "Bottom Label Size (px)",
            type: "slider",
            attrs: { min: 8, max: 24, step: 1 },
            defaultValue: 10,
            onChange: triggerRefresh
        },

        {
            id: `${PREFIX}.SplitScreen.RememberPosition`,
            name: "Remember Split Line Position",
            tooltip: "Stores the Split Line position in the workflow and restores it. If switched off, the line starts in the middle.",
            type: "boolean",
            defaultValue: true,
        },

        {
            id: `${PREFIX}.SplitScreen.LineColor`,
            name: "Split Line Color (Hex)",
            type: "text",
            defaultValue: "#08B5A7", 
            onChange: triggerRefresh
        },

        {
            id: `${PREFIX}.SplitScreen.LineWidth`,
            name: "Split Line Width (px)",
            type: "slider",
            attrs: { min: 1, max: 20, step: 1 },
            defaultValue: 4,
            onChange: triggerRefresh
        },

        {
            id: `${PREFIX}.SplitScreen.Enabled`,
            name: "Enable Split Screen",
            tooltip: "Enables Split Screen functionality in Top Menu Bar. Note: can have impact on performance. Not compatible with Nodes 2.0: the button is hidden while Nodes 2.0 is on. (Requires Reload of page)",
            type: "boolean",
            defaultValue: true,
        },


        // =========================================================
        // SECTION: UMightHaveANodeForThat
        // =========================================================

        {
            id: `${PREFIX}.UMHANFT.DebugNodeName`,
            name: "Debug Match Node (Title or S&R Name)",
            tooltip: "If Debug is enabled, specifically log scoring details for nodes matching this text (e.g., 'LoadEmbedding'). Leave empty to just see top results.",
            type: "text",
            defaultValue: "",
        },

        {
            id: `${PREFIX}.UMHANFT.DebugEnabled`,
            name: "Debug Logic to Console",
            tooltip: "Outputs detailed scoring info to the main console window.",
            type: "boolean",
            defaultValue: false,
        },

        {
            id: `${PREFIX}.UMHANFT.MaxAlternatives`,
            name: "Max Suggestions",
            type: "slider",
            attrs: { min: 1, max: 50, step: 1 },
            defaultValue: 15,
        },

        {
            id: `${PREFIX}.UMHANFT.MinScore`,
            name: "Minimum Match %",
            type: "slider",
            attrs: { min: 0, max: 100, step: 5 },
            defaultValue: 50,
        },

        {
            id: `${PREFIX}.UMHANFT.StrictConnected`,
            name: "Match only to already Connected Input/Output Types",
            type: "boolean",
            defaultValue: false,
        },

        {
            id: `${PREFIX}.UMHANFT.StrictMatch`,
            name: "Require ALL Input/Output Types to Match alternative",
            type: "boolean",
            defaultValue: false,
        },

        {
            id: `${PREFIX}.UMHANFT.ScoringType`,
            name: "Scoring Display",
            type: "combo",
            options: ["Percentage", "Raw Score"],
            defaultValue: "Percentage",
        },

        {
            id: `${PREFIX}.UMHANFT.Enabled`,
            name: "Enable UMightHaveANodeForThat",
            tooltip: "Enables Rightclick contectmenu item UMightHaveANodeForThat on nodes to search for matching alternatives. Great when missing nodes in downloaded Workflows. (Requires Page Reload)",
            type: "boolean",
            defaultValue: true,
        },

        // =========================================================
        // SECTION: NODE SWAPPING & UX
        // =========================================================
        
        {
            id: `${PREFIX}.UX.EnableContextMenu`,
            name: "Enable 'Swap Save/Preview Image' ContextMenu Override",
            tooltip: "Enables the right-click menu option to quickly swap between Core and IMGNR Preview/Save nodes.",
            type: "boolean",
            defaultValue: true,
        },

        {
            id: `${PREFIX}.UX.ZoomToFit`,
            name: "Zoom To Fit on Workflow Load",
            tooltip: "Automatically zooms and centers the canvas to fit all nodes when a workflow is opened (not when switching between open workflows).",
            type: "boolean",
            defaultValue: false,
        },

        // =========================================================
        // SECTION: IMGNR ToSVG-Potracer
        // =========================================================

        {
            id: `${PREFIX}.You Might Also like`,
            name: "Image to smooth BW Vectors using Potracer with ToSVG-Potracer",
            type: (name, setter, value) => {
                const tr = document.createElement("tr");
                tr.innerHTML = `
                    <td colspan="2">
                        <div style="display: flex; justify-content: space-between; align-items: right; width: 100%;">
                            <a href="https://github.com/ImagineerNL/ComfyUI-ToSVG-Potracer" target="_blank" style="color: #08B5A7; text-decoration: underline;">ToSVG Potracer on GitHub.</a>
                        </div>
                    </td>
                `;
                return tr;
            },
        },
    ]
});
