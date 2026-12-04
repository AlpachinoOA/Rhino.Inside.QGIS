# 09 Grasshopper

Delivered in M9. Basic Grasshopper use (open and solve) is proven earlier, in M2.

## As built (M9)
This section wins over the design below where they differ.
- **Library** `dotnet/RhinoQgis.GH` (`.gha`), ribbon tab **QGIS**. It is loaded for the current session when Grasshopper is opened **from QGIS**, by calling Grasshopper's non-public `LoadGHA`; nothing is put in the user's Grasshopper folders. A Rhino update could break this, and Grasshopper opened by typing `_Grasshopper` before that has no QGIS components. The [installer](10-INSTALLER.md) should install the file properly.
- **Components:** Link Info; Query Layers; Query Features (layer, QGIS expression, selected only, limit; "Update on change"); Feature Identity; Get Attributes; Attribute List; Map to Model; Model to Map; Add Features (tracked; creates and updates); Delete Features; Set Attribute (also reads); Define Attribute; Commit; Select in QGIS.
- **Added 2026-11-29:** **Live Table** (Attribute Table with an editing window: double-click; cells are written to the QGIS edit buffer, and the window follows changes; `tests/e2e/g20_gui.py`), **Raster to Rhino**, **Geometry to Raster**, **Import Shapefile**, and **QGIS Samples** (no inputs or outputs; its right-click menu places explained examples by chapter, built from the installed components so they cannot go out of date). Every component has its own icon, coloured by ribbon group.
- **Added 2026-11-29 (second set):** group **Style**: Layer Style, Colour by Value, Colour From Key, Layer Labels, Layer 3D Style (`qgis_adapter/styling.py`; no data is changed; the look is stored in the link file). Live Table: sorting, statistics, bulk set, new column, field calculator (QGIS expression engine), select/zoom, copy. **Shapefile** outputs geometry, keys, values and problems before any import. **Commit** is now named **Save QGIS Edits**, and writing components offer *Save after writing*. Checked by `tests/e2e/g20_gui.py` and `g22_gui.py`; the dialogs themselves have not been checked by hand.
- **QGIS Reference** (2026-11-29): references chosen features, from the QGIS or Rhino selection, and stores their IDs in the definition. It replaces the missing referencing left by the M9 simplification below; there are still no custom parameter types.
- **Simpler than designed:** layers are text names and features are ID text (no custom parameter types); one geometry per feature when writing; one expression input replaces the filter components.
- **Write rules:** preview unless `Apply`; writes run after the solution; **inputs that were already applied are not applied again**, so reopening a definition or a manual QGIS edit is never silently overwritten (the component shows the difference; menu **Apply again**). Define Attribute saves the new field at once and needs a layer without unsaved edits. Commit and Select act only on a false-to-true change.
- **Tracking** is stored in the component: link, layer, slot (list position or `Track` key) to feature ID. State from another link, layer or a pasted copy is discarded. More than 10 deletions need "Allow one large deletion".
- **Change reaction:** per Query Features component, off by default, polling a per-layer change counter each second. A component causing 5 automatic writes within 20 s is stopped.
- **QGIS menu "Grasshopper tools":** open, recompute, solver on/off, preview off/wireframe/shaded, script folder with sub-menus (nothing runs until chosen).
- **Examples** in `examples/`: extrude footprints by height; spheres from points; write volumes back. They open with `Apply` off and assume the layer names `buildings`, `rhino_points`, `rhino_polygons`.
- **Added later (G11):** Add Layer (empty layer; add keys with Define Attribute), Active Extent, Layer Style Info (symbol colour), Filter Features (rectangle and kind), Convert Coordinates (map coordinates, `EPSG:a+EPSG:b` for a vertical pair), Raster Sample and DEM to Mesh (nearest cell; *Metres per value* says what the raster's numbers are; up to 250,000 points; no-data left open), Preview Changes, and the attribute tables below.
- **Bake** is in the QGIS menu: geometry of the selected Grasshopper components and parameters, previewed, then added to a linked layer's edit buffer as new, untracked features.
- **Tracked features** (Add Features menu): highlight, release, delete. A manual edit to a tracked feature is kept until **Apply again**; there is no separate pin.
- **Standalone Rhino (0.3.x):** components that need QGIS are hidden (`QgisComponent.Exposure`) when no link exists, so only Project CRS, Set Project CRS, Map to Model, Model to Map, Convert Coordinates (PROJ), Import Map File and Export Map File show. The last two call `GhEntry` in the Rhino plug-in by reflection. Test: `g30_gui.py`.
- **Not built:** Feature Geometry as its own component, separate attribute and selection filter components (Query Features covers them).

## What we take from Rhino.Inside.Revit

Based on its v1.0 [Grasshopper guide](https://www.rhino3d.com/inside/revit/1.0/guides/rir-grasshopper), [interface](https://www.rhino3d.com/inside/revit/1.0/reference/rir-interface) and [component](https://www.rhino3d.com/inside/revit/1.0/reference/gh-components) references (the last only partly read). It is inspiration for behavior; no code is reused.

| Revit pattern | Here |
|---|---|
| Add components track what they create, with modes Disabled, Replace, Update (default) | Same, for QGIS features |
| Tracked outputs can be highlighted, unpinned, released, deleted | Same |
| Components grouped by Query, Analyze, Modify, Create, with consistent icon coding | Same |
| Pass-through components (object in, optional property inputs, current values out) | Feature Identity, Feature Geometry, Layer Style Info |
| Chaining pass-throughs fixes operation order | Same |
| One transaction over many items | One batch per component per solution |
| Host ribbon: Grasshopper, preview off/wire/shaded, solver on/off, recompute, bake; script folders become buttons | QGIS Grasshopper toolbar |
| Start Rhino automatically is a setting | Same, off by default |

Its behavior on host document changes and its undo grouping were **not confirmed** in the pages read; our rules for both are our own.

## Implementation (D-10)
- C# `.gha` (`RhinoQgis.GH`).
- Components reach QGIS only through the JSON bridge the `.rhp` uses ([06](06-UI.md#as-built-m8)), extended with feature queries and writes. They never open the GeoPackage themselves, so edit-buffer and sync rules always apply.
- Without a connected controller (plain Rhino), components show "QGIS not connected" and do nothing.
- Custom parameter types: `RQ Layer`, `RQ Feature` (uuid, layer, geometry, attributes), `RQ Field`, `RQ CRS`. They serialize identity references, not live host objects.

## Components (ribbon tab "QGIS")

| Panel | Component | Kind | Function |
|---|---|---|---|
| Document | Link Info | Query | CRS, origin, units, tolerance, link state |
| Document | Active Extent | Query | QGIS map canvas extent as a rectangle |
| Layers | Query Layers | Query | linked and unlinked project layers |
| Layers | Add Layer | Create | linked layer from name, family, fields |
| Layers | Layer Style Info | Analyze | symbol colors per feature where resolvable (L) |
| Filter | Filter by Expression, Extent, Selection, Attribute, Geometry Type | Query | composable filters |
| Features | Query Features | Query | layer + filter + limit (default 1,000; reports truncation) |
| Features | Feature Geometry | Pass-through | native geometry for linked; converted for unlinked ([03](03-GEOMETRY.md)); optional new geometry |
| Features | Feature Identity | Analyze | uuid, layer, class, origin, sync state |
| Features | Add Feature | Create | geometry + attributes; tracked |
| Features | Delete Features | Modify | explicit trigger |
| Features | Select / Zoom | Modify | QGIS selection and canvas; no data change |
| Attributes | Get Attributes | Query | all keys and typed values |
| Attributes | Get Attribute / Set Attribute | Pass-through | one key; typed |
| Attributes | Attribute List | Query | the [registry](04-ATTRIBUTES.md#attribute-list-the-schema-registry) |
| Attributes | Define Attribute | Create | key, type, default |
| Coordinates | Map to Model, Model to Map | Analyze | uses link origin and units |
| Coordinates | Transform CRS | Analyze | via QGIS transform context |
| Terrain | Raster Sample, DEM to Mesh | Query | (L) |
| Sync | Preview Changes | Analyze | planned creates, updates, deletes |
| Sync | Commit | Modify | commit layer edits; button input, rising edge only |

Data trees: layer queries output one branch per layer; multipart features one sub-branch per feature. Attribute outputs match geometry branches.

## Writing rules
1. Query and Analyze have no side effects.
2. Every writing component has an `Apply` input, default **false**. While false it previews only.
3. Writes are not made during a solution. Components register planned operations; the controller applies them as one batch after the solution ends, through the normal [sync pipeline](05-SYNC.md#pipeline), into the edit buffer. Outputs update by one scheduled follow-up solution.
4. Unchanged inputs and unchanged target means no write.
5. **No automatic commit.** Only Commit, a user action, or the link's auto-commit setting commits.
6. A feature written to a linked layer appears in the Rhino document through sync. Grasshopper preview of that component is therefore off by default, to avoid visual duplicates. No separate bake is needed.
7. Per-item failures show on the component and in Issues.

## Tracking
- Only Create components track.
- The definition stores, per component: component instance ID, link ID, and a map from slot key to `rq_uuid`. Slot key is the data-tree path and item index, or an optional `Key` input for stability when lists reorder.
- **Update** (default): same slot updates the same feature; replace only if the geometry family changes, keeping the UUID. **Replace:** delete and create with a new UUID. **Disabled:** always create; warn about duplicates.
- Removed slots delete their tracked features, under the mass-delete guard.
- Copying a component or definition must not take over the original's features: a new instance ID starts empty. A definition used with another link starts empty.
- Context actions: highlight, release (keep feature, stop tracking), delete, unpin.
- **Pinned** tracked features changed manually in either app are drift: warn on next solve and let the user overwrite or release. Pinned is tracking metadata and does not lock the feature.

## Reacting to changes
- Option per Query component: "Update on change" (default off).
- After a sync batch, only components querying changed layers expire, once, debounced.
- Changes produced by a definition's own batch do not re-expire it. A detected cycle (same definition writes, then reads, then writes differently three times in a row) stops the solver for it and reports.
- Solver disabled: collect dirtiness; recompute on request.
- Manual `Recompute` in both UIs.

## Attribute tables
For long attribute lists and the back-and-forth between Field Calculator, Grasshopper and Rhino.

| Component | In | Out |
|---|---|---|
| Attribute Table | layer, keys (empty: all), filter, selected only, limit | feature IDs, keys, values as one branch per key, IDs changed since the last solution |
| Write Attribute Table | layer, feature IDs, keys, values as one branch per key (or one value for all), apply | number of differing cells |

- Only chosen keys cross; no geometry. After the first read an unchanged layer sends nothing, and value edits send only their rows. Added or removed features or fields, a filter or "selected only" cause a full read. Works with or without the live link.
- Writing touches only differing cells, as one undo step in the QGIS edit buffer; the sync carries them to Rhino. Empty removes the value. Computed Rhino properties are refused. The tracked-write rules above apply, including the loop guard.
- **Field Calculator → Rhino:** updates to existing fields go with the next push, or at once with the live link. A *new* field waits for approval; QGIS offers **Send to Rhino** in its message bar.
- Timings are in 08.

## QGIS toolbar
Open Grasshopper · Grasshopper window only · Preview off/wire/shaded · Solver on/off · Recompute · Bake selected to a chosen QGIS layer (with preview) · Script folders.

- **Script folders:** definitions in a configured folder appear as QGIS menu entries; subfolders as submenus.
- QGIS Processing algorithm wrapping a definition: later (L).
- Definitions can run code. Never run one automatically on project open; script folders are opt-in.
- Grasshopper Player is not supported (removed by the user on 2026-11-28).

## Examples to ship
1. Building footprints + height attribute → extrusions written to a 3D surface layer.
2. Points with attributes → parametric SubD or Brep objects, tracked.
3. Rhino-modelled massing → area and volume written back as attributes.
