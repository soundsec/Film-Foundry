"""Roll display segmentation and read-only film observation."""


def roll_segments(data,length=6):
    if length not in (4,6):raise ValueError('Strip display length must be 4 or 6')
    if data['phase'] not in ('developed','scanned'):return []
    ordered=[{'frame_index':f['frame_index'],**data['frames'][str(f['frame_index'])]} for f in data['roll']['frames']]
    return [ordered[i:i+length] for i in range(0,len(ordered),length)]


class RollLightTable:
    """Single-worker owner of one reduced viewing copy, never a forming state."""
    def __init__(self):self.path=None;self.medium=None;self.has_relief=False

    def observe(self,path,ev=0.,temperature=5500.,*,mode='auto',light_angle=30.,view_angle=0.,background=.02):
        from film_foundry.app.film_observation import FilmViewingSettings
        settings=FilmViewingSettings(mode,ev,temperature,light_angle,view_angle,background)
        return self.observe_settings(path, settings)

    def observe_settings(self, path, settings):
        from film_foundry.app.film_observation import load_observable_medium, observe
        relief = settings.mode == "reflection"
        if path!=self.path or (relief and not self.has_relief):
            self.medium=None;self.path=None
            self.medium=load_observable_medium(path,preview_long_edge=1600,include_relief=relief)
            self.path=path
            self.has_relief=relief
        return observe(self.medium,settings)
