"""Inspect a film gate against a photograph using its actual exposure-grid geometry."""
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np

from film_foundry.app.material_image_io import load_exposure_image
from film_foundry.core.accidents import exposure_occlusion_grid
from film_foundry.core.color import inverted_photo_exposure, linear_to_srgb
from film_foundry.core.film_border import resolve_film_border_layout, vertical_transport


class InsectPreview:
    def __init__(self, path, config):
        path = path or Path(__file__).resolve().parents[1] / 'assets' / 'selection_fruit.jpg'
        image, info = load_exposure_image(path, 1200, input_icc_policy=config.input_icc_policy)
        width, height = info['source_size']
        if config.exposure.invert_photo:
            image = inverted_photo_exposure(image, linear_input=True)
        if config.exposure.film_side == 'base':
            from film_foundry.contracts.film_exposure import rear_optics
            mirror = rear_optics(config.exposure.rear_optics)['mirror']
            if mirror != 'none':
                image = cv2.flip(image, 1 if mirror == 'horizontal' else 0)
        border = config.film_border
        if border.enabled and border.formation_mode == 'native':
            layout = resolve_film_border_layout(border, (height, width), strip_coordinates=True)
            _, top, _, gate = layout.image_rect
            across = layout.canvas_size[1]
            bottom = across - top - gate
            if vertical_transport(border, width, height):
                # Returning from strip coordinates turns the lower edge to the left.
                left = round(bottom * image.shape[1] / width)
                right = round(top * image.shape[1] / width)
                if left or right:
                    image = cv2.copyMakeBorder(image, 0, 0, left, right, cv2.BORDER_CONSTANT)
                width = across
            else:
                upper = round(top * image.shape[0] / height)
                lower = round(bottom * image.shape[0] / height)
                if upper or lower:
                    image = cv2.copyMakeBorder(image, upper, lower, 0, 0, cv2.BORDER_CONSTANT)
                height = across
        self.photo = image
        self.background = self.display_pixels(image)
        self.frame_shape = (height, width)
        strength = config.chemistry.exposure_occlusion_insect
        self.recipe = replace(config.chemistry, exposure_occlusion_dust=0., exposure_occlusion_hair=0.,
                              exposure_occlusion_debris=0., exposure_occlusion_insect=strength if strength > 1e-6 else 1.)
        # Use the same framing for asymmetric silhouettes and all three sizes.
        anchor = self.grid(None, 'normal')
        x, y, w, h = cv2.boundingRect((anchor > 0).astype(np.uint8))
        self.center = ((x + w / 2) / anchor.shape[1], (y + h / 2) / anchor.shape[0])

    def grid(self, silhouette, size):
        recipe = replace(self.recipe, exposure_occlusion_insect_shape=silhouette, exposure_occlusion_insect_size=size)
        return exposure_occlusion_grid(self.frame_shape, recipe)

    @staticmethod
    def display_pixels(linear):
        return np.ascontiguousarray(np.clip(linear_to_srgb(linear) * 255. + .5, 0, 255).astype(np.uint8))

    def render(self, silhouette, size):
        field = self.grid(silhouette, size)
        h, w = self.photo.shape[:2]
        mask = cv2.resize(field, (w, h), interpolation=cv2.INTER_LINEAR)
        pixels = self.background.copy()
        x, y, width, height = cv2.boundingRect((mask > 0).astype(np.uint8))
        if width and height:
            region = np.s_[y:y+height, x:x+width]
            pixels[region] = self.display_pixels(self.photo[region] * (1. - mask[region][..., None]))
        side = min(h, w, max(32, round(min(h, w) / 6)))
        left = min(w-side, max(0, round(self.center[0] * w - side / 2)))
        top = min(h-side, max(0, round(self.center[1] * h - side / 2)))
        return pixels, (left, top, side, side)
