"""Disposable, source-bath previews of an uncommitted film process."""
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from film_foundry.app.control import WorkflowCancelled
from film_foundry.app.diagnostic_targets import diagnostic_target
from film_foundry.app.film_test_strip import FilmStripSession
from film_foundry.core.film_process.continuation import FilmProcessPaused, FilmProcessRun
from film_foundry.core.film_process.event_schedule import reaction_indices


@dataclass(frozen=True)
class BathState:
    reactions: int
    density: np.ndarray
    # Each map holds a raw pool quantity per pixel. The viewer owns the display scale.
    pools: dict[str, np.ndarray]

    def density_view(self):
        from film_foundry.core.color import linear_to_srgb
        from film_foundry.core.optical_relay import transmission_radiance
        return linear_to_srgb(transmission_radiance(self.density, (1., 1., 1.)))


def _pool_maps(boundary, material, program):
    state = boundary.state
    pools = {}

    def add(name, value):
        if value is None:
            return
        image = value.sum(axis=-1) if value.ndim == 3 else value.copy()
        if image.shape != state.halide.shape[:2] or not np.isfinite(image).all():
            raise ValueError(f'Invalid {name} map at reaction boundary')
        if name in pools:
            pools[name] += image
        else:
            pools[name] = image

    add('silver', state.metallic_silver)
    add('dye', state.dye)
    for dye in (state.bath_dyes or {}).values():
        add('dye', dye)
    add('halide', state.halide)
    add('bleached', state.bleached_halide)
    add('developability', state.developability.mean(axis=-1))
    from film_foundry.core.film_process.operators import reaction_density_rgb
    return BathState(boundary.next_step, reaction_density_rgb(material, state, program), pools)


def _run_to_bath(latent, config, rng, bath, cancel):
    from film_foundry.core.engine import develop_negative_from_latent
    stop = optical_inputs = None

    def pause(index, total):
        return cancel.requested() or index == stop

    class Probe(FilmProcessRun):
        def bind(self, material, program, compatibility, shape):
            nonlocal stop, optical_inputs
            # Only the actual program knows which substeps, waits and chemistry
            # were injected. Keep the entire program for rate and contact setup.
            regular, _ = reaction_indices(program)
            if bath and bath - 1 not in regular:
                raise ValueError(f'No reaction boundary for bath {bath}')
            stop = regular[bath - 1][-1] + 1 if bath else 0
            optical_inputs = material, program
            return super().bind(material, program, compatibility, shape)

    try:
        develop_negative_from_latent(latent, config, rng=rng, process_run=Probe(pause_requested=pause))
    except FilmProcessPaused as paused:
        if cancel.requested():
            raise WorkflowCancelled()
        if paused.boundary.next_step == stop:
            return _pool_maps(paused.boundary, *optical_inputs)
    raise ValueError('This process does not expose intermediate reaction states')


class BathPreview:
    """One request, no file output, no modification of roll or editor."""
    def __init__(self, config, bath, label, *, source=None, latent=False, roll=None, long_edge=480):
        self.config = deepcopy(roll.config if roll else config)
        self.bath = bath
        self.label = label
        self.long_edge = long_edge
        self.roll = roll
        self.source = roll.source if roll else Path(source) if source else None
        self.latent = roll is not None or latent
        self._prepared = None

    def _prepare(self, cancel):
        from film_foundry.core.engine import expose_image_to_latent, expose_linear_to_latent
        if cancel.requested():
            raise WorkflowCancelled()
        config = deepcopy(self.config)
        edge = self.long_edge
        probe = None
        if self.source:
            mode = 'develop_latent' if self.latent else 'develop'
            probe = FilmStripSession(self.source, mode, config, long_edge=edge)
            config = probe.config
            seed = probe.seed
        else:
            seed = config.random_seed if config.random_seed is not None else 0
        config.seed_strategy = 'fixed'
        config.random_seed = seed
        rng = np.random.default_rng(seed)
        if probe and self.latent:
            from film_foundry.app.preview_inputs import preview_latent
            from film_foundry.core.latent_io import load_exposed_latent
            from film_foundry.core.incident_identity import bind_incident_frame
            full, _ = load_exposed_latent(self.source)
            latent = preview_latent(full, edge)
            del full
            if not self.roll:
                config = bind_incident_frame(config, stored_seed=latent.incident_frame_seed, path=self.source)
        else:
            expose = expose_image_to_latent
            if probe:
                from film_foundry.core.preview import resize_to_long_edge
                from film_foundry.core.source_image import bind_imprint_source, load_formation_image
                original, color = load_formation_image(self.source, input_icc_policy=config.input_icc_policy)
                image = resize_to_long_edge(original, edge)
                del original
                config = bind_imprint_source(config, self.source)
                if color['encoding'] == 'linear_rgb':
                    expose = expose_linear_to_latent
            else:
                image = diagnostic_target(long_edge=edge)
            latent = expose(image, config, rng=rng)
        return probe, latent, config, rng

    def render(self, cancel, *, bath=None):
        # Reuse just one reduced latent and the post-exposure RNG position
        # while the comparison window is open. Every development owns its copy.
        if self._prepared is None:
            self._prepared = self._prepare(cancel)
        probe, latent, config, rng = self._prepared
        if cancel.requested():
            raise WorkflowCancelled()
        if probe:
            probe.check_source()
        result = _run_to_bath(latent.copy(), deepcopy(config), deepcopy(rng),
                              self.bath if bath is None else bath, cancel)
        if probe:
            probe.check_source()
        if self.roll and self.roll.roll_path.stat().st_mtime_ns != self.roll.revision:
            raise ValueError('Roll changed. Reopen the preview.')
        return result
