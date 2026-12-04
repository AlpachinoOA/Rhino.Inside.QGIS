# 05 Sync

## As built (M7)
This section wins over the design below where they differ.
- **Reading only what changed:** during live steps Rhino keeps an index of linked objects that its events update, and QGIS reads a layer's identities again only after that layer's features came or went. A preview, push, pull or full comparison reads everything again. `tests/e2e/g17_gui.py` checks that both ways give the same result.
- **Compact links** (`core/compact.py`): three linked layers whose Rhino path is `*`; each feature stores its Rhino layer in `rq_layer`. `compact_paths` in the link settings lists the covered Rhino layers (or all of them with `all_layers`). After a sync the column and legend follow the Rhino side. Checked by `tests/e2e/g26_gui.py`.
- **Engine** (`app/live.py`): events are hints; a 100 ms timer syncs after 0.3 s of quiet when no Rhino command or QGIS edit command is open. Only the flagged objects are compared; events that cannot be named (layer table, document or field changes, unknown deletions) cause a full comparison.
- **Echo:** events raised during our own writes are ignored; per-side baselines stop anything else bouncing.
- **After a QGIS commit the identity map is rebuilt** (new features get new ids). Without this, M7 testing lost deletions.
- **Undo** in either app is mirrored like any other edit, including undo in QGIS. **Discarding** QGIS edits (rollback) pauses the link; nothing is pushed or reapplied by itself.
- **Mass delete:** live never confirms; it pauses. In a partial comparison the 10 % rule needs at least two deletions.
- **Conflicts** are recomputed from current state, not stored in `rq_conflicts`. Resolve with Use QGIS, Use Rhino (only the conflicting part changes) or Keep both.
- **Live speed:** during a live step only, each side reuses what it read of anything no event has reported as changed (Rhino user text per object; QGIS identities until features are added or removed). A manual preview, push or pull always reads everything again. A batch over 400 objects without deletions is synced in steps, so both interfaces respond between them; batches with deletions stay whole for the mass-delete guard. Only changed baselines are written.
- **Save As:** the link stores the `.3dm` path. When it changes, the live link pauses and `W_SAVED_AS` offers **Use this Rhino file for the link**.
- **Crash marker:** a link that was not closed raises `W_UNCLEAN` on the next open (table `rq_session`).
- **Auto-save** (per link, off by default): commits what a sync wrote into QGIS, never a layer that already had unsaved edits.
- **Direction per layer:** both, Rhino → QGIS, QGIS → Rhino, or not synced. A change against the direction waits; with the live link or a per-layer restriction it is listed as drift (`I_DRIFT`, up to 20 objects).
- **Not built:** start-editing setting (editing starts automatically).

## Links and layers
**Every layer** (setting `all_layers`, on for new links from the wizard and from Rhino when no layer was left out): objects on any Rhino layer are linked, and a QGIS layer named after the Rhino layer is created when first needed. Unlinking a layer switches the setting off. Tested in `tests/e2e/g15_gui.py`.

**Closing QGIS:** QGIS deletes layers before it unloads plugins, so the link never touches the signals of a deleted layer; before Rhino is shut down its documents are marked as saved (the exit guard has already asked), or Rhino waits and QGIS never exits. Tested in `tests/e2e/g14_gui.py`.

A **link** pairs one GeoPackage with one `.3dm`. Version 1.0 has one active link and one active Rhino document.

A QGIS layer has one geometry type, while a Rhino layer can hold anything. So one Rhino layer maps to up to three linked QGIS layers (**points**, **lines**, **surfaces**), grouped in the layer tree under the Rhino layer path. Layers are created only when needed. All use MultiZ geometry types for Rhino-origin data.

An existing QGIS layer can be linked in either of two ways:
- **Convert** (default for non-GeoPackage or 2D sources): copy into the linked GeoPackage, leaving the source untouched.
- **Adopt** (existing GeoPackage layers; their file becomes the link file): adds the `rq_` fields through the edit buffer after a backup (`.before-link.bak`). Required: 3D without measures, projected CRS equal to the link's, no unsaved edits, no filter, no existing `rq_` fields. The layer keeps its geometry type; a Rhino shape that does not fit it (several parts into a single-part layer, an arc into a straight-segment layer) is refused and reported.

**Changing the layers** (`mapping.py`; needs saved, matching layers): add an empty layer or a copy of a QGIS layer; point a linked Rhino layer at another path (objects and layer text move); unlink a Rhino layer with its QGIS layers (both sides keep their objects; Rhino tags are removed; its text rows are marked `unlinked:`).

**History:** the table `rq_history` records time, action and counts (never object data), at most 500 rows.

## Storage schema (in the GeoPackage)

### Per-feature system fields
| Field | Meaning |
|---|---|
| rq_uuid | identity (text) |
| rq_origin | `qgis` or `rhino` |
| rq_kind | Rhino type name |
| rq_class | A / B / C |
| rq_payload, rq_payload_fmt | native geometry ([03](03-GEOMETRY.md)) |
| rq_geom_hash | hash of authoritative geometry |
| rq_proxy_hash | hash of the proxy as generated, to detect QGIS geometry edits |
| rq_meta | JSON: part/ring structure, had_z, M values, proxy mode |
| rq_raw | JSON: original attribute text ([04](04-ATTRIBUTES.md)) |
| rq_solid, rq_text | optional type-specific fields |

QGIS-origin Class A features may have an empty payload until first built in Rhino. System fields are hidden in the attribute form by default.

### Tables (non-spatial)
| Table | Columns |
|---|---|
| rq_link | schema_version, settings JSON (link_id, crs, origin, unit_scale, rhino_units, tolerance). Storing the Rhino document path is M7 |
| rq_layers | table_name, family, rhino_path (direction and proxy mode come later) |
| rq_baseline | uuid, data JSON: per side geometry hash and per-key attribute hashes, Rhino object ids, QGIS feature id |
| rq_schema | attr_id, data JSON; see [04](04-ATTRIBUTES.md). Added in schema version 2; version 1 links are backed up and upgraded on open |
| rq_kv | scope, owner, key, value |
| rq_conflicts | id, uuid, type, qgis_snapshot, rhino_snapshot, detected_at, resolution |
| rq_blockdef | see [03](03-GEOMETRY.md#blocks-s) |

QGIS feature IDs are looked up from `rq_uuid` and cached, never stored as identity. In Rhino, objects carry user text `rq_uuid`, `rq_link`, and for multipart `rq_part`, `rq_ring`. The `.3dm` stores the `link_id` in document user text.

Schema migrations are versioned, forward-only, and back up the file first. A newer schema version opens read-only.

## Coordinates
- Require a **projected** link CRS. Geographic CRS is refused.
- `rhino = (map - origin) × scale` and `map = rhino / scale + origin`, in double precision. X and Y use `unit_scale` (Rhino units per map unit); Z uses `z_unit_scale` (Rhino units per height unit).
- Layers in other CRS are transformed once, at Convert, with `QgsCoordinateTransform` and the project transform context. A change of datum raises `W_TRANSFORM` with the operation's stated accuracy.
- Origin defaults to a rounded center of the chosen extent. Changing CRS or units afterwards is **Set** or **Change** (below).
- An edit is any move of **1 µm** or more (`CHANGE_TOLERANCE_METRES`), in plan or height. Rhino's modelling tolerance does not affect change detection.
- An object more than 20 km from the origin raises `W_FAR_FROM_ORIGIN` (usually drawn with map coordinates).
- The user changing Rhino units pauses the link. Moving the whole model is a real edit of every object.
- Later: Rhino EarthAnchorPoint mode.

### Heights
- A link may have a **vertical CRS**; the GeoPackage layers then use the compound CRS. Without one, the user states the height unit (metres, feet, US survey feet); the default is the horizontal unit.
- Converted layers: with a vertical CRS on both sides PROJ converts datum and unit (a warning says when only the unit changed, as happens if a grid is missing). Otherwise heights are converted by unit only, with a warning when their meaning is unknown.

**Height systems (built 2026-12-04).**
- *Choosing:* the window that makes or changes a link lists common vertical systems with their EPSG numbers (`core/heights.py`: NAVD88 in metres and US survey feet, NGVD29, ODN, EVRF2007, DHHN2016, Baltic 1977, Oostende, EGM96, EGM2008, mean sea level). Only those that the QGIS in use knows as vertical systems are listed. Any other vertical system can still be picked with QGIS's own chooser.
- *Saying what Z means:* a line under the choice ("Heights are NAVD88 height (metres)." or "...measured in feet; which level they start from is not recorded.").
- *Checking a conversion:* changing the coordinate system between two different height systems asks QGIS (`QgsDatumTransform.operations`) and, when the best conversion needs a grid file that is not installed, says so before anything is applied (`qgis_adapter/crs.transformation_note`).
- *Tested:* `tests/e2e/g33_gui.py` puts heights on the map through four settings (feet, US survey feet, NAVD88 metres, NAVD88 US survey feet) and compares every Z with an exact calculation (error under 0.1 nm); it also checks that each suggested system exists in the QGIS in use.
- *Not built:* choosing the vertical system from Rhino's own window; a conversion of heights between systems when a link is created from layers that already carry a different vertical system is reported, not corrected.

### Anchor
- `rhino = turn(map - origin, -rotation) × scale`: `origin` is the map position of Rhino's 0,0,0 and `rotation` turns the model counter-clockwise on the map.
- The user gives any model point and its map position, plus a rotation, or a second point pair (the rotation is computed and the length mismatch reported; nothing is scaled). Points can be picked in Rhino or on the map, or read from Rhino's EarthAnchorPoint (true north includes grid convergence).
- With linked objects the user chooses to keep the **model** (the project moves on the map) or the **map** (objects move in Rhino). Both are rigid moves, exact for every shape. Requires linked objects in sync; the link file is backed up. Unlinked objects are not moved.

### Set and Change
- **Set** relabels: map numbers stay; the Rhino model is rescaled only if units differ.
- **Change** reprojects. QGIS-editable shapes are converted vertex by vertex. Rhino-owned shapes cannot be reprojected point by point without damaging them: they are moved by a fitted plan rotation, scale and shift, and the largest placement error is shown before applying. It grows with the size of the area.
- Both need matching sides and saved layers, and back up the link file first.

### What the numbers mean
- Rhino distances are **projected grid distances**, not ground distances (they differ by the projection's scale factor).
- Measured accuracy (`tests/e2e/g3_gui.py`, 2026-11-28: five unit and CRS combinations, results read back with OGR): QGIS-editable shapes, points, mesh vertices and stored native shapes within 3 nm; QGIS → Rhino within 1 nm; no drift after repeated edits; 10 µm edits detected. Display shapes of solids: corners within 0.3 µm for a 10 m solid (meshing is single precision, so this grows with object size, about 0.03 mm at 1 km). Curved display shapes are approximations by chords; their vertices lie on the curve.
- This is numerical accuracy of the transfer. It says nothing about the accuracy of the survey data or of a datum transformation.

## Identity
- A UUID is created once, by the side that creates the object.
- **Duplicates** (Rhino copy/paste, Array, Mirror copy; QGIS duplicate or paste) carry the same `rq_uuid`. Rule: the object matching the baseline native ID (Rhino) or the original feature ID (QGIS) keeps it; the others get new UUIDs and become adds. If neither can be determined, raise a conflict. Valid multipart sets are exempt.
- **Replace** (Rhino transform or edit): same object, modify.
- **Split, join, boolean, explode:** whichever result retains the UUID continues; others are new; consumed inputs are deletes. Verify what each command does to attributes (V-18).
- QGIS split can copy `rq_uuid` and `rq_payload` to the new feature: apply the duplicate rule.
- QGIS new features get an empty `rq_uuid`; assign on processing. Handle temporary negative feature IDs and remap on `committedFeaturesAdded`.
- Objects imported from another link (different `rq_link`) are treated as new.

## Events
Adapters only enqueue. Verify exact signatures in M7.

**QGIS:** `featureAdded`, `featuresDeleted`, `geometryChanged`, `attributeValueChanged`, `selectionChanged`, `beforeCommitChanges`, `committedFeaturesAdded`, `afterCommitChanges`, `afterRollBack`, `editingStarted/Stopped`; undo stack index changes; `updatedFields`; project `layersWillBeRemoved`, `crsChanged`, `readProject`, `writeProject`. Provider-level writes (processing tools, external programs) may bypass these: rescan on `dataChanged` and by manual refresh (V-19).

**Rhino:** `AddRhinoObject`, `DeleteRhinoObject`, `ReplaceRhinoObject`, `UndeleteRhinoObject`, `ModifyObjectAttributes`, selection events, `BeginCommand`, `EndCommand`, `LayerTableEvent` (full comparison only for a rename, move, deletion or layer-text change, not for the current layer, visibility, lock, colour or a new empty layer), `UserStringChanged`, `DocumentPropertiesChanged`, `BeginSaveDocument`/`EndSaveDocument`, `CloseDocument`, `BeginOpenDocument`/`EndOpenDocument`, `Idle`.

## Pipeline

```
event → queue → coalesce → settle → read current state → compare hashes
      → plan operations → (preview if required) → apply with echo guard
      → update baseline → publish status
```

1. **Coalesce** per UUID. Events are only hints that an object is dirty; the **current state** decides the operation. This handles replace (delete + add), undo and redo.
2. **Settle:** wait 300 ms quiet (setting), and until no Rhino command is running and no QGIS edit command is open. Grasshopper solutions and dragging must not flood the queue.
3. **Compare** with the baseline. Unchanged hashes mean drop. This is the main echo defense.
4. **Echo guard:** a transaction ID is active while applying; events raised for the objects it writes are tagged. Hash comparison after apply updates the baseline from what the target **actually holds**, so float or serialization differences do not bounce.
5. **Apply** in batches inside one Rhino undo record and one QGIS edit command per layer.
6. A failed object keeps its old baseline and gets an Issue. Retries are bounded.
7. **Verify writes:** if an update reports success but the target still holds its old, different value, treat it as failed. (M4 found Rhino silently ignoring an attribute change made through a stale object reference.)

### Hashing
Hash canonical forms, not raw serialization that may differ between saves (V-20). Geometry: quantized to tolerance-aware canonical data; A types hash coordinates and structure. Polygon ring start vertex, direction and hole order are ignored. Attributes: sorted (attr_id, canonical value). Selection, proxy settings and timestamps are excluded.

### Selection
Separate fast path, no baseline: map selected UUIDs, apply with a guard flag, debounce 100 ms. Toggle on/off; optional zoom to selection.

## Applying to QGIS
- If the layer is not editable, start editing (setting), otherwise queue and show "waiting".
- Never auto-commit unless the user enables **auto-commit** per link.
- The baseline is **provisional** until commit. On commit, make it permanent. On rollback or QGIS undo, recompare: the Rhino side is now ahead, so show pending changes and let the user re-apply or revert Rhino. Do not silently push the rollback into Rhino, and do not silently reapply.
- Baseline and conflict tables are written only after a successful layer commit. If the process dies between them, reconciliation by hashes recovers.
- QGIS changes mirror to Rhino from the **edit buffer** (live) by default; setting: only on commit.
- Read-only or locked GeoPackage: pause the link.

## Applying to Rhino
- Use `doc.Objects` replace and modify-attributes operations so the Rhino object ID is kept where possible.
- Locked or hidden objects and layers: unlock temporarily only with the link setting enabled, else Issue.
- Create missing layers from the path; never delete user layers.
- A Rhino save writes the `.3dm` only. Prompt the user when the store is committed but the `.3dm` is unsaved, and the reverse.

## Modes and direction
Link state: `Live`, `Paused` (keep collecting dirty UUIDs), `Manual`, `Error`. Direction per link and per layer: both, QGIS → Rhino, Rhino → QGIS. A change on a non-authoritative side shows as **drift** with "revert" or "accept once".

## Reconciliation (open, resume, recover)
For each UUID in the union of QGIS, Rhino and baseline:

| QGIS vs baseline | Rhino vs baseline | Action |
|---|---|---|
| same | same | none |
| changed | same | QGIS → Rhino |
| same | changed | Rhino → QGIS |
| changed | changed, equal results | update baseline |
| changed | changed, different | conflict |
| deleted | same | delete in Rhino |
| same | deleted | delete in QGIS |
| deleted | changed (or reverse) | conflict |
| deleted | deleted | drop baseline |
| new (no baseline) | absent | create in Rhino |
| absent | new | create in QGIS |
| present | present, no baseline | equal: adopt; else conflict |

Geometry and attributes are compared separately, and attributes **per key**: changes to different parts merge; only the same key or both geometries conflict.

Safety: if the plan deletes more than 10 objects or 10% of the link, or a whole side is empty or the wrong document is open, **require confirmation**. First sync and every reconciliation show a preview.

## Conflicts
Types: geometry/geometry, attribute/attribute, delete/modify, duplicate identity, Class B geometry edited in QGIS, schema, type or constraint failure, multipart ambiguity.

Resolutions: use QGIS, use Rhino, merge per key, keep both (second gets a new UUID), skip. Bulk apply is allowed. The conflicted object stops syncing; others continue. Both snapshots are kept until resolved.

## Layer and structure changes
| Event | Behavior |
|---|---|
| QGIS layer removed from project | unlink in the session; delete nothing |
| Rhino layer renamed or moved | update mapping by layer ID |
| Rhino layer deleted | objects are deletes, with mass-delete confirmation |
| Object moved to another Rhino layer | feature moves between QGIS layers, same UUID, merged schema rules |
| Object type changes family (curve → surface) | delete and add across layers, same UUID, attributes carried |
| Another `.3dm` opened or Save As | pause; ask whether to re-point the link |
| QGIS project closed | flush or discard queue with prompt, stop link |

The QGIS project stores only the link file path and UI state; the link itself lives in the GeoPackage.

## Unlink
Options: keep both sides as they are (default), optionally strip `rq_` data from either side. Unlinking never deletes geometry.
