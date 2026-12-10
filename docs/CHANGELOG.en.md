# Changelog

<a id="windows-052"></a>

### Windows 0.5.2

- Personal settings and presets persist across upgrades. Select their location and a separate thumbnail cache, back up or restore a profile, and manage remembered gallery paths.
- Choose from 11 stocks in the Kodachrome-like family. Expose at the recommended EI and compare seven process recipes, including K-11, K-12, K-14 and K-14M.
- Record storage intervals and conditions for film and solutions, then track each split bottle separately. Saved work restores its lot history. Hardener and developing-agent activity are tracked separately.
- Silver-deposition recipes now specify silver concentration and reducing equivalents. Older files retain their deposition setting. Zero silver concentration or zero reducing equivalents yields no new surface silver.

<a id="patch051021"></a>

### Windows 0.5.1

- Review missing numeric values and out-of-range settings before accepting corrections to shared presets. Unknown fields block import.

- Check shared preset versions and required fields on import. A darkroom preset enters the library after it previews successfully.

- Select the 1024-colour gradient grid to compare adjacent colours. Its red, green, blue and black corners blend into a white centre. Open darkroom presets from the material chooser sidebar and compare materials in the preview column.

- Set halation, emulsion MTF and digital artifact suppression on the exposure page. Black-and-white negative mode is under Material & format. Bath variation is in Process controls.

- Append photos from the library. Share the film workflow as a .ffroom preset and preview it on your photos before creating work.
- Add photos directly from the film preview. Open Work photos to switch frames or remove photos from the current work.
- Filter the material chooser by variant family and inspect its image records or coating layers and recommended process.
- Global grain in material-pool development now follows the local image silver or dye. Existing masters can be rescanned. To reproduce the previous global grain, set `legacy_optical_artifacts=true` in the development configuration.
- Share an offline FFS1 code for a custom recipe. Codes over 400 characters offer separate film, process and scan entries. Use FFC2 with earlier versions.
- Choose Blue Phoenix (HARMAN Phoenix II D55) and standard color negative processing. Its spectral response, base and warm halation come from the 0.5.0 D55 reference recipe.
- Positive images from custom five-bath processing reopen as positives. Flat strips use direct transmission. Existing 0.5.0 masters retain their saved direction; select an interpretation manually or redevelop a saved latent. Archived chromogenic monochrome latents recover their monochrome dye and base from the material snapshot.

### Android 0.2.1

- Share an offline FFS1 code for a custom recipe. Codes over 400 characters offer separate film, process and scan entries. Use FFC2 with earlier versions.
- Load Blue Phoenix into a new roll. The phone processes the shared D55 spectral definition with its reduced kernel.
- Restored group, option and advance-direction labels in the edge lettering dialog. Desktop 0.5.1 masters with undetermined polarity can be viewed in direct transmission.

**Compatibility**　Windows 0.5.0 and Android 0.2.0 cannot open new masters with undetermined polarity.

[0.5.0 Release Summary](#v050) · [Android 0.2.0](#android020) · [0.4.0 Release Summary](#v040) · [Android 0.1.0](#android010) · [Desktop 0.4.0 Highlights](#v040-desktop) · [0.3.1 & 0.3 Series](#v031)

[中文](CHANGELOG.md) · [Project home](../README.en.md)

> Historical release notes reflect the capabilities and limits of each respective version. For current usage, see the [Desktop Guide](DESKTOP_GUIDE.en.md) and [Mobile Guide](MOBILE_GUIDE.en.md).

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
