# Film Foundry Mobile

[中文](MOBILE_GUIDE.md) · [Illustrated overview](MOBILE_SHOWCASE.en.md) · [Project home](../README.en.md)

[Installation](#android-installation) · [Roll workflow](#from-roll-to-photograph) · [Camera controls](#camera-controls) · [Sheets](#sheet-materials-and-printing) · [Baths & recipes](#baths-and-recipes) · [Viewing & scanning](#viewing-and-scanning) · [Library](#rolls-and-library) · [Export & exchange](#saving-and-export)

This guide covers [Android 0.2.2](CHANGELOG.en.md#android-022), including Pro camera controls, single exposures, print stacks, reflection and linear scanning, text size, and `FFS2:` short codes.

## Android installation

**[Android 0.2.2](https://github.com/soundsec/Film-Foundry/releases/tag/PC-V0.5.3%26Android-V0.2.2)** runs on Android 8.0 or later. Install `arm64-v8a` on a 64-bit ARM device or choose `universal` if unsure; packages for `armeabi-v7a`, `x86_64`, and `x86` are also provided. Each device requires one APK. [Source and build instructions](../android/README.md)

- **Permissions & backups**: Camera permission is used for capture and live transmission viewing. Background processing and print queues use a foreground service and notifications; older Android versions may request storage permission for system-gallery export. App-private rolls and film are excluded from Android auto-backup, so export important resources before uninstalling or switching devices.
- **Supported capture formats**:
  - **JPEG**: The camera captures and processes a still photo. Film Foundry reads it and applies the inverse sRGB transfer function before simulating film exposure. Capture prioritizes a short shutter delay.
  - **RAW (DNG)**: Supports uncompressed 8/16-bit Bayer DNG and interleaved three-channel LinearRaw DNG (Bayer is demosaiced by active-area phase; LinearRaw reads three channels directly), calibrated into linear working RGB.
  - **Ultra HDR**: Requires Android 14+, a compatible sRGB base image, and a real gain map; availability depends on the device. Compressed DNG and wide-gamut P3 are not fully supported, and 16-bit scanned outputs remain SDR images.

## From roll to photograph

1. **Load**: Choose film stock, gate, capacity, capture format, and size on Camera. Open **More loading settings** for naming, pairings, and rewind options.
2. **Shoot**: Use the landscape viewfinder to tap-to-focus/meter, pinch-to-zoom, and adjust EV. An unfinished roll can be left at any time and resumed later.
3. **Seal**: Seal the roll from the camera menu to move it to Rolls for development.
4. **Develop**: Open the roll in Rolls, pick a process preset, or arrange custom baths in **Free processing**.
5. **View and scan**: Open a developed frame on the light table or in the scanner, adjust style, light, color, and curves, then save to Library.

## Camera controls

| Control | Behavior |
| --- | --- |
| Manual advance | The shutter locks after each shot; tap **Advance** to move to the next frame |
| Multiple exposure | Tap **Multi** to re-cock the shutter on the current frame |
| Auto advance | Enable in camera settings to advance automatically after saving (a quick toggle stays on the capture screen) |
| EV and zoom | Slide vertically on the left for EV and horizontally on the bottom for zoom; double-tap to reset |
| 135 panoramic gate | Adds unexposed top/bottom bands on 135 frames; toggle before advancing, with each exposure retaining its own state |
| Lenses and flash | The bottom left displays capture dimensions and format; tap the lens ID and approximate equivalent focal length to switch lenses, and use the right button for flash |
| Format and framing guides | Open the right sliders: select JPEG, HDR (Ultra HDR), or DNG (RAW) in the top row and Simple, Center, Golden, or Thirds in the bottom row; only formats supporting the current dimensions are offered |

- **Multi-camera sizing**: Selecting **Maximum useful size** picks the highest pixel count within the gate whenever switching lenses. Selecting specific dimensions locks that size even if it is the largest listed. Multiple exposures on one frame retain the first exposure's dimensions.

### Default shooting mode

Applies to the [Android 0.2.2](CHANGELOG.en.md#android-022). On Camera, select **Default shooting mode** (**Simple** is the factory default, where the camera sets ISO and shutter speed automatically). Toggle **Pro controls** in the finder menu to switch for the active session; reopening the finder from the loading page restores the saved default.

| Pro exposure mode | Shutter speed | ISO |
| --- | --- | --- |
| Auto | Automatic | Automatic |
| S · Shutter priority | Manual | Metered automatically |
| M · Manual | Manual | Manual |

Tap **ISO** on the left column to switch exposure modes for the session. Shutter input uses milliseconds (for example, `8 ms` corresponds to `1/125 s`). Tap shutter speed or EV to open the command dial and slide vertically; changing shutter speed in S keeps ISO automatic.

- **Metering**: Tap **Meter** on the left or select from the finder menu. Spot is default, positioning focus and exposure on tap; Center keeps metering centered while focus follows tap; Global leaves exposure evaluation to the camera. EV adjusts automatic exposure in all modes.
- **White balance**: Tap **WB** to pick presets such as daylight or cloudy, and **AWB** to return to automatic. Auto mode supports WB lock, and cameras with native temperature control accept Kelvin input.
- **Manual focus**: Under Pro, slide up on **Focus** in the left column to focus nearer and down to focus farther, or tap once to open the vertical focus ring beside it and drag. The lens tracks continuously and holds on release; double-tap the original **Focus** button or tap **AF** below the ring to restore continuous autofocus.
- **Sheet materials**: All seven families keep tap-to-focus/metering, EV, and zoom; Auto / S / M exposure modes apply to roll film only.
- **Device and mode limits**: Available controls depend on the active lens (fixed-focus lenses hide manual focus). Center and Spot request metering regions of roughly 40% and 10% of frame width and height respectively, with weighting determined by the camera. Under manual focus, tapping updates only active automatic metering; M disables EV compensation, AE lock, and photo flash. S prefers native shutter priority; on lenses offering manual sensor control only, capture computes and locks ISO within lens limits from the latest metered preview (preview stays on auto exposure, so motion blur may differ from the final shot, and photo flash is disabled).

### Home layout & roll loading

- The roll page separates **Loaded roll**, **Camera & capture settings**, and **Next-roll defaults**. The loaded roll displays its frozen stock, format, capacity, and progress. **Default shooting mode** sets the controls for subsequent exposures. Next-roll defaults (grain, ageing, MTF softness, halation, sprockets, and factory edge lettering) freeze into a roll only when loaded.
- The loader lists 17 daily stocks by default; enabling **Show more stock variants** lists all 22 regular stocks and variants. Negatives appear first, followed by reversals, each grouped into Color, B&W, and Special.
- The roll-loading dialog summarizes grain, ageing, and film-edge settings; **Adjust grain / ageing / film edges…** updates that summary without losing the selected stock, format, or length.
- Open the right sliders and tap **Finder help** to reopen the landscape guide.

### Camera effects & text imprinting

- **Camera effects**: Organized under **Light leaks / Gate dirt / Imprint** tabs with a fixed sample preview and active-effects summary. Combine up to 8 independent light-leak components (each with shape, direction, and strength; setting strength to zero preserves placement). Dust, debris, hair, insects, and imprinting combine freely and apply only to future exposures.
- **Text imprinting**: Accepts up to **24 uppercase/lowercase English letters, digits, spaces, and ASCII punctuation** (full-width ASCII is normalized; CJK and emoji are unsupported; blank disables imprinting). Date-only strings use classic numeric glyphs; adding letters or other punctuation switches the string to a 5×7 dot-matrix font. Brightness spans 0–200% (100% baseline), with four corner presets plus horizontal/vertical sliders.
- **Gate orientation & half-frame pairs**: New exposures fix date and text to the film gate by default; disabling this places the imprint relative to the viewed image. Before shooting half-frame rolls, enable **Print on the first frame of each half-frame pair** to expose one imprint on odd frames (1, 3, 5, …) while leaving even frames clean. Scanning retains imprints already exposed on the film.
- **Capture details on the film edge**: Open **Next-roll defaults → Sprockets & factory marks**, select both edges, one edge, or no perforations, tap **Arrange capture details**, select aperture, shutter, actual focal length, ISO, or film size to replace the top or bottom row, and set dimensions under **Film size label (mm)**. Changes take effect on the next loaded roll.
- **Factory edge plate (FFPL2)**: Use **Arrange factory marks → Free plate / FFPL2** to edit text, capture fields, frame numbers, symbols, barcodes, and stencils. Supports desktop Print sans, Code 128 C data sources and quiet zones, print length, and module width. Share layouts via `FFPL2:` and complete edge configurations via `FFC2:`.
  - **Edge printing scope**: Preview readings are illustrative; actual marks record measured single-shot values, leaving missing readings and multiple exposures blank. The film size label is independent of cropping. For complex desktop perforations, intrusion, or wear, retain the original code for forwarding and use **Preview mobile copy** before saving standard mobile margins and holes.
- **Grain, MTF, and halation**: Set strength before loading (*Natural* retains stock defaults; *Grain Off* disables both dye and silver grain). On new 0.2.2 rolls, the lightweight model shares one grain sample set across layers while each layer responds according to stock and development; already loaded rolls keep their original settings.

<a id="sheet-materials-and-printing"></a>

## Sheet materials and printing

This section applies to the [Android 0.2.2](CHANGELOG.en.md#android-022). Tap the page title on Camera to jump directly to a family, or swipe horizontally / tap the arrows to switch between **Roll film** and seven sheet families: **Peel-apart, Integral instant, Silver plate, Photographic paper, Wet plate, Cyanotype, and Platinum / palladium**. Each sheet page remembers its last stock, and sheet capture leaves the loaded roll at its current frame.

### Sheet capture and background printing

1. **Stock and viewfinder**: Tap the stock name to open the thumbnail strip and select a variant. Configure lens, JPEG / HDR / DNG, capture size, aspect ratio, guides, and print options on Camera, then tap **Shoot** to review settings and enter the finder. Tap to focus and meter or pinch to zoom; EV and zoom sit above the shutter, top-left arrow returns, and **?** opens stock help.
2. **Interactive proofing**: Press the shutter and tap **Proof** (drag up on peel-apart film to reveal the print), then tap **Save to library** to store the result under **Library → Photos**.
3. **Background queue**: Enable **Background print** before capture so each shutter press queues the original with its current settings; shooting resumes once the shutter clears, and later changes apply only to new captures.

- **Queue behavior and storage**: Prints finish in capture order. You can leave the camera, pause from the notification, and tap **Resume queue** on Camera (while paused, the first queued sheet can be discarded). After an interruption, reopening the app resumes queued work. Each queued sheet keeps one original until finished or explicitly discarded; background printing skips manual proofing and peeling.
- **Stock switching and film packs**: Silver plates, cyanotypes, and photographic papers can switch variants during capture or proofing via the stacked-sheets icon left of the shutter; wet plates and platinum/palladium return to stock selection. Instant and peel-apart stocks load in separate packs of 8 or 10 sheets; each successful capture consumes one sheet even if discarded (proofs, saves, and retries consume no extra sheets). Packs can be resumed later, or tap **Unload** and confirm to discard only the unused sheets in that pack and change stock.
- **Resuming a pack**: Capture format, aspect ratio, and maximum print edge remain editable on Camera and persist independently per pack family. After the first exposure, a fixed capture size restricts formats and lenses to compatible options while maximum size follows the chosen lens and format.
- **Aspect ratios and framing guides**: Sheet families default to 4:3, with 3:2, 1:1, 5:4, 16:9, and Full sensor available and rotating with portrait/landscape orientation. The finder, proofs, saved photos, and queued prints share one centered crop; the line below the stock name shows capture size, format, and ratio. Golden guides sit near 38.2% and 61.8%; Thirds sit near 33.3% and 66.7%; guides appear only in the finder.
- **Capture settings, preview scene, and audio**: Tap the sliders right of the shutter in the finder to switch framing guides; maximum size tracks lens changes while a fixed size restricts switching to lenses supporting it. Under **Settings → Material previews**, choose the 24-colour chart, grayscale, *Fruit and leaves*, or **Add preview image** (stored privately at up to 480 px on the long edge; removing it leaves the system original untouched and restores the 24-colour chart), shared by samples, thumbnails, and print-receiver selection. Expand **Camera sounds** in **Settings** for audio; tap **?** beside **Import & share recipes** under **Settings → Recipes** for input and compatibility notes.

### Final print size and preview boundaries

- **Maximum print edge (px)**: Select **1280**, **3072 (default)**, or **4096** on Camera; the selection persists across sessions, and queued shots use the size stored at capture.
- **Full-resolution re-read**: Capture previews cap at 768 px on the long edge. Saving re-reads the original capture file with the same stock, inversion state, and random seed; **Cancel print** returns to the active capture to retry.
- **Exposure records**: Under **Library → Photos → Photo information**, **Exposure record** shows original format, aperture, shutter speed, focal length, and ISO, and **Capture details** retains encoding/decoding records; subsequent prints trace back to the initial capture.
- **Scope**: Smaller captures retain their native dimensions; unqueued temporary files are freed on retake or exit. RAW requires a decodable DNG and Ultra HDR requires a supported base image and gain map; if decoding fails, choose another format and retake. Judge fine texture on the saved output rather than the preview.

<a id="make-a-positive-directly-or-keep-a-negative-for-printing"></a>

### Initial inversion, printing, and material stacks

Regular black-and-white and colour papers, wet-plate glass negatives, cyanotypes, and platinum/palladium prints default to **Invert exposure** on the Camera page. Negative-working stocks share the last toggle state; positive-working stocks such as direct-positive paper hide the switch while preserving that state. The viewfinder and original capture stay normal, and only the light delivered to the first sheet is inverted.

- **Printing one negative onto multiple materials**:
  1. Select a glass negative under **Wet plate**, disable **Invert exposure**, capture, and save via **Proof → Save to library** before altering settings.
  2. Open the negative in **Library → Photos**, choose **Print onto new material**, select a receiving material (such as regular paper), adjust print exposure to inspect the proof on release, and tap **Save new sheet**.
  3. Repeat from the original negative onto cyanotype or another sheet family. Open **Material stack and sources** on any print to inspect each material, transmission or reflection path, print exposure, and sibling branches. Printing from a paper positive onto another negative-working sheet produces a negative.
- **Film and peel-apart printing**: Developed transparent film also provides **Print onto new material** and **View print branches**. Peel-apart film prints from either the receiver or donor (recovered silver negatives print by transmission; ordinary donor residue uses reflection). Printing uses original orientation and optical data, excluding viewer rotation, scan grading, and initial inversion.
- **Film & sheets view and stacks**: Under **Library → Film & sheets**, filter by **All**, **Film**, **Sheets**, or **Recovered** (clearing any roll filter reveals individual sheets; **Photos** lists finished images and saved scans). Sheets sharing a source stack on one card whose badge counts retained masters. Open a card and tap **Stack** to revisit earlier masters, inspect exposure, layer dimensions, and storage, or expand downstream branches; deleting an upstream master leaves saved downstream prints accessible.
- **Recovered silver negatives**: Both B&W positive / negative and Dense silver positive / negative stocks clear automatically during output. Tap a face label or swipe across the preview to switch between receiver and silver negative, or open the negative directly from **Recovered**. Tap **Scan**, optionally enable **Scan as positive**, adjust gain, and tap **Save scan**. **Print** reads the selected original face independently of scan settings.
- **Retention and deletion**: By default both the photo and its material master are saved. Deleting a photo keeps its master, allowing **More… → Render photo again** or **Export material NPZ** from the material card. **Delete master…** removes all faces of that material (including both faces of a paired sheet) while keeping saved photos, separate scans, and downstream prints.
- **Availability and limits**: Ordinary donor residue supports reflection viewing and printing only. If you clear **Keep material master** or **Keep master and recovered negative** before shooting, or choose **Image only** or **Positive only** when printing, the app saves the image and its history. Negative recovery, further printing, material NPZ export and tilt viewing require a master. Print proofs cap at 192 px on the long edge; formal prints keep the source sheet's master dimensions (up to 4096 px from transparent film), support `−6` to `+6 EV` in `0.25 EV` steps, and allow up to 16 sequential print steps across the seven sheet families. Older silver plates with masters remain printable; flat legacy images remain viewable and exportable.

### Tilt a silver plate

- After processing, tap **View silver plate · Tilt**. Hold the phone steady and tap **Recenter**. Tilt a few degrees in any direction to see highlights and changes in silver-particle brightness. Choose **Manual** to drag the viewing angle directly.
- Saved plates reopen from **Library → Photos → ••• → View silver plate · Tilt** without modifying the saved image; if the photo was deleted, open the plate from **Film & sheets** and tap **Tilt view**.
- **Scope**: Silver plates use a dedicated reflection viewer; manual drag takes over when motion sensing is unavailable.

## Baths and recipes

### Preparation & recipe selection

- Development opens on **Prepare**, summarizing loaded stock, resolved process, expected film polarity, and step order before tapping **Start** (unfinished tasks resume automatically).
- Under **Choose a process**, scroll or swipe across Recommended, Processes, Bath styles, and My recipes; tap a row to apply.
- Top tabs open **Bath conditions**, **Processing incidents**, **Additional base bleaching**, and **Scan & save**. Prepare, Free processing, and individual bath editors display a live **synthetic process chart** reflecting draft settings.
- Color stocks processed in B&W baths are tagged as silver images with their native base retained. Pairing a dye-free B&W stock with a full color process prompts a warning that silver bleaching may clear the image and offers a one-tap switch to color-negative with retained silver.

### Free processing & processing incidents

- **Free processing**: Starts with the base bath sequence and switches across **Shared chemistry / Agitation / Reactions / Adjacency & DIR**. Select any bath to view inherited conditions or override locally (*Shared bath duration* applies to baths without a local duration, not total time). **Done** updates the workbench draft; **Apply to this development** commits it to Prepare, prompting before discarding pending edits.
- **Gyroscope agitation**: Record physical agitation with the gyroscope or enter values manually. Each run creates an independent batch so one roll can be developed repeatedly.
- **Incidents & base bleaching**: Managed separately. Uneven development, chemical stains, and reticulation each support **Inherit / Off / Set** with 24-step in-session undo/redo (continuous slider drags count as one step). *Clean process* disables only those three incidents while retaining grain and stock settings.
- **Recipes & custom coating stacks**: Material, bath, and scan definitions are managed independently under Settings and exchanged via `FFC2:` codes while loaded rolls and existing tasks retain frozen recipes. Pasting a desktop `FFC2:` collection lets you select film, process, scanner, or exposure/rebate items (standalone solutions paste into individual baths under **Chemistry**; saved process codes carry bath definitions, order, and conditions together). Under a material copy's **Film coating stack**, emulsions, filter layers, and supports can be added, reordered, edited, and exported to desktop via `FFC2:`.

### Recipe sharing, short codes, and special processes

Short-code (`FFS2:`) and special-process validation rules below apply to the [Android 0.2.2](CHANGELOG.en.md#android-022).

- **Short codes and single-file export**: Under **Settings → Recipes → Import & share recipes**, tap **Share current recipe**, or paste a code and choose **Shorten the pasted code** (compressed in the background). If the code exceeds 400 characters, tap **Save file** to write the complete recipe to one `.ffc2` file, or choose **Save complete recipe** directly.
- **Opening files and standalone baths**: Tap **Open recipe file** to load a file, then **Apply share code** to open a collection and select **Share selected presets** or **Apply selected**. For standalone solutions, select the target bath in the process editor and tap **Open bath file**. New scanner settings work on existing results while loaded rolls keep their film.
- **Special processes and validation**: **Special stock and process…** provides the 11 Kodachrome-like stocks and Ilfochrome Classic with P30 (select **Current share / default stock** when loading a new roll; Ilfochrome uses a reflective support with directional or diffuse light). Select both the modified stock and its process so Android can verify the coating stack and bath sequence; if only an unmodified factory special stock is supplied, **Add factory process** may be enabled. Missing processes for modified stocks, incompatible pairings, or unsupported operations halt application without modifying current settings; request both items in one `FFC2`.
- **Upgrades and execution limits**: Personal presets and factory examples are stored separately. Unreadable legacy recipes, process adjustments, incident settings, or scanner adjustments are flagged and preserved (skipped by auto-save, with a recovery copy kept on manual replacement). Kodachrome-like and Ilfochrome run on a reduced three-record mobile model; per-layer masks, projected beams, and custom lamps combined with relief require desktop processing. For ordinary transparent film, tap **Choose a phone scanner…** to pick a supported mobile light path.
- **Encoding and compatibility**: `FFS2:` uses ASCII letters, digits, hyphens, and underscores; historical long codes and `FFS1:` codes with Chinese characters remain readable. Send a complete `.ffc2` file when the recipient lacks a matching baseline.

### Patterned stocks and pre-exposure lamps

Applies to the [Android 0.2.2](CHANGELOG.en.md#android-022).

- **Patterned stocks**: Apply a patterned stock under **Settings → Recipes → Import & share recipes** before loading a new roll. After shooting and development, uncoated regions show support tint and base printing on the light table, while partially coated areas transmit through both regions; reflected appearance is viewed under **Scan → Light → Backed reflection**. Latents record frame format, slot, loading offset, and transport direction so redevelopment preserves alignment; export the latent or optical film NPZ to continue on desktop.
  - **Scope**: Design patterns on desktop. Android 0.2.2 supports rectangular, elliptical, polygonal, and embedded reserve masks, repeating shapes, diagonal stripes, local silver/coupler levels, fixed front dye, and printed supports. Shape exposures, individual layer inventory maps, and non-reserve embedded images require desktop processing.
- **Stock pre-exposure lamps**:
  1. Open **Film materials → Copy & edit → Stock pre-exposure** and select a point, horizontal strip, vertical strip, or two points (power splits equally between two points).
  2. Drag the light map to position the group, starting from the default `−6 EV` and `5500 K` and adjusting exposure and colour temperature as needed.
  3. Tap **Apply to draft → Save new material** and load it in a new roll (loaded rolls keep their original stock). For comparison without pre-exposure, save a second copy with **Disable stock layout** (lamp positions remain preserved if re-enabled).
  - **Behavior and scope**: Factory pre-exposure enters from the emulsion side while camera EV affects only the scene; front dyes filter pre-exposure lamps and uncoated areas retain the support; shared materials remain editable on desktop. The map depicts incident light on the first 135 frame and repeats at the stock's millimetre pitch (default `38 mm` for new patterns). Android supports up to four active point or strip lamps; complex layouts forward via the original code, while projected beams, field stops, and shape exposures require desktop processing.

> **Cross-platform execution**: Ordinary phone latents freeze effective records; the special processes above retain physical coating order, including per-layer dye inventories for preloaded paper. Desktop can develop phone latents or rescan phone optical masters; transfer external light-leak mask images separately.

## Viewing and scanning

| Mode | Behavior |
| --- | --- |
| Light table | Preserves the film's actual polarity; tap **Light** for brightness and colour temperature |
| Scene transmission | Overlays transparent film onto the live camera feed with zoom, drag, and reset |
| Positive projection | Interprets the film directly as a positive image |
| Emulsion relief · Tilt | Sweeps a highlight across transparent film while preserving polarity |
| Scan | Adjusts style, base correction/inversion, light, colour, and curves before saving to Library |

Open a frame or batch from development results to scan; each scan reads the developed film without altering it.

### View emulsion relief

- **Live scene relief**: Open a developed negative or slide, choose **Light table ▾ → Scene transmission**, hold the phone steady, and enable **Relief**. Tilt `3°`–`5°` in any direction to view moving surface reflections; returning to the reference angle restores pure transmission. Tap **↻** to set the current posture as straight-on (when Relief is off, **↻** restarts the camera).
  - **Live viewing limits**: Relief starts off. The rear camera supplies the transmitted scene; at the reference angle parallel light strikes head-on along the viewing axis, and as the phone tilts the fixed light shifts highlights across the emulsion. The first `2°` remain pure transmission and surface reflection fades in from `2°` to `4°`, leaving the frame at steeper angles. This mode neither measures front ambient light nor saves camera frames; without a motion sensor, scene transmission remains usable and the standalone viewer supports manual drag.
- **Standalone relief viewer**: Open a developed transparency or negative, tap **Light table ▾ → Emulsion relief · Tilt**, tap **Recenter**, and tilt a few degrees in any direction (or tap **Manual** to drag directly). **Enhance slopes ×8** affects viewing only and leaves film and saved photos unchanged.
- **Dry geometry and defaults**: To retain computed dry-layer thickness and roughness, enable **Save dry emulsion geometry** before developing (labeled **Dry geometry**); frames without this field open as **Density estimate** (the original roll can be redeveloped with geometry enabled). Unspecified stock retention defaults to 4% for ordinary negatives and 20% for slides, with missing frame dimensions assumed at 36 mm on the long edge. Geometry archiving defaults to off and adds two floats per pixel (about 192 MB uncompressed for a 24 MP frame).

### Scan drawer, tools, and touch controls

- **Preview-first drawer**: Scanning opens with a large preview; tap or swipe up **Scan controls** to expand tools and drag its handle to dock at any height (keeping at least 1/5 open for the image).
- **Tool order**: Swipe horizontally across **Film → Light → Tone → Normalize → Color → Curves → Output → More**.
- **Base correction & inversion**: Initial switches match actual polarity and colored base (both on for negatives, both off for neutral positives, base correction only for strongly masked positives). Override manually or tap **Restore automatic matching**; switching styles on the same frame keeps current switches. Under **Film**, pin the frame's **Process sample** chart across tools.
- **Precision touch**: Tap or drag a ruler to position directly, hold and drag for fine adjustment, tap a numeric button for exact entry, and double-tap a ruler to restore its inherited value.
- **Light and Tone**: Lamp EV alters illumination reaching the film (lowering it typically brightens an inverted scan); adjust finished brightness under **Tone**.
- **Color HSL & curves**: Under **Color**, swipe the hue strip to adjust 8-band HSL directly beneath the preview. Under **Curves**, tap luma/R/G/B dots to switch channels, double-tap to add points, drag to adjust, or tap coordinates for numeric entry. Modifying style controls appends `· Custom` (hold to inspect changes).

### Transmission and backed reflection

Applies to the [Android 0.2.2](CHANGELOG.en.md#android-022).

- **Light path and optical model**: Open a developed transparent negative or slide under **Scan → Light** and choose **Transmission** (rear illumination) or **Backed reflection** (front illumination passing through the film to the backing and returning through the film). **Effective** serves routine scanning; **Parallel slab** includes both interfaces and internal reflections (default relative refractive index `1.50`, comparable under fixed lamp, gain, and normalization).
  - **Transmission**: Adjust cone half-angle (e.g., `0°` to `30°`) to compare collimated vs. wide-cone illumination.
  - **Backed reflection**: Adjust backing reflectance (e.g., `1.0` to `0.8`); open perforations expose the backing directly while uncoated support still refracts light.
- **Angles and illumination modes**:
  - **Directional**: Sets incident and viewing angles independently from `−80°` to `80°` relative to the surface normal (`0°`). Drag to read angles and release to update; tap `−` / `+` for `1°` steps, hold for fine adjustment, tap the number to type directly, or double-tap to reset.
  - **Diffuse**: Combines incoming directions so only viewing angle is adjusted; returning to Directional restores the previous light angle.
  - Set front illumination exposure and colour temperature before **Sensor gain**.

#### Free light placement and stock lamp reuse

- Under **Backed reflection → Light layout**, choose a point, two points, horizontal strip, or vertical strip, drag the group on the light map or tap **Center lamps**, and tap **Apply** so lamp positions determine local incidence while viewing angle stays on the scan panel. Switching to **Diffuse** for comparison preserves the layout upon return.
- When the source roll contains compatible lamps, **Copy stock lamps** copies positions, relative power, and per-lamp colour temperature while keeping scanner exposure, global temperature, and viewing angle independent; editing scan lamps does not modify the roll or its pre-exposure.
- **Map scale and limits**: The map covers `36 × 24 mm`. Reflection templates default to `−3 EV` total (`−4 EV` per lamp in a pair) to compensate for short lamp distance; copied lamps keep their original power (reduce front light exposure first if highlights clip). Android accepts up to four active point or strip lights moving as a template group; complex layouts and custom lamps combined with relief require desktop processing. Both desktop slab variants run via lookup tables on mobile while preserving the original recipe.

#### Emulsion relief in static reflection scans

- Open a transparent slide or negative under **Scan → Light → Backed reflection**, select **Parallel slab** and **Directional** (e.g., `35°` incidence and `−25°` viewing angle) or **Diffuse**.
- Under fixed light exposure and gain, switch among **No relief** (backing return only), **Native** (adds surface specular return), and **Boost** (fourfold height scale). If highlights clip, lower front light exposure before scanner gain.
- The readout indicates whether relief uses archived **Dry geometry** (saved during development) or an estimate from stock response and net density.
- With directional relief enabled and no explicit front light exposure, the scanner reserves headroom for the combined return of a clear film and its backing. A manual setting, including `0 EV`, always takes priority.
- **Scope**: Relief defaults to off; unspecified stock retention defaults to 4% for ordinary negatives and 20% for slides. Static scanning ignores the live Relief switch, the tilt viewer's `×8` switch, and phone orientation, leaving the film unaltered. Opaque sheets such as daguerreotypes use their own reflection observers.

### Linear scanning and fixed endpoints

Applies to transmission and backed reflection scans in the [Android 0.2.2](CHANGELOG.en.md#android-022):

1. Under **Light**, set lamp exposure, colour temperature, and **Sensor gain** (explicit `0 EV` also enables linear readout), monitoring the same-exposure blank, balance reference, and clipping percentage in the preview.
2. Under **More**, configure dark offset, stray light fraction and radius, and readout bit depth (`0` retains continuous values); output image bit depth is set separately under **Output**.
3. Under **Normalize → Set fixed black and white**, enter two lines (one luminance value or three comma-separated RGB values per line) and enable normalization with desired strength to compare frames on one fixed scale; choose **Use per-frame percentiles** to restore automatic measurement.

**Scope**: Saved tasks retain their original scanner version. Preview stray-light radius is approximated on the downsampled preview grid, and preview readouts apply to the preview only. The mobile library has no external film import entry.

### Sessions, undo history, and histogram

- **Preview reuse and comparison**: Unchanged sampling settings reuse preview data; switching light paths triggers a new capture. Completed previews and save receipts survive backgrounding. Hold the preview to inspect the initial frame and histogram, releasing to return to current settings.
- **Top bar & sessions**: Provides Back, rotation, corner histogram toggle, Undo/Redo, and Save (up to 8 parameter-only sessions × 24 undo steps in memory). From a saved photo's menu, **Continue editing this photo** restores frozen parameters and original scanner code; **Scan from source film** opens a fresh session.
- **Saving & gallery export**: **Save** writes to the app Library and stays in the editor (identical parameter sets prompt reuse without overwriting earlier versions); batch scanning and simultaneous system-gallery export live under **Output**.
- **Half-frame pairs**: Save confirmation can pair adjacent frames (1–2, 3–4, etc.) from the same development batch—joining two portraits side by side or two landscapes top to bottom while saving mixed orientations separately; output rotation applies to the combined diptych.

### Compute & GPU assistance

- Toggle **GPU assistance (automatic selection)** under **Settings → Processing → Compute & acceleration** (enabled by default; applies to subsequent jobs). Qualified linearization, transmission, spectral integration, lightweight continuous-bath development, and combined scan output stages run on OpenGL ES 3.1 when accuracy and transfer-inclusive timing pass, falling back to CPU on failure.
- Latent and optical archives use lossless compression. **Recent execution records** lists stage duration and compute backend.

## Rolls and Library

The four bottom tabs are **Camera / Rolls / Library / Settings**:

| Resource layer | Management | Reuse |
| --- | --- | --- |
| Exposure rolls (originals & latents) | Whole-roll | Develop repeatedly with different recipes |
| Developed film | Individual or batch | View, rescan, or export optical NPZ |
| Scanned photos | Individual or batch | Browse, rate/favorite, export, and trace source |

- **Deleting a source**: Deleting a roll prevents further development; deleting developed film prevents further rescanning. Photos already saved in Library remain intact in both cases.
- **Views, filtering, and display cache**: Switch Library between 3-column grid, 5-column grid, and detailed list; sort by creation time, file size, or roll name; filter by roll, favorites, and ratings; choose paged or continuous scrolling (pan past a zoomed photo's horizontal edge to advance). Zooming developed film loads high-resolution optical rows asynchronously within memory limits, and rendered light-table/projection views use a separate disk cache clearable under **Processing → Display cache**.
- **Reset buttons (↺)**: Individual **↺** restores a preset/inherited value; group resets affect only that group; *Preset curves* restores style curves while channel **↺** resets to linear; light-table lamp resets to `0 EV / 5500 K`.

## Saving and export

### Formats & precision boundaries

- **JPEG**: 8-bit lossy (Low / Medium / High = 40 / 70 / 100); exports to system gallery or folder (unrotated JPEGs copy directly).
- **PNG**: 8-bit or 16-bit lossless; supports system gallery and folder export.
- **TIFF**: 16-bit lossless; folder export (SAF) only.
- Re-exporting a lower-precision image cannot recover higher precision; rescan the source film instead.

| Resource | Image export | Reusable material export |
| --- | --- | --- |
| Scanned photo | Compatible JPEG, PNG, or TIFF | Follow Source back to the film and rescan |
| Developed film | Light-table view (preserving polarity) or positive projection (JPEG / PNG / TIFF) | Optical NPZ for continued desktop viewing & scanning |
| Exposure roll | Retained camera JPEG / DNG originals to a folder | Whole-roll latent NPZ files for desktop development |

Mobile exposes into effective colour or silver records. Desktop develops an exported roll using those saved records; to evaluate a different emulsion stack, export the original JPEG or DNG and expose anew on desktop. [Desktop layer controls](DESKTOP_GUIDE.en.md#coatings)

### Cross-platform exchange and legacy exports

The exchange and legacy export notes below apply to the [Android 0.2.2](CHANGELOG.en.md#android-022) (Android 0.2.1 uses the earlier symmetrical edges and layout format).

- **Two-way recipe and edge exchange**: Use `FFC2:` for full recipes, `FFS2:` for short codes, and `FFPL2:` for separate edge layouts. When Android cannot execute a step, select **Copy original input code** to forward the recipe; when the original exceeds 400 characters, save it as an `.ffc2` file as prompted.
- **Develop a phone roll on desktop**: Seal the roll and export **all latent NPZ files** from Rolls, keep `.ffroll.json` beside the latent NPZ files in one directory, and open it in the desktop electronic roll importer.
- **Rescan developed film on desktop**: Select developed film in Library and export **NPZ · optical film (for desktop)**, then open it directly in the desktop scanner.
- **Transfer direction and legacy retrieval**: Latents and developed film transfer only from phone to desktop; the mobile library manages images captured and processed locally. **Settings → Export legacy files** appears only when a legacy video or master directory exists on the device.

### Metadata, provenance, and appearance

- **Information & frozen recipes**: Tiles and viewer show dimensions, polarity/stock type, and timestamps. Open **••• → Information** to inspect frozen recipes and records (missing fields show *not recorded* or *File time* rather than guessing).
- **Source provenance**: Tap **Source** in the viewer to inspect and jump to the source roll, roll frame position (`Frame 01`), development batch, and scan record using stable short IDs that do not renumber when other items are deleted (full IDs appear under **Information → Resource IDs**).
- **Batch export**: Long-press items in Library or Rolls and tap **Export selected**; negative exports always render from full optical data rather than small previews.
- **Display language and themes**: Under **Settings → Appearance & language → Display language**, follow the system or choose Chinese, English, Japanese, French, or German (the last three are marked as AI translations), or tap **Import language pack…** to install a community JSON while preserving recipe drafts. Appearance provides four themes (*Black & amber*, *Ivory*, *Slate*, *Silver*); **?** opens the current page's offline guide. [Creating and installing language packs](../android/TRANSLATING.md)
- **Text size**: Choose 90%, 100% (default), 110%, 125%, 150%, or **Use system size** under **Settings → Appearance & language → Text size**; this affects the interface only and leaves film imprints and output dimensions unchanged.
