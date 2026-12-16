"""Headless observation of frozen film, with full-size exports of a fixed view."""
from dataclasses import dataclass,asdict
from pathlib import Path
import json
import math
import numpy as np
from film_foundry.core.material_family import ViewingConditions


@dataclass(frozen=True)
class FilmViewingSettings:
    mode:str='auto'
    ev:float=0.
    temperature:float=5500.
    light_angle:float=30.
    view_angle:float=0.
    background:float=.02
    relief_height_um:float=3.
    relief_roughness:float=.1
    relief_azimuth_deg:float=0.
    lights:tuple | None=None

    def __post_init__(self):
        self.relief()
        if self.lights is not None:
            from film_foundry.contracts.light_layout import lights
            object.__setattr__(self, "lights", tuple(lights(self.lights)))
        if self.mode not in ('auto','transmission','reflection'):raise ValueError('Unknown film observation mode')
        for key,low,high in (('ev',-20,20),('temperature',2000,12000),('light_angle',-80,80),('view_angle',-80,80),('background',0,1)):
            value=getattr(self,key)
            if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or not low<=value<=high:
                raise ValueError(f'Invalid viewing {key}')

    def relief(self):
        from film_foundry.core.film_relief import Relief
        return Relief(self.relief_height_um, self.relief_roughness, self.relief_azimuth_deg)


def load_observable_medium(path,*,preview_long_edge=None,include_relief=True):
    from film_foundry.core.negative_io import load_developed_medium_for_scan
    from film_foundry.app.preview_inputs import preview_medium
    medium=load_developed_medium_for_scan(path,include_process_surface=True,include_relief=include_relief)
    return preview_medium(medium,preview_long_edge) if preview_long_edge else medium


def viewing_mode(medium, mode):
    if mode == 'auto':
        return 'reflection' if medium.view_mode in ('reflective', 'angle_reflective') else 'transmission'
    return mode


def uses_relief(medium, mode):
    from film_foundry.core.film_surface_optics import MODEL
    process = medium.metadata.get("film_process_model") or {}
    return (mode == "reflection" and medium.view_mode == "transmissive"
            and process.get("support_reflectance_rgb") is None
            and (process.get("process_surface") or {}).get("observation") != MODEL)


def observe(medium,settings=FilmViewingSettings()):
    from film_foundry.core.color import linear_to_srgb
    from film_foundry.core.scanner import color_temperature_rgb
    from film_foundry.core.optical_relay import print_reflection_radiance, transmission_radiance
    from film_foundry.contracts.optical_cascade import OpticalRelay

    mode = viewing_mode(medium, settings.mode)
    light = color_temperature_rgb(settings.temperature)
    if mode == 'transmission':
        if medium.view_mode != 'transmissive':
            raise ValueError('This medium requires reflected light')
        density = medium.optical_density_rgb
        if density is None:
            from film_foundry.core.optical_observation import _medium_optical_density_rgb, _resolve_scan_interpretation_config
            config, _ = _resolve_scan_interpretation_config(medium, None, False)
            density = _medium_optical_density_rgb(medium, config.film)
        image = transmission_radiance(density, light * 2.**settings.ev)
    elif uses_relief(medium, mode):
        from film_foundry.core.film_relief import reflected_view
        image = reflected_view(medium, settings.relief(), light, settings.light_angle, settings.view_angle,
                               settings.background, settings.ev, lights=settings.lights, kelvin=settings.temperature)
    elif settings.lights is not None:
        from film_foundry.core.reflection_rig import illuminate, silver_return
        support = medium.metadata.get("film_process_model", {}).get("support_reflectance_rgb")
        if support is None:
            image = silver_return(medium, settings.lights, settings.temperature, settings.view_angle,
                                  background=settings.background)
        else:
            image = illuminate(medium.optical_density_rgb, items=settings.lights, kelvin=settings.temperature,
                               view_angle=settings.view_angle, medium=medium, backed=False, support=support)
        image *= 2.**settings.ev
    elif (support := medium.metadata.get('film_process_model', {}).get('support_reflectance_rgb')) is not None:
        relay = OpticalRelay(mode='reflection', light_angle=settings.light_angle, view_angle=settings.view_angle)
        image = print_reflection_radiance(medium.optical_density_rgb, support, relay)
        image *= light * 2.**settings.ev
    else:
        from film_foundry.core.film_surface_optics import observe_surface
        def direction(angle):
            angle=math.radians(angle)
            return (math.sin(angle),0.,math.cos(angle))
        view=ViewingConditions(illuminant_rgb=tuple(light),exposure_ev=settings.ev,
            light_direction=direction(settings.light_angle),view_direction=direction(settings.view_angle),background_rgb=(settings.background,)*3)
        image = observe_surface(medium,view)
    return linear_to_srgb(image,consume_input=True)


def export_observation(source,target,settings=FilmViewingSettings()):
    """Use the original medium, never the reduced viewing cache."""
    from PIL import Image,PngImagePlugin
    from film_foundry.core.atomic_io import atomic_output_path
    target=Path(target);source=Path(source)
    if target.suffix.lower()!='.png' or source.resolve()==target.resolve():raise ValueError('Choose a separate PNG observation output')
    medium=load_observable_medium(source,include_relief=settings.mode=='reflection');image=observe(medium,settings)
    record={'model':'film_observation_export_v1','source_name':source.name,'view':{**asdict(settings),'mode':viewing_mode(medium,settings.mode)},
        'encoding':'display_srgb_8bit','resolution':'original_medium','width':image.shape[1],'height':image.shape[0],
        'surface_observation':medium.metadata.get('film_process_model',{}).get('process_surface',{}).get('observation')}
    if settings.lights is not None and viewing_mode(medium, settings.mode) == "reflection":
        from film_foundry.core.reflection_rig import record as rig_record
        record["rig"] = rig_record(settings.lights, medium)
    if uses_relief(medium, settings.mode):
        from film_foundry.core.film_relief import MODEL, VIEW_INDEX
        record.update(surface_observation=MODEL, relative_refractive_index=VIEW_INDEX,
                      emulsion_relief=settings.relief().record(medium))
    info=PngImagePlugin.PngInfo();info.add_text('FilmFoundryObservation',json.dumps(record,allow_nan=False))
    with atomic_output_path(target) as temporary:
        Image.fromarray(np.uint8(np.rint(np.clip(image,0,1)*255))).save(temporary,format='PNG',pnginfo=info)
    return target
