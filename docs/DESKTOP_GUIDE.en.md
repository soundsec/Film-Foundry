# Desktop User Guide

[中文](DESKTOP_GUIDE.md) · [Technical reference](REFERENCE.en.md) · [Examples & recipes](SHOWCASE.en.md) · [Project home](../README.en.md)

This guide covers desktop installation, the gallery and single-window workbench, presets, test strips and density probes, export and hardware compute, CLI batch processing, film preparation and capture geometry. See the [Technical Reference](REFERENCE.en.md) for the formation model and complete parameter dictionary, and [Examples & Recipes](SHOWCASE.en.md) for visual comparisons.

## Table of Contents

- [Installation and Launch](#start) · [Personal data and backup](#profile-backup)
- [Workbench, Tasks, Previews, and Controls](#workbench) · [Emulsion layers and grain](#coatings)
- [Saving Work, Automatic Recovery, and Preset Sharing](#preset-sharing)
- [Material, Development, and Scanner Catalog](#presets)
- [Preset Roles and Style Guidance](#preset-details)
- [Scan Tone References](#scan-tones)
- [Dimensions, Quality, Output, and Hardware Compute](#output)
- [Command Line & Batch Processing](#cli) · [Python / IDE Scripts](#scripts) · [Standalone Editors](#editors)
- [Film preparation and workspace overrides](#preparation) · [Light paths, lamps and gain](#scan-light)

---

<a id="start"></a>

## Installation and Launch

### Run from source (Python 3.11+ recommended)

```bash
pip install -r requirements.txt
python run_film_foundry_launcher.py
```

Or create an environment with Conda:

```bash
conda env create -f environment.yml
conda activate film-foundry
python run_film_foundry_launcher.py
```

To open the workbench directly without the launcher:

```bash
python -m film_foundry.tools.run_desktop_gui
```

### Windows portable build

Download the portable package from GitHub Releases, extract the entire ZIP into a new folder and run `FilmFoundry.exe` from that folder. Alpha builds are unsigned and may trigger a Windows SmartScreen prompt.

---

<a id="profile-backup"></a>

## Personal data and backup

Open **Global settings → Personal data & backup**. Settings and user presets default to `%LOCALAPPDATA%\FilmFoundry\user_presets`, and the thumbnail cache defaults to `%LOCALAPPDATA%\FilmFoundry\cache`. Each directory can be set independently. Save and restart to apply the selected profile across the desktop workbench, standalone editors, and CLI.

- **Upgrade or move drives**: When upgrading from 0.5.1, select the `user_presets` folder beside the previous executable to retain existing presets. To move to another drive, select **Copy current profile to another location…**, pick the destination, then save and restart.
- **Backup and restore**: Select **Back up current settings and presets…** to export an `.ffbackup` archive. On another computer, select **Restore backup into a new folder…**, pick the parent folder, then save and restart. Backups include presets, insect silhouettes, resolvable masks, and the gallery index; original photos, work files, and outputs must be backed up separately.
- **Gallery path cleanup**: Under **Global settings → Workspace & library → Manage remembered paths**, select source folders, recent work, or last import folders to remove. **Select unavailable paths** filters unreachable entries; deselect temporarily disconnected removable drives before confirming. Removing a reference leaves files on disk intact.

---

<a id="workbench"></a>

## Workbench and Daily Workflow

### 1. Gallery entry, onboarding, and specialty workflows

- **Start in the gallery**: Import individual files or register source folders (indexed in place without moving originals). Double-click any item for read-only high-resolution viewing, ratings, favorites, and related-artifact inspection; select one or more images and click **Choose material, create work…** to open a workspace. All workspaces and full editors switch inside one main window while preserving drafts.
- **Append photos to the current work**: Click **Add photos…** above the large preview to return to the library, select photos, and click **Add to current work** (use **Import…** first for files outside the library). Double-click a thumbnail to switch the active preview.
- **Darkroom presets (`.ffroom`)**: Export a complete film workflow via **Materials & presets → Save and share darkroom preset…** as a single `.ffroom` file. On the receiving side, select photos in the library, open **Start from preset… → Import preset…**, preview installed presets on the same image, and click **Create work with this preset**; local presets are listed in the left **Darkroom presets** sidebar. Open a 0.5.0 film workspace first to export its setup.
  - **Import validation**: When numeric values can be repaired, the dialog lists each field, its original value, and the proposed default or range limit; select **Use corrections and continue** to accept or cancel to leave current work unchanged. Unknown fields and unsupported format versions reject the entire preset. Missing named base presets must be installed locally first; partial recipes may contain only selected settings.
  - **Compatibility**: Darkroom presets apply to desktop photo jobs; both sides must support the referenced process and have the named base presets installed, and external leak masks must be selected by filename locally. To transfer original photos and progress together, share the full film work package directory.
- **Exposure optics and process switches**: **Exposure optics** on the exposure page adjusts halation threshold, strength, edge compensation, emulsion MTF, and digital artifact suppression (Principle mode edits the stock's optical parameters directly). Black-and-white negative mode sits under **Material & format**, and random bath variation under **Development → Process controls**.
- **First darkroom walkthrough**: On first launch, click **Start walkthrough** in the gallery to step through selection, exposure, development, scanning, and saving on a bundled sample photo. Confirmed parameter edits refresh the sample automatically (or click **Update sample**). Reopen anytime via **Tools → First Darkroom Workflow…**.
- **Drag-and-drop & filters**: An empty gallery offers direct buttons for **Import photos… / Open negative or latent… / Electronic roll darkroom…**, or drop local photos, NPZ files, result records, or folders directly (folders index recursively in the background; open `.fffilm` / `.ffworkspace` directory bundles via *Open existing work…*). Detailed type, family, origin, and rating filters collapse under **Filters**, and batch actions appear once items are selected.
- **Shared toolbar & contextual guide**: Work, File, Materials & presets, FFC2 share codes, and Tools sit on the left; **Settings** and **? Page guide** (`F1`) stay pinned on the right to summarize your source, editable stages, output settings, or completed steps with direct jump buttons.
- **Half-frame darkroom**: Choose **Work → Half-frame darkroom…** and pick frames in film order (two portraits join side by side, two landscapes join top to bottom, or pick **Independent half-frames** for mixed orientations).
  - **Native pair**: Scales two photos into adjacent `18×24 mm` gates (`18 mm` gate on a `19 mm` pitch, leaving ~1 mm in the center and ~0.5 mm at each end) and exposes/develops them together as one negative sharing a single date imprint.
  - **Post pair**: Develops and scans two frames separately before saving a single diptych, or pairs two existing optical NPZ files (preserving existing imprints). In the roll darkroom, select a developed frame and click **Scan pair…** to bring in its adjacent half-frame (1–2, 3–4, and so on).
- **Continue a phone roll on desktop**: After sealing a roll on Android, export its latents from Rolls, keep the `.ffroll.json` manifest beside the exported latent NPZ files, and open it via **Electronic roll darkroom → Import roll…** to inspect frozen stock/reverse-loading flags and choose a desktop bath. Negatives or slides already developed on Android can be opened directly via **Open negative or latent…** in the gallery for read-only scanning.

### 2. Material chooser, three-scene A/B comparison, and favorites

Click **Choose material, create work…** or **Current material → Change…** on the film page. Choose a material family, then search by name or filter by polarity, category (Color, B&W, Special) and source. The [catalog](#presets) includes 17 everyday stocks shared with Android, the desktop Kodachrome-like series and 32 presets across seven experimental material families. Choosing a stock also selects its recommended process and scanner. In the material editor, **Build material…** offers panchromatic, orthochromatic and blue-sensitive B&W templates.

- Open **Darkroom presets…** below the material families to create work with the selected photos. **Pin as A** and **Compare A/B…** sit beside the selected material preview. The 1024-colour chart has red and green at the top corners, blue and black at the bottom corners, and white in the centre.
- **Reference previews & exposure inversion**: Compare presets on either the **24-colour chart**, **1024-colour gradient grid** or **first source photograph** (240 px long edge, fixed seed). If no matching preview is available, the workbench renders a thumbnail from the current recipe. **Invert exposure** above the preview starts off; enabling it inverts RGB channels prior to material exposure—useful for contact-printing positive digital photos onto negative-working paper, cyanotype, or Pt/Pd—and carries into the created workspace. On peel-apart stocks, switch the preview among **receiver print**, **peeled donor**, and (for silver positive/negative pairs) **cleared negative**.
- **Pinned A/B & three-scene view**: Select a stock and click **Pin as A**, then pick another and click **Compare A/B…** to render matched 640 px references (the neutral view follows the medium and uses negative scanning, a light table or front reflection, with a toggle for **Recommended pairing**). Click **Three-scene view** to compare three photographs taken by the project team — **Red fruit and leaves**, **Eaves bell** and **City at night** (each row accepts a custom photo), open any pair for synchronized zoom/pan/region inspection, and click **Select B** to return and apply.
- **Disk thumbnail cache**: Chooser and gallery thumbnails cache locally in SQLite (up to 128 MiB / 2048 entries, LRU eviction) across restarts. Clear anytime under **Settings → Cache & Info → Clear disk thumbnails** without touching originals, media, or saved work.
- **Favorites & recent**: Filter choosers by **All / Favorites / Recent** (up to 512 favorites and 40 recent confirmations, stored by stable ID independent of UI language).

### 3. Tasks, stage bar, and recalculation scope

| Task | Input source | Main output |
| --- | --- | --- |
| Full | Photo or folder | Developed medium and scanned image |
| Develop only | Photo or folder | Reusable developed electronic medium |
| Scan only | Image, developed medium, or scanner raw | New scanned image |
| Expose only | Photo or folder | Undeveloped latent (`.darkroom_latent.npz`) |
| Develop latent | Saved latent archive | Developed medium |

- **Top four-stage bar**: Displays *Exposure & Latent → Development → Observation & Scan → Save & Export*, marking each stage as **Editable**, **Frozen**, **Observe only**, or **Skipped**. Click a card body to inspect controls, click **Set endpoint / Endpoint** on the right to choose where execution stops (the scan endpoint menu also offers *Skip formation, scan image only*), and click the bottom primary button to run formal processing and save.
- **Subtitles & recalculation hints**: Stage subtitles indicate the starting preset or frozen source record; group headers display recalculation scope—**Re-expose**, **Re-develop**, or **Observe only** (cached media skip re-formation when only scan controls change). **Storage & ageing** on the material page refers to film storage history, not file saving.
- **Preserving latents & reusing versions**:
  - Formal development and previews never destroy the source latent; use **Develop again from latent** to try another process while keeping earlier media and scans (legacy latents already marked consumed cannot be redeveloped).
  - Opening a developed medium enters **Medium · Scan**, locking formation controls while exposing **Formation record** and **Related results**.
  - Selecting a saved film scan in the gallery or related results enables **Adjust this scan version**, reopening the source medium with that scan's saved light, curves, color, rotation, and export settings (requires both the scan JSON and original NPZ).
- **Staged development checkpoints**: From a latent workspace, click **Develop in stages** to open an independent checkpoint page, advance via **Run to here & save**, branch eligible upcoming baths in a small dialog, or **Return to last checkpoint** after finishing to explore alternate endings.

### 4. Camera DNG and RAW input

Select `.dng` files directly from the gallery. Desktop decodes black/white levels, camera white balance, and color matrices via `rawpy` / LibRaw into 16-bit linear sRGB before floating-point exposure (ordinary JPEGs enter via the inverse sRGB transfer function).

- **Verified layouts**: Uncompressed and lossless-JPEG Bayer DNG, 3-channel Linear DNG, and single-channel monochrome DNG; other compressions and camera models depend on the installed LibRaw version.
- **Keeping manufacturer color**: To retain a camera's RAW filter, film simulation, or vendor software look, apply it in the vendor's tool and export a 16-bit sRGB TIFF before importing. A dismissible notice appears on first RAW import/processing (with a *Don't show again* option).

### 5. Reverse loading, lens filters, gate insects, and three-color separation

- **Reverse loading (base toward lens)**: Under **Material & Exposure → Single / Batch Exposure → Lens filter & exposure conditions…**, set **Film orientation** to **Base toward lens** (on mobile, enable **Reverse loading** under **Load new film → More loading settings**; CLI: `--film-side base`).
  - **Mirroring & focus shift**: Base-first loading mirrors horizontally by default (or choose **Camera orientation** / **Vertical**; factory edge marks keep film coordinates). **Automatically compensate focus shift** starts off and tracks paraxial residual $d / n$ from support thickness and refractive index (e.g., `125 µm` at `n = 1.48` yields `84.46 µm`, or enter a manual µm shift; defocus scales with taking aperture at equal exposure).
  - **Support transmission & HARMAN RED 125**: Generic reverse exposure attenuates incident light through the unprocessed permanent support ($10^{-D}$ per RGB band, using `clear_support_density_rgb` capped by total base on color negatives and full `film_base_density_rgb` on silver B&W/reversals) plus initial carbon backing. Load the [matched RED 125 reference recipe](../film_foundry/presets/harman_red_125_reference.json) for calibrated stock, standard C41, and fixed scan, or pick **HARMAN RED 125 wedge reference** inside loading controls (CLI: `--film-side base --rear-profile harman_red_125 --rear-mirror horizontal`, optional `--rear-auto-refocus`).
- **Visible-light lens filters**: In the same **Lens filter & exposure conditions…** dialog, pick Yellow, Orange, Red, Green, Blue, Skylight, or custom RGB transmittance percentages. Enabling **neutral-light compensation** restores neutral total exposure while preserving color shifts or B&W tonal separation; disabling it retains true filter light loss (turn off scanner auto-normalization when comparing exposure loss). Selected filters freeze into the latent image.
- **Gate insect silhouette library**: Expand **Gate dirt → Insect library** in the film workspace (or process editor) to hand-draw silhouettes or import transparent PNGs / high-contrast shapes (the `insects` subfolder of your profile), previewing **Small gnat**, **Normal**, and **Large moth** sizes on the full scene and a fixed loupe crop. Click **Use selected shape** and enable **Insects** for exposure; resetting gate identity changes placement and angle, and workspaces/FFC2 codes embed the chosen silhouette.
- **Three-color separation & registration**: Open **Work → Three-Color Separation & Composite** to expose one photo into three R/G/B monochrome negatives, or load three already-developed B&W media in R, G, B order. Switch to **Composite** to adjust per-channel pixel offsets and exposure, then export a 16-bit color PNG, parameter record, and three independently rescannable NPZ files.

```bash
python -m film_foundry.app.cli full scene.jpg scan.png --film-preset monochrome_fine_negative --develop-preset standard_bw_negative --lens-filter orange --filter-compensation
python -m film_foundry.app.cli separations scene.jpg --seed 19 --output Tricolour
python -m film_foundry.app.cli separations red.darkroom_negative.npz green.darkroom_negative.npz blue.darkroom_negative.npz --red-offset 2 0 --output Registered
```

> **Model scope**: The matched RED 125 recipe fits neutral RGB density to the published 135 C41 wedge ([manufacturer data, pp. 2–3](https://ilford.co.jp/photo/wp-content/uploads/2026/09/TDS_HARMAN_-RED125.pdf), 18% gray at ~0.50 D net red density, holding the final reading above $\log_{10} H \approx 3.86$), with estimated blue cross-sensitivity and grain. Lens filters use visible-light linear RGB transmittances and do not model vendor filter spectra, UV, or IR.

<a id="coatings"></a>

#### Emulsion layers, spectral response and grain

New film workspaces start with the stock’s effective response. For stocks with distinct layer data, select **Layered response** under **Material & format** to expose each emulsion separately. Hover over a disabled control to see which data or processing stage it requires. Set **Independent grain per coating** under **Development → Grain & halation**. Both switches are available under **Job model**.

![Film coatings editor with the layer stack and color chart](images/desktop-0.5.0/coatings.en.png)

1. Load **Clear Modern Negative**, open **Material and format → Coatings…**, and select an emulsion. The preview shows the current photograph or a diagnostic target at 240 or 480 px. Edit the selected layer’s R, G and B values individually. Choose **Edit spectrum…** to drag a point or type its coordinates. Release to update the preview, double-click to add a point, or right-click an interior point to remove it. Return to **Coatings** or apply directly. Cancel discards the entire draft. Its speed shifts exposure in EV, its amount sets the initial halide load, and its development rate controls how it responds to the bath. A filter row attenuates light reaching subsequent layers. A support row places the base between emulsions for a double-sided stock.
2. To compare RGB and spectral exposure, keep the baths, scan and seed fixed. The Spectrum menu can build a response from the current stock’s RGB sensitivities or load a measured profile. With spectral lift enabled, custom emulsion sensitivities and filter transmission curves operate over 380–780 nm. RGB exposure uses the RGB weights and filter densities. Both choices retain the authored layer curves.
3. Enable grain during development, then compare **Independent grain per coating** off and on. By default, color film combines a shared texture with fluctuations per color record. Independent grain forms a texture from each emulsion’s retained dye or silver and costs more as layer count increases. A saved layered latent can be developed again with either grain setting. Its exposure records stay fixed.

The work recipe stores the two processing choices. The material stores the layer order and properties and can be edited while using effective records. [See the spectral and grain comparisons](SHOWCASE.en.md#coatings).

**Model scope**

RGB reconstruction estimates incident spectra. Built-in coating values are authored stock designs. Stocks with only whole-film calibration, including the RED 125 reference, use effective records. Mobile uses effective records; develop desktop layered latents on desktop.

### 6. Layout, menus, and experimental material workspaces

- **Top menus**:
  - **Work**: Navigate workspaces (instant film, plates, and printing papers live under *Experimental materials*);
  - **File**: Save/open film workspaces and `.ffworkspace` material workspaces, plus crash recovery;
  - **Materials & Presets**: Preset Manager, full resource editors, and recipe sharing;
  - **Tools**: Medium viewer, material scanning, density/exposure probe, full-scale local preview, shortcuts, and onboarding.
- **Adaptive layout & memory**: Single- and dual-sidebar layouts keep extra space for the preview as windows widen. Splitter widths and histogram/viewing heights persist per layout and can be reset anytime via **Settings → Appearance & Layout → Reset window & panel layout**. Unfocused sliders, spinboxes, and closed combo boxes ignore scroll wheels to prevent accidental edits.
- **Interface size**. Choose Standard or Large under **Global settings → Appearance & layout → Interface size**. The setting applies at the next launch. Text, common controls, and chart labels use shared desktop measurements, with Windows display scaling applied per monitor. Actual-pixel preview zoom has its own control.
- **Control tiers & units**: Development offers **Common / Expected effect / By bath** tiers (each retaining its draft); scanning offers an independent **Show advanced controls** toggle (`F8` toggles the active tier on Develop or Scan). Numeric inputs display unit suffixes (`min`, `°C`, `EV`, `×`) inline with per-control reset buttons.
- **Themes and languages**　Open **Settings → Appearance & Layout** to change the theme and language. Choose Chinese, English or one of the three AI translations in Japanese, French and German. The main workbench keeps your draft. Reopen any separate editors or material pages to use the new language. You can also [import a community translation](TRANSLATING.en.md).
- **Experimental material workspaces**:
  - Loading a source before formation shows a **Source preview · Not exposed** badge. The single-row adaptive step bar underlines the inspected step and marks currently executable steps with **●**; clicking a step inspects parameters without executing.
  - **Peel-apart, integral instant, and daguerreotype** offer **Run standard steps with current parameters** before formation begins (built-in peel-apart stocks default to 180 s transfer), while optional clean-up, gilding, and accident actions live under **Optional interventions**.
  - **Peel-apart negative recovery & brushing**: After separating either of the two silver positive/negative peel-apart stocks, click **Recover negative…** to brush-clean (adjusting radius, strength, hardness, wheel sizing, and holding `Shift` to inspect residual gel/silver loss) or quick-clear the donor on a light table, previewing contact prints via **Paper proof…** before sending the recovered negative directly into photographic paper, cyanotype, or Pt/Pd.
  - **Dye-channel response & live comparison**: In color peel-apart and integral instant studios, open **Material → Dye channel response** to tune R / G / B sensitivity (+1 EV halves required exposure) and post-spread transfer rates; click **Compare adjustments…** to pin the starting material as A while tuning all six parameters live on B, then **Apply B channel settings**.
  - Bright areas of a photograph usually print dark on negative-working paper, cyanotype, and platinum/palladium. Choose **Invert exposure** in the material selector or load an existing negative via **Optical source** to contact-print it. Direct-positive paper uses its own material response.
  - **Save state/medium** and **Export image** remain pinned at the bottom of the preview panel and operate independently.

### 7. Pinned controls, scan framing, and optical dodge/burn

- **Pin controls**: Open **Pin parameters…** from Film **Tools** or Material **Quick setup** to pin frequently used fields into the workbench's **Common** section (saved per family while preserving original units, resets, and freeze rules).
- **Scan base reference & eyedropper**: Enabling **Remove base mask** automatically uses the formed medium's known base (or recorded capture reference on project RAWs). To calibrate manually, open **Observation → Base / Eyedropper…**, pick a 1×1 / 3×3 / 5×5 / 9×9 neighborhood, and click a neutral area in the uninverted capture preview; **Restore automatic reference** reverts anytime.
- **Crop & straighten**: Under **Observation → Crop & Straighten…**, choose free or fixed aspect ratios, toggle guides, straighten up to ±45° (or draw along a horizon edge) with automatic inscribed cropping. Framing applies only to scanned output without altering the underlying medium.
- **Per-frame batch exposure**: Under **Work Settings → Sources / Per-Frame Exposure…**, assign individual relative EV offsets per frame (with optional source-brightness suggestions); formal runs, test strips, resumes, and portable film workspaces retain all offsets.
- **Optical dodge & burn**: Before loading an optical source into paper or another receiving material, open **Dodge / Burn…** to place feathered elliptical, rectangular, or gradient EV masks (overlapping regions add EV). Paper workspaces also provide a 240 px **Paper estimate** preview and approximate Grade 00–5 variable-contrast filter conversions.

### 8. Previews, histograms, probes, and characteristic curves

- **Preview processing** offers Quick preview and Job settings preview. Quick preview lists omitted incidents and spatial responses from the current recipe. Job settings preview uses the selected job algorithm and quality at preview dimensions.
- **Responsive previews**: Auto-refresh is enabled by default. Dragging film sliders produces a fast 320 px draft and refines to the target long edge on release (default 900 px; configurable 480–1600 px and 100–800 ms delay under **Settings → Preview & Recovery**). Queue priority is strictly *interactive preview > test strips > thumbnails*. Right-click the canvas to change viewing backdrop color.
- **Comparison & zoom**: Switch **Single / Side-by-side / Split (drag)**; in Single mode, hold the mouse button or `Space` to inspect the original. `100%` reflects preview pixels—use **Full-Scale Local Preview** to inspect output-resolution grain.
- **Histogram & display clipping**: Supports **Sidebar · Compact** and **Below preview · Wide** layouts with Curve/Bar, Linear/Log, and Outline/Translucent/Solid modes plus any R/G/B/L combination (saved immediately). Corner triangles flag RGB channels hitting display `0 / 255`; click to toggle blue shadow / red highlight overlays (display clipping only, not RAW headroom).
- **Density & exposure probe**: Open **Tools → Density & Exposure Probe** on film pages to read cursor coordinates, display RGB8, optical density D, and per-layer relative $\log_{10} H$ overlaid on the material curve (1×1, 5×5, or 15×15 aperture; `Shift + Click` pins up to 4 points). Experimental materials provide **Viewing Tools → Material Density Probe**.
- **Characteristic curve**: **Characteristic Curve…** runs a real grayscale wedge through your active film recipe to measure RGB optical densities, toe/shoulder points, and average contrast; keep the window open, adjust baths in the workbench, and click **Refresh curve** to re-measure.

### 9. Preview history and customizable shortcuts

- **Preview history (`Ctrl+H`)**: Stores thumbnails of recent successful previews (default 6 per page, 32 MiB shared budget, configurable under **Settings → Preview & Recovery**; in-session only). Pin a fixed reference, hover to inspect parameter diffs, compare via split/side-by-side/hold, and click **Restore selected parameters** to apply (undoable; on experimental materials, older states after process advancement are comparison-only).
- **Keyboard shortcuts**: Customize primary and alternate bindings under **Settings → Shortcuts** (or **Tools → Work Shortcuts…**) with conflict detection and immediate apply:

| Default shortcut | Action |
| --- | --- |
| `Ctrl+Z` / `Ctrl+Y` (`Ctrl+Shift+Z`) | Undo / Redo |
| `Ctrl+S` | Save current work (or material state in standalone window) |
| `F5` | Update preview manually |
| `Ctrl+\` | Cycle Single / Side-by-side / Split comparison |
| `Ctrl+H` | Open preview history |
| `Hold Space` / `Hold Shift+Space` | Peek original / Peek previous preview |
| `Alt+← / →` | Switch film stage page |
| `Ctrl+T` | Open test strip / bracket dialog |
| `Ctrl+0` / `Ctrl+1` | Fit to window / 100% |
| `Ctrl+Enter` | Run formal processing |
| `F1` / `F8` | Page guide / Advanced Develop or Scan controls |

### 10. Test strips, full-scale local preview, and process checkpoints

- **Film test strips (`Ctrl+T`)**: Fix source and random identity to sweep 2–9 linear, geometric, or custom values along one axis—or up to 25 cells on a **2D test strip** (Exposure EV × time/temperature/concentration/contrast) at 480 / 640 / 900 px with synchronized zoom, cropping, and one-click **Adopt selected parameters**.
- **Experimental material test strips**: New sheets preview along standard steps at the chosen long edge; already-formed sheets keep their formation dimensions and test only the active executable step or viewing controls (viewing-only sweeps reuse one formed preview state).
- **Full-scale local preview**: Available from Film **Tools**, Material **Quick setup**, or the side-by-side test-strip window. Computes the recipe at your formal output dimensions (preserving spatial neighborhoods and whole-frame scan statistics), crops the selected region, and displays it at `100%` physical pixels to judge grain and halation (caches up to 32 MiB for quick re-cropping).
- **Material process checkpoints**: Under **Quick setup → Process Checkpoints…**, review completed steps, **Branch from selected step** into a new tab (replaying earlier steps from recorded seeds and parameters), or save the current full-precision state to a `.ffworkspace` directory.

#### Process blocks and node previews

- **Views and canvas**: The film bath editor shares one draft and active bath selection across **List**, **Vertical blocks**, and **Workbench**. Drag empty canvas space to pan and scroll to zoom around the pointer; click **Fit** to frame the entire sequence or click the percentage readout to return to `100%`. Selecting a node displays its parameters below; **Panel left** switches the inspector side and the divider resizes it. Standard sequences and shared chemistry reside under **Process and shared conditions**.
- **Layout and reordering**: Dragging a node body changes canvas position only; **Arrange** aligns nodes in a single row by process order. Under **Custom steps**, reorder baths by dragging the top-right grip onto a target bath or using `Alt + ← / →` (in **Vertical blocks**, drag the block directly or use `Alt + ↑ / ↓`). **Add bath** inserts or duplicates a bath; **Attach operation** adds contact, washing, and related operations, which move with their bath when reordered and stay on the original bath when duplicated.
- **Wire probes and node preview**: In **Workbench** or **Vertical blocks**, click the outgoing wire of any bath (including the final bath) and click the eye icon at the probe tip to inspect the reaction state after that bath. Click another wire to move the probe, or click empty space / press `Esc` to dismiss; selecting a bath and clicking **Preview node** opens the same view. The left menu switches between the initial latent image and each bath endpoint; the right menu switches between RGB composite density and individual chemical pools (brighter pixels indicate larger quantities; select **Metallic silver** across development and bleach nodes to inspect bleaching).
- **Branching from steps and baths**:
  - Under **Quick setup → Process checkpoints…**, enable **Workbench**, select a completed step, and click **New branch** to open an independent tab stopped at that step while keeping fixing and washing intact on the original tab.
  - Under **Film reaction stages**, enable **Workbench**, select a reaction inside an editable subsequent bath, and click **Branch bath…** to alter that bath's conditions and save a separate checkpoint without modifying the original archive. When a bath contains multiple reactions, edits apply to the bath as a whole.
- **Roll arrangement and frame re-exposure**: **Roll darkroom → Process editor…** opens in **Workbench**. Before developing a sealed roll, select an exposed frame and click **Preview whole frame…** for a 640 px forecast. After development, select a frame and click **Re-expose frame** to project the optical master onto film, paper, or another material. **Projection scale** ranges from `1×` to `16×` (`2×` maps the central half of width and height across the receiver); framing can be inspected in **Dodge / burn…**.
- **Preview and model scope**: Node coordinates and zoom persist only for the current editing session. Node previews compute from the active photo, latent, or built-in chart up to 480 px on the long edge; the density view uses fixed white illumination. Previews neither commit drafts nor advance rolls and are discarded on close. Projection scale adjusts the centered crop only; receiver exposure is set by EV and time without modeling magnification-dependent lens light loss.

### 11. Running tasks and completion

- Output directories are confirmed only when execution starts (defaulting to a timestamped subfolder under `outputs/YYYY-MM-DD/`).
- Active runs lock task type, sources, and paths while keeping parameter controls editable for the next run. The footer shows stage number and progress; clicking the primary button requests cooperative cancellation, and interrupted batches offer **Resume batch…**.

---

<a id="preset-sharing"></a>

## Saving Work, Automatic Recovery, and Preset Sharing

### Manual saves, crash recovery, and fault logs

- **Manual saves**: Portable film workspaces, electronic rolls, staged development checkpoints, and `.ffworkspace` material directories each serve distinct stages; saving parameters and source references does not save mid-bath chemical states.
- **Automatic recovery (`File → Restore Last Work…`)**: Checks valid parameters every 5 seconds and atomically updates `desktop_recovery/last_work.json` (configurable 1 / 3 / 5 rotating slots under **Settings → Preview & Recovery**). After an unexpected exit, the previous slot freezes and offers **Restore** or **Ignore** in the gallery (starting new work first archives the unresolved slot under **File → Unrecovered Work**).
  - **Scope**: Stores task settings, recipes, source references, and valid uncommitted drafts—**never original images, large arrays, preview caches, or unsaved intermediate media**.
- **Fault logs**: Main/worker exceptions rotate in `desktop_recovery/desktop.log` (native faults in `native-fault.log`), containing no image data and never uploaded.

### Preset Manager and selective FFC2 sharing

Choose **FFC2 share codes** at the top of the library or workbench to enter a code, share the current film recipe, or share selected presets from the preset library. You can save a received recipe before opening a film job.

Under **Materials & presets → Preset library**, you can search and filter materials, bath solutions, development processes, scanners, and exposure/edge presets. You can also edit a copy of a built-in preset.

- **Share current / Share selected**: Supports multiple presets of the same type. For older Android builds, enable **Legacy single recipe**, select one item per category, and save an `.ffc2` file. Materials carry their complete coating stack; standalone edge layouts use `FFPL2:`. [Phone workflow and execution scope](MOBILE_GUIDE.en.md#baths-and-recipes)
- **Selective import**: Independently check **Keep in my presets** and **Apply to current work** per item (default Keep only; duplicates auto-number; frozen stages allow Keep only). Processes embed their bath solutions and do not rely on matching local filenames.

#### Offline short codes and recipe files (FFS2 / FFS1 / FFC2)

- **GUI**: Select entries in **Share presets** and click **Copy code**. When the short code exceeds 400 characters, copying is disabled and **Save share file** stores the entire selection in a single `.ffc2` file; special stocks must be selected together with their paired processes.
- **CLI**: Run `share-config encode recipe.json` to emit a code, `share-config shorten file.ffc2` to shorten an existing recipe (pass `--stage film|develop|scanner` for a single stage), or `share-config expand CODE` to restore `FFC2`. All three commands cap text output at 400 characters and accept `--save-ffc2 path.ffc2` to write the complete selection to disk.
- **Encoding and compatibility**: `FFS2:` uses ASCII letters, digits, hyphens, and underscores; historical long codes and `FFS1:` codes with Chinese characters remain readable. Send a complete `.ffc2` file when the recipient lacks a matching baseline.

<a id="preset-screens"></a>

<details>
<summary>View the preset library and import controls</summary>

![Preset library](images/desktop-0.5.0/presets.en.png)

![Keep and Apply controls for each imported item](images/desktop-0.5.0/receive.en.png)

</details>

---

<a id="presets"></a>

## Material, Development, and Scanner Catalog

### Kodachrome-like stocks, storage lots, and silver deposition

- **Kodachrome-like family**: Desktop includes 11 Kodachrome-like slide stocks; 10 appear by default and enabling **More film variants** reveals the 64 remjet stock. Selecting a stock displays its recommended exposure index (EI) and process. Comparing 25, 64, and 200 uses one source photo exposed at each stock's recommended EI with its recommended process and one shared neutral scan; comparing baths reuses one saved latent image while varying only the process recipe. The family models historical mechanisms, and commercial product-specific color and density responses await independent calibration.
- **Storage lots**: Record starting dates, storage conditions, and intervals for materials or solutions in the storage lots dialog. Splitting a bottle creates a child lot to track each bottle separately; reopening saved work resumes from the last recorded interval.
- **Silver-deposition supply**: To configure silver deposition in older accident recipes, set **Plating bath silver (mg/L)** and **Reducing equivalents (mmol/L)** in the process editor. Legacy exhausted monobath and kelp light-leak files retain their original deposition strength; selecting the corresponding preset from the current catalog loads its supply parameters as well.

### New materials in Windows 0.5.3

To compare the two black-and-white stocks, use [Red fruit and leaves](images/fruit-and-leaves.jpg) with the recommended processes. Keep the exposure compensation and neutral B&W scan settings the same.

| Material | Recommended process | Usage |
| --- | --- | --- |
| Kodak TRI-X 400 | D-76 stock | Panchromatic film. Compare the gray levels of the fruit and leaves. |
| FOMA Ortho 400 | Microphen stock | Orthochromatic film. Red objects generally appear darker in the positive scan. |
| Silver Stripe 135 | Standard B&W negative | Open Film preparation, change the stripe spacing and expose the image again. |
| Ilfochrome Classic | P30 silver dye bleach | Choose the stock from the paper tab. Print from a developed slide by transmitted light, then view the paper with the neutral reflection scan. |

### Shared film stocks and desktop presets

The table below lists the **17 everyday stocks** shared by Windows 0.5.3 and Android 0.2.2. In addition to the slide stocks above, the desktop app offers **32 presets** across seven non-film material families and **six standard scanner presets**. Enable **More film variants**, **Show more style variants** or **Show more bath recipes** to explore more options.

| Film category | Daily stocks (17) |
| --- | --- |
| Negative · Color | Clear Modern, Warm Consumer, Vivid Balanced, Soft Shoulder Portrait, Blue Phoenix · HARMAN Phoenix II D55 |
| Negative · B&W | Fine Grain, Documentary Midtone, High Contrast (CLI key `monochrome_push`) |
| Negative · Special | Cyan Shadow Warm Highlight, B&W negative · Orthochromatic response, B&W negative · Blue-sensitive response |
| Reversal · Color | Standard Reversal, Vivid |
| Reversal · B&W | Neutral Fine, Hard Coarse |
| Reversal · Special | Amber Warm, Cobalt Cool |

**Soft Shoulder Portrait** gives cheeks and foreheads a warm blush with a broad highlight shoulder for smooth roll-off on skin and pale clothing. **Documentary Midtone** sits between Fine Grain and High Contrast in contrast and silver grain strength for everyday street work, while **Orthochromatic** and **Blue-sensitive** reproduce red-blind and blue-only monochrome spectral separation.

| Experimental family | Built-in presets (32 total) |
| --- | --- |
| Peel-apart (6) | Colour peel-apart, Soft colour, Warm daylight, Cool shade, B&W positive / negative, Dense silver positive / negative |
| Integral instant (6) | Colour instant, Rich colour, Cream colour, Cool colour, B&W instant, Soft monochrome |
| Daguerreotype (3) | Daguerreotype, Mirror-polished plate, Satin-grain plate |
| Photographic paper (8) | Variable-contrast B&W, Graded B&W, Warm matte fibre, Hard glossy RC, Direct-positive, Chromogenic colour, Soft matte colour, Rich glossy colour |
| Wet plate (3) | Glass negative, Ambrotype, Tintype |
| Cyanotype (3) | Cyanotype paper, Deep blue contrast, Soft brush-coated |
| Platinum / palladium (3) | Platinum / palladium paper, Platinum-rich neutral, Palladium-rich warm |

| Development catalog | Included processes |
| --- | --- |
| Daily five | Color negative, B&W negative, Color reversal, B&W reversal, Experimental negative reversal with mask bleach |
| Seven Kodachrome-like processes | 1935 controlled bleach, 1938 selective re-exposure, K-11, K-12, K-14, K-14 with ferricyanide bleach, K-14M |
| Extended baths | Fine grain, Compensating, High acutance (enables first-dev adjacency), B&W push, Clean monobath, Exhausted silver-retaining monobath |
| New material processes | D-76 stock, Microphen stock, P30 silver dye bleach |
| Diagnostic / accident | Retained as explicit files outside the daily list |

| Scanner / interpreter | Typical use |
| --- | --- |
| Negative · Color · Neutral Scan | General color-negative baseline |
| Negative · Color · Warm Consumer Scan | Gentle warm consumer print interpretation |
| Negative · Color · Channel Compensation (more style variants) | Explicit scanner-side blue/green compensation |
| Negative · B&W · Neutral Scan | Monochrome negative interpretation |
| Positive · Neutral Light Table | Standard slide viewing baseline |
| Paper · Neutral Reflection Scan | View a positive print on a white support |
| Chrome Vivid | Higher saturation and contrast |

**Reference Soft** and **Reference Deep** in the tone editor replace only the output tone curve on any scanner preset. On mobile, choose **Standard · match this film** on a sealed roll to run its native process (the standalone recipe editor also offers fixed programs across rolls); processes that bleach away silver on a dye-free B&W roll are grouped under **No image on this roll** for base-inspection experiments.

---

<a id="preset-details"></a>

## Preset Roles and Style Guidance

Split presets into three clean subdirectories (`film_foundry/presets/film/`, `develop/`, `scanner/`); root `*.json` files remain only as full-configuration examples. Official display names localize with UI language, while CLI commands use the English filename keys.

### Representative film stocks

- **`film/clear_modern_negative` + `scanner/neutral_scan` (Recommended default)**: Gentle toe/shoulder, mild channel crosstalk, and `luma` global black/white normalization—ideal as a neutral starting point.
- **`film/clean_digital_like` + `scanner/clean_digital_scan`**: Wide latitude, restrained grain/halation, standard orange mask—useful as a forgiving neutral base.
- **`film/warm_consumer_negative`**: Warm highlights with fuller grain, halation, and dye crosstalk—suited to street and indoor warm light (stylized by design rather than a neutral baseline).
- **`film/red_rich_negative`**: Stronger warm/red separation in the material/dye layer; tame skin tones via scanner saturation or `print_color_shift` first.
- **`film/deep_shadow_negative`** remains available by key. It gives a similar tonal rendering to the extended catalog’s hard-tone color negative with finer grain. Saved recipes retain their original stock.
- **`film/high_contrast_push`**: Punchy, coarser-grained base stock (actual process pushing still belongs to `push_stops`, time, and temperature in development).

### Representative scanner presets

Transparent film supports transmission and backed reflection. Opaque prints use reflected light.

- **`scanner/paper_reflection_scan`** uses reflected white light and preserves the positive image on paper.

- **`scanner/neutral_scan`**: Moderate `luma` normalization (scales RGB equally without auto white balance); ideal for scan-only baselines.
- **`scanner/color_restored_scan`**: Enables bounded scanner-side blue/green compensation (`0.35`) without inverting material dye matrices.
- **`scanner/rich_color_scan` / `warm_consumer_scan` / `dense_shadow_scan`**: Ready-made stylized prints for richer color, gentle warmth, or deeper blacks.
- **`scanner/positive_transparency_scan` / `bright` / `warm`**: Light-table baselines at `+0.35 EV`, `+0.80 EV`, and `+0.50 EV / 4800 K`.

### Recommended tuning order

Build film character from material outward rather than forcing strong RGB splits in the scanner:

```text
H-D toe/shoulder -> D-min/D-max -> density grain -> base mask
-> gentle dye crosstalk -> scanner black/white points & midtone contrast -> subtle print shift & saturation
```

See the [Technical Reference](REFERENCE.en.md#process-fields) for full field definitions.

---

<a id="scan-tones"></a>

## Scan Tone References

The **Reference Soft** and **Reference Deep** buttons in the tone editor swap only the final output tone curve while keeping all other scanner settings intact (legacy full presets remain available via *Show more style variants* or CLI):

| UI label | CLI flag | Tonal tendency |
| --- | --- | --- |
| Negative · Photo Reference · Soft Tone | `--scanner-preset reference_soft_tone_scan` | Lifts shadows and reins in bright highlights while keeping midtones intact |
| Negative · Photo Reference · Deep Tone | `--scanner-preset reference_deep_tone_scan` | Deepens shadows and expands upper-midtone contrast |

These two curves describe relative output brightness only—not commercial stock or scanner calibrations—and no third-party photographs are bundled. Trends were informed by public same-negative comparisons (copyright remains with their respective authors): [theFINDlab](https://thefindlab.com/2016/02/01/frontier-and-noritsu-contrast-comparison/) (Marla Cyree), [PhotoVision](https://www.photovision.co/working-with-us/film-scannerbattle/) (Kristine Herman), and [Richard Photo Lab](https://richardphotolab.com/blogs/post/find-your-film-stock-and-exposure-comparisons).

---

<a id="output"></a>

## Dimensions, Quality, Output, and Hardware Compute

### Three orthogonal processing controls

- **Edge scaling**: Caps working long edge for fast iteration (default 1600 px; disable for native resolution).
- **Reduced fast mode**: Uses a lighter formation profile for speed (enabled by default; disable for the full formation model).
- **Quality tier**: `draft` / `standard` / `high` controls internal spatial and grain grid resolution (under full formation, `standard` defaults to an 1800 px dye-grain working cap while `high` uses native size) without dropping enabled phenomena or changing output size.

See [Performance & Compute Strategy](REFERENCE.en.md#performance) for architectural details.

### Output files

- **Full / Develop**: Creates a timestamped output folder containing scans, `film_foundry_run.json`, and `.darkroom_negative.npz` / `.darkroom_positive.npz` under `negative/`.
- **Scan only**: Defaults to the parent folder of the source medium (or any chosen folder), creating distinct results without overwriting prior scans.
- **Optional exports**: Transparent plates (`export_transparent_plate`), plate layers (`export_plate_set`), 16-bit linear scanner raw TIFF, and comprehensive **Layer Packs** (`export_layer_pack`).

### Global compute settings and GPU acceleration

Configure backend (`CPU` / `Auto` / `CUDA` / `OpenCL`) and CPU thread cap (default CPU, Auto up to 4 threads) under **Settings → Compute**, restarting the workbench to apply.

For NVIDIA acceleration in the Windows portable release, close Film Foundry and copy the matching `FilmFoundry-CUDA` folder beside `FilmFoundry.exe`. Select CUDA in Compute settings and restart. The GUI and CLI share the component. Close the app and move the folder out to uninstall it.

- **CLI launcher & diagnostics**:
  ```bash
  python -m film_foundry.tools.run_compute_desktop --compute auto --diagnose
  ```
  Override per launch with `--compute` (`cpu` / `auto` / `cuda` / `opencl`) and `--material-threads`. Individual fallback env vars: `FILM_FOUNDRY_EXPOSURE_GPU=0`, `FILM_FOUNDRY_DEVELOPMENT_GPU=0`, `FILM_FOUNDRY_GRAIN_RESIDENT=0`.
- **Current GPU operator coverage**:

| Material | GPU-accelerated stages | Primarily CPU stages |
| --- | --- | --- |
| Film | Selected development reactions, 3-layer latent curve, reversal dye shaping, Smits 7-basis exposure mapping, edge-anchored wetting, CUDA resident multiscale grain (≥ 524,288 px), shared display encoding | Remaining formation, stage orchestration, and archive saving |
| Peel-apart | Finite developer, light competition, transfer (12-node FP64), shared encoding | Exposure/spread fields and paper observation (kept CPU due to transfer overhead) |
| Integral instant | Transfer reactions, receiver/opacifier optics (FP64), shared encoding | Exposure/spread fields and state handling |
| Daguerreotype | Exposure response, normals, specular/particle reflection & tarnish optics (FP64), shared encoding | Remaining formation steps |
| Paper / Wet plate / Cyanotype / Pt-Pd | Exposure response, native optical observers (FP32), shared display encoding | Coating, flow, and remaining formation steps |

> **Hardware note**: Auto probes CUDA → OpenCL → CPU with per-platform OpenCL isolation; FP64-requiring operators automatically fall back to CPU on FP32-only devices. CUDA and OpenCL paths have been verified on an NVIDIA RTX 3070 Laptop; integrated and AMD GPUs await real-hardware verification. Minor floating-point rounding differences (at most 1/255 in 8-bit output) may occur between CPU and GPU.

---

<a id="cli"></a>

## Command Line and Batch Processing

The Windows portable build includes `FilmFoundryCLI.exe` alongside `_internal`. In a source environment, use `python -m film_foundry.app.cli`, `python film_foundry/tools/run_foundry_cli.py`, or `film-foundry` after installing the project. For the portable build, replace `python -m film_foundry.app.cli` in the examples below with the path to `FilmFoundryCLI.exe`.

<a id="external-api"></a>

### Call the desktop engine from another application

Double-clicking `FilmFoundry.exe` starts only the desktop app. An external application starts its own `FilmFoundryCLI.exe` process on demand and exchanges JSON over standard input and output. A request can use `config_share` to supply an imaging recipe as an FFC2 code.

From PowerShell in the portable folder, list the terminal commands and query the JSON API version.

```powershell
.\FilmFoundryCLI.exe --help
.\FilmFoundryCLI.exe api info
.\FilmFoundryCLI.exe api run --request .\request.json --progress
```

Example `request.json` (UTF-8). Relative paths resolve from the caller's working directory.

```json
{
  "api_version": 1,
  "command": "full",
  "input_path": "input_images/photo.jpg",
  "output_path": "outputs/scan.png",
  "config_path": "recipe.json"
}
```

An application can start a subprocess, write the same object as UTF-8 JSON to stdin, and close the input stream when done.

```python
import json
import subprocess

request = {
    "api_version": 1,
    "command": "full",
    "input_path": r"C:\Photos\input.jpg",
    "output_path": r"C:\Photos\output\scan.png",
}
process = subprocess.run(
    [r"C:\FilmFoundry\FilmFoundryCLI.exe", "api", "run"],
    input=json.dumps(request).encode("utf-8"),
    capture_output=True,
)
response = json.loads(process.stdout)
if process.returncode != 0:
    raise RuntimeError(response["error"])
print(response["result"]["output_path"])
```

- `api info` returns `api_version`, `app_version`, and `commands`. `api run` writes one JSON response to stdout. `--progress` writes stage reports to stderr.
- Supply at most one of `config` (inline full recipe), `config_path` (full recipe file), or `config_share` (single-recipe `FFC2:` code). Omit all three for engine defaults.
- On success, `ok` is `true` and `result` includes the actual `output_path`, `medium_path` when available, and an `artifacts` map of paths. On error, `ok` is `false` and `error` contains a stable `code`, a human-readable `message`, and `path` when available. Exit status is 0 for success, 2 for invalid requests, 1 for workflow or file errors, and 130 for cancellation.

**Scope.** JSON API v1 handles one source file per call. `full` develops and scans a photo and writes the optical master. `expose` writes a latent archive, `develop` forms a medium from a photo, `develop_latent` develops a saved latent archive, `scan` observes a medium and writes an image, and `reexpose` exposes a new latent archive from a finished medium. Use an image filename for `full` and `scan`, an `.npz` file or destination directory for `expose`, `develop`, and `develop_latent`, and a `.darkroom_latent.npz` filename for `reexpose`. Use the CLI commands below for folder batches and material recipe replay.

Exposure and development requests can also supply `frame_identity` (`roll_id` with `frame_id` or `frame_index`), `scaled_override` (allow scaling as configured), and `path_seed_offset` (unsigned 32-bit source seed offset). `reexpose` accepts `optical_relay` (optical transfer settings) and `source_body_id` (the source body within the medium).

<a id="api-session"></a>

#### Persistent calls and stage reuse

Start `FilmFoundryCLI.exe api serve` and send one UTF-8 JSON object per line (JSON Lines). Each request includes `api_version`, a caller-supplied nonempty `request_id`, and `command`, followed by a newline. Requests run in order. Stdout contains one JSON response per request with the same `request_id`, `ok`, and either `result` or `error`. If the ID cannot be read, it is `null`. For example:

```jsonl
{"api_version":1,"request_id":"1","command":"info"}
{"api_version":1,"request_id":"2","command":"load_photo","input_path":"input_images/photo.jpg","config":{"output":{"render_long_edge":640}}}
```

`api info` lists the file commands and `session` capabilities. The `info` command in `api serve` returns the same information inside `result`. File commands also work over the stream with their usual paths and a `request_id`. Session-specific commands are listed below.

| `command` | Request fields and results |
| --- | --- |
| `validate_config` | Supply a recipe source. The engine reads and returns the normalized `config` using its existing rules. |
| `measure_curve` | Forms and measures a neutral step wedge with the current recipe. Returns `log_h`, `densities_rgb`, `unexposed_rgb`, a `positive` polarity flag, and `thresholds` (`toe`, `shoulder`, `slope`) when available. |
| `load_photo` | Supply `input_path`. Reads the photo with the recipe's input color and size settings and returns a `handle`, width, and height. |
| `load_latent` / `load_medium` | Supply `input_path` for a film latent archive or optical-medium NPZ. Returns the corresponding handle. |
| `expose` | Supply the photo's `input_handle`. Returns a new latent `handle`. Reuse the photo for other materials or exposure settings. |
| `develop_latent` | Supply a latent `input_handle`. Returns a new medium `handle`, `polarity`, and `resolved_seed`. Reuse a latent for independent development branches. |
| `scan` | Supply a medium `input_handle`. Returns `image_png_base64` (8- or 16-bit sRGB PNG), width, height, `bit_depth`, medium polarity, and the scan interpreter. Submit new scanner settings to observe the same medium again. |
| `release` | Supply `input_handle` to release an object. A released handle returns `unknown_handle` when referenced. |

Session recipes accept `config`, `config_path`, or `config_share`. Use matching input ICC and size settings for `load_photo` and subsequent `expose` calls on that handle. Exposure freezes the material fields. Each development branch takes its bath settings from its own recipe, and path-based randomness uses the source path recorded for the latent handle. Session scans observe the medium itself and apply output orientation and bit depth. Close stdin to end the session and release its resources. `--progress` sends progress to stderr; `Ctrl+C` while work is running requests cancellation and ends the session.

**Scope.** Handles are local to the running subprocess. The input limit is 8 MiB per line. The session retains up to 64 handles and 256 MiB of stage arrays. On `session_capacity`, release an object and retry. Temporary computation memory depends on recipe and image size. The CLI below covers existing experimental-material file batching and replay.

### Single image with a saved recipe

```bash
python -m film_foundry.app.cli full docs/images/fruit-and-leaves.jpg outputs/example.png \
  --preset film_foundry/presets/generic_color_negative.json --format png --progress
```

| What you have | CLI option |
| --- | --- |
| Full configuration JSON (*Export recipe*) | `--preset recipe.json` |
| Exported desktop session JSON | `--session session.json` (input/output paths come from CLI) |
| Split presets | `--film-preset`, `--develop-preset`, `--scanner-preset` |

Explicit CLI flags override loaded configuration values. Run `python -m film_foundry.app.cli full --help` for all options.

### Folder batching and resume

```bash
python -m film_foundry.app.cli full input_images outputs/prints \
  --preset film_foundry/presets/generic_color_negative.json --progress
python -m film_foundry.app.cli full input_images outputs/session-prints \
  --session session.json --progress
```

`--progress` reports stage progress on stderr. Re-run with `--resume` after an interruption to skip files whose primary outputs are already complete (use a fresh output folder when changing recipes).

### Staged execution: expose → develop latent → rescan

```bash
python -m film_foundry.app.cli expose docs/images/fruit-and-leaves.jpg outputs/latent \
  --film-preset clear_modern_negative --seed-strategy fixed --seed 43
python -m film_foundry.app.cli develop_latent outputs/latent outputs/media \
  --develop-preset standard_color_negative
python -m film_foundry.app.cli scan outputs/media outputs/scans \
  --scanner-preset neutral_scan --format png
```

Use `develop` to combine the first two steps. Add `--processing-mode scaled_fast --resize-long-edge 1600 --fast --quality-mode draft` on `full` for quick scaled drafts.

### Instant film, plates, and paper recipes

```bash
python -m film_foundry.app.cli material-replay photo.jpg paper-recipe.json outputs/print.npz --stop medium --progress
python -m film_foundry.app.cli material-batch run --recipe paper-recipe.json --sources first.jpg second.jpg --output outputs/paper --progress
python -m film_foundry.app.cli material-batch resume outputs/paper/material_batch.json
```

<a id="scripts"></a>

### Running from Python or an IDE

**Invoke the CLI from Python** (handles spaces safely and raises on error):

```python
import subprocess
import sys

subprocess.run(
    [
        sys.executable, "-m", "film_foundry.app.cli", "full",
        "docs/images/fruit-and-leaves.jpg", "outputs/script-example.png",
        "--preset", "film_foundry/presets/generic_color_negative.json",
        "--format", "png", "--progress",
    ],
    check=True,
)
```

**Edit parameters directly in an IDE**: Open `film_foundry/tools/run_darkroom.py`, adjust the top user-settings block (`PIPELINE_MODE` = `"full"`, `"develop"`, or `"scan"`; `FAST_MODE = True` by default), and run `python -m film_foundry.tools.run_darkroom`.

<a id="editors"></a>

### Standalone editors

User presets live in the configured profile folder and take precedence over built-in presets of the same name. Besides opening them inside the main window, you can launch each editor standalone:

- Material editor: `python -m film_foundry.tools.run_film_material_editor`
- Development process editor: `python -m film_foundry.tools.run_develop_process_editor`
- Transmission scanner editor: `python -m film_foundry.tools.run_scanner_render_editor`

---

<a id="preparation"></a>

## Film preparation and workspace overrides

Open **Materials & presets → Film preparation** to load a preparation preset or configure the three editors below. The processed preview uses the active material and process; on transparent stock, enable **Direct transmission** to inspect the base directly.

| Editor | Scope and behavior |
| --- | --- |
| Coating, print & pre-exposure | Defines regions left as uncoated clear base, base-printed ink, or pre-exposure to compare post-development color and density. Uncoated regions retain the support; physical perforations pass through the support. |
| Picture imprint & date | Provides laser and date styles with adjustable position, exposure, spot size, and halo. Operates independently even when film rebates are disabled. |
| Edge lettering & perforations | Starts from 135 or 120 templates with independent margin, perforation, and image-intrusion controls on each side (allowing one solid edge and one intruding perforated edge), plus frame numbers, aperture, shutter speed, focal length, ISO, or custom film dimensions. |

- **Barcodes and transport marks**: A centre-number layout places frame numbers between barcode runs. With a barcode selected, enabling millimetre layout sets the narrowest module width and target length (for example, at `0.270 mm`, increasing length from `8.10 mm` to `15.12 mm` increases the count from 30 to 56 modules); expand the bounding box to fit the requested length, as numeric codes fit only in complete copies including both quiet zones. Transport controls set perforation wear, light leaks, and exposed-lettering glow independently.
- **Workspace overrides and saving**: **Apply** updates the active workspace. Individual sections (such as the current roll's imprint date) can be overridden after loading a preset and reset individually with the section reset arrow, or reset together via **Restore preset**; **Save preset as** saves all three sections. Previously exposed latents and developed media retain the settings active at exposure.

### Files and versions

Preparation JSON files (`film_preparation_v1`) open via **Film preparation → Load preset**; CLI `--preset` and API `config_path` expect a complete darkroom configuration. These preparation and capture-geometry controls apply to Windows 0.5.3. Android 0.2.1 supports only the earlier edge format; Android 0.2.2 reads developed media with new edges and preserves or forwards updated recipes. Layouts the mobile engine cannot form must be prepared on desktop, switched to a supported mobile layout, or disabled on mobile.

<a id="scan-light"></a>

## Choosing a light path and setting scanner gain

1. **Light path**: Open a developed medium and choose **Match medium**, **Transmission**, or **Reflection** under viewing controls. Transparent negatives and slides support both paths; opaque materials lock to reflection. Select the light path before choosing image interpretation.
2. **Base illumination**: Set backlight intensity and colour temperature for transmission, or front illumination for reflection. **Directional** sets incident and viewing angles independently relative to the surface normal (`0°`); **Uniform diffuse** provides even illumination for flat prints.
3. **Free placement**: Select **Free placement · advanced** to place point lights, strip lights, or projected beams and adjust strip orientation, edge hardness, and diffusion. Reusing the pre-exposure layout illuminates the developed medium without re-exposing it.
4. **Film optics and relief**:
   - **Effective path and parallel slab**: **Effective path** serves routine viewing; **Slab · multiple reflections** adds transmission cone half-angle and backing reflectance controls. Different light paths can be compared on the same developed master without redeveloping.
   - **Fast reflection lookup**: During light placement, **Slab · fast reflection** with **Emulsion reflection and relief** computes backing feedback and diffuse angular integrals by density lookup while evaluating surface detail and lamp geometry at native resolution; switch back to **Slab · multiple reflections** for final comparison. Both slab modes share the same transmission calculation.
   - **Emulsion relief and dry-layer geometry**: Ordinary negatives default to weak relief. To alter film surface parameters prior to exposure, open **Material → Emulsion relief and drying** in the material editor and enable custom retention, gelatin thickness, base roughness, and drying time constant. To archive computed dry-layer geometry for reflection relief, enable **Archive thickness and roughness** and set drying time before development (adding 8 bytes per pixel); on already developed film, the height scale modifies observation only.
5. **Scanner gain and fixed endpoints**: After setting illumination, adjust **Scanner gain (EV)** while monitoring dense regions and highlights. To apply uniform black/white points across a roll, refresh the preview and select **Lock this frame** to store luminance or per-channel RGB endpoints; select **Auto per frame** to resume per-frame measurement.

### Measurement limits

Nominal base balance may be used for negative inversion. Net density measurements require capturing a same-exposure blank and sample under identical light and gain using linear readings before the device curve. Retain the accompanying JSON alongside scanner RAW TIFF outputs to distinguish linear values from device-encoded data; response plateaus and clipping discard per-pixel information. Parallel-slab and relief options are optional optical models whose results depend on refractive-index, surface, and lighting parameters.
