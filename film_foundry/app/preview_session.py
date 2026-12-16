"""Bounded, UI-free preview reuse across observation-only edits."""

import copy
from dataclasses import asdict
from pathlib import Path
from threading import Lock

import numpy as np

from film_foundry.core.engine import develop_negative, scan_medium_output
from film_foundry.core.source_image import load_formation_image, exposure_preview
from film_foundry.core.preview import resize_to_long_edge
from film_foundry.app.workflow import rng_for_develop
from film_foundry.core.file_cache import file_revision, source_revision


def _raster_bytes(*views):
    """Count backing buffers once when two sizes share border samples or display pixels."""
    buffers = {}
    for view in views:
        for array in view:
            if isinstance(array, np.ndarray):
                while isinstance(array.base, np.ndarray):
                    array = array.base
                buffers[id(array)] = array.nbytes
    return sum(buffers.values())


class PreviewSession:
    """One source, optional paired screen sizes, and one deterministic formed medium.

    Random runs still form afresh. Fixed/path runs reuse their medium only when
    every formation setting and the source revision match. No image hashing.
    """

    _SCAN_RASTER_BYTES = 64 * 1024 * 1024

    def __init__(self):
        self._lock = Lock()
        self._source_key = None
        self._alternate_input = None
        self._image = None
        self._frozen_input = None
        self._formation_key = None
        self._medium = None
        self._rendered_key = self._rendered = None
        self._profile = None
        self._scan_sidecar = None

    def clear(self):
        with self._lock:
            self._source_key = self._image = self._frozen_input = self._formation_key = self._medium = None
            self._rendered_key = self._rendered = self._profile = None
            self._alternate_input = None
            self._scan_sidecar = None

    def clear_probe(self):
        with self._lock:
            self._profile = None
            if self._rendered_key is not None and self._rendered_key[-1]:
                self._rendered_key = self._rendered = None

    def _photo(self, path, policy, long_edge, alternate_edge=None):
        self._scan_sidecar = None
        revision = file_revision(path)
        source_key = ('photo', revision, long_edge, policy)
        alternate_key = ('photo', revision, alternate_edge, policy) if alternate_edge else None
        if source_key != self._source_key:
            self._medium = self._formation_key = self._frozen_input = self._profile = None
            self._rendered_key = self._rendered = None
            if self._alternate_input is not None and self._alternate_input[0] == source_key:
                image = self._alternate_input[1]
                self._alternate_input = (self._source_key, self._image) if self._source_key == alternate_key else None
            else:
                self._alternate_input = None
                self._source_key = self._image = None
                original, color = load_formation_image(path, input_icc_policy=policy)
                if file_revision(path) != revision:
                    raise OSError(f"Photo changed while reading: {path}")
                self._encoding = color["encoding"]
                image = resize_to_long_edge(original, long_edge)
                if alternate_edge is not None and alternate_edge != long_edge:
                    # Both screen sizes come directly from the original pixels.
                    # Dropping the decoded original keeps residency bounded by the two previews.
                    other = resize_to_long_edge(original, alternate_edge)
                    other.setflags(write=False)
                    self._alternate_input = (alternate_key, other)
            image.setflags(write=False)
            self._image = image
            self._source_key = source_key
        elif self._alternate_input is not None and self._alternate_input[0] != alternate_key:
            self._alternate_input = None
        return self._image, self._encoding

    def photo(self, path, policy, long_edge, *, alternate_edge=None):
        with self._lock:
            return self._photo(path, policy, long_edge, alternate_edge)

    def _frozen(self, kind, path, edge, alternate_edge, load, reduce):
        if self._scan_sidecar is not None:
            from film_foundry.app.workflow import transmission_raw_path_for_medium
            raw_revision, _ = self._scan_sidecar
            if kind != 'scan_npz' or Path(raw_revision[0][0]) != transmission_raw_path_for_medium(Path(path).absolute()):
                self._scan_sidecar = None
        revision = source_revision(path)
        key = (kind, revision, edge)
        alternate_key = (kind, revision, alternate_edge) if alternate_edge else None
        if key == self._source_key:
            if self._alternate_input is not None and self._alternate_input[0] != alternate_key:
                self._alternate_input = None
            return self._frozen_input
        if self._alternate_input is not None and self._alternate_input[0] == key:
            current = self._alternate_input[1]
            self._alternate_input = (self._source_key, self._frozen_input) if self._source_key == alternate_key else None
        else:
            self._source_key = self._image = self._alternate_input = self._frozen_input = None
            self._medium = self._profile = self._formation_key = self._rendered_key = self._rendered = None
            original = load(path)
            if revision != source_revision(path):
                raise OSError(f"Material archive changed while reading: {path}")
            current = reduce(original, edge) if edge is not None else original
            # Keep cold drag previews responsive when opening a multi-plane archive.
            if edge and alternate_edge and alternate_edge < edge:
                self._alternate_input = (alternate_key, reduce(original, alternate_edge))
        self._source_key, self._frozen_input = key, current
        return current

    def latent_copy(self, path, long_edge, *, alternate_edge=None):
        from film_foundry.core.latent_io import load_exposed_latent
        from film_foundry.app.preview_inputs import preview_latent
        with self._lock:
            latent = self._frozen('latent', path, long_edge, alternate_edge,
                                  lambda p: load_exposed_latent(p)[0], preview_latent)
            return latent.copy()

    def scan_medium(self, path, long_edge, *, alternate_edge=None, include_relief=False):
        """Retain the current reduced optical master for read-only scanner adjustments."""
        from film_foundry.app.workflow import load_developed_medium
        from film_foundry.app.preview_inputs import preview_medium
        with self._lock:
            if include_relief:
                return self._frozen('relief_npz', path, long_edge, alternate_edge,
                                    lambda p: load_developed_medium(p, include_relief=True), preview_medium)
            return self._frozen('scan_npz', path, long_edge, alternate_edge, load_developed_medium, preview_medium)

    def scan_sidecar(self, path):
        """Read the capture record once per TIFF revision, including sidecar replacement."""
        from film_foundry.app.workflow import load_scanner_raw_sidecar
        with self._lock:
            revision = source_revision(path)
            if self._scan_sidecar is not None and self._scan_sidecar[0] == revision:
                return self._scan_sidecar
            self._scan_sidecar = None
            payload = load_scanner_raw_sidecar(path)
            if source_revision(path) != revision:
                raise OSError(f"Scan source changed while reading: {path}")
            record = (revision, payload)
            if revision[1] is None or revision[1][2] <= 1024 * 1024:
                self._scan_sidecar = record
            return record

    def scan_raster(self, path, edge, settings, load, *, alternate_edge=None, revision=None):
        """Keep at most the current screen-size pair, including exact captured border samples."""
        with self._lock:
            if revision is None:
                self._scan_sidecar = None
                revision = source_revision(path)
            base = ('scan_raster', revision, settings)
            key = (*base, edge)
            alternate_key = (*base, alternate_edge) if alternate_edge and alternate_edge != edge else None
            if key == self._source_key:
                if self._alternate_input is not None and self._alternate_input[0] != alternate_key:
                    self._alternate_input = None
                return self._frozen_input
            old = (self._source_key, self._frozen_input) if alternate_key and self._source_key == alternate_key else None
            if self._alternate_input is not None and self._alternate_input[0] == key:
                self._source_key, self._frozen_input = self._alternate_input
                self._alternate_input = old
                return self._frozen_input
            self._source_key = self._image = self._alternate_input = self._frozen_input = None
            self._medium = self._profile = self._formation_key = self._rendered_key = self._rendered = None
            current, other = load(edge, alternate_edge if alternate_key and old is None else None)
            if source_revision(path) != revision:
                raise OSError(f"Scan source changed while reading: {path}")
            # JPEG draft sizes can exceed the requested edge. Other photo decoders can
            # return the full image. Leave oversized captures entirely transient.
            if settings[0] == 'photo':
                pixels, color = current
                limit = min(edge * 2, 2048) if color.get('capture_kind') == 'display_referred_srgb' else edge
                if max(pixels.shape[:2]) > limit:
                    return current
            alternate = (alternate_key, other) if other is not None else old
            if _raster_bytes(current) <= self._SCAN_RASTER_BYTES:
                self._source_key, self._frozen_input = key, current
                if alternate and _raster_bytes(current, alternate[1]) <= self._SCAN_RASTER_BYTES:
                    self._alternate_input = alternate
                for values in (current, self._alternate_input[1] if self._alternate_input else ()):
                    for value in values:
                        if isinstance(value, np.ndarray):value.setflags(write=False)
            return current

    def _develop(self,path,config,path_seed_offset):
        from film_foundry.core.incident_identity import bind_incident_frame
        config=bind_incident_frame(config,path=path,source_offset=path_seed_offset)
        from film_foundry.core.source_image import bind_imprint_source
        config=bind_imprint_source(config,path)
        return develop_negative(self._image,config,input_encoding=self._encoding,
            rng=rng_for_develop(path,config,path_seed_offset=path_seed_offset))

    def form_photo(self,path,config,*,long_edge,path_seed_offset=None):
        """Form a private preview medium for inspecting its capture and changing observation."""
        with self._lock:
            path=Path(path).resolve()
            self._photo(path,config.input_icc_policy,long_edge)
            return self._develop(path,config,path_seed_offset)

    def render(self, path: Path, config, *, long_edge: int, path_seed_offset=None, include_source=True, alternate_edge=None,
               display_readings=None):
        with self._lock:
            path = Path(path).resolve()
            self._photo(path, config.input_icc_policy, long_edge, alternate_edge)
            return self._render(path, config, path_seed_offset, include_source, display_readings)

    def render_target(self, kind, config, *, long_edge=480, comparison_seed=13579, include_source=True):
        """Same film pipeline, synthetic source and stable comparison identity."""
        from film_foundry.app.diagnostic_targets import diagnostic_target, target_identity
        config = copy.deepcopy(config)
        config.seed_strategy = 'fixed'
        config.random_seed = comparison_seed
        with self._lock:
            key = target_identity(kind, long_edge)
            self._scan_sidecar = None
            if key != self._source_key:
                self._alternate_input = None
                self._medium = self._formation_key = self._frozen_input = self._profile = None
                self._rendered = self._rendered_key = None
                self._image = diagnostic_target(kind, long_edge=long_edge)
                self._image.setflags(write=False)
                self._encoding = 'srgb'
                self._source_key = key
            return self._render(Path('diagnostic_' + kind), config, None, include_source)

    def _render(self, path, config, path_seed_offset, include_source, display_readings=None):
        from film_foundry.core.formation_observer import observer
        probe = observer.get()
        rendered_key = (self._source_key, asdict(config), path_seed_offset, probe is not None)
        reusable = config.seed_strategy in {'fixed', 'path'}
        if reusable and rendered_key == self._rendered_key:
            if display_readings is not None:
                display_readings["levels"] = copy.deepcopy(self._rendered[2])
            if probe is not None:
                probe.scan_geometry = self._scan_geometry
                probe.use_profile(self._profile)
                probe.medium(self._medium)
                probe.expected_pixels = self._image.shape[0]*self._image.shape[1]
            source = self._rendered[0].copy() if include_source else None
            return source, self._rendered[1].copy(), True
        values = rendered_key[1].copy()
        values["look"] = values["look"].copy()
        values['path_seed_offset'] = path_seed_offset
        # Only the established observation bank is excluded. Unknown/new
        # formation fields automatically invalidate the cache.
        for key in ("scanner", "enable_subtractive", "output", "debug_output", "save_sidecar", "comparison_grid"):
            values.pop(key)
        for key in ("print_contrast", "print_exposure_ev"):
            values["look"].pop(key)
        hit = reusable and values == self._formation_key and self._medium is not None
        if probe is not None and self._profile is None:
            hit = False
        if not hit:
            self._rendered = self._rendered_key = None
            self._profile = None
            self._medium = self._formation_key = None
            medium = self._develop(path,config,path_seed_offset)
            if probe is not None:
                self._profile = probe.profile()
            if reusable:
                # Preview needs observation only, never Inspector history.
                for name in ("linear_input", "after_mtf", "after_halation"):
                    setattr(medium, name, np.empty((0, 0, 3), dtype=np.float32))
                if medium.optical_density_rgb is not None:
                    medium.density_cmy = np.empty((0, 0, 3), dtype=np.float32)
                    medium.density_grain = np.empty((0, 0, 3), dtype=np.float32)
                    storage = dict(medium.metadata.get("stage_storage", {}))
                    storage.update({
                        "profile": "scan_optical_only_v1",
                        "layer_masters": "discarded_after_optical_compose",
                        "optical_master": "resident_authoritative",
                        "reversible_full_path": "clear preview cache and form again",
                    })
                    medium.metadata["stage_storage"] = storage
                self._medium, self._formation_key = medium, values
        else:
            medium = self._medium
        if probe is not None:
            probe.use_profile(self._profile)
            probe.medium(medium)
            probe.expected_pixels = self._image.shape[0]*self._image.shape[1]
        scanned = scan_medium_output(medium, config, config.scanner.interpretation_mode)
        levels = scanned.metadata.get("display_levels")
        if display_readings is not None:
            display_readings["levels"] = copy.deepcopy(levels)
        result = scanned.output_srgb
        if not include_source:
            # Catalog thumbnails own the finished image. Keep the medium for scanner changes.
            return None, result, hit
        source = exposure_preview(self._image, self._encoding)
        if reusable:
            self._scan_geometry = probe.scan_geometry if probe is not None else None
            self._rendered_key = rendered_key
            self._rendered = (source.copy(), result.copy(), levels)
        return source, result, hit
