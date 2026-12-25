# ComfyUI-IMGNR-Utils *In fieri* <!-- omit from toc -->

**A Quality-of-Life node pack designed to solve specific annoyances, reduce clicking, and keep your workflow clean.**

> **Philosophy:**
>
> * Don't re-invent the wheel.
> * Make ComfyUI easier to use, not harder.
> * Solve actual workflow bottlenecks and annoyances.
> * Minimal Change, Maximum Effect.
> * ZERO new requirements to mess up your install

---

## Contents <!-- omit from toc -->

- [🛠️ The Utilities](#️-the-utilities)
  - [1. Split Screen View](#1-split-screen-view)
  - [2. Catch \& Edit Text](#2-catch--edit-text)
  - [3. Preview Image (No Save)](#3-preview-image-no-save)
  - [4. Preview Image (Ad-Hoc Save)](#4-preview-image-ad-hoc-save)
  - [5. Preview Compare Lastgen](#5-preview-compare-lastgen)
  - [6. Node Matcher ("U Might Have A Node For That")](#6-node-matcher-u-might-have-a-node-for-that)
  - [7. DIY-Nodes (Previously Txt2Combo nodes)](#7-diy-nodes-previously-txt2combo-nodes)
  - [8. ABBA Switch](#8-abba-switch)
  - [9. Filename from Node](#9-filename-from-node)
- [📥 Installation](#-installation)
- [📋 ChangeLog (V3.5.0)](#-changelog-v350)
- [🧪 Running the tests](#-running-the-tests)
- [⚠️ Disclaimer, Credits, License](#️-disclaimer-credits-license)
  - [Credits \& Inspiration](#credits--inspiration)
  - [Definitely worth checking out](#definitely-worth-checking-out)
  - [License](#license)

---

## 🛠️ The Utilities

### 1. Split Screen View

**Dual viewports for large workflows.** *(**NOT!!** Nodes 2.0 compatible: the button is hidden there)*

Adds a "Split Screen" toggle to the main toolbar, allowing you to view two independent areas of the same workflow simultaneously.

* **Independent Navigation:** Zoom in on a control group in the Left Pane while watching the results in the Right Pane.
* **Shared Graph:** Moving a node in one view moves it in the other.
* **State Saving:** Remembers your split position and camera coordinates in the workflow metadata.
* *(Experimental)* Toggle interaction on/off for the secondary view.

![Split Screen Icon](img/split_screen_icon.png) *(Shift+Click icon for settings)*

![Example SplitScreen](img/SplitScreen_1.png)

[Example SplitScreen Video](img/SplitScreen.mp4)

---

### 2. Catch & Edit Text

**Manual control for generated prompts.** *(Nodes 2.0 compatible)*

Often, AI-generated prompts (e.g., from dynamic prompt nodes) are *almost* perfect but need a human touch. A little change of words, removing some nonsense, etc. Or maybe you now want a *blue* car instead of a *red* one. You don't need an completely new generated prompt for that, costing valuable resources and possibly rated API calls. 
This `Catch & Edit Text` node shows text being created by a previous node and enables editing the text for subsequent runs.

* **Edit & Continue:** After the initial run, tweak the text in the box, and continue processing.
* **Save Resources:** When editing, the previous generator does not run, to prevent wasted API calls or regeneration.
* **Visual Clarity:** toggle to show selected mode on node header.(Green=Pass input, Yellow=Mute, Red=Block)

**Modes (`action` switch):**

* **`use_input`**: Passes the incoming text through unchanged. (overwrites the text box with newly generated content, ready to edit)
* **`use_edit_mute_input`**: Uses your edited text. The connected node does not run, unless another node also needs it.
* **`use_edit_block_inputnode`**: Only shown in existing workflows that already use it. Uses your edited text and mutes the connected node itself, for all nodes that use it.

![Catch Edit Text Workflow](img/Catch_Edit_Text_V2.gif)

---

### 3. Preview Image (No Save)

**A true disposable preview.** *(Nodes 2.0 compatible)*

Standard "Preview Image" nodes save files to your `ComfyUI\temp` directory, which persists until the server restarts. This node sends the image directly to your browser memory without writing to the disk.

* **Zero Clutter:** On page reload, the image is gone.
* **Privacy:** No residual files left on the server.
* **Flexible:** Supports resizing options, RGBA images, and masks.

---

### 4. Preview Image (Ad-Hoc Save)

**Preview now, save later.** *(Nodes 2.0 compatible)*

Behaves like the "No Save" node by default (images are disposable), but gives you the option to save specific successful generations without re-running the workflow.

* **Manual Save:** Click the button to save the current image immediately.
* **History:** Shows the last 10 images as thumbnails. Click one to view it, and save it with its own workflow. All images of a batch are in the list. Saved images have a check mark. *Turn off* stops adding images, for this node only, and is saved with the workflow. *Hide* only hides the thumbnails.
* **Filename before saving:** Shows the name that *Save Now* or the next autosave will use, and warns if the file already exists.
* **Auto-Save Toggle:** Switch `autosave` to true to save every run automatically.
* **Filename Sync:** Supports `filename_prefix` and `counter` inputs to keep multiple Ad-Hoc save nodes (e.g., Original vs. Upscaled) in sync with the same index number.

**Good to know** *(also for Preview Compare Lastgen)*:

* **Counter:** With `autosave` and `add_counter` on, the counter goes up by 1 for every queued run, so queued runs never share a number. Cancelled, failed or skipped runs leave a gap. Runs through the API use the number they were sent with.
* **Linked counter:** The node can't raise a number that comes from another node. Set that number node to `increment`. Clicking *Save Now* twice then uses the same number twice, so `overwrite` decides what happens.
* **Overwrite:** Replaces an existing file with the same name. If off, `_001` is added. To replace image 5, set the counter back to 5.
* **Batches:** Autosave saves all images of a batch: `ComfyUI_00005_01.png`, `ComfyUI_00005_02.png`. *Save Now* saves only the image that is shown, without an image number.
* **Same image again:** If neither the image nor the filename settings have changed, autosave does not save it a second time (`ALREADY SAVED`).
* **Save Now uses the current values**, also for fields linked from a DIY node, a primitive node or another save node. For links from other types of nodes it uses the value of the last run, and says so in the status. If you changed a linked choice after the run, the filename can describe settings that did not make that image. The embedded workflow still has the real settings.
* **Output folder:** Images can only be saved inside the ComfyUI output folder. Subfolders are fine.
* **Memory:** Previews are kept in server memory, 256 MB at most for all nodes together. The oldest ones are removed first, so with large images the history can be shorter than 10. A batch of more than 10 images makes the list longer, up to 50. The list is empty after reloading the page.
* **Names with node values:** Works the same as in the [ComfyUI save nodes](https://blenderneko.github.io/ComfyUI-docs/Interface/SaveFileFormatting/): `%Empty Latent Image.width%`, `%date:yyyy-MM-dd%`. If several nodes have the same name, the first one is used. To choose one, set `Node name for S&R` in the properties of that node. For autosave, values such as `%KSampler.seed%` are filled in when the workflow runs, so the name shows them as they are until then.

![Ad-hoc Save Example](img/AdhocSave.png)

---

### 5. Preview Compare Lastgen

**Compare your image against last run.** *(Nodes 2.0 compatible)*

Partly a clone of Ad-hoc Save, but has comparison tools built in. Regular A/B compare already exists as nodes; this one compares against previous generated image. 

* **Preview Ad-hoc Plus:** Same features, and more.
* **Compare against last Gen:** Easy slider to compare with reference and see the differences with new seed or new prompt.
* **Pick a reference:** Shift+click an image in the history to compare with that one. It is locked, so new runs don't replace it.
* **Blink and workflow info:** Quick blink the reference for 'at a glance' comparison. Check the workflow info for changes in the workflow.

![Preview Compare Lastgen Example](img/Compare_Lastgen_1.png)

---

### 6. Node Matcher ("U Might Have A Node For That")

**Stop installing duplicate node packs.** *(Nodes 2.0 compatible)*

When loading workflows from CivitAI or Reddit, you often see missing nodes. This utility helps you find equivalent nodes you **already have installed** based on inputs, outputs, and functionality.

* **Usage:** Right-click any node (missing or existing) to see a ranked list of alternatives.
* **Replace or place:** Click a result to choose. *Replace* moves the links to the new node and copies values with the same name. The old node stays, muted, and a list shows what you still have to connect or copy by hand. *Place next to it* only adds the node.
* **Smart Matching:** Matches based on Name, S&R Name, Inputs, and Outputs.
* **Core Awareness:** Identifies standard ComfyUI nodes as `*(Core)` to help you reduce dependencies.
* **Settings:** Tweak search sensitivity in `ComfyUI Settings > IMGNR`.

| Right-Click Menu | Ranked Results |
| :---: | :---: |
| ![Menu](img/UMightHaveANodeForThat_1.png) | ![Results](img/UMightHaveANodeForThat_2.png) |

> ***NOTE:*** As not all nodes have clear descriptions and input/output, the matching is based on 'name', 'S&R name', 'inputs' and 'outputs'. It could therefor also rank nodes that are actually different. But it could also rank nodes that don't *seem* to match, but actually *do*.

---

### 7. DIY-Nodes (Previously Txt2Combo nodes)

**Build your own dynamic nodes** *(Nodes 2.0 compatible)*

Create your own nodes using simple text files. This is ideal for prompt styles, camera models, or frequently used settings.
You can use comboboxes, `STRING`, `TEXTBOX`, `INT`, `FLOAT` and even `concat` different combinations, all in one node, tailored to your needs.

* **Create:** Use the `DIY Node Writer` node (or edit files in `User/IMGNR-Utils/DIY-nodes`) to create and maintain your custom combonodes.
* **Connect:** Link your DIY node outputs to be the input for any node.
* **Use:** Fill in the fields, or Select your value from the dropdown.
* **Write:** The Writer only writes a file when you press `Write File`, not when the workflow runs. New nodes can be used right away.

![DIY Usecase](img/Txt2Combo_Usecase.gif)

**Advanced Features:**

* **Multi-Combo:** Use brackets `[Section Name]` in your text file to create one node with multiple dropdowns and outputs.
* **Inspect:** Connect the Writer `inspect`-output to an existing combo input on *any* node to import its values into the editor box to then cherrypick and make your custom list.[^1]

* **Default value:** `[Width=int;default=1024]` sets the start value of a field. For a dropdown, use the name of an item.
* **Next or random item per run:** `[Style;control=true]` adds the ComfyUI option to use the next, previous or a random item for every queued run. It starts on `fixed`.
  * This adds a field to the node. Adding it to a file that you already use can shift the values of the sections below it in saved workflows, so check those.
  * *Save Now* uses the item that made the shown image, unless the option is set to `fixed`. Then it uses the current choice.
* **Build your own path:** By combining comboboxes and inputfields you can create your own path for example for consistent file saving.
  * Names such as `%Empty Latent Image.width%` and `%date:yyyy-MM-dd%` in that text are filled in, also if you link it to the `filename_prefix` of a ComfyUI save node such as *Save Image*. This works for text straight from a DIY node or a primitive node, not if another node changes the text in between.
  * Ready-made example: [Save_Filename.txt](./DIY-node-library/Save_Filename.txt), with dropdowns for the date, size, model, seed and more. Copy it to the `DIY-nodes` folder and press `Load New`.

![DIY Usecase](img/DIY-nodes-savedirs.png)

> ***NOTE:***
>
> - Editing items inside existing sections only requires a Refresh (R).
> - New files (Nodes) don't need a restart: `Write File` loads them. For files you copied into the folder yourself, press `Load New` in the Writer. (`filename` --> Node Name: `DIY: Filename`)
> - Changing the `[Sections]` or outputs of an existing file requires a Server Restart to update the node.
> - Two files with almost the same name (`my file.txt` and `my_file.txt`) would become the same node, so the Writer refuses the second one.
> - More examples in the examples folder [DIY-node-library](./DIY-node-library/) or in the Example Workflows in ComfyUI
> - Will try to find missing DIY nodes in the node-library; feel free to submit your own by adding an Issue here. If a file is replaced, the old one is kept as a `.bak` file.

---

### 8. ABBA Switch

**Switch AB to BA** *(Nodes 2.0 compatible)*

Not much to it.... just swap any 2 inputs

* **SWAP** Swap ANY 2 inputs (must be same type; a whole number and a decimal number can be combined)
* **Why** Quickly switch Width/Height, Positive/Negative, etc.
* **Toggle** Toggle the Swap on or off.
  
![ABBA Switch Usecase](img/ABBA_Switch.png)

---

### 9. Filename from Node

**Get the name of the loaded file as text.** *(Nodes 2.0 compatible)*

Connect any output of a node that loads a file: a model, LoRA, VAE, image, video, etc. The data is passed on unchanged, so you can place it between two nodes or next to them.

* **Filename:** `sdxl/style/name.safetensors` becomes `name`. Turn on `include_path` for `sdxl/style/name` (the folder as shown in the loader), and `include_extension` for `name.safetensors`.
* **Nearest file:** If the connected node loads no file, the nodes before it are checked. After a LoRA loader you get the name of the LoRA. For the checkpoint, connect it to the checkpoint loader.
* **More files:** If a node loads several files, such as two text encoders, the names are separated by a comma.
* **In filenames:** Link `filename` to a save node, or to a field of a DIY node to combine it with the date, seed, etc.
* **No name:** The text is empty if there is no file, if a switch node makes it unclear which one is used, or if another node picks the file during the run. The console then shows a message.

---

## 📥 Installation

**Option 1: ComfyUI Manager (Recommended)**

> Search for `ComfyUI-IMGNR-Utils` in the Custom Node Manager.

**Option 2: Manual Clone**

```bash
cd ComfyUI/custom_nodes/
git clone https://github.com/ImagineerNL/ComfyUI-IMGNR-Utils
```

**Option 3: ComfyRegistry**

```bash
  comfy node registry-install ComfyUI-IMGNR-Utils
```

## 📋 ChangeLog (V3.5.0)

| Major | Minor | Notable Changes |
| :-------------: | :-------------: | :------------- |
| | V3.5.0 | New: [Filename from Node](#9-filename-from-node), gives the name of a loaded model, LoRA, image, etc. as text <br> New: history of the last 10 images in Ad-hoc Save and Compare, can be turned off per node <br> New: the filename is shown before saving <br> New: Node Matcher can replace a node and move its links <br> New: DIY dropdowns can use the next or a random item per run (`control=true`), `default=` for DIY fields, new DIY nodes without a restart <br> New: example DIY node `Save_Filename` for filenames with the date, size, model, seed, etc. <br> Autosave: saves all images of a batch, counter goes up for every queued run, skips an image that was already saved, shows an error if saving fails <br> Save Now: uses the current values, also of linked DIY and primitive nodes <br> Saved images show up in Assets > Generated <br> Images can only be saved inside the output folder <br> DIY Node Writer only writes with the button <br> DIY: one bad file no longer stops the pack, edited files are used after a refresh, files with similar names no longer replace each other, restoring keeps a backup <br> Catch \& Edit Text: 'mute' really skips the connected node, 'block' only in existing workflows, loading a workflow no longer changes muted nodes <br> Fix `%Empty Latent Image.width%` and dates in a filename that is linked from a DIY or primitive node to a ComfyUI save node, and standard node titles in our own save nodes <br> `%Node.widget%` follows the ComfyUI rules: `Node name for S&R` works, the first node with that name is used (was: the last one), and `/` or `\` in a value becomes `_` instead of a folder <br> Fix preview images showing up in another workflow, less server memory used by previews <br> Fix Compare: shows all changed prompts and settings <br> Fix swapping nodes: settings and links are matched by name <br> Fix Node Matcher scanning on every right-click <br> Fix dialogs and zoom after every undo; Fix nodes and menus inside subgraphs <br> Split Screen: hidden in Nodes 2.0, 'Remember Split Line Position' works <br> ABBA Switch accepts a whole number with a decimal number <br> `%date:hhmmss%` and `1,920` in DIY files are read correctly |
| | V3.4.0 | New: Rightclick swap SaveImage/PreviewImage node for IMGNR version; Fix Preview Adhoc Save to include variables such as `%date:yyyy-MM-dd%`(also renamed `filename_main` to `filename_prefix` to match standard ComfyUI ); Fix nodes behaviour and coloring when 'disabled' and when zooming |  
| | V3.3.0 | New: Preview Compare Lastgen; New: ABBA Switch; Fix: Preview-no-save now also doesn't save to workflow |
| | V3.2.0 | ❌ Breaking change: Txt2Combo renamed to DIY-Nodes due to extended functionality |
| | V3.1.0 | Expanded on Txt2Combo Nodes, added save, added examples folder [Txt2Combo_Examples](./Txt2Combo_Examples/); toggle for counter in Ad-Hoc Save node.
| V3.0.0 | | Added new Utility [Split Screen View](#1-split-screen-view) ; [Preview Image (Ad-Hoc Save)](#4-preview-image-ad-hoc-save) ; Consolidated Settings file ; UI Fixes and Cleanup/Documentation. |
| | V2.3.0 | Txt2Combo Support for multiple comboboxes in 1 node, Fix: Catch&Edit Text hover showed full inputnode text |
| | V2.2.0 | Fix Issue [#3](https://github.com/ImagineerNL/ComfyUI-IMGNR-Utils/issues/3), [#6](https://github.com/ImagineerNL/ComfyUI-IMGNR-Utils/issues/6) ; Tweaks on Catch \& Edit Text and "Preview Image - No Save", ; New Nodes: [Txt2Combo (Autonodes)](#6-txt2combo-autonodes) ; Added Node Descriptions and tooltips. |
| | V2.1.0 | Fix menu-item showing up unwanted and added menu in ComfyUI Settings for tweaking search/matching |
| V2.0.0 | | Added new Utility: [Node Matcher ("U Might Have A Node For That")](#5-node-matcher-u-might-have-a-node-for-that) |
| V1.0.0 | | Initial Upload |

## 🧪 Running the tests

The tests don't need ComfyUI or extra packages. Run `python -m unittest discover tests` in the main folder of the pack.

## ⚠️ Disclaimer, Credits, License
**Usage:** As with any file you download from the internet: **Use at your own risk**. While tested, this is a personal passion project. Even though I have a degree in IT, I am no programmer by trade. This is a passion project for my own specific usecases and I'm sharing it so other people can benefit from it, the same way as i benefit from other people's work.

### Credits & Inspiration

- [ComfyUI Outputlists Combiner](https://github.com/geroldmeisinger/ComfyUI-outputlists-combiner) by Gerold Mesinger
- [Custom Scripts](https://github.com/pythongosssss/ComfyUI-Custom-Scripts) by Pythongosssss
- [Inpaint Crop&Stitch](https://github.com/lquesada/ComfyUI-Inpaint-CropAndStitch) and [Interactive nodes](https://github.com/lquesada/ComfyUI-Interactive) by Luis Quesada
- [Screen 2 Gif Screenrecorder](https://github.com/NickeManarin/ScreenToGif) by Nicke Manarin for animations in this readme
- [Split Screen Icon](https://thenounproject.com/icon/split-screen-6095990/) by Yudhi Restu Pebriyanto from Noun Project (CC BY 3.0)
  
### Definitely worth checking out

- [ComfyUI Nvidia Docker](https://github.com/mmartial/ComfyUI-Nvidia-Docker) by MMartial
- [LoRaManager](https://github.com/willmiao/ComfyUI-Lora-Manager) by Willmiao
- [Smart ComfyUI Gallery](https://github.com/biagiomaf/smart-comfyui-gallery) by Biagiomaf
- [ComfyUI-ToSVG-Potracer](https://github.com/ImagineerNL/ComfyUI-ToSVG-Potracer), Smooth BW Image to Vector made by me (Shameless self-plug)

### License

This package is mostly licensed under the [MIT license](LICENSE}).

[^1]: *The 'inspect' code is heavily inspired on the `inspect combo` in the `String Outputlist` node of [ComfyUI Outputlists Combiner by Gerold Mesinger](https://github.com/geroldmeisinger/ComfyUI-outputlists-combiner). Therefor, the DIY Node and code is licensed under the [GPL-3.0 license](https://www.gnu.org/licenses/gpl-3.0.txt).*