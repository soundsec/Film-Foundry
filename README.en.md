# Film Foundry

![Input, color negative, reversal, negative-to-reversal processing, and bath accidents](docs/images/examples-en/three-scenes.jpg)

## About the project

Film Foundry is an image-creation tool organized around **imaging materials and photographic processes**. Exposure creates a latent image, materials and baths form the developed medium, and read-only viewing and scanning bring it to screen. Use the same material to explore cross processing, silver retention, and processing accidents.

**Current public downloads · Windows 0.5.2 · Android 0.2.1** · [中文](README.md) · [Command line & API](docs/DESKTOP_GUIDE.en.md#cli) · [Python scripts](docs/DESKTOP_GUIDE.en.md#scripts) · [Changelog](docs/CHANGELOG.en.md#windows-052)

[Windows 0.5.2](https://github.com/soundsec/Film-Foundry/releases/tag/PC-V0.5.2) · [Android 0.2.1](https://github.com/soundsec/Film-Foundry/releases/tag/Android-V0.2.1)

**Release history and mirrors** · [GitHub Releases](https://github.com/soundsec/Film-Foundry/releases) · [Google Drive mirror](https://drive.google.com/drive/folders/1aMLlaL3N_q7zjFuBW73jR7osw5X__h5Y?usp=drive_link) · [Baidu Netdisk mirror](https://pan.baidu.com/s/1twJiU7B5h_2-19-T_KrehA?pwd=u6fh) (access code `u6fh`)

- **Windows x64 portable (unsigned Alpha)**: Extract the complete base folder and open `FilmFoundry.exe` (runs on CPU by default). For NVIDIA GPU acceleration, place the optional `FilmFoundry-CUDA` folder beside the executable and select CUDA in Compute settings.
- **Android mobile (0.2.1)**: Requires Android 8.0 or later. Install `arm64-v8a` on modern 64-bit ARM phones, or `universal` if unsure.

This release also adds storage histories for film and solutions, portable backups of settings and presets, and silver plating governed by the silver supplied by the bath. [Windows 0.5.2 changelog](docs/CHANGELOG.en.md#windows-052)

## Kodachrome-like reversal film

Windows 0.5.2 includes 11 Kodachrome-like reversal stocks and seven process recipes. All three scans use our photograph of a gardener, exposed at each stock’s recommended EI and scanned with the neutral slide preset. Compare the highlights on the white shirt, the shadow under the hat and the green leaves.

| Kodachrome 64 · EI 64 | Kodachrome Type F · EI 12 | Kodachrome 64 remjet variant · EI 64 |
| --- | --- | --- |
| ![Gardener scanned with Kodachrome 64](docs/images/desktop-0.5.2/64.jpg) | ![The same gardener scanned with Type F](docs/images/desktop-0.5.2/type_f.jpg) | ![The same gardener scanned with the 64 remjet variant](docs/images/desktop-0.5.2/64_remjet.jpg) |
| K-14-like | K-11-like | K-14M-like |

## Blue Phoenix · HARMAN Phoenix II D55

In our photograph of a power pylon, the red lettering and yellow frame of a warning sign stand out against a gray-blue sky. This Windows 0.5.2 sample uses Blue Phoenix with standard color negative processing and the neutral negative scan. The stock is also available on Android.

<img src="docs/images/desktop-0.5.2/blue-phoenix.jpg" alt="Blue Phoenix scan of a pylon and a yellow-framed warning sign with red lettering" width="380">

## Mobile

Android follows its own release schedule. We first stabilize the material and process architecture on desktop, then design a reduced model for the phone’s compute and memory budget. Each feature also needs to work well while shooting a roll, previewing a frame and developing on-device. New desktop stocks and processes can therefore arrive on Android in a later release.

[Illustrated mobile overview](docs/MOBILE_SHOWCASE.en.md) · [Mobile guide](docs/MOBILE_GUIDE.en.md) · [Android source and build instructions](android/README.md)

![Mobile workflow illustration: load, shoot, develop, scan, and organize](docs/images/mobile-0.2.0/workflow.en.svg)

Shoot a roll with manual or automatic advance, multiple exposures, reverse loading, or paired half-frames. After development, adjust the light and curves for each scan. The samples below show how the same red fruit and leaves render on three materials.

| Warm daylight peel-apart | Rich colour instant | Cyanotype |
| --- | --- | --- |
| ![Warm daylight peel-apart](docs/images/mobile-0.2.0/peel-warm_daylight.png) | ![Rich colour instant](docs/images/mobile-0.2.0/integral-rich_colour.png) | ![Cyanotype](docs/images/mobile-0.2.0/cyanotype.png) |

## Desktop

Open a photo from the gallery and compare stocks on a portrait, landscape, or building. Use test strips and density probes to choose an exposure, or open the coating editor to change how an emulsion responds.

![Desktop workbench](docs/images/desktop-0.5.1/workbench.en.png)

[Desktop guide](docs/DESKTOP_GUIDE.en.md) · [Upgrade and back up a profile](docs/DESKTOP_GUIDE.en.md#profile-backup) · [Compare emulsion layers](docs/SHOWCASE.en.md#coatings)

## Features

- Color and black-and-white negative and reversal stocks sharing one processing architecture, with cross processing, push/pull, silver retention, and layered emulsion response.
- Grain, emulsion MTF, halation, reverse loading, lens filters, light leaks, gate debris, FFPL2 factory edge plates, material ageing, and processing accidents.
- Separate latent images, developed media, and scans; rescan and grade the same medium repeatedly without altering formation results.
- Seven experimental material families (peel-apart, integral instant, daguerreotype, photographic paper, wet plate, cyanotype, platinum/palladium), spectral exposure/viewing, 16-bit TIFF, plate-layer export, and a CLI JSON API.

## One material, different processes

The same latent image is developed as a standard color negative, a reversal positive with mask-dye removal, and a silver-retaining negative. Developed media appear on top, scans below.

![One latent image, three processes](docs/images/examples-en/one-latent.jpg)

## How do different film stocks render red fruit?

The top row pairs our photograph of red fruit and green leaves with a color negative and a color reversal scan. The bottom row uses identical exposure, development, and scanning across three monochrome silver negatives—the tonal shift between fruit and leaves comes purely from panchromatic, orthochromatic, and blue-sensitive emulsion responses.

![Our source photograph alongside color negative, color reversal, panchromatic, orthochromatic, and blue-sensitive film scans](docs/images/examples-en/film-stocks.jpg)

[Lens filters on color film](docs/SHOWCASE.en.md#lens-filters) · [Filters on silver negatives](docs/SHOWCASE.en.md#silver-filters) · [Instant film, plates, and prints](docs/SHOWCASE.en.md#materials) · [Grain, MTF, and halation close-ups](docs/SHOWCASE.en.md#details)

## Quick start

**Python 3.11 or newer** is recommended when running from source:

```bash
pip install -r requirements.txt
python run_film_foundry_launcher.py
```

Desktop builds accept JPEG, PNG, TIFF, BMP, WebP, Ultra HDR gain-map JPEGs, and camera DNGs (`tifffile` validates the DNG container and `rawpy` / LibRaw decodes 16-bit linear data for exposure; see [decoder credits and licenses](THIRD_PARTY_NOTICES.md#desktop-050-input-codecs)).

> **Keeping the camera look**: To preserve a camera's RAW filter, film simulation, or manufacturer rendering, apply that style in the manufacturer's software and export a 16-bit TIFF with an embedded sRGB profile before importing.

### Run an existing recipe from a terminal or script

Use the desktop workbench to choose materials and adjust recipes visually. With dependencies installed in a source checkout (or using `FilmFoundryCLI.exe` in the portable folder), run the command below to process the bundled sample photo with a complete JSON recipe:

```bash
python -m film_foundry.app.cli full docs/images/fruit-and-leaves.jpg outputs/example.png --preset film_foundry/presets/generic_color_negative.json --format png --progress
```

Pass a photo directory and a separate output directory for batch runs, using `--session` for exported desktop sessions or `--preset` for full configurations (`--progress` writes stage progress to stderr). To run fixed settings from an IDE, edit the top of `film_foundry/tools/run_darkroom.py` and run `python -m film_foundry.tools.run_darkroom`. [CLI & JSON API](docs/DESKTOP_GUIDE.en.md#cli) · [Python and IDE scripts](docs/DESKTOP_GUIDE.en.md#scripts)

## Guides and reference

| Document | Contents |
| --- | --- |
| [Documentation index](docs/README.en.md) | Full catalog of bilingual user guides, translation docs, and technical references |
| [Changelog](docs/CHANGELOG.en.md) | Windows and Android release notes and version history |
| [Desktop guide](docs/DESKTOP_GUIDE.en.md) | Gallery, workbench, A/B stock views, coatings & filters, test strips, export, CLI, and movie masters |
| [Command line & JSON API](docs/DESKTOP_GUIDE.en.md#cli) / [Scripts](docs/DESKTOP_GUIDE.en.md#scripts) | External JSON integration, folder batches, staged rescanning, and batch resume |
| [Mobile overview](docs/MOBILE_SHOWCASE.en.md) / [Mobile guide](docs/MOBILE_GUIDE.en.md) | Mobile workflow, interface screenshots, installation, controls, and resource management |
| [Examples and recipes](docs/SHOWCASE.en.md) | Film sensitivity, layered coatings, lens filters, instant film, plates, prints, and detail crops |
| [Technical reference](docs/REFERENCE.en.md) | Unified material/process model, film edge formation, parameter dictionary, spectra, and performance |
| [Development snapshot](docs/DEVELOPMENT_SNAPSHOT.en.md) | Milestone checkpoints, compatibility notes, and experimental boundaries |
| [Build instructions](packaging/README.md) | Build Windows EXE, optional CUDA add-on, and Android APK from the public source |

## Acknowledgements and license

Thanks to spektrafilm, Fotufilm, Smits's spectral research, and the authors of all open-source dependencies. [Acknowledgements](docs/REFERENCE.en.md#acknowledgements) distinguish design references from adopted algorithms. AI tools assisted development.

[GPL-3.0-or-later](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md) · [Source status](docs/REFERENCE.en.md#source). Contact the author for other licensing arrangements.

Author: **soundsec** · [GitHub](https://github.com/soundsec/Film-Foundry)
