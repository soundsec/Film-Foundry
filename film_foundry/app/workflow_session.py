"""Owned, process-local snapshots for repeated headless stage calls."""

from dataclasses import dataclass, fields, is_dataclass
from pathlib import Path
from uuid import uuid4

import numpy as np

from film_foundry.app.api import WorkflowError, prepare_frame_config
from film_foundry.app import workflow
from film_foundry.core.execution import processing_long_edge
from film_foundry.core.file_cache import file_revision
from film_foundry.core.frame_identity import frame_identity_from_mapping
from film_foundry.core.latent_io import load_exposed_latent
from film_foundry.core.scan_runtime import scan_medium_output


MAX_RESIDENT_BYTES = 256 * 1024 * 1024
MAX_HANDLES = 64


@dataclass(frozen=True)
class _Photo:
    image: np.ndarray
    color: dict
    decode_options: tuple
    revision: tuple

    def load(self, path, config, axes, long_edge):
        if self.decode_options != (config.input_icc_policy, axes.scaling_enabled, long_edge):
            raise ValueError("Load a photo handle with matching ICC and source size settings.")
        if file_revision(path) != self.revision:
            raise ValueError("Photo changed on disk. Load a new photo handle.")
        return self.image, self.color


@dataclass(frozen=True)
class _Snapshot:
    kind: str
    source: Path
    state: object
    metadata: dict
    shape: tuple[int, ...]


def _array_bytes(value, seen):
    """Count retained array buffers once, including an ndarray view's owner."""
    if id(value) in seen:
        return 0
    seen.add(id(value))
    if isinstance(value, np.ndarray):
        if isinstance(value.base, np.ndarray):
            return _array_bytes(value.base, seen)
        return value.nbytes
    if is_dataclass(value):
        return sum(_array_bytes(getattr(value, field.name), seen) for field in fields(value))
    if isinstance(value, dict):
        return sum(_array_bytes(item, seen) for item in value.values())
    if isinstance(value, (list, tuple)):
        return sum(_array_bytes(item, seen) for item in value)
    return 0


class WorkflowSession:
    """One sequential caller owns every handle until release or process exit."""

    def __init__(self):
        self._snapshots: dict[str, tuple[_Snapshot, int]] = {}
        self._resident_bytes = 0

    def _get(self, handle, kind=None):
        if handle not in self._snapshots:
            raise WorkflowError("unknown_handle", "Handle is unknown or has been released.")
        snapshot, _ = self._snapshots[handle]
        if kind is not None and snapshot.kind != kind:
            raise ValueError(f"Expected a {kind} handle, got {snapshot.kind}.")
        return snapshot

    def _keep(self, snapshot, control):
        size = _array_bytes(snapshot, set())
        if len(self._snapshots) >= MAX_HANDLES or self._resident_bytes + size > MAX_RESIDENT_BYTES:
            raise WorkflowError("session_capacity", "Session capacity exceeded. Release handles or load smaller images.")
        control.check_cancel()
        handle = uuid4().hex
        result = {
            "handle": handle,
            "kind": snapshot.kind,
            "width": snapshot.shape[1],
            "height": snapshot.shape[0],
            "frame_identity": frame_identity_from_mapping(snapshot.metadata),
        }
        self._snapshots[handle] = (snapshot, size)
        self._resident_bytes += size
        return result

    def release(self, handle):
        self._get(handle)
        _, size = self._snapshots.pop(handle)
        self._resident_bytes -= size
        return {"handle": handle}

    def load(self, kind, path, config, *, control, scaled_override=False):
        command = f"load_{kind}"
        control.report(command, "loading")
        revision = file_revision(path)
        if kind == "photo":
            runtime, axes = workflow.prepare_develop_runtime_config(config, scaled_override=scaled_override)
            edge = processing_long_edge(config, scaled_override=scaled_override)
            image, color = workflow.load_formal_photo(path, runtime, axes, edge)
            image.setflags(write=False)
            state = _Photo(image, color, (runtime.input_icc_policy, axes.scaling_enabled, edge), revision)
            metadata, shape = {}, image.shape
        elif kind == "latent":
            state, metadata = load_exposed_latent(path)
            shape = state.halide.shape
        else:
            # A retained handle can subsequently be observed with a different lamp.
            state = workflow.load_developed_medium(path, include_relief=True)
            metadata, shape = state.metadata, state.frame_shape
        if file_revision(path) != revision:
            raise OSError(f"Source changed while reading: {path}")
        result = self._keep(_Snapshot(kind, path, state, metadata, shape), control)
        control.output_saved(command)
        return result

    def expose(self, handle, config, *, control, frame_identity=None, **options):
        photo = self._get(handle, "photo")
        config = prepare_frame_config("expose", config, frame_identity)
        state, metadata = workflow.expose_photo_state(
            photo.source, config, source_loader=photo.state.load, control=control,
            frame_identity=frame_identity, **options,
        )
        result = self._keep(_Snapshot("latent", photo.source, state, metadata, state.halide.shape), control)
        control.output_saved("expose")
        return result

    def develop(self, handle, config, *, control, scaled_override=False, frame_identity=None, **options):
        latent = self._get(handle, "latent")
        config = prepare_frame_config("develop_latent", config, frame_identity)
        runtime, _ = workflow.prepare_develop_runtime_config(config, scaled_override=scaled_override)
        control.report("develop_latent", "loading")
        medium, _, seed = workflow.develop_loaded_latent(
            latent.source, latent.state.copy(), latent.metadata, runtime, control=control,
            frame_identity=frame_identity, **options,
        )
        result = self._keep(_Snapshot("medium", latent.source, medium, medium.metadata, medium.frame_shape), control)
        control.output_saved("develop_latent")
        return {**result, "polarity": medium.image_polarity, "resolved_seed": seed}

    def scan(self, handle, config, *, control):
        medium = self._get(handle, "medium")
        control.report("scan", "scanning")
        result = scan_medium_output(medium.state, config, config.scanner.interpretation_mode)
        control.check_cancel()
        return result
