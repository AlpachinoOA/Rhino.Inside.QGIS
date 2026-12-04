# 03 Geometry

## Dual representation

| Part | Role | Stored in |
|---|---|---|
| Native payload | Exact Rhino geometry; source for rebuilding in Rhino | `rq_payload` BLOB on the feature |
| Proxy | QGIS geometry derived for display and analysis | the feature geometry |

### Payload format (decided in M5)
- `CommonObject.ToJSON` with user data, zlib-compressed; format id `rhino-json-zlib/1` (`core/payload.py`). All 20 test types round-tripped with the same type and structure. `File3dm` was not needed.
- **The serialized text is not stable** (render caches, SubD internals), so it is never compared. Change detection uses a hash of the defining geometry (`rhino_adapter/canonical.py`): curve and surface control points, knots and weights, Brep topology, mesh data, SubD control net and tags, cloud points, and similar.
- Not covered by that hash: user text stored on the geometry, text formatting (only plain text and height count), and render materials. A change to only these is **not detected** (geometry user text is M6).
- Cached Brep display meshes are replaced by empty meshes before storing (about 80 % smaller for a simple solid; verified to display again after rebuilding).
- Per object limit: 100 MB uncompressed, enforced while decompressing. Data from a file must deserialize to valid, supported geometry.
- Payload coordinates are in **link-local Rhino coordinates** (origin and units from the link, [05](05-SYNC.md#coordinates)). Changing origin or units requires a migration that transforms every payload.
- User text is **not** trusted from the payload. Fields are authoritative in the store ([04](04-ATTRIBUTES.md)).
- A class B feature stores `rq_payload`, `rq_payload_fmt` and `rq_meta` = `{"class":"B","hash":…,"proxy":…}`; `proxy` is the hash of the display shape as written, which reveals QGIS shape edits.

## Edit classes

| Class | Geometry authority | QGIS geometry edit |
|---|---|---|
| **A** round-trip | either side | accepted; rebuilds the payload |
| **B** Rhino-owned | Rhino | rejected: attributes editable; proxy geometry is restored and an Issue offers "fork as new QGIS-origin object" |
| **C** reference | one-way or unsupported | stated per row |

QGIS cannot block geometry editing per feature through the layer alone, so Class B is enforced by detect-and-restore (V-13). Moving or rotating a Class B proxy in QGIS is a later option (L), not v1.0.

## Rhino type matrix

| Rhino type | Class | Proxy (QGIS) | Notes |
|---|---|---|---|
| Point | A | PointZ | |
| Grouped points (from MultiPoint) | A | MultiPointZ | one linked object per feature, see Multipart |
| PointCloud | B | MultiPointZ, decimated above limit | colors, normals stay in payload |
| LineCurve | A | LineStringZ | |
| PolylineCurve | A | LineStringZ | |
| ArcCurve (arc, circle), level | A | CircularStringZ | see [Arcs](#arcs) |
| ArcCurve, tilted | B | tessellated | seen from above it is an ellipse |
| EllipseCurve / conics | B | tessellated | usually NurbsCurve once in the document |
| NurbsCurve | B | tessellated LineStringZ | degree, knots, weights in payload |
| PolyCurve of lines and level arcs, with at least one arc | A | CompoundCurveZ | otherwise B |
| Surface | B | MultiPolygonZ (tessellated) | usually stored as a Brep in the document |
| Brep, single planar face with line edges | A | PolygonZ with holes | exact polygon equivalent |
| Brep, single level face with line and arc edges | A | CurvePolygonZ with holes | |
| Brep, other (open, closed, trimmed, polysurface) | B | MultiPolygonZ (render mesh faces) | solid state kept in `rq_solid` |
| Extrusion | B | MultiPolygonZ | must come back as Extrusion |
| Mesh | B | MultiPolygonZ, one part per triangle or quad | quads may be split for planarity; payload keeps quads, ngons, colors, UVs |
| SubD | B | MultiPolygonZ from SubD tessellation | payload keeps SubD and creases; never replace with mesh or Brep |
| InstanceReference (block) | B (S) | its contents, placed per copy (see [Blocks](#blocks-s)) | needs definition storage; nested blocks; see below |
| Hatch | B (S) | MultiPolygonZ of boundaries | pattern in payload |
| TextDot, TextEntity | B (S) | PointZ, text in `rq_text` | font fidelity not guaranteed |
| Leader, dimensions | C (L) | LineStringZ reference | report if payload round trip fails |
| Clipping plane, light, detail view, named views | C | none | listed as skipped with reason (R-16) |
| Plugin custom objects, history | C | proxy of base geometry if any | warn that custom data and construction history are not preserved |
| Morph control, grips, other | C | none | reported |

Unknown types default to C with an Issue.

## Arcs
- QGIS stores circular arcs (CircularString, CompoundCurve, CurvePolygon) but no NURBS or Bézier curve. NURBS, ellipses and other curves stay class B: exact payload plus a chord display copy.
- A QGIS arc is a circle seen from above, so only **level** arcs are class A. In QGIS an arc whose three points differ in height cannot be built in Rhino: the change is refused and reported.
- New links use `MultiCurveZ` and `MultiSurfaceZ` layers (setting `curves`). Older links keep straight-segment layers and treat Rhino arcs as class B.
- In the core an arc is a flag on its middle vertex (`SimpleGeometry.arcs`). Two halves of one circle are rebuilt as a Rhino circle.
- GeoPackage keeps curves. QGIS's export to Shapefile, DXF and GeoJSON turns them into chords.

### Arcify
On request only, for the selection in QGIS or in Rhino, always previewed (`core/arcfit.py`, `app/arcify.py`).
- The **largest deviation** bounds the distance between the old polyline and the new shape along whole segments, not only at vertices. An arc segmented into chords therefore needs a limit of at least its chord height.
- An arc replaces at least 3 level segments that each span at most 35°, all turning the same way, so corners are never rounded. Arc ends are original vertices; straight parts keep every vertex. Rings that already have arcs are left alone.
- Rhino's `Curve.ToArcsAndLines` was tried first and made no arcs from polylines (it only split segments; 2026-11-28).

## QGIS → Rhino (QGIS-origin features)

| QGIS | Rhino | Metadata to keep |
|---|---|---|
| Point(Z/M) | Point | had_z, M values |
| MultiPoint | grouped Points or PointCloud (setting) | part order |
| LineString | LineCurve (2 vertices) or PolylineCurve | |
| MultiLineString | grouped curves | part order |
| CircularString / CompoundCurve | ArcCurve / PolyCurve | falls back to tessellation if non-planar |
| Polygon, planar | planar Brep, or boundary curves (setting) | ring order |
| Polygon, non-planar | closed boundary curves; optional mesh | no surface is invented |
| MultiPolygon | grouped objects | part and ring indices |
| TIN / PolyhedralSurface | Mesh (L) | |
| Raster DEM | Mesh, one-way (L) | |
| Null or empty geometry | no object; Issue | |
| Invalid (self-intersection etc.) | curves only; Issue | never auto-repair |

2D input is placed at Z = 0 or a per-layer elevation source (constant or field). The elevation setting is **not** written back as Z to a 2D layer. M values have no Rhino geometry equivalent: keep them in metadata and restore them only while vertex count and order are unchanged.

## Multipart: one feature, several Rhino objects
Identity stays one UUID per feature. Each Rhino part carries the same `rq_uuid` plus `rq_part` and `rq_ring`, in one Rhino group. The adapter treats the set as one linked object. If the user deletes, adds or splits parts, the set is reassembled; if it is ambiguous, raise a conflict. Same-UUID objects **without** valid distinct part keys are copies ([05](05-SYNC.md#identity)).

## Rasters
Rasters are sent when asked; they are not kept in step like objects. New files go in `<link name>_rasters/` next to the link file, and nothing is overwritten.

| Direction | What happens |
|---|---|
| QGIS raster to Rhino | Drawn with its QGIS styling in the link's coordinate system (at most 4096 pixels a side) and placed as a picture frame at its true position, height 0, on the layer `QGIS rasters`. Sending again replaces it. The picture is marked `rq_raster` and is never mirrored as an object. |
| Rhino picture to QGIS | Each selected level picture (turned is fine, tilted is refused) becomes a georeferenced RGBA GeoTIFF layer named `<name>_from_rhino`. |
| Rhino surfaces and meshes to QGIS | An elevation GeoTIFF in map height units: the highest height at each cell centre, no data elsewhere, at most 1,000,000 cells. |
| QGIS elevation raster to Rhino geometry | The Grasshopper components DEM to Mesh and Raster Sample. |

## Shapefiles
With a link open, a file is converted into a new linked layer. Without one (`shapefile.py`), its features become Rhino objects with one user-text entry per non-empty attribute. Coordinates are kept, except when they lie more than 20 km from 0,0: then Rhino's 0,0 is set at the data's south-west corner (to 100 m), remembered in the document (`rq_shp_origin`, `rq_shp_crs`) for later imports. Latitude/longitude files are converted to their UTM zone. A feature without usable geometry is listed with its number and reason.

## Far from the origin
Coordinates are stored in double precision on both sides, and QGIS display shapes are meshed near Rhino's 0,0. Measured up to 1,000 km from 0,0 (`tests/e2e/g21_gui.py`): QGIS vertices within 0.0001 mm of the true position, and a line edited in QGIS came back within 0.000001 mm. **Rhino itself** draws and models poorly far from 0,0. The remedy is the link origin (anchor): keep the model near 0,0 and put 0,0 at the site. Objects beyond 20 km are reported (`W_FAR_FROM_ORIGIN`), imports too, with the advice to use *Place model on map* keeping the map positions. A model deliberately drawn in map coordinates (origin 0,0) is not reported.

**True arcs on flat faces (2026-12-04):** a flat face whose boundary is made of straight edges and level arcs or circles (a column's top and bottom, a round hole) is stored as a curve polygon with real arcs, not as chords: a circle is four points and two arcs, exactly on the circle. A boundary that is tilted or free-form is still approximated. Checked in `tests/e2e/g32_gui.py` (every arc point within 2 nm of the true circle). Curved faces themselves (a cylinder's side) remain small flat pieces.

**Exact placement (`tests/e2e/g29_gui.py`, 2026-12-04):** six cases (metres, millimetres, centimetres and inches on UTM; international feet on a US-survey-foot system; a local system with no EPSG code), origins with 9 decimals, random coordinates and a solid in each. Every vertex was compared with an exact (rational) calculation of origin plus model value divided by the scale. Worst error 0.46 nm, which is half the spacing of the doubles near 4.5 million. Rhino coordinates did not change by themselves, and a quarter-unit edit in QGIS came back to Rhino within 1 nm of ground. `tests/unit/test_transform_exact.py` checks the arithmetic alone, with rotations.

## Blocks (S)
Each instance stores its definition tree (nested blocks included) and its transform, so another document can rebuild it. Hash, stored form and display shape are computed once per definition and reused for every copy; a definition's name and member serial numbers show when it was edited. Linked (external-file) blocks are reference only.

**QGIS shape:** one feature per copy showing the contents. Surfaces and meshes give a polygon, else curves give a line, else points give a multipoint; other members of a mixed block are not drawn. Per copy at most about 48 faces (the mesh is reduced, or shown as its box), 100 paths or 100 points. Centroid mode and links that take only points from that Rhino layer show the insertion point. Links made before 2026-11-29 keep the insertion point for a copy until that copy's geometry changes.

## Proxy generation
- **Solids and surfaces (Surface mode):** each flat face is one polygon with its real edges and holes (straight edges exact, curved edges to the display tolerance); only curved faces are meshed (since 2026-11-29; before, the whole object was meshed). On a 2,300-object building model this cut the display faces from 1.72 million to 209,000, the shapes in the file from 205 MB to 26 MB and a full 2D redraw from 16.5 s to 2.3 s, then to 1.5 s once the flat faces were also stored as plain polygons rather than curve polygons (same layer type). Links made earlier keep their old shapes until an object's geometry changes.
- **3D view:** a linked layer without 3D symbology gets one with **absolute** altitude clamping (the stored Z values are real heights). A user's own 3D symbology is left alone.
- Tessellate with Rhino meshing (`Mesh.CreateFromBrep`, `Mesh.CreateFromSubD` or equivalents) using per-link quality: Draft, Standard, Fine, or tolerances.
- Curve tessellation uses chord height and angle tolerance in model units.
- Proxy modes, chosen **per link** for now: **Surface** (3D faces, default) and **Footprint** (outline projected to XY, for 2D maps). Bounding rectangle is the automatic fallback. Centroid mode and per-layer choice are later.
- Vertical faces collapse in a 2D map view; Footprint mode addresses this. A layer shows one mode, not both (V-15).
- Invalid 2D polygons from 3D faces are expected. Warn in the UI that area and overlay analysis on Surface proxies is not meaningful.
- Solids are meshed around the model origin and moved back in double precision. A footprint lies at the object's lowest height; centroid is the bounding-box centre; a dimension's point is its first defining point.
- **Curve accuracy in millimetres** (per link, `curve_accuracy_mm`; 0 = by quality): curves and hatch outlines are split until the chords are within that distance of the true curve, from 0.01 mm up. Surfaces and solids follow the quality setting only. Rhino's `ToPolyline` tolerance was not strict enough (7–15 % over, 2026-11-28). A curve needing more than 100,000 points is drawn coarser and reported. Measured on a curve about 100 m across (`tests/e2e/g9_gui.py`): automatic 77 mm with 37 points; 10 mm: 9.6 mm, 103 points; 1 mm: 0.97 mm, 343 points; 0.1 mm: 0.097 mm, 888 points.
- Proxies are derived data: regenerate when payload or settings change. A proxy change alone is never a user edit.

## Limits (provisional, configurable)

| Limit | Default | When exceeded |
|---|---|---|
| Proxy faces per object | 50,000 | decimate proxy, then footprint or box; payload unaffected |
| Proxy points (point cloud) | 100,000 | decimate proxy |
| Payload size per object | 100 MB | skip and report |
| Total linked payload | warn at 1 GB | warn |

## Fidelity tests (R-15)
For each supported type: Rhino → store → new Rhino document. Compare object type, validity, bounding box, area/volume or length within document tolerance, topology counts (faces, edges, vertices, creases), and mesh vertex and face data. Also test: after QGIS commit, after reopening, after a QGIS attribute-only edit (payload bytes must not change), and far from the origin.

Fixtures to build: trimmed Brep with holes, closed solid, open polysurface, extrusion with caps and holes, quad/ngon/colored mesh, 1M-face mesh, SubD with creases, rational NURBS, polycurve with arcs, tilted arc, point cloud with colors, nested block, polygon with holes, multipolygon.
