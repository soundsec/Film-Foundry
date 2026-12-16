# Changelog

[中文](CHANGELOG.md) · [Project home](../README.en.md)

[Windows 0.5.3](#windows-053) · [Android 0.2.2](#android-022) · [Windows 0.5.2](#windows-052) · [0.5.1 / 0.2.1](#patch051021) · [0.5.0 / 0.2.0](#v050) · [0.4.0 / 0.1.0](#v040) · [0.3.1 & 0.3 Series](#v031)

> Historical release notes reflect the capabilities and limits of each respective version. For current usage, see the [Desktop Guide](DESKTOP_GUIDE.en.md) and [Mobile Guide](MOBILE_GUIDE.en.md).

---

## Windows 0.5.3 / Android 0.2.2

<a id="windows-053"></a>

### Windows 0.5.3

- **Materials and processes.** Added Kodak TRI-X 400 with D-76, FOMA Ortho 400 with Microphen, Silver Stripe 135 and Ilfochrome Classic paper with P30 for printing slides.
- **Reference photographs.** The first tour uses Red fruit and leaves. The three-scene view also includes Eaves bell and City at night. The project team took all three photographs.
- **Bath editor.** The list, vertical blocks and zoomable workbench share one draft. Probes placed on connections show density and the silver image after each bath. Processing can branch from checkpoints. Developed frames can be printed onto paper or other receiving materials.
- **Film preparation.** Presets store coating masks, base printing, pre-exposure and edge lettering. Settings can be overridden for each workspace. The 135 and 120 templates provide separate controls for margins, perforations, wear, light leaks, glowing edge lettering and barcode length. Edge imprints can include capture settings and frame dimensions.
- **Viewing and scanning.** Transparent media support transmission and backed reflection. Reflection settings include illumination and viewing angles, shadowless lighting, free lamp placement, parallel-slab optics and material-dependent emulsion relief. Rescanning preserves the developed master.
- **Recipe sharing.** If a short code exceeds 400 characters, **Save share file…** stores the entire selection in one `.ffc2` file. Individual stages can also be selected for sharing.
- **Workspace and languages.** Updated stock previews and reduced layout shifts during loading. Video and motion-picture preparation controls are hidden. Japanese, French and German interfaces are available and marked as AI translations.
- **Development and grain.** Fixed missing grain in dyes supplied by K-14-type baths and updated the affected stock previews. Existing masters are unchanged. Developing a saved latent image again applies the fix.

<a id="android-022"></a>

### Android 0.2.2

- **Roll camera.** Set Simple or Pro as the default and switch temporarily in the finder menu. Simple includes EV, white balance, tap-to-focus and global, center or spot metering. Pro adds Auto, S and M. Slide up on **Focus** for a nearer subject or down for a more distant one. Tap to open the vertical ring or double-tap the original control to restore autofocus.
- **Single exposures.** Swipe between peel-apart film, integral instant film, daguerreotype, paper, wet plate, cyanotype and platinum/palladium. The default aspect ratio is 4∶3. Set the aspect ratio, capture format, dimensions and output long edge before making a proof or queuing a job. Unloading a pack discards only the unused sheets in that pack.
- **Gallery and masters.** Transfers are grouped by source so each exposure can be traced. A saved positive/negative master supports separate scans and transfers from the receiving positive and recovered silver negative. Deleting a photo keeps its master. Deleting a master removes all its image surfaces and preserves separately saved photos and subsequent transfers.
- **Viewing and scanning.** Enable Relief in live transmission and tap ↻ to set the current orientation as the front view. Tilt the phone to see reflections and return to this orientation for transmission alone. The separate relief and daguerreotype viewers support manual angles. Reflection scans support adjustable illumination and viewing angles or shadowless lighting.
- **Materials and processes.** Added 11 Kodachrome-like stocks with matching processes and Ilfochrome Classic paper with P30.
- **Recipe sharing.** Short codes are generated in the background. When a code exceeds 400 characters, the full selection can be saved as one `.ffc2` file. The bath editor can open recipe files directly. Android validates stock and process compatibility before applying a recipe and can forward the original code if the recipe cannot run locally.
- **Film formation.** New rolls use updated exposure sampling and development. The lightweight model reuses one set of grain samples and computes a separate response for each of the three records. Existing rolls keep the model chosen at loading.
- **Text size and language.** Set text size independently and follow the system language or select a language manually. Switching languages preserves recipe drafts. Japanese, French and German interfaces are available and marked as AI translations.

**Compatibility.** Both platforms exchange ASCII short codes (`FFS2:`), full recipes (`FFC2:`) and edge layouts (`FFPL2:`). Both can still read `FFS1:` codes. Send the full recipe if the receiving version lacks the matching dictionary. Phone captures can be exported as latent images or optical masters for further processing on the desktop. See the [Desktop Guide](DESKTOP_GUIDE.en.md) and [Mobile Guide](MOBILE_GUIDE.en.md).

---

<a id="windows-052"></a>

## Windows 0.5.2

- **Personal data and backup**: Settings and user presets persist across upgrades, with independent profile and thumbnail-cache paths, `.ffbackup` archive/restore, and remembered gallery-path cleanup.
- **Kodachrome-like stocks and processes**: Adds 11 Kodachrome-like stocks in the chooser, exposing at the recommended EI across seven companion processes including K-11, K-12, K-14, and K-14M.
- **Storage and lot history**: Records storage intervals and conditions for rolls and solutions, tracking split bottles separately; reopening work restores lot history, with hardener and developing-agent activity computed independently.
- **Silver-deposition parameters**: Silver-deposition recipes now record bath silver concentration and reducing equivalents. Older files retain their deposition strength; zero silver concentration or zero reducing equivalents produces no new surface silver.

---

<a id="patch051021"></a>

## Windows 0.5.1 / Android 0.2.1

### Windows 0.5.1

- **Preset validation and import**: Shared imports verify format versions and required fields, list missing or out-of-range numeric values with proposed corrections before confirmation, and reject payloads containing unknown fields. External darkroom presets (`.ffroom`) enter the local library only after previewing successfully.
- **Material chooser and workspace actions**: Adds a 1024-colour gradient grid (red, green, blue, and black corners blending into a white centre) for adjacent colour checks; the chooser filters by variant family, inspects image records or coating structures and recommended processes, opens darkroom presets from the sidebar, and places A/B comparison in the preview column. Photos can be appended from the library or large preview and managed under **Work photos**.
- **Exposure and development controls**: Halation threshold, strength, edge compensation, emulsion MTF, and digital artifact suppression are placed on the exposure page; black-and-white negative mode sits under **Material & format**, and random bath variation under **Process controls**.
- **Material and rendering fixes**: Global grain in material-pool development now follows local image silver or dye (existing masters rescan normally; set `legacy_optical_artifacts=true` in development config to reproduce earlier global grain). Positive outputs from custom five-bath runs reopen as positives and flat strips view in direct transmission; 0.5.0 masters keep their saved direction, and archived chromogenic monochrome latents recover monochrome dye and base from the material snapshot.
- **Blue Phoenix and short codes**: Adds Blue Phoenix (HARMAN Phoenix II D55) using the 0.5.0 D55 reference spectral response, base, and warm halation with standard colour negative processing. Custom recipes support `FFS1` offline short codes, splitting into film, process, and scan entries above 400 characters while preserving `FFC2` compatibility for older versions.

### Android 0.2.1

- **Short codes**: Custom recipes copy as `FFS1` offline short codes, splitting by film, process, and scan above 400 characters while keeping `FFC2` for earlier versions.
- **Blue Phoenix**: Available when loading a new roll using the shared D55 spectral definition under the mobile reduced kernel.
- **Edge labels and viewing compatibility**: Restores group, option, and advance-direction labels in the edge lettering dialog and supports direct transmission viewing for desktop 0.5.1 masters with undetermined polarity.

**Compatibility**: Windows 0.5.0 and Android 0.2.0 cannot open newly generated masters with undetermined polarity.

---

<a id="v050"></a>

## Desktop 0.5.0 Alpha / Android 0.2.0 Release Summary

Prepared 2026-12-03. Desktop version is **0.5.0** (Windows x64 portable); Android uses an independent version **0.2.0** (signed with the release certificate).

### Desktop 0.5.0 Highlights

- **Modular portable distribution & external JSON API**:
  - The Windows x64 base package runs on CPU out of the box. NVIDIA CUDA acceleration is shipped as an optional `FilmFoundry-CUDA/` add-on folder placed beside `FilmFoundry.exe` and shared by the GUI and CLI.
  - `FilmFoundryCLI.exe` adds a versioned JSON API (`api info`, one-shot `api run`, and persistent handle-reusing `api serve` JSONL sessions; see [External API](DESKTOP_GUIDE.en.md#external-api)) alongside folder batching and material replay.
- **Gallery-first workbench, stock comparison & expanded presets**:
  - Starts in a wall/grid/list gallery and opens workspaces and full editors inside one single/dual-sidebar window, with selective `FFC2:` collection sharing and 5-second parameter-only crash recovery.
  - Daily film stocks expand to **16** (adding Soft Shoulder Portrait, Documentary Midtone, Orthochromatic, and Blue-Sensitive negatives), alongside **32 presets** across seven experimental material families (peel-apart, integral instant, daguerreotype, photographic paper, wet plate, cyanotype, platinum/palladium).
  - Includes **94 built-in chooser previews**, pre-exposure **Invert exposure**, pinned **A/B comparison (640 px)**, and synchronized **three-scene views** (portrait, landscape, architecture).
- **Layered emulsions, specialty capture & darkroom craft**:
  - Author per-layer **spectral sensitivity curves (380–780 nm) and filter layers**, with independent workspace toggles for layered response and per-coating grain ([Layer controls](DESKTOP_GUIDE.en.md#coatings) · [Comparison](SHOWCASE.en.md#coatings)).
  - Adds **base-first (reverse) film exposure** (with focus-shift modeling and a HARMAN RED 125 reference recipe), six **visible-light lens filters** and three-color separation/registration, native and post **18×24 mm half-frame pairing**, a custom **gate insect silhouette library**, and **FFPL2 free-layout factory edge plates** with ink and rebate glow options.
  - Silver positive/negative peel-apart stocks support interactive **light-table negative brushing & recovery** with live paper proofs and direct optical relay into printing papers; color peel-apart and instant studios add interactive RGB dye-channel comparison.
- **Metering tools, RAW/HDR input & UI scaling**:
  - Adds 1D/2D test-strip matrices (`Ctrl+T`), multi-aperture density and exposure probes, measured grayscale characteristic curves, 100% full-scale local grain preview, material process checkpoints/branching, per-frame batch EV offsets, scan crop/straighten and base eyedropper, and optical dodge/burn masks.
  - Accepts camera **DNG** (`rawpy` / LibRaw 16-bit linear decoding) and **Ultra HDR** gain-map JPEGs.
  - **Appearance & Layout** offers **Standard / Large** UI text sizes, four built-in plus custom color themes, and runtime community JSON language packs (bundling 170-entry Japanese and French trial packs under `languages/`; see [Desktop Translation Guide](TRANSLATING.en.md)). *About Film Foundry* links to the repository, GitHub Issues, and feedback email.

<a id="android020"></a>

### Android 0.2.0 Highlights

- **Installation & in-place upgrades**: Requires Android 8.0+. Ships standalone release-signed APKs for `arm64-v8a` (recommended for modern 64-bit ARM phones), `armeabi-v7a`, `x86_64`, `x86`, and `universal`. Devices on the matching signing channel can upgrade in place while retaining app data (see [Upgrade notes](../android/README.md)).
- **Film formation, neutral scan parity & preset sync**:
  - New rolls use lightweight `fast_v6` / detailed `detailed_v3` formation (stock H-D curves, dose-driven development, explicit timing response, adjacency/DIR, surface silvering, per-frame stain/reticulation) with qualified OpenGL ES 3.1 continuous-bath acceleration and CPU fallback. Auto-scan matches desktop `neutral_scan`, while existing rolls and interrupted legacy jobs replay their frozen versions.
  - The mobile and desktop film catalogs now share 16 everyday stocks and five additional variants.
- **Capture, half-frame, cross-platform recipes & touch controls**:
  - Same-roll switching among JPEG, uncompressed Bayer & 3-channel LinearRaw DNG, and compatible Ultra HDR; adds whole-roll **reverse loading**, orientation-aware **half-frame pair saving**, **gate-fixed date/text imprints** (with optional first-frame-per-pair printing), five customizable camera sounds, and a seal/rewind exit animation.
  - Edits and exchanges film coating stacks (preserving stock coating tables), `FFPL2:` factory edge plates, and selective desktop `FFC2:` collections.
  - Features a preview-first dockable scan drawer, direct/hold-to-fine-tune sliders, hold-to-compare previews, live synthetic process charts, four color themes, and runtime JSON language pack import ([Mobile Translation Guide](../android/TRANSLATING.md)).

<details>
<summary>Intermediate 0.4.0 → 0.5.0 development checkpoints (2026-11-10 to 2026-12-01)</summary>

#### Desktop 0.5.0 & Android 0.2.0 Candidate (2026-12-01)

- Android now carries stock coating definitions into the mobile editor and FFC2 exchange, preserved legacy rebate/grain behavior on older resumed tasks, and added repository/issues/email links to Settings.
- Refreshed Windows 0.5.0 factory chooser previews, bundled optional Japanese/French trial packs, and added one-shot and persistent JSON CLI endpoints.

#### 2026-11-30 · Desktop 0.5.0 Development Source

- Bumped desktop source to 0.5.0 with repository, GitHub Issues, and email links in *About Film Foundry*.
- Added orientation-aware half-frame pairing, gate-fixed imprints, coating-stack and `FFPL2` plate editing, and selective `FFC2` collection import on Android.

#### 2026-11-28 · Desktop Coating Controls & Runtime Translations

- Moved layered exposure and independent coating grain switches to the workbench while preserving coating tables in stock presets ([Workbench](DESKTOP_GUIDE.en.md#coatings) · [Comparison](SHOWCASE.en.md#coatings)).
- Added runtime JSON community language pack loading on both desktop and Android ([Desktop](TRANSLATING.en.md) · [Android](../android/TRANSLATING.md)).

#### 2026-11-24 · Documentation & Red-Fruit Sample Plates

- Expanded CLI batching, staged rescanning, material replay, and Python/IDE script guides ([CLI](DESKTOP_GUIDE.en.md#cli) · [Scripts](DESKTOP_GUIDE.en.md#scripts)), and unified showcase comparisons around the project's red-fruit photograph ([Film stocks](SHOWCASE.en.md#film-stocks) · [Lens filters](SHOWCASE.en.md#lens-filters) · [Materials](SHOWCASE.en.md#materials)).

#### 2026-11-19 · Source Snapshot

- **Android**: Preview-first resizable scan drawer, direct/fine-tuning sliders, hold-to-compare preview, four color themes, and translation packaging CLI.
- **Desktop**: Auto-refreshing onboarding sample, manual curve re-measurement, and pinned canvas probe markers ([Development Source Snapshot](DEVELOPMENT_SNAPSHOT.en.md)).

#### 2026-11-18 · Source Snapshot

- **Desktop**: 2D test-strip matrices, density/exposure probes, measured characteristic curves, 100% full-scale local preview, material process checkpoints, pinned parameters, per-frame batch exposure, scan crop/straighten and base eyedropper, dodge/burn masking, crash recovery, and SQLite thumbnail caching.
- **Android**: Updated lightweight film sensitivity and added OpenGL ES 3.1 acceleration for continuous baths on supported devices.

#### 2026-11-10 · Source Checkpoint

- **Workbench & presets**: Gallery-first single-window workbench, split/side-by-side/hold comparisons, 8-band HSL, and selective `FFC2:` Preset Manager.
- **Materials, codecs & compute**: Unified three-tier film controls, seven experimental material families, desktop DNG and Ultra HDR input, field-level storage precision, and optional CUDA / OpenCL compute.

</details>

---

<a id="v040"></a>

## 0.4.0 Alpha Release Summary / Android 0.1.0 Test

Prepared 2026-11-02. Desktop display version is **0.4.0**; Android uses an independent version **0.1.0**.

### Desktop maintenance

- Scan tiling shares immutable whole-image calibration and output curves, running normalization, sRGB encoding, and luma curves contiguously per tile while keeping CPU parity.
- Replaced 8-bit output antibanding with explicitly attributed `lowbias32`, preserving determinism and tile consistency.
- Restricted Windows portable DLL search paths to the bundled Python environment and system directories, with complete native dependency/license manifests.

<a id="android010"></a>

### Android Test · 0.1.0

- **Capture & rolls**: Full roll lifecycle (12 / 24 / 36 frames), manual/auto advance, multiple exposure, 135 panorama gate, landscape text imprinting, sealing, and three independent resource layers (originals/latents, developed film, scanned photos); supports JPEG, uncompressed 8/16-bit Bayer DNG, and compatible Ultra HDR.
- **Development & scanning**: Preparation screen summarizing process and bath order, Free processing workbench, film-only or auto-scan runs, bounded background concurrency, and qualified OpenGL ES compute with CPU fallback.
- **Library & export**: 3-column / 5-column / list layouts, independent ratings/favorites with filtering and sorting; JPEG (Low/Medium/High), 8/16-bit PNG, and folder-exported 16-bit TIFF.
- **Installation & signing**: Requires Android 8.0+, ships `arm64-v8a`, `armeabi-v7a`, `x86`, `x86_64`, and `universal` APKs (tested on ARM64); signed with an independent release certificate and bundles complete third-party license notices in-app.

[Mobile overview](MOBILE_SHOWCASE.en.md) · [Mobile guide](MOBILE_GUIDE.en.md) · [Android build & architecture](../android/README.md) · [Third-party notices](../THIRD_PARTY_NOTICES.md)

<a id="v040-desktop"></a>

### 0.4.0 Alpha · Desktop Highlights (2026-10-26)

- **Workbench & editors**: Unified six-page Qt workbench with common controls up front, collapsible advanced sections, bilingual UI, dark/light themes, and standalone material/process/scanner editors.
- **Materials & creation**: Five workflows (`full`, `expose`, `develop_latent`, `develop`, `scan`), unified negative/reversal/cross-processing operators, experimental mask bleaching, Smits 7-basis spectral exposure, and spectral material/observer editors.
- **Files & compatibility**: Canonical `film_foundry` package entry point, backward-compatible media/sessions/FFC2, optional PyAV frame-by-frame material movie masters, and cross-platform medium interchange with Android.

[Desktop guide](DESKTOP_GUIDE.en.md#workbench) · [Mobile guide](MOBILE_GUIDE.en.md) · [Acknowledgements](REFERENCE.en.md#acknowledgements)

---

<a id="v031"></a>

## 0.3.1 Alpha and 0.3 Series

v0.3.1 was a stability, compatibility, and general-performance maintenance release on top of v0.3.0 that established the unified silver-halide model and read-only scanning architecture:

- **Unified silver-halide formation & read-only scanning**: Color/B&W negative and reversal films share conserved material pools and ordered operators so polarity emerges from process order; scanning reads `optical_density_rgb` with independent base-removal and inversion controls.
- **Tile consistency & common optimizations**: Material and scan tiling share frozen whole-image calibration to eliminate seams, alongside tighter array lifetimes, buffer reuse, and atomic multi-file commits.
- **Outputs & robustness**: Added `.darkroom_negative.npz` / `.darkroom_positive.npz`, 16-bit scanner raw TIFF, transparent media, Layer Packs, EXIF orientation normalization, run manifests, and fail-closed validation.
- **Compatibility notes**: Removed the legacy `half_frame_darkroom` package name and CLI; split `film/`, `develop/`, and `scanner/` presets are recommended while legacy full JSON files remain readable; `legacy_density` remains available only for explicit regression comparisons.
