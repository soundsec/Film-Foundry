# Third-party sources and acknowledgements

Film Foundry is distributed under GPL-3.0-or-later for the project's own code.
The items below distinguish algorithm sources from design references and
separately installed dependencies. This document is not a binary dependency
inventory or a statement that every provenance question has been resolved.

## Edge lettering

The proportional film-edge face uses uppercase Latin and numeral bitmaps rasterized from Roboto Light 1.100141. Font data copyright Google 2012. The desktop and Android renderers read the same atlas. [Upstream Roboto](https://github.com/googlefonts/roboto) · [Apache 2.0 license and modification notice](third_party_licenses/ROBOTO_APACHE_2_0.txt).

## Algorithms

- **Tanner Helland — Kelvin-to-RGB approximation.** The coefficients and
  piecewise fit in `film_foundry/core/scanner.py:color_temperature_rgb` follow
  [Helland's 2012 algorithm](https://tannerhelland.com/2012/09/18/convert-temperature-rgb-algorithm-code.html).
  Film Foundry adds its own range handling and normalization. The author's
  [code licensing page](https://tannerhelland.com/code.html) identifies the
  BSD license; the complete upstream notice is retained in
  [third_party_licenses/TANNER_HELLAND_BSD_2_CLAUSE.txt](third_party_licenses/TANNER_HELLAND_BSD_2_CLAUSE.txt).
- **Chris Wellons — lowbias32.** The integer mixer in
  `film_foundry/core/silver_grain.py:_mix_u32` and
  `film_foundry/core/antibanding.py:_dither_mix` correspond to lowbias32 from
  [hash-prospector](https://github.com/skeeto/hash-prospector). The surrounding
  grain model and dither coordinate composition are Film Foundry code. The upstream Unlicense is retained in
  [third_party_licenses/HASH_PROSPECTOR_UNLICENSE.txt](third_party_licenses/HASH_PROSPECTOR_UNLICENSE.txt).

## Anti-banding replacement (2026-11-02)

The earlier coordinate expression with unresolved acquisition history has been
removed from the current implementation. Output dither now uses the explicitly
credited lowbias32 implementation above, with separately mixed global axes and
channel salts. Its noise amplitude, smooth-area mask and wrapped-field averaging
are retained; the exact noise realization changes when 8-bit anti-banding is on.
This replacement does not alter developed media or 16-bit output. It does not
retroactively resolve the provenance of older source snapshots or binaries.

## Print delivery dependencies

The print/plate workspace uses separately installed Pillow (ImageCms/LittleCMS)
for ICC conversion and tifffile for standard 16-bit TIFF files. Print-shop ICC
profiles are supplied by the user; the system profile used for local checks is
not copied into this repository or its runtime resources. Future binaries must
include the notices from the dependency versions actually bundled.

## Design references

Research and design references include spektrafilm, Fotufilm and the
Smits RGB-to-spectrum method. See [acknowledgements](docs/REFERENCE.md#acknowledgements)
and [desktop performance strategies](docs/REFERENCE.md#performance) for
the specific references and local implementation boundaries.

Other photographic comparisons used for relative output tones are credited
in [scan-reference notes](docs/DESKTOP_GUIDE.md#scan-tones); their photographs
are not included in this source tree.

## Dependencies and binary distribution

The Python environment declares NumPy, OpenCV, Pillow, tifffile, rawpy,
imagecodecs, python-lcms2 and PySide6-Essentials; optional video decoding uses
PyAV, and optional GPU compute uses PyOpenCL or CuPy / CUDA Runtime / NVRTC.
These packages and their bundled libraries retain their own licenses.

The current desktop build's dependency metadata and supplied license texts
are retained under [third_party_licenses/runtime](third_party_licenses/runtime/); the version
and license summary is in [third_party_licenses/README.md](third_party_licenses/README.md).
This includes Python and the PyInstaller bootloader terms. python-lcms2 is GPL-licensed, and
Qt/PySide6/Shiboken offer LGPL/GPL options; this GPL release uses their
GPLv3 option.

The Windows 0.5.0 base package contains 156 native files. Its inventory includes the original notices for ten matching Conda package builds. [Base package inventory](third_party_licenses/windows-native/)

The optional NVIDIA component contains 66 native files. CuPy, CUDA Pathfinder, NVRTC and CUDA Runtime notices accompany the component under `runtime/` in the respective wheel metadata directories. [CUDA component inventory](third_party_licenses/windows-cuda-native/)
The Windows build resolves native libraries from the selected Python environment and Windows.

A binary distributor must inventory the actual bundled versions, preserve
the applicable license texts/notices and meet their source obligations.
Third-party terms still apply to distributions made under a commercial agreement with the Film Foundry author.

## Android source and build dependencies

Android dependency coordinates and declared versions are recorded in
`android/gradle/libs.versions.toml` and each module's `build.gradle.kts`.
They include Kotlin, kotlinx.coroutines, AndroidX (CameraX, Lifecycle and
Activity), org.json, and JUnit for tests. The Android Gradle plugin and Gradle
are build tools. These upstream projects retain their own copyrights and
license conditions; the desktop runtime inventory above does not cover an APK.

The source tree includes the Gradle wrapper JAR. The matching Gradle 9.6.0
distribution's original license and notice are retained under
[third_party_licenses/gradle](third_party_licenses/gradle/). That distribution
notice also describes components of Gradle itself; it is not an APK inventory.
SDK installations, dependency caches, signing keys and local device results
are excluded from the prepared source tree.

The Android release runtime graph is recorded in
[third_party_licenses/android/README.md](third_party_licenses/android/README.md).
It includes all 51 resolved components (including metadata constraints), their
original POMs and inherited license declarations, original AAR notices,
JSON-java's public-domain notice, and libyuv's BSD/patent/author notices.
CameraX camera-core supplies the two native libraries for each ABI. The same
license text is packaged in the APK and readable from Settings > About >
Open-source licenses. A release build checks that the recorded dependency
coordinates match the resolved graph; changing dependencies requires refreshing
the collected notices. The JDK/Gradle/SDK and test tools are separate build-time
dependencies, not part of this runtime list.

## Desktop 0.5.0 input codecs

- Desktop DNG container identification uses Christoph Gohlke’s tifffile (BSD-3-Clause). [Upstream](https://github.com/cgohlke/tifffile) · [License](third_party_licenses/input-codecs/TIFFFILE_LICENSE.txt)
- The desktop calls Maik Riechert’s rawpy (MIT) to unpack DNG and run LibRaw’s camera-aware linear conversion, including demosaicing where needed. The LibRaw project offers LGPL-2.1 or CDDL-1.0 licensing. [rawpy](https://github.com/letmaik/rawpy) · [LibRaw](https://www.libraw.org/) · [rawpy notice](third_party_licenses/input-codecs/RAWPY_LICENSE.txt) · [LibRaw license](third_party_licenses/input-codecs/LIBRAW_LICENSE.txt)
- Ultra HDR JPEG: [imagecodecs](https://github.com/cgohlke/imagecodecs), BSD-3-Clause, using [libultrahdr](https://github.com/google/libultrahdr), Apache-2.0/MIT. No gain-map formula is copied into the formation pipeline.
- Original notices are retained in `third_party_licenses/input-codecs/`, and the bundled wheel metadata is collected under `licenses/dependencies/` in the Windows portable package. Regenerate the packaged inventory whenever dependencies are updated.

## Sample photographs

The Eileen Collins portrait is from NASA Great Images, distributed in the public domain with scikit-image. [Image credits](https://scikit-image.org/docs/stable/api/skimage.data.html#skimage.data.astronaut).

The material chooser includes two JPEG previews derived from these photographs. Both previews are distributed under [CC BY 2.0](https://creativecommons.org/licenses/by/2.0/).

- `selection_valley.jpg` is a reduced-size copy of Chase Lindberg’s *Winter Morning Sunrise Tunnel View Yosemite Valley – Yosemite National Park*. [Original photograph](https://commons.wikimedia.org/wiki/File:Winter_Morning_Sunrise_Tunnel_View_Yosemite_Valley_-_Yosemite_National_Park_%285763418254%29.jpg)
- `selection_garden.jpg` is a JPEG preview of Daniel Büchele’s *IMG_2143 (china.jpg)*. [Original photograph](https://www.flickr.com/photos/danielbuechele/6061409035/)
