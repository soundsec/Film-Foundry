# Shoot a roll. Choose how to develop it.

[中文](MOBILE_SHOWCASE.md) · [Mobile guide](MOBILE_GUIDE.en.md) · [Project home](../README.en.md)

Choose a stock and format before shooting. After sealing the roll, choose the baths that will form a negative or slide. The scan controls the final photograph.

**Android 0.2.0 (build 37) · Android 8.0+ · Chinese / English (community language packs) · Four themes**

![Workflow illustration: load, shoot, develop, scan, and keep](images/mobile-0.2.0/workflow.en.svg)

[Capture](#capture) · [Single-shot samples](#sheet-samples) · [Development](#develop) · [Scanning](#scan) · [Library](#library) · [Installation and support](#install)

---

<a id="capture"></a>

## Capture: give the roll its own character

Choose color or black-and-white, negative or reversal stock, and 135, half-frame, or 120 format. The landscape viewfinder offers tap-to-focus/metering, zoom, and exposure compensation; available lenses and flash options depend on the device.

Manual advance gives every frame a distinct start and finish, while automatic advance suits rapid shooting. Multiple exposure lets you re-expose the same frame, and the 135 panoramic gate can be toggled before advancing with each exposure retaining its own mask state.

### Text imprinting

The preview stays pinned on the left while you edit text or switch to brightness and placement on the right:

- Up to 24 uppercase/lowercase English letters, digits, spaces, and ASCII punctuation (date-only strings keep classic numeric glyphs);
- Brightness from 0–200%, four corner presets, and fine horizontal/vertical sliders;
- Imprinting participates during exposure and applies only to subsequent shots.

### Light leaks, gate effects, and material effects

Set leaks, gate debris, ageing, and imprinting independently. Choose grain, MTF softness, and halation before loading the roll.

<a id="sheet-samples"></a>

### Single-shot materials

The Android 0.2.0 material engine processed the same 720 × 477 photograph with each preset. Compare the color of the fruit in the two instant prints, then follow the leaves into the blue and white of the cyanotype.

| Source photograph | Warm daylight peel-apart |
| --- | --- |
| ![Source photograph](images/fruit-and-leaves.jpg) | ![Warm daylight peel-apart](images/mobile-0.2.0/peel-warm_daylight.png) |

| Rich colour instant | Cyanotype |
| --- | --- |
| ![Rich colour instant](images/mobile-0.2.0/integral-rich_colour.png) | ![Cyanotype](images/mobile-0.2.0/cyanotype.png) |

[Open the experimental camera and save a print](MOBILE_GUIDE.en.md#sheet-camera).

---

<a id="develop"></a>

## Development: explore several results from one roll

After sealing a roll, start from a suggested process or open **Free processing** to arrange baths and adjust time, temperature, concentration, and agitation. Explore cross processing, silver retention, uneven development, chemical stains, and reticulation. Preparation summarizes the stock, process, expected film polarity, and step order before execution.

Each development creates an independent batch: retain only the developed film, or scan automatically into Library (format, bit depth, and JPEG quality are set under *Scan & save*). Long-press a batch on the roll page to manage its results directly.

---

<a id="scan"></a>

## Viewing and scanning: keep the film and continue editing

Use the light table to see the film in its original polarity, or hold transparent film against the live camera view. Scan the developed frame to make a photograph.

Start with a scan style, then refine base correction and inversion, light, tone, normalization, saturation, 8-band HSL, and tone/RGB curves. The preview provides a histogram overlay, hold-to-compare, and multi-step undo/redo; after saving, you can keep tweaking while preserving earlier versions.

| Output format | Typical use |
| --- | --- |
| JPEG (Low / Medium / High = 40 / 70 / 100) | 8-bit lossy photos for easy sharing |
| PNG (8-bit / 16-bit) | Lossless output for gallery or file export |
| TIFF (16-bit) | Folder export for further editing |

For higher bit depth, return to the source film and scan as 16-bit PNG or TIFF.

---

<a id="library"></a>

## Library: browse, filter, and trace the source

Cycle between 3-column grid, 5-column grid, and detailed list layouts with either paged or continuous scrolling. Opening a photo smoothly transitions from thumbnail to high-resolution image; long-press to enter batch selection.

Ratings and favorites are independent. Filter by roll, favorites, and rating comparisons (`>`, `<`, `≥`, `≤`), and sort by creation time, file size, or roll name.

| Retained layer | Next steps |
| --- | --- |
| Originals and latent images | Return to the roll and develop again |
| Developed film | View, rescan, or export optical NPZ |
| Scanned photographs | Rate, favorite, export, and trace provenance |

Export the rolls, film, and photos you want to keep before uninstalling or changing phones.

---

<a id="install"></a>

## Installation and current support

- **APK architectures**: Available as `arm64-v8a`, `armeabi-v7a`, `x86_64`, `x86`, and `universal` packages, each installable standalone. Device validation currently focuses on **ARM64 phones**; there is no iOS version. [Build and architecture instructions](../android/README.md)
- **Capture formats**: JPEG is standard. RAW supports uncompressed 8/16-bit Bayer DNG and interleaved 3-channel LinearRaw DNG; Ultra HDR requires Android 14+, a compatible sRGB base, and a real gain map. Compressed DNG and wide-gamut P3 are not fully supported, and scanned outputs remain SDR photographs.
- **GPU acceleration**. Under *Compute & acceleration*, run the self-test to select eligible OpenGL ES 3.1 operations. The remaining stages use the CPU.
- **Desktop interchange**. Both platforms share 29 film stocks, 32 standard single-sheet presets, latent and optical NPZ files, and FFC2 recipe collections.

### Image notes

The project photograph, workflow diagram, and sample images are available under GPL-3.0-or-later.
