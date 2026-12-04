"""Builds links from the two real adapters. Needs QGIS and a running Rhino."""
from .app.controller import HostError
from .app.linking import ActiveLink
from .core import linkstore


class LinkFactory:
    def __init__(self):
        self._rolled_back = None

    reporter = None  # callable(label, done, total) while someone is waiting

    def create(self, path, crs, origin, sources, rhino_layers, **display):
        """Creates the GeoPackage, then opens it. Returns (link, issues)."""
        from .qgis_adapter.create import LinkCreationError, create_link
        from .rhino_adapter.side import active_document, metres_per_unit, unit_name

        document = active_document()
        try:
            path, issues = create_link(path, crs, origin, metres_per_unit(document), unit_name(document),
                                       sources, rhino_layers, report=self.reporter, **display)
        except LinkCreationError as error:
            raise HostError("E_LINK_CREATE", str(error))
        return self.open(path), issues

    def plan_rebase(self, link, request):
        from . import rebase

        return rebase.plan(link, rebase.Request(**request))

    def rebase(self, link, request):
        from . import rebase

        return rebase.apply(link, rebase.Request(**request), self.open)

    def add_layer(self, link, family, rhino_path, source, **options):
        from . import mapping

        return mapping.add_layer(link, family, rhino_path, source, **options)

    def unlink_layer(self, link, rhino_path):
        from . import mapping

        return mapping.unlink(link, rhino_path)

    def move_layer(self, link, old_path, new_path):
        from . import mapping

        return mapping.move(link, old_path, new_path)

    def set_curve_accuracy(self, link, millimetres):
        from . import display

        return display.set_curve_accuracy(link, millimetres)

    def publish_system(self, link):
        """The document follows its link: the link's coordinate system and origin become the document's."""
        from . import quick
        from .qgis_adapter import crs as vcrs
        from .rhino_adapter.side import active_document

        settings = link.settings
        horizontal = vcrs.horizontal(vcrs.from_text(settings.crs))
        text = horizontal.authid() or vcrs.as_text(horizontal)
        if text:
            quick.remember_system(active_document(), text, settings.origin)

    def adopt_project_crs(self):
        """A Rhino document without a coordinate system takes the one the QGIS project is set to (when it is projected)."""
        from . import quick
        from .rhino_adapter.side import active_document

        document = active_document()
        if quick.document_system(document) is not None:
            return
        options = quick.options()
        if options.get("crs") and options.get("crsNote") == "from the QGIS project"                 and str(options.get("originNote", "")).startswith("the middle of the QGIS map"):  # never a guess, never 0,0
            quick.remember_system(document, options["crs"], options["origin"])

    def document_system(self):
        from . import quick
        from .rhino_adapter.side import active_document

        return quick.document_system(active_document())

    def quick_options(self):
        from . import quick

        return quick.options()

    def import_file(self, link, path, issues):
        from . import mapping

        return mapping.import_file(link, path, issues)

    def read_shapefile(self, link, path, limit=None):
        """(Reading, placement to remember). ``link`` may be None."""
        from . import shapefile
        from .rhino_adapter.side import active_document, metres_per_unit

        document = active_document()
        return shapefile.read(path, document, metres_per_unit(document), link,
                              **({} if limit is None else {"limit": limit}))

    def encode(self, geometry):
        from .rhino_adapter import native
        from .rhino_adapter.side import active_document

        return native.serialize(geometry, active_document())

    def shapefile_to_rhino(self, path):
        """The import that needs no link."""
        from . import shapefile
        from .rhino_adapter.side import active_document

        reading, remember = self.read_shapefile(None, path)
        return shapefile.add_to_rhino(reading, active_document(), remember)

    def distance_from_origin(self, link, table):
        from . import mapping

        return mapping.distance_from_origin(link, table)

    def raster(self, link, action, **args):
        """``action``: to_rhino, pictures_to_qgis or heights_to_qgis."""
        from . import rasters

        actions = {"to_rhino": rasters.to_rhino, "pictures_to_qgis": rasters.pictures_to_qgis,
                   "heights_to_qgis": rasters.heights_to_qgis}
        return actions[action](link, **args)

    def crs_search(self, text):
        from . import quick

        return quick.crs_search(text)

    def quick_arguments(self, **request):
        from . import quick

        return quick.link_arguments(**request)

    def plan_anchor(self, link, request):
        from . import anchor

        return anchor.plan(link, anchor.Request(**request))

    def anchor(self, link, request):
        from . import anchor

        return anchor.apply(link, anchor.Request(**request), self.open)

    def pick_point(self, prompt):
        from .rhino_adapter.pick import pick_point

        return pick_point(prompt)

    def earth_anchor(self, link):
        from .qgis_adapter.earth import anchor_values
        from .rhino_adapter.pick import earth_anchor

        found = earth_anchor()
        return anchor_values(link.settings, found) if found else None

    def open(self, path):
        from .qgis_adapter.quiet import quiet_map
        from .qgis_adapter.side import QgisSide
        from .rhino_adapter.side import RhinoSide

        try:
            settings, layers, state = linkstore.load(path)
            holder = {}

            def current_state():
                return holder["link"].state if holder else state

            rhino = RhinoSide(settings, layers, current_state)
            rhino.document()  # refuses a document whose units do not match
            with quiet_map():
                qgis = QgisSide(path, settings, layers, current_state, report=self.reporter)
        except (linkstore.LinkStoreError, ValueError, RuntimeError) as error:
            raise HostError("E_LINK_OPEN", str(error))
        state.written = {u: (b, tuple(state.object_ids.get(u, ())), state.feature_ids.get(u))
                         for u, b in state.baselines.items()}
        link = ActiveLink(path, settings, layers, state, qgis, rhino)
        link.unclean = linkstore.mark_open(path)

        def add_named_layer(name, family, rhino_path):
            from . import mapping

            return mapping.add_layer(link, family, rhino_path, name=name)

        link.add_named_layer = add_named_layer  # Grasshopper's Add Layer
        holder["link"] = link
        qgis.watch(link.committed, link.rolled_back)
        with quiet_map():
            for number, table in enumerate(qgis.layers):
                if self.reporter is not None and number % 10 == 0:
                    self.reporter("Preparing the QGIS layers", number, len(qgis.layers))
                qgis.apply_list_settings(table)
        return link
