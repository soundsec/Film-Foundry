# Development Source Snapshot

[中文](DEVELOPMENT_SNAPSHOT.md) · [Changelog](CHANGELOG.en.md) · [Project home](../README.en.md)

This snapshot covers [Windows 0.5.3](CHANGELOG.en.md#windows-053) and [Android 0.2.2](CHANGELOG.en.md#android-022). See the [changelog](CHANGELOG.en.md) for each release.

---

## 2026-12-16 · Camera controls, recipe files, and reference photographs

- **Desktop**: Switched the first tour, default gate-insect preview, and three-scene comparison to team-shot photographs (*Red fruit and leaves*, *Eaves bell*, and *City at night*), updated workbench screenshots and one-page quickstart PDFs, and fixed K-14 bath-editor reversal metadata and wire-probe source binding.
- **Mobile**: Added default Simple/Pro roll camera modes (Auto / S / M, vertical manual focus ring with double-tap AF reset), global/center/spot metering, independent in-app text scaling, and coaxial `↻` recentering shared across live relief, standalone relief, and silver plate viewers.
- **Recipe sharing**: Both platforms use a shared material dictionary to shorten custom `FFS2:` codes. If the short code exceeds 400 characters, the full selection is saved as a single `.ffc2` file.

---

## 2026-12-15 · Grain and film viewing

- **Desktop**: Restored grain in externally supplied dyes under K-14-like development and refreshed the affected stock previews; existing masters remain unchanged while frames with saved latents can be redeveloped.
- **Mobile**: New lightweight rolls share one grain sample set with independent per-layer responses; enabling Relief in [Scene transmission](MOBILE_GUIDE.en.md#view-emulsion-relief) adds tilt-driven surface reflections; integral instant and peel-apart packs unload independently.

---

## 2026-12-14 · Candidate source

- **Desktop**: The bath workbench supports inspecting intermediate bath states, film preparation and edge layouts support per-workspace overrides, and transparent film supports comparing transmission and backed reflection on the same master.
- **Mobile**: Camera pages are organized by material family, and the library groups prints and recovered negatives in stacks. Both platforms exchange parameters via `FFS2:` short codes or full `FFC2:` recipes.

---

## 2026-12-12 · Published releases

- **Windows 0.5.2**: Adds 11 Kodachrome-like slide stocks and seven companion processes at recommended exposure indices, independent storage tracking for rolls and bottles, and [profile migration and backup](DESKTOP_GUIDE.en.md#profile-backup).
- **Android 0.2.1**: Adds Blue Phoenix, restores edge-lettering labels, and supports direct transmission viewing for frames with undetermined polarity. Both platforms support [recipe sharing](MOBILE_GUIDE.en.md#baths-and-recipes) via `FFS1` offline short codes.

---

## 2026-11-28 · From a coating recipe to a developed frame

- **Exposure**: Compare emulsion-first and base-first loading, or assign distinct spectral sensitivity curves per emulsion layer to inspect how internal filters affect downstream layers. [Desktop guide](DESKTOP_GUIDE.en.md#coatings)
- **Development comparison**: Reopen a layered latent under fixed bath and scanner settings to compare grain modes. The showcase provides matched crops. [Experimental stock comparison](SHOWCASE.en.md#coatings)
- **Translations**: Desktop reads language packs from the repository or executable `languages` directory; Android imports the same JSON format from Downloads. [Desktop translation packs](TRANSLATING.en.md) · [Android translation packs](../android/TRANSLATING.md)

---

## 2026-11-24 · Desktop DNG Decoding, Batch Entry Points, and Sample Plates

- Desktop source decodes camera DNG into 16-bit linear exposure input, reports progress by processing stage in the workbench, and provides CLI and Python/IDE batch workflows for saved recipes ([CLI & scripts](DESKTOP_GUIDE.en.md#cli)).
- Showcase comparisons and CLI examples use our own photograph of red fruit and green leaves to compare panchromatic, orthochromatic, and blue-sensitive silver emulsions, six lens filters on color negative and reversal film, and instant film, plates, and printing papers ([Examples & recipes](SHOWCASE.en.md)).

---

## 2026-11-19 · Mobile Scan Interactions and Community Translation Tooling

- **Mobile**: Introduces a preview-first resizable scan drawer, direct/fine-tuning sliders, double-tap resets, hold-to-compare preview, and four workbench color themes ([Mobile guide](MOBILE_GUIDE.en.md)).
- **Community translations**: Android adds a template and packaging CLI that reuses desktop v1 language packs and tests partial translations inside a debug APK ([Android translation guide](../android/TRANSLATING.md)).
- **Desktop**: Onboarding sample preview refreshes automatically after parameter confirmation, the characteristic-curve dialog supports manual re-measurement after editing baths, and material density probes display pinned point markers directly on the canvas ([Desktop guide](DESKTOP_GUIDE.en.md)).

---

## 2026-11-18 · Desktop Darkroom Analysis Tools, Recovery, and Mobile Lightweight Updates

To try the current desktop source, install root dependencies and run `python run_film_foundry_launcher.py`, then open **First Darkroom Workflow** from the gallery. [Desktop quick start](DESKTOP_GUIDE.en.md#start) · [Android build guide](../android/README.md)

- **Comparison & analysis**: Adds 2D film test-strip matrices (synchronized zoom/pan and one-click adoption), multi-point variable-aperture density probes, measured grayscale characteristic curves, and 100% full-scale local grain previews computed at formal output dimensions.
- **Recovery & checkpoints**: Adds 5-second parameter-only crash recovery (`last_work.json`, configurable 1 / 3 / 5 rotating slots, archiving unresolved sessions on new work without storing images or large arrays), plus `.ffworkspace` process checkpoints and step-prefix branching for all seven experimental material families.
- **Workflow & customization**: Adds per-family pinned controls, per-frame batch exposure EV offsets, scan crop/straighten and base eyedropper, optical dodge/burn masking with 240 px paper previews, viewport-aware library thumbnail loading with SQLite disk cache, custom themes, and importable desktop language packs ([Desktop translation guide](TRANSLATING.en.md)).
- **Mobile**: Updated film sensitivity and presets. Lightweight development can use OpenGL ES 3.1 for continuous baths, with CPU fallback. Existing rolls retain their original formation model.

---

## 2026-11-10 · Earlier Checkpoint: Single-Window Workbench, Selective FFC2, and Experimental Materials

[Desktop guide](DESKTOP_GUIDE.en.md) · [Changelog](CHANGELOG.en.md) · [Build & packaging](../packaging/README.md)

### Single-window workbench & gallery entry

- Indexes source folders or imported files without copying originals; double-click opens a read-only viewer while selecting images creates work inside a unified single/dual-sidebar window shared with full resource editors (output location is chosen at execution time).
- Supports side-by-side, draggable split, and hold-for-original preview comparisons, 90° rotation, undo/redo, histograms, tone/RGB curves, and 8-band HSL.

### Expanded film processing & selective preset sharing

- Normal, Expected-effect, and Principle modes share one film formation pipeline covering per-bath solution capabilities, local grain/fog kinetics, silver retention, edge-anchored rotary wetting, contamination/wash/hardening, surface silver/dye damage, time history, electronic rolls, staged development checkpoints, and formed edge marks/imprints.
- **Materials & Presets → Preset Manager** organizes materials, solutions, processes, scanners, and exposure/edge presets with selective `FFC2:` collection sharing and independent *Keep* / *Apply* selection on import (processes embed their bath solutions; Android and CLI remain compatible with legacy single-item FFC2 codes).

[See the preset library and import controls in the desktop guide](DESKTOP_GUIDE.en.md#preset-screens).

### Seven experimental materials, RAW/HDR input & compute

- Integrates integral instant, peel-apart, daguerreotype, photographic paper, wet plate, cyanotype, and platinum/palladium as experimental workspaces (default 1600 px formation cap, toggleable) with shared save, observation, and optical-cascade interfaces.
- Adds desktop DNG (`rawpy` / LibRaw) and Ultra HDR JPEG gain-map ingestion, field-level storage precision (keeping authoritative optics and chemical pools in FP32 with full-precision opt-out), and optional CUDA / OpenCL acceleration for selected operators with CPU fallbacks (Vulkan not implemented).
