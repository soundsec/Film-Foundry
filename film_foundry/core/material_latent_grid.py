"""Read-only material-pool work grids shared by local development estimates.

Downsampling follows material exposure, never precedes its nonlinear response.
Both a scene-side row source and a frozen latent therefore supply the same
bounded pools without reconstructing RGB or allocating another full latent.
"""

from __future__ import annotations

import cv2
import numpy as np

from film_foundry.core.film_process.integration import (
    _exposure_material, _material_latent_state, _material_layer_count,
    _color_material, _is_monochrome_material, _silver_material,
)
from film_foundry.contracts.coating_stack import preloaded_dye_inventory
from film_foundry.core.film_process.coatings import emulsions, load_factory_dyes
from film_foundry.core.film_process.model import FilmProcessState
from film_foundry.core.spatial_fields import global_field_grid


def _resize_rows(values, width):
    height, _, layers = values.shape
    if layers <= 4:
        return cv2.resize(values, (width,height), interpolation=cv2.INTER_AREA).reshape(height,width,layers)
    # OpenCV's area kernel handles at most four interleaved channels on some backends.
    out = np.empty((height,width,layers), values.dtype)
    for start in range(0,layers,4):
        group = values[...,start:start+4]
        out[...,start:start+4] = cv2.resize(group, (width,height), interpolation=cv2.INTER_AREA).reshape(height,width,group.shape[-1])
    return out


class MaterialLatentSource:
    MODEL = "post_exposure_pool_area_grid_v1"
    ROW_PIXELS = 262144
    POOLS = ("halide", "developability", "metallic_silver", "coupler", "dye", "bleached_halide")

    def __init__(self, film, *, image_linear=None, exposed_latent=None,
                 latent_layer_exposure_addition=None, exposure_duration_seconds=None, film_side="emulsion", roll_window=None):
        if (image_linear is None) == (exposed_latent is None):
            raise ValueError("local development requires either image rows or frozen latent pools")
        if exposed_latent is not None:
            if latent_layer_exposure_addition is not None:
                raise ValueError("layer exposure additions are already frozen in the latent")
            exposed_latent.validate()
            layers = _material_layer_count(film, exposed_latent)
            self.material = (_silver_material(film, layers) if _is_monochrome_material(film)
                             else _color_material(film, layers))
            self.shape = tuple(exposed_latent.halide.shape[:2])
        else:
            image_linear = np.asarray(image_linear, dtype=np.float32)
            if image_linear.ndim != 3 or image_linear.shape[-1] != 3 or min(image_linear.shape[:2]) <= 0:
                raise ValueError("local development requires a non-empty HxWx3 linear source")
            low, high = float(np.min(image_linear)), float(np.max(image_linear))
            if not np.isfinite(low) or not np.isfinite(high) or low < 0.0:
                raise ValueError("local development source must be finite and non-negative")
            self.material = _exposure_material(film)
            self.shape = tuple(image_linear.shape[:2])
        self.film, self.image, self.latent = film, image_linear, exposed_latent
        self.addition = latent_layer_exposure_addition
        self.exposure_duration_seconds = exposure_duration_seconds
        self.pool_count = len(emulsions(film)) if film.ordered_coatings else self.material.layer_count
        self.film_side = film_side
        if film.halide_pattern is not None and image_linear is not None and roll_window is None:
            from .roll_coating import RollWindow
            from film_foundry.model.config import FilmBorderConfig
            roll_window = RollWindow.from_gate(FilmBorderConfig(), self.shape)
        self.roll_window = roll_window
        from .roll_coating import has_field
        if has_field(film.halide_pattern, "reserve"):
            self.POOLS = (*self.POOLS, "emulsion_coverage")
        self._grids = {}
        self.factory_dyes = preloaded_dye_inventory(film.coating_stack)

    def _grid_factory_dyes(self, state):
        if not self.factory_dyes:
            return
        pools = None
        if self.latent is not None:
            height, width, _ = state.halide.shape
            pools = {key: np.stack([
                cv2.resize(layer, (width, height), interpolation=cv2.INTER_AREA)
                for layer in np.moveaxis(pool, -1, 0)], axis=-1)
                for key, pool in self.latent.bath_dyes.items()}
        load_factory_dyes(state, self.factory_dyes, pools)
        if pools is None and state.emulsion_coverage is not None:
            for pool in state.bath_dyes.values():
                pool *= state.emulsion_coverage[..., None]

    @staticmethod
    def _channels(rows, name):
        values = getattr(rows, name)
        return values[..., None] if name == "emulsion_coverage" and values is not None else values

    @staticmethod
    def _grid_state(fields, auxiliary, masking):
        area = fields.pop("emulsion_coverage", None)
        if area is not None:
            area = np.clip(area[..., 0], 0., 1., out=area[..., 0])
        return FilmProcessState(**fields, emulsion_coverage=area,
                                auxiliary_remaining=auxiliary, masking_coupler_remaining=masking)

    def _rows(self, start, stop):
        if self.latent is not None:
            pools = {name: (None if (a := getattr(self.latent, name)) is None else a[start:stop])
                     for name in self.POOLS}
            return FilmProcessState(**pools,
                auxiliary_remaining=self.latent.auxiliary_remaining,
                masking_coupler_remaining=self.latent.masking_coupler_remaining)
        addition = self.addition
        if addition is not None:
            addition = (addition.slice_rows(start, stop) if hasattr(addition, "slice_rows")
                        else np.asarray(addition)[start:stop])
        return _material_latent_state(self.image[start:stop], self.film, self.material,
                                     latent_layer_exposure_addition=addition,
                                     exposure_duration_seconds=self.exposure_duration_seconds, film_side=self.film_side,
                                     roll_window=self.roll_window, row_start=start)

    def prepare_working_states(self, work_long_edges, *, workers=1):
        """Share source exposure between two reduced grids, preserving each integral.

        A bounded worker queue exposes independent source blocks. Their area
        integrals are consumed in the original order. Callers with an explicit
        memory budget use the ordinary one-grid path. Frozen latent inputs
        already have cheap row views.
        """
        from heapq import merge
        from .execution_topology import reference_execution_enabled
        if self.latent is not None or reference_execution_enabled():return False
        grids={}
        for edge in work_long_edges:
            grid=global_field_grid(self.shape,max(1,int(edge)))
            grids[grid.work_shape]=grid
        if len(grids)!=2 or any(not grid.reduced for grid in grids.values()):return False
        grids=list(grids.values());height,width=self.shape
        block_rows=max(1,self.ROW_PIXELS//width)
        def requests(index,grid):
            gh,gw=grid.work_shape
            for y in range(gh):
                top,bottom=y*height/gh,(y+1)*height/gh
                a,b=int(np.floor(top)),min(height,int(np.ceil(bottom)))
                for start in range(a,b,block_rows):
                    yield start,index,y,min(start+block_rows,b),a,top,bottom
        def blocks():
            batch=[];cached_start=cached_stop=0
            for request in merge(*(requests(i,g) for i,g in enumerate(grids))):
                start,index,y,stop,a,top,bottom=request
                if not batch or start<cached_start or stop>cached_stop:
                    if batch:yield cached_start,cached_stop,batch
                    cached_start,cached_stop=start,min(height,max(stop,start+block_rows));batch=[]
                batch.append(request)
            if batch:yield cached_start,cached_stop,batch
        def prepare(block):
            cached_start,cached_stop,batch=block
            rows=self._rows(cached_start,cached_stop);horizontal={}
            for index in sorted({request[1] for request in batch}):
                gw=grids[index].work_shape[1];horizontal[index]={}
                for name in self.POOLS:
                    values=self._channels(rows,name)
                    horizontal[index][name]=(None if values is None else values if width==gw else
                        _resize_rows(values, gw))
            return cached_start,batch,horizontal,rows.auxiliary_remaining,rows.masking_coupler_remaining
        from .material_parallel import ordered_results, PARALLEL_MIN_PIXELS
        fields=[None,None]
        workers=workers if height*width>=PARALLEL_MIN_PIXELS else 1
        with ordered_results(blocks(),prepare,workers=workers) as (_,results):
            for cached_start,batch,horizontal,auxiliary,masking in results:
                for start,index,y,stop,a,top,bottom in batch:
                    gh,gw=grids[index].work_shape
                    if fields[index] is None:
                        fields[index]={name:None if values is None else np.empty((gh,gw,values.shape[-1]),np.float32)
                            for name,values in horizontal[index].items()}
                    indices=np.arange(start,stop,dtype=np.float64)
                    weight=((np.minimum(indices+1,bottom)-np.maximum(indices,top))/(bottom-top)).astype(np.float32)
                    for name,target in fields[index].items():
                        if target is None:continue
                        if start==a:target[y].fill(0.)
                        values=horizontal[index][name][start-cached_start:stop-cached_start]
                        target[y]+=np.einsum('y,yxl->xl',weight,values)
        # Publish only after both grids are complete; failed preparation leaves
        # the previous cache intact. No partially initialized pool is exposed.
        self._grids={grid.work_shape:self._grid_state(values,auxiliary,masking) for grid,values in zip(grids,fields)}
        for state in self._grids.values():
            self._grid_factory_dyes(state)
        return True

    def working_state(self, work_long_edge):
        """Borrowed, read-only-by-contract pools. A consuming estimator must copy."""
        grid = global_field_grid(self.shape, max(1, int(work_long_edge)))
        if grid.work_shape in self._grids:
            return self._grids[grid.work_shape], grid
        # A cache miss uses the ordinary one-grid path. An explicitly prepared
        # pair above is returned before this point and consumed independently.
        self._grids.clear()
        if not grid.reduced:
            state = self.latent if self.latent is not None else self._rows(0, self.shape[0])
        else:
            height, width = self.shape
            gh, gw = grid.work_shape
            fields = None
            block_rows = max(1, self.ROW_PIXELS // width)
            from .execution_topology import reference_execution_enabled
            reuse_rows = not reference_execution_enabled() and self.latent is None
            cached_start = cached_stop = 0
            cached_rows = cached_horizontal = None
            for y in range(gh):
                # Integrate exact source-pixel coverage. Only one output row's
                # source footprint and the bounded destination pools are live.
                top, bottom = y * height / gh, (y + 1) * height / gh
                a, b = int(np.floor(top)), min(height, int(np.ceil(bottom)))
                for start in range(a, b, block_rows):
                    stop = min(start + block_rows, b)
                    if reuse_rows:
                        if cached_rows is None or start < cached_start or stop > cached_stop:
                            cached_start, cached_stop = start, min(height, max(stop, start+block_rows))
                            cached_rows = self._rows(cached_start, cached_stop)
                            cached_horizontal = {}
                            for name in self.POOLS:
                                values = self._channels(cached_rows, name)
                                cached_horizontal[name] = (None if values is None else values if width == gw else
                                    _resize_rows(values, gw))
                        rows = cached_rows
                    else:
                        rows = self._rows(start, stop)
                    if fields is None:
                        fields = {name: (None if getattr(rows, name) is None else
                                        np.empty((gh, gw, 1 if name == "emulsion_coverage" else self.pool_count),
                                                 np.float32)) for name in self.POOLS}
                    indices = np.arange(start, stop, dtype=np.float64)
                    weight = ((np.minimum(indices + 1, bottom) - np.maximum(indices, top))
                              / (bottom - top)).astype(np.float32)
                    for name, target in fields.items():
                        if target is None:
                            continue
                        if start == a:
                            target[y].fill(0.0)
                        if reuse_rows:
                            horizontal = cached_horizontal[name][start-cached_start:stop-cached_start]
                        else:
                            values = self._channels(rows, name)
                            horizontal = (values if width == gw else _resize_rows(values, gw))
                        target[y] += np.einsum("y,yxl->xl", weight, horizontal)
            state = self._grid_state(fields, rows.auxiliary_remaining, rows.masking_coupler_remaining)
            self._grid_factory_dyes(state)
        self._grids[grid.work_shape] = state
        return state, grid

    def take_working_state(self, work_long_edge):
        """Transfer an owned work grid, copying only a borrowed original latent."""
        state, grid = self.working_state(work_long_edge)
        del self._grids[grid.work_shape]
        return (state.copy() if state is self.latent else state), grid
