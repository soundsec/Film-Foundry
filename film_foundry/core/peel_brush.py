"""Spatial cleaning of the separated silver donor, in normalized sheet coordinates."""
import math
import numpy as np


def fraction(value, low=0., high=1.):
    if type(value) not in (float, int) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError('Brush parameter outside its supported range')
    return value


def silver_and_gel(fields, maximum_density):
    native = fields['donor_native'][..., None]
    silver = fields['developed_donor'] * native * maximum_density
    silver += fields['received'] * fields['receiver_on_donor'][..., None] * maximum_density
    gel = (.35 + .8 * fields['remaining']) * (fields['donor_gel'] * fields['donor_native'])[..., None]
    return silver, gel


class RecoverySurface:
    def __init__(self, initial_gel):
        self.initial_gel = initial_gel
        self.gel_left = np.ones_like(initial_gel, dtype=np.float32)
        self.image_left = np.ones_like(self.gel_left)

    def apply(self, action):
        if action == {'tool': 'auto'}:
            self.gel_left.fill(0)
            return
        if not isinstance(action, dict) or set(action) != {'tool','radius','strength','hardness','points'} or action['tool'] != 'brush':
            raise ValueError('Unknown recovery action')
        points = action['points']
        if not isinstance(points, list) or not points or not isinstance(points[0], (list, tuple)):
            raise ValueError('Brush stroke needs a path')
        stroke = BrushStroke(self, action['radius'], action['strength'], action['hardness'])
        for point in points:
            if point is None:
                stroke.lift()
            elif isinstance(point, dict) and set(point) == {'radius'}:
                stroke.resize(point['radius'])
            else:
                stroke.extend(point)


class BrushStroke:
    """Dabs follow traveled distance; event frequency does not set brush pressure."""
    def __init__(self, surface, radius, strength, hardness):
        self.surface = surface
        self.height, self.width = surface.gel_left.shape
        self.radius = fraction(radius, .005, .25) * min(self.width, self.height)
        self.strength = fraction(strength)
        self.hardness = fraction(hardness)
        self.spacing = self.radius * .36
        self.lift()

    def lift(self):
        self.last = None
        self.until_next = self.spacing

    def resize(self, radius):
        radius = fraction(radius, .005, .25) * min(self.width, self.height)
        # Preserve the fractional distance to the next dab. Turning the wheel
        # over a stationary point does not deposit another dab.
        self.until_next *= radius/self.radius
        self.radius = radius
        self.spacing = radius * .36

    def extend(self, point):
        if not isinstance(point, (tuple, list)) or len(point) != 2:
            raise ValueError('Expected a normalized brush point')
        x = fraction(point[0]) * self.width - .5
        y = fraction(point[1]) * self.height - .5
        if self.last is None:
            self._dab(x, y, 1., 0.)
        else:
            x0, y0 = self.last
            length = math.hypot(x-x0, y-y0)
            if length:
                dx, dy = (x-x0)/length, (y-y0)/length
                distance = self.until_next
                while distance <= length:
                    self._dab(x0 + distance*dx, y0 + distance*dy, dx, dy)
                    distance += self.spacing
                self.until_next = distance - length
        self.last = x, y

    def _dab(self, x, y, dx, dy):
        if not self.strength:
            return
        r = self.radius
        left, top = max(0, math.floor(x-r)), max(0, math.floor(y-r))
        right, bottom = min(self.width, math.ceil(x+r)+1), min(self.height, math.ceil(y+r)+1)
        yy, xx = np.ogrid[top:bottom, left:right]
        u, v = (xx.astype(np.float32)-x)/r, (yy.astype(np.float32)-y)/r
        h = self.hardness
        contact = np.clip((1 - np.hypot(u, v))/(1 - .85*h), 0, 1)
        ridges = (.5 + .5*np.cos(22*(v*dx-u*dy)))**4
        pressure = self.strength * contact
        area = np.s_[top:bottom, left:right]
        gel = self.surface.gel_left[area]
        bare = 1 - gel*self.surface.initial_gel[area]
        self.surface.image_left[area] *= 1 - pressure**2*h**2*(.015+.18*ridges)*(.12+.88*bare)
        gel *= 1 - pressure*(.70-.24*h*ridges)
