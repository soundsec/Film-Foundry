# Film Foundry

[中文](README.md) · **English**　|　[中文文档](docs/README.md) · [English guides](docs/README.en.md)

An open-source simulator for silver-halide materials and darkroom workflows. Exposure, chemical processing, and optical scanning are decoupled, supporting mobile capture, multi-process desktop development, non-destructive rescanning, and secondary optical printing.

[Install](#download) · [Updates](#updates) · [Photos](#process) · [PC](#darkroom) · [App](#mobile) · [Share](#exchange) · [CLI](#developers)

![A bell under the eaves against a blue sky, flanked by berries and their negative on the left and a field and city lights on the right.](docs/images/darkroom-cover.jpg)

<details>
<summary>On the cover · Four photographs in five frames</summary>

The center frame uses Phoenix II D55 at −0.55 EV. The berries at top left use `warm_consumer_negative` and the night scene at bottom right uses `vivid_balanced_negative`. These three frames were processed in Film Foundry 0.5.3 with standard color negative development and the `chrome_saturated_scan` preset.

The negative at bottom left comes from [one exposure developed three ways](#process). The field at top right uses the Kodachrome 64 look. Expand 0.5.2 under [Updates](#updates) to see the original.

The mount, perforations and numbers are part of the cover design.

</details>

<a id="download"></a>

## Download and install

| Public release | First steps |
| --- | --- |
| [**Windows 0.5.3**](https://github.com/soundsec/Film-Foundry/releases/tag/PC-V0.5.3%26Android-V0.2.2) | Portable x64, unsigned Alpha. Extract the base package and run `FilmFoundry.exe`. [Workbench guide](docs/DESKTOP_GUIDE.en.md#workbench) |
| [**Android 0.2.2**](https://github.com/soundsec/Film-Foundry/releases/tag/PC-V0.5.3%26Android-V0.2.2) | Android 8.0 or later. Select `arm64-v8a` for most devices or `universal` if unsure. [Roll workflow](docs/MOBILE_GUIDE.en.md#from-roll-to-photograph) |

**Release history and mirrors** · [GitHub Releases](https://github.com/soundsec/Film-Foundry/releases) · [Google Drive mirror](https://drive.google.com/drive/folders/1aMLlaL3N_q7zjFuBW73jR7osw5X__h5Y?usp=drive_link) · [Baidu Netdisk mirror](https://pan.baidu.com/s/1twJiU7B5h_2-19-T_KrehA?pwd=u6fh) (access code `u6fh`)

<details>
<summary>Upgrade the desktop app, move presets or enable NVIDIA acceleration</summary>

Keep your existing profile directory to reuse presets after an upgrade. [Back up your profile](docs/DESKTOP_GUIDE.en.md#profile-backup) before moving to another drive. The desktop app uses the CPU by default. To use a GPU, download the matching add-on, place the entire `FilmFoundry-CUDA` folder beside the executable, select CUDA in Compute settings and restart.

</details>

<a id="updates"></a>

### Recent updates

[Full changelog](docs/CHANGELOG.en.md) · [Source updates](docs/DEVELOPMENT_SNAPSHOT.en.md)

<details>
<summary><strong>Windows 0.5.3</strong> · Baths and reflection scans</summary>

Select an outgoing connection on the workbench to place a probe and inspect density or silver at that stage, or branch from the same point (such as retaining metallic silver). Scanning adds backed reflection, adjustable lighting geometry, and emulsion relief.

[0.5.3 changes](docs/CHANGELOG.en.md#windows-053) · [Baths and node previews](docs/DESKTOP_GUIDE.en.md#process-blocks-and-node-previews)

</details>

<details>
<summary><strong>Android 0.2.2</strong> · Roll camera, seven materials and print stacks</summary>

The roll camera sets ISO and shutter speed automatically. Tap the scene to focus and meter. [Pro controls](docs/MOBILE_GUIDE.en.md#default-shooting-mode) add Auto, S and M modes. Slide vertically on Focus to adjust the lens and double-tap to restore AF.

Swipe from the roll camera across seven sheet families: peel-apart, integral instant, daguerreotype, photographic paper, wet plate, cyanotype, and platinum/palladium. Prints made from the same negative are grouped in a gallery stack. Keeping a peel-apart master allows separate scanning or printing of the recovered silver negative.

[0.2.2 changes](docs/CHANGELOG.en.md#android-022) · [Prints and stacks](docs/MOBILE_GUIDE.en.md#make-a-positive-directly-or-keep-a-negative-for-printing)

</details>

<details>
<summary><strong>Windows 0.5.2</strong> · Kodachrome-like slides</summary>

Adds 11 Kodachrome-like reversal stocks and seven processing recipes. Each sample below uses the stock's recommended exposure index and a neutral slide scan for comparing highlights, shadow detail, and foliage greens.

![In reading order, the original photograph, Kodachrome 64, Type F and the 64 remjet variant.](docs/images/desktop-0.5.2/kodachrome-comparison.jpg)

[0.5.2 changes](docs/CHANGELOG.en.md#windows-052)

</details>

<details>
<summary><strong>Windows 0.5.1 / Android 0.2.1</strong> · Phoenix II</summary>

HARMAN Phoenix II D55 is included on both platforms. The desktop bracket below fixes standard color negative development and neutral scanning while varying exposure only, illustrating red saturation and sky gradation.

![The original photograph of a pylon and sign, followed by Blue Phoenix scans at −1 EV, 0 EV and +1 EV.](docs/images/desktop-0.5.2/blue-phoenix-bracket.jpg)

[0.5.1 and 0.2.1 changes](docs/CHANGELOG.en.md#patch051021)

</details>

<a id="process"></a>

## Processing pipeline

**Exposure → Latent image → Chemical baths → Developed film → Scan or enlargement**

![Top row, developed film viewed by transmitted light. Bottom row, the corresponding scans. Left to right, standard color negative, cross reversal with mask removal, and bleach bypass.](docs/images/examples-en/one-latent.jpg)

**One latent image, three processes.** The top row shows transmitted appearances of the developed film; the bottom row shows the corresponding scans. Left to right: standard color negative development, reversal with mask removal, and bleach bypass.

[Original photo](docs/images/fruit-and-leaves.jpg) · [Processing and scan settings](docs/SHOWCASE.en.md#shared-process)

- **Redevelopment.** A saved latent image can be developed repeatedly under different times, solutions, or bleaching sequences.
- **Read-only scanning.** Rescanning and grading read the optical master without modifying the developed film.
- **Optical printing.** A developed negative can be projected onto paper or another light-sensitive material as a subsequent exposure.

[Film sensitivity comparison](docs/SHOWCASE.en.md#film-stocks)　·　[Scenes and recipes](docs/SHOWCASE.en.md#recipes)

<a id="darkroom"></a>

## Desktop capabilities

### Bath arrangement and node inspection

Open an image in the gallery, select a stock and its recommended process, and generate exposure or process test strips with `Ctrl+T`. Clicking an outgoing wire in the bath workbench and opening the probe preview inspects metallic silver, dye, or silver-halide distributions after that stage, allowing direct comparison before and after bleaching.

The ordered list, vertical blocks, and zoomable workbench share one draft. Branches can be created from completed process checkpoints while retaining earlier results, and individual frames from a developed roll can be selected for optical enlargement, dodging, and burning.

[Baths and node previews](docs/DESKTOP_GUIDE.en.md#process-blocks-and-node-previews)　·　[Desktop screenshot](docs/images/desktop-0.5.3/workbench.en.png)

### Film preparation and edge layouts

Custom materials can be defined from the base and emulsion stack, including spectral sensitivity, grain, and halation. Film preparation supports uncoated reserve regions, base printing, and pre-exposure on defined areas to compare transmitted and reflected behavior after development.

Edge layouts start from 135 or 120 templates with independent perforation, margin, and transport-wear controls on each side, plus edge imprints for aperture, shutter speed, focal length, or film dimensions. Configurations save as preparation presets and can be overridden per workspace.

[Preparation and film edges](docs/DESKTOP_GUIDE.en.md#preparation)　·　[Emulsion layers](docs/SHOWCASE.en.md#coatings)　·　[Grain and halation](docs/SHOWCASE.en.md#details)

### Non-roll material families

In addition to roll film, the desktop darkroom includes seven material families: peel-apart, integral instant, daguerreotype, silver gelatin paper, wet-plate glass negative, cyanotype, and platinum/palladium. The samples below render the same source photograph across all seven families.

![Top row, original, peel-apart, integral instant and daguerreotype. Bottom row, wet-plate glass negative, silver gelatin paper, cyanotype and platinum/palladium print.](docs/images/examples-en/seven-materials.jpg)

[Materials and viewing conditions](docs/SHOWCASE.en.md#materials)　·　[Color film and filters](docs/SHOWCASE.en.md#lens-filters)　·　[Filters for black and white](docs/SHOWCASE.en.md#silver-filters)

### Transmission, reflection, and lighting

Transparent negatives and slides support both transmitted light and backed reflection; opaque materials use reflection. Scanning configures illumination intensity, color temperature, and lamp geometry before scanner gain. With emulsion relief enabled, grazing incidence and viewing angles reveal surface topography; uniform diffuse illumination provides an even view of prints.

[Lighting, film optics and relief](docs/DESKTOP_GUIDE.en.md#scan-light)　·　[Scanning and output](docs/DESKTOP_GUIDE.en.md#output)

<a id="mobile"></a>

## Mobile client

**Roll capture**　Select stock, frame format, roll length, and capture format before loading. Supports manual advance, multiple exposure, and half-frame pairing. Processes are chosen after sealing, and a single roll can retain multiple development batches.

**Sheet capture and printing**　Swipe across seven sheet families on the camera screen for single-shot proofing or queued background output. A single negative (such as a wet-plate glass negative) can be printed onto paper or cyanotype, with related prints grouped in a library stack. Retaining the master of a positive/negative peel-apart pair allows separate scanning of the recovered silver negative.

[Mobile guide](docs/MOBILE_GUIDE.en.md)　·　[Printing and stacks](docs/MOBILE_GUIDE.en.md#make-a-positive-directly-or-keep-a-negative-for-printing)　·　[Viewing and scanning](docs/MOBILE_GUIDE.en.md#viewing-and-scanning)

<a id="exchange"></a>

## Cross-platform exchange

| Direction | Scope and format |
| --- | --- |
| Both ways | **Stocks, processes, and edges.** Offline short codes use `FFS2:` and full recipes use `FFC2:`. If the short code exceeds 400 characters, save the entire selection as one `.ffc2` file. Standalone edge layouts use `FFPL2:`. |
| Phone → desktop | **Roll redevelopment.** Place the `.ffroll.json` manifest beside the exported latent NPZ files and open them in the desktop electronic roll importer. |
| Phone → desktop | **Optical rescanning.** Export a developed optical master as an NPZ file and open it directly in the desktop scanner for read-only relighting. |

[Share recipes](docs/DESKTOP_GUIDE.en.md#preset-sharing)　·　[Receive and forward on mobile](docs/MOBILE_GUIDE.en.md#baths-and-recipes)　·　[Export files](docs/MOBILE_GUIDE.en.md#saving-and-export)

<a id="developers"></a>

## Running from source and batch processing

<details>
<summary>Start the desktop application or process the bundled sample via CLI</summary>

Use Python 3.11 or newer. Run these commands from the repository root.

```bash
python -m pip install -r requirements.txt
python run_film_foundry_launcher.py
```

With dependencies installed, you can also apply the sample recipe directly.

```bash
python -m film_foundry.app.cli full docs/images/fruit-and-leaves.jpg outputs/example.png --preset film_foundry/presets/generic_color_negative.json --format png --progress
```

For a batch, specify separate input and output directories. Replay an exported desktop session with `--session` or load a full configuration with `--preset`. The portable build includes `FilmFoundryCLI.exe`.

</details>

[CLI and batches](docs/DESKTOP_GUIDE.en.md#cli)　·　[JSON API](docs/DESKTOP_GUIDE.en.md#external-api)　·　[Python scripts](docs/DESKTOP_GUIDE.en.md#scripts)　·　[Build instructions](packaging/README.md)　·　[Android source](android/README.md)

## Documentation and scope

[All guides](docs/README.en.md)　·　[Desktop](docs/DESKTOP_GUIDE.en.md)　·　[Mobile](docs/MOBILE_GUIDE.en.md)　·　[Examples and recipes](docs/SHOWCASE.en.md)　·　[Technical reference](docs/REFERENCE.en.md)　·　[Changelog](docs/CHANGELOG.en.md)

**Materials and devices**　Simulations depend on material parameters, processing and viewing conditions. Recipes explore the characteristics of commercial stocks. Matching a specific batch requires measurements. Android uses its own reduced models and gains support for desktop processes in stages. Send a full recipe if the receiver lacks the short code’s baseline. A phone can forward the original code even when it cannot run the process. [Model and parameters](docs/REFERENCE.en.md#model)

**Input and color**　Desktop supports JPEG, PNG, TIFF, BMP, WebP, Ultra HDR JPEG and DNG. To preserve a camera maker’s RAW rendering, export a 16-bit TIFF with an embedded sRGB profile from the manufacturer’s software. [Decoder credits and licenses](THIRD_PARTY_NOTICES.md#desktop-050-input-codecs)

**Languages**　Both apps include Chinese and English, plus Japanese, French and German marked as AI translations. Documentation is available in Chinese and English. [Create a language pack](docs/TRANSLATING.en.md)

## Acknowledgements and license

Thanks to spektrafilm, Fotufilm, Smits for his spectral research and the authors of our open-source dependencies. The [acknowledgements](docs/REFERENCE.en.md#acknowledgements) cover design references and algorithms used. AI tools assisted development. All comparisons on this page use the project’s own photographs and actual software output.

**[soundsec](https://github.com/soundsec/Film-Foundry)**　·　[GPL-3.0-or-later](LICENSE)　·　[Third-party notices](THIRD_PARTY_NOTICES.md)　·　[Source status](docs/REFERENCE.en.md#source)　·　Contact the author for other licensing options.
