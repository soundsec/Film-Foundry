"""Registered final-body acquisition and the material workbench's display controls."""
from copy import deepcopy
from dataclasses import replace
import json
import math
import numpy as np
from film_foundry.core.computation_control import checkpoint
from film_foundry.core import scan_slab
from film_foundry.model.config import ScannerConfig,normalize_scanner_tone_curve,normalize_scanner_color_curve_rgb,normalize_color_mixer
from film_foundry.core.scanner import render_positive_transparency_scan,scan_normalization_range,apply_scan_normalization_range,encode_scan_output


def is_material_archive(path):
    """Recognise the product envelope even for a user-renamed NPZ."""
    if path.name.lower().endswith(".ffmaterial.npz"):
        return True
    import zipfile
    try:
        with zipfile.ZipFile(path) as archive:
            return "manifest.npy" in archive.namelist()
    except zipfile.BadZipFile:
        return False  # The film loader reports the original archive error.


def product_scan_config(path, *, body_id=None, current=None):
    """Use the selected body (first for a group) and fixed display endpoints."""
    from .catalog_assets import inspect_archive
    from .material_reference import PLATE_VIEW_ANGLE
    from film_foundry.model.config import DarkroomConfig
    archive = inspect_archive(path)
    if archive["kind"] != "material":
        raise ValueError("请选择已完成的材料成品 / Select a finished material product")
    body = archive["bodies"][0] if body_id is None else next(
        (item for item in archive["bodies"] if item["body_id"] == body_id), None)
    if body is None:
        raise ValueError("原片体已不在档案中 / The selected body is missing from this archive")
    scanner = scanner_for_material()
    scanner.material_role = body["role"]
    if body["role"] == "silver_plate":
        scanner.reflection_view_angle = PLATE_VIEW_ANGLE
    scanner.remove_base_mask = scanner.invert_transmission = bool(body["usable_negative"])
    config = DarkroomConfig(scanner=scanner)
    if current is not None:
        config.processing = deepcopy(current.processing)
        config.output = deepcopy(current.output)
        config.save_sidecar = current.save_sidecar
    return config


def _lit_surface(body, scanner, observe, long_edge_mm=36.):
    from film_foundry.core.material_family import ViewingConditions
    from film_foundry.core.light_field import eye, grid, plane_irradiance, rays, sources
    from film_foundry.core.scan_lighting import directional_surface
    from film_foundry.core.scanner import reflection_light_parameters
    h, w = next(iter(body.fields.values())).shape[:2]
    result = np.zeros((h, w, 3), np.float32)
    direction = eye(scanner.reflection_view_angle)
    kelvin = reflection_light_parameters(scanner, backed=False)[1]
    stride = max(1, 65536//w)
    directional = directional_surface(body.role, body.schema_version)
    diffuse = None if directional else observe(body, ViewingConditions())
    prepared = tuple(sources(scanner.reflection_lights, kelvin, normalize=True)) if not directional else None
    for top in range(0, h, stride):
        rows = slice(top, min(h, top+stride))
        if not directional:
            x, y = grid((h, w), long_edge_mm/max(h,w), rows)
            result[rows] = diffuse[rows]*plane_irradiance(x, y, prepared)
            continue
        part = body.observation_rows(rows.start, rows.stop)
        for light, power in rays(scanner.reflection_lights, (h,w), long_edge_mm/max(h,w), rows, kelvin, normalize=True):
            view = ViewingConditions(view_direction=direction, light_direction=np.stack(light, axis=-1),
                                     background_rgb=(0.,)*3)
            rgb = observe(part, view, chunk_pixels=0)
            if body.role != "silver_plate":
                power *= light[2][..., None]
            result[rows] += rgb*power
    return result


def _capture_product(path, scanner, body_id):
    from . import material_families
    from .optical_cascade import select_body
    from film_foundry.core.material_family import ProductGroup, ViewingConditions
    from film_foundry.core.media import capture_geometry
    from film_foundry.core.scanner import capture_radiance, reflection_illuminant_rgb, transmission_illuminant_rgb
    from film_foundry.core.scan_lighting import backed_return, directional_surface, reflection_paths, surface_return

    group = material_families.load(path)
    if not isinstance(group, ProductGroup):
        raise ValueError("请选择已完成的材料成品 / Scan a finished product, not a processing state")
    if body_id is None and scanner.material_role is not None:
        matches = [b.body_id for b in group.bodies if b.role == scanner.material_role]
        if len(matches) != 1:
            raise ValueError("请选择组内的一个片体 / Select a unique material body")
        body_id = matches[0]
    try:
        body = select_body(group, body_id)
    except ValueError as exc:
        choices = ", ".join(f"{item.role} = {item.body_id}" for item in group.bodies)
        raise ValueError(f"请选择一个片体 / Select one body by ID (--body-id). {choices}") from exc
    geometry = capture_geometry(scanner.capture_geometry, opaque=not body.usable_negative)
    backed = body.usable_negative and geometry == "reflection"
    # Observe the frozen surface at full resolution before resampling.
    slab = None
    if scanner.film_optics in scan_slab.MODELS:
        if backed and scanner.emulsion_relief:
            raise ValueError("回收片无乳剂起伏档案 / Emulsion relief requires a developed film master")
        if not body.usable_negative:
            raise ValueError("平行片算子只用于透光胶片 / Slab optics require transparent film")
        slab = scan_slab.slab_for(scanner, reflected=backed)
        light = reflection_illuminant_rgb(scanner, backed=True) if backed else transmission_illuminant_rgb(scanner)
    if geometry == "reflection" and scanner.reflection_lighting == "free":
        from film_foundry.core.reflection_rig import scan_return
        from film_foundry.contracts.roll_coating import number
        material = json.loads(group.provenance_json).get("material") or {}
        long_edge_mm = number(material.get("material_long_edge_mm"), 10., 1000., "material_long_edge_mm") if material.get("artwork") else 36.
        light = reflection_illuminant_rgb(scanner, backed=backed)
        if backed:
            transmission = material_families.observe(body, ViewingConditions())
            radiance = scan_return(-np.log10(np.maximum(transmission, 1e-35)), scanner, backed=True,
                                   long_edge_mm=long_edge_mm)*light
        else:
            radiance = _lit_surface(body, scanner, material_families.observe, long_edge_mm)*light
    elif slab is not None:
        radiance = slab.observe_transmission(material_families.observe(body, ViewingConditions())) * light
    elif geometry == "transmission":
        light = transmission_illuminant_rgb(scanner)
        view = ViewingConditions(illuminant_rgb=tuple(float(v) for v in light))
        radiance = material_families.observe(body, view)
    else:
        light = reflection_illuminant_rgb(scanner, backed=backed)
        if backed:
            radiance = backed_return(material_families.observe(body, ViewingConditions()), scanner) * light
        elif directional_surface(body.role, body.schema_version):
            radiance = surface_return(scanner, lambda view: material_families.observe(body, view),
                                      illuminant=light, projects_light=body.role == "silver_plate")
        else:
            projected = sum(weight for _, weight in reflection_paths(scanner))
            radiance = material_families.observe(body, ViewingConditions(illuminant_rgb=tuple(light * projected)))
    linear = capture_radiance(radiance, scanner, encode_device=False)
    record = dict(family=body.family, group_id=body.group_id, body_id=body.body_id,
                  role=body.role, observation_model=body.observation_model, geometry=geometry,
                  polarity="negative" if body.usable_negative else "positive",
                  illuminant_rgb=[float(v) for v in light])
    if slab is not None:
        record["film_optics"] = slab.record(spectral=False)
    elif backed:
        record.update(passes=2, backing_reflectance_rgb=[1., 1., 1.])
    if body.role == "silver_negative":
        # The recovered donor records the support separately from image silver
        # and residual stain. Only a uniform support defines a global blank.
        base = body.fields["base_transmission"]
        if np.all(base == base.flat[0]):
            record["support_transmission"] = float(base.flat[0])
    if geometry == "reflection":
        if scanner.reflection_lighting == "free":
            height, width = radiance.shape[:2]
            pitch_mm = long_edge_mm / max(height, width)
            record.update(pixel_pitch_um=1000.*pitch_mm, frame_mm=[width*pitch_mm, height*pitch_mm],
                          scale_source="archive" if material.get("artwork") else "assumed_36mm")
            if not backed and not directional_surface(body.role, body.schema_version):
                record["strip_integration"] = "projected_solid_angle"
        record.update(lighting=scanner.reflection_lighting,
                      light_angle=scanner.reflection_light_angle if scanner.reflection_lighting == "directional" else None,
                      view_angle=scanner.reflection_view_angle, background_rgb=[0., 0., 0.])
    return linear, record


def _support_reference(record, scanner):
    """Capture the bare support at nominal exposure and at the actual lamp setting."""
    from film_foundry.core.scanner import capture_radiance, reflection_illuminant_rgb, transmission_illuminant_rgb
    from film_foundry.core.scan_lighting import backed_return
    if "support_transmission" not in record:
        return None, None

    transmission = record["support_transmission"]
    free = record["geometry"] == "reflection" and scanner.reflection_lighting == "free"
    if free:
        from film_foundry.core.reflection_rig import scan_return
        d = -np.log10(max(transmission, 1e-35))
        transmission = scan_return([d]*3, scanner, backed=True)
    elif "film_optics" in record:
        slab = scan_slab.slab_for(scanner, reflected=record["geometry"] == "reflection")
        transmission = float(slab.observe_transmission(transmission))
    if record["geometry"] == "reflection":
        if not free and "film_optics" not in record:
            transmission = backed_return(transmission, scanner)
        nominal = reflection_illuminant_rgb(scanner, backed=True, nominal=True)
    else:
        nominal = transmission_illuminant_rgb(replace(scanner, transmission_light_ev=0.))

    def sample(lamp):
        light = np.asarray(lamp, np.float32).reshape(1, 1, 3) * transmission
        return capture_radiance(light, scanner, encode_device=False).reshape(3)

    return sample(nominal), sample(record["illuminant_rgb"])


def scan_material_file(path, config, *, body_id=None, include_preview=True, edge=None,
                       preview_session=None, alternate_edge=None):
    """Feed a registered product's linear capture into the ordinary scan interpreter."""
    from film_foundry.core.color import linear_to_srgb
    from film_foundry.core.engine import scan_scanner_raw_direct
    from film_foundry.core.preview import resize_to_long_edge
    from film_foundry.core.runtime_validate import _validate_scan_runtime
    from film_foundry.core.scan_measurement import CaptureMeter
    from film_foundry.core.scan_sensor import sensor_record
    from film_foundry.core.scanner import (
        scanner_color_response_record, scanner_light_exposure_record, transmission_illuminant_rgb,
        reflection_light_record,
    )

    _validate_scan_runtime(config)
    scanner = config.scanner
    if scanner.spectral_observation_profile is not None:
        raise ValueError("此材料的观察模型提供 RGB / Material observers provide RGB light only")

    def load(size, other):
        linear, record = _capture_product(path, scanner, body_id)
        return ((resize_to_long_edge(linear, size), record),
                (resize_to_long_edge(linear, other), record) if other else None)

    if preview_session is None:
        (linear, record), _ = load(edge, None)
    else:
        key = ("material", body_id, scanner.material_role, scanner.capture_geometry, tuple(sensor_record(scanner).items()),
               scanner.film_optics, scanner.emulsion_relief, scanner.slab_refractive_index, scanner.slab_backing_reflectance,
               scanner.transmission_cone_deg, scanner.slab_quadrature_order,
               scanner.reflection_light_angle, scanner.reflection_view_angle, scanner.reflection_lighting,
               json.dumps(scanner.reflection_lights, sort_keys=True) if scanner.reflection_lighting == "free" else None,
               scanner.reflection_light_ev, scanner.reflection_light_temperature_k,
               tuple(scanner.scanner_light_color), tuple(transmission_illuminant_rgb(scanner)),
               tuple(map(tuple, scanner.scanner_response_matrix)))
        linear, record = preview_session.scan_raster(path, edge, key, load, alternate_edge=alternate_edge)
    negative = record["polarity"] == "negative"
    config = replace(config, scanner=replace(scanner, material_role=record["role"]))
    nominal, blank = _support_reference(record, scanner)
    scanned = scan_scanner_raw_direct(
        linear, config, scanner.interpretation_mode, source_path=path,
        raw_source_kind="material_" + record["geometry"],
        medium_polarity=record["polarity"],
        known_base_transmittance_rgb=nominal, captured_border_rgb=blank,
        recorded_device_curves=scanner.device_response_rgb,
    )
    meter = CaptureMeter()
    meter.observe(linear)
    metadata = scanned.metadata
    source = metadata.get("base_balance_source")
    # A paper surface has no clear film base. Never label a picture percentile
    # as a measured blank, even when the renderer used it to balance a negative.
    measurement = "modeled_support" if blank is not None else "no_blank"
    if source in ("eyedropper_rgb", "selected_region_median"):
        blank, measurement = metadata["base_anchor_rgb"], source
    elif source == "known_base_transmittance" and nominal is not None:
        metadata["base_balance_source"] = "nominal_support"
    metadata.update(meter.record(blank, measurement,
                                 exposure="user_supplied" if source == "eyedropper_rgb" else "same_capture"))
    model = record["observation_model"]
    if "film_optics" in record:
        model = scan_slab.TRANSMISSION if record["geometry"] == "transmission" else scan_slab.REFLECTION
    if record["geometry"] == "transmission":
        lighting = scanner_light_exposure_record(scanner)
    else:
        if negative and "film_optics" not in record:
            model = "white_backed_reflection_v1"
        lighting = reflection_light_record(scanner, model, backed=negative)
        if "rig" in lighting:
            lighting["rig"].update(scale_source=record["scale_source"], pixel_pitch_um=record["pixel_pitch_um"],
                                   frame_mm=list(record["frame_mm"]))
            if "strip_integration" in record:
                lighting["rig"]["strip_integration"] = record["strip_integration"]
    lighting["illuminant_rgb"] = list(record["illuminant_rgb"])
    metadata.update(scan_source="material_npz", capture_model=model, capture_sensor=sensor_record(scanner),
                    scanner_light_exposure=lighting, scanner_color_response=scanner_color_response_record(scanner),
                    material_capture=deepcopy(record), recorded_medium_polarity=record["polarity"])
    return scanned, "material_npz", path.resolve(), linear_to_srgb(linear) if include_preview else None


DEFAULTS={'print_gamma':1.,'scan_saturation':1.,'print_color_bias':(1.,1.,1.),
          'print_color_shift':(0.,0.,0.),'highlight_color_bias':(1.,1.,1.),
          'highlight_bias_threshold':.72,'highlight_bias_softness':.18,
          'scan_normalize':False,'scan_black_percentile':.3,'scan_white_percentile':99.7,
          'scan_normalize_strength':.45,'scan_normalize_mode':'luma',
          'tone_curve':None,'color_curve_rgb':None,'color_mixer':None,'rotation_quarters':0}


def normalize_adjustments(value):
    if value is None:return {}
    if not isinstance(value,dict) or set(value)-set(DEFAULTS):raise ValueError('Unsupported material scan controls')
    data=deepcopy(value)
    turns=data.get('rotation_quarters',0)
    if type(turns) is not int or not 0<=turns<=3:raise ValueError('Invalid observation rotation')
    limits={'print_gamma':(.01,8),'scan_saturation':(0,4),'highlight_bias_threshold':(0,1),
            'highlight_bias_softness':(.001,1),'scan_black_percentile':(0,100),
            'scan_white_percentile':(0,100),'scan_normalize_strength':(0,1)}
    for key,(low,high) in limits.items():
        v=data.get(key,DEFAULTS[key])
        if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or not low<=v<=high:raise ValueError('Invalid scan control: '+key)
    if data.get('scan_black_percentile',.3)>=data.get('scan_white_percentile',99.7):raise ValueError('Black percentile must be below white percentile')
    if type(data.get('scan_normalize',False)) is not bool:raise ValueError('Invalid scan normalize switch')
    if data.get('scan_normalize_mode','luma')!='luma':raise ValueError('Material auto endpoints use luminance, preserving colour preferences')
    for key,low,high in (('print_color_bias',0,4),('print_color_shift',-2,2),('highlight_color_bias',0,4)):
        if key in data:
            a=np.asarray(data[key],dtype=np.float64)
            if a.shape!=(3,) or not np.isfinite(a).all() or np.any((a<low)|(a>high)):raise ValueError('Invalid scan RGB control: '+key)
            data[key]=tuple(float(x) for x in a)
    for key,fn in (('tone_curve',normalize_scanner_tone_curve),('color_curve_rgb',normalize_scanner_color_curve_rgb),('color_mixer',normalize_color_mixer)):
        if key in data:data[key]=fn(data[key])
    return {k:v for k,v in data.items() if v!=DEFAULTS[k]}


def scanner_for_material(value=None):
    settings={**DEFAULTS,**normalize_adjustments(value)};settings.pop('rotation_quarters')
    return ScannerConfig(**settings,
        positive_scan_color_control_strength=1.,remove_base_mask=False,invert_transmission=False)


def render_material_scan(image,adjustments=None,*,border=(0,0,0,0)):
    checkpoint()
    values=normalize_adjustments(adjustments);turns=values.pop('rotation_quarters',0);scanner=scanner_for_material(values)
    from film_foundry.core.image_orientation import rotate_output
    if not values:
        from film_foundry.core.material_parallel import run_rows
        def encode(start,stop):
            checkpoint()
            image[start:stop]=encode_scan_output(image[start:stop],scanner,consume_input=True)
        run_rows(image.shape[0],image.shape[1],encode)
        return rotate_output(image,turns)
    image=render_positive_transparency_scan(image,scanner,consume_input=True)
    if scanner.scan_normalize and scanner.scan_normalize_strength>0:
        checkpoint()
        top,bottom,left,right=border
        sample=image[top:image.shape[0]-bottom,left:image.shape[1]-right]
        low,high=scan_normalization_range(sample,black_percentile=scanner.scan_black_percentile,
            white_percentile=scanner.scan_white_percentile,mode='luma')
        image=apply_scan_normalization_range(image,low,high,strength=scanner.scan_normalize_strength,consume_input=True)
    checkpoint()
    return rotate_output(encode_scan_output(image,scanner,consume_input=True),turns)
