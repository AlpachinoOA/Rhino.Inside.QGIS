# 01 Requirements

Priority: **M** must (v1.0), **S** should (v1.0 if feasible), **L** later. `Mx` is the delivering [milestone](07-MILESTONES.md).

## Hosting
| ID | P | Requirement | Mx |
|---|---|---|---|
| R-01 | M | Start Rhino 8 inside QGIS on user action, never at QGIS startup | M1 |
| R-02 | M | Show the full Rhino window, usable alongside QGIS | M2 |
| R-03 | M | Open and use Grasshopper | M2 |
| R-04 | M | A Rhino startup failure leaves QGIS usable and shows a diagnosable error | M1 |
| R-05 | M | Closing QGIS or Rhino never silently discards unsaved work | M2, M7 |

## Geometry
| ID | P | Requirement | Mx |
|---|---|---|---|
| R-10 | M | Link points, point clouds, lines, polylines, arcs, circles, NURBS and polycurves | M4, M5 |
| R-11 | M | Link surfaces, Breps (open, closed, trimmed) and extrusions | M5 |
| R-12 | M | Link meshes, including large meshes within the limits in [03](03-GEOMETRY.md) | M5 |
| R-13 | M | Link SubD, keeping creases and the editable SubD form | M5 |
| R-14 | S | Link block instances, hatches, text, text dots, leaders and dimensions | M5, M10 |
| R-15 | M | A Rhino → store → Rhino round trip preserves the native type and geometry | M5 |
| R-16 | M | Every object type is supported, or reported with a reason; none is dropped silently | M5 |
| R-17 | M | QGIS-created points, lines and polygons (multipart, holes, Z) become Rhino geometry | M4 |

## Attributes
| ID | P | Requirement | Mx |
|---|---|---|---|
| R-20 | M | Sync Rhino object user text (key-value) with QGIS fields, both directions | M4, M7 |
| R-21 | M | Provide an attribute list: every key, with type, source, target field, direction and usage | M6 |
| R-22 | M | Add, rename, delete and retype keys from either UI, with a preview of effects | M6 |
| R-23 | M | Never lose a key or value through naming, type or length conversion | M6 |
| R-24 | S | Expose layer, name, color, material and similar object properties as read-only or mapped fields | M6 |
| R-25 | S | Sync layer-level and document-level user text | M6 |
| R-26 | S | Export the attribute list to CSV | M6 |

## Live link
| ID | P | Requirement | Mx |
|---|---|---|---|
| R-30 | M | QGIS changes (add, geometry, attribute, delete) appear in Rhino automatically | M7 |
| R-31 | M | Rhino changes appear in QGIS automatically, in the edit buffer | M7 |
| R-32 | M | Selection syncs both ways | M7 |
| R-33 | M | No echo loops and no duplicates, including after undo, redo, rollback and copy-paste | M7 |
| R-34 | M | Detect conflicts and let the user resolve them | M7 |
| R-35 | M | Pause and resume the link; manual push and pull; one-way modes | M7 |
| R-36 | M | After save, close and reopen, reconcile without duplicating objects | M7 |
| R-37 | M | Correct placement: CRS, units, local origin | M4 |

## UI
| ID | P | Requirement | Mx |
|---|---|---|---|
| R-40 | M | QGIS dock: session, links, layer mapping, attributes, sync, conflicts, issues, settings | M3, M8 |
| R-41 | M | Rhino panel: status, object link info, attribute editing, push/pull, conflicts, issues | M3, M8 |
| R-42 | M | Both UIs show the same state from one controller | M3 |
| R-43 | S | The Rhino panel docks like native Rhino panels | M8 |

## Grasshopper
| ID | P | Requirement | Mx |
|---|---|---|---|
| R-50 | S | Components to read layers, features and attributes | M9 |
| R-51 | S | Components to preview and commit writes | M9 |
| R-52 | S | Create components track their features (update, replace, disabled) across saves | M9 |
| R-53 | S | Components to filter, create and delete features and to get, set and define attributes | M9 |
| R-54 | S | QGIS Grasshopper toolbar: preview, solver, recompute, bake, script folders | M9 |
| R-55 | — | Removed by the user on 2026-11-28: Grasshopper Player | — |

## Distribution
| ID | P | Requirement | Mx |
|---|---|---|---|
| R-70 | S | Setup `.exe` installs, upgrades and uninstalls all components ([10](10-INSTALLER.md)) | M11 |

## Quality
| ID | P | Requirement | Target |
|---|---|---|---|
| R-60 | M | Single edit latency (simple object) | under 1 s |
| R-61 | M | Initial sync of 10,000 simple features, with progress and cancel | under 60 s |
| R-62 | M | No batch work blocks the UI for long | slices of about 50 ms; report single operations that exceed it |
| R-63 | M | Logs with timestamps and object UUIDs; exportable diagnostics | |
| R-64 | M | Pure-Python core covered by automated tests | |
| R-65 | M | Install and uninstall without writing into Program Files | |

Targets are provisional. M4 and M5 measure them, then confirm or revise them here.

## Non-goals for v1.0
- macOS or Linux; Rhino 7; QGIS 4 / Qt6 (use `qgis.PyQt` to ease migration).
- Multi-user concurrent editing, cloud sync, server databases (PostGIS is later).
- Writing to Shapefile, WFS or other non-GeoPackage layers. They can be **imported one-way** or copied into the linked GeoPackage.
- Editing Brep, SubD or NURBS shape with QGIS tools.
- Vertical datum conversion.
- Syncing render materials, textures, lights or layouts.
