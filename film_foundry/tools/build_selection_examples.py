"""Build read-only comparison thumbnails for the bundled public presets."""
from film_foundry.app import workflow
from film_foundry.app.control import WorkflowControl
from film_foundry.app.material_selection import VARIANTS, material_choices, peel_preview_roles
from film_foundry.app.seasonal_collection import collection_ids
from film_foundry.app.selection_preview import SelectionPreviewSession
from film_foundry.app.thumbnail_cache import FACTORY_THUMBNAILS, ThumbnailCache
from film_foundry.core.atomic_io import atomic_output_path


class BundledPreview(SelectionPreviewSession):
    @staticmethod
    def preset_path(bank, key):
        return workflow.PRESET_DIR / bank / (key + '.json')


class FactoryCache(ThumbnailCache):
    """A failed thumbnail write must abort the build before replacing the library."""
    def __init__(self, path):
        super().__init__(path)
        self.requested = set()

    def lookup(self, key):
        self.requested.add(key)
        return super().lookup(key)

    def verify(self):
        with self.connect() as db:
            stored = {row[0] for row in db.execute('SELECT key FROM thumbnails WHERE length(image)>0')}
        if not self.requested or stored != self.requested:
            raise RuntimeError(f'Incomplete factory previews ({len(stored)} of {len(self.requested)})')
        return len(stored)


def build():
    with atomic_output_path(FACTORY_THUMBNAILS) as temporary:
        cache = FactoryCache(temporary)
        control = WorkflowControl()
        session = BundledPreview(cache=cache)
        try:
            for family in VARIANTS:
                for record in material_choices(family):
                    session.render(record, False, control)
                    if family == 'peel':
                        for role in peel_preview_roles(record['material'])[1:]:
                            session.render(dict(record, peel_preview_role=role), False, control)
            base = session.film_config({'key': 'clear_modern_negative'})
            for bank in ('film', 'develop', 'scanner'):
                session = BundledPreview(bank=bank, base=base, cache=cache)
                names = workflow.public_builtin_preset_names(workflow.PRESET_DIR / bank)
                if bank in ('film','scanner'):
                    names -= collection_ids(bank)
                for key in sorted(names):
                    session.render({'key':key}, False, control)
                    if bank=='film':
                        session.render({'key':key, 'neutral_scan':False}, False, control)
            count = cache.verify()
            with cache.connect() as db:
                db.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchall()
                db.execute('PRAGMA journal_mode=DELETE')
        finally:
            cache.close_thread_connection()
    return count


if __name__ == '__main__':
    print(f'{build()} factory previews prepared')
