# 08 Verification and risks

Nothing below is proven. Record each result with date, versions and evidence.

## Assumptions to verify

| ID | Question | M | If false | Result |
|---|---|---|---|---|
| V-01 | CoreCLR 8 + pythonnet + RhinoCommon load inside QGIS Python 3.12; which versions work? | M1 | try other versions, else F-1 | 2026-11-28, **standalone QGIS Python only, not yet QGIS desktop**: works with Python 3.12, pythonnet 3.0.5, clr_loader 0.2.10, rhinoinside 0.8.2 resolver, .NET 8.0.31, Rhino 8.32.26160.13001, QGIS 3.40.15; line, Brep, SubD created. QGIS desktop (qgis-ltr-bin.exe): 1 run passed the same checks. Automated: 10/10 desktop cycles passed |
| V-02 | No DLL or runtime clash with QGIS libraries or other plugins | M1 | isolate, else F-1 | 2026-11-28, **standalone QGIS Python only, not yet QGIS desktop**: after loading, PROJ transform, GEOS buffer, GDAL SRS import and SSL setup worked (GDAL 3.12.1, OpenSSL 3.0.18). No network request or other plugins tested. QGIS desktop (qgis-ltr-bin.exe): 1 run passed the same checks. Automated: OSM HTTPS request and tile render passed after load in 2 of the cycles; no QGIS crash/hang events in Windows Application log. Temporary profile, so third-party plugins remain untested |
| V-03 | The QGIS main thread is STA, as Rhino is expected to need | M1 | find host initialization option, else F-1 | 2026-11-28, **standalone QGIS Python only, not yet QGIS desktop**: main thread already STA before .NET loaded (CoGetApartmentType=3); .NET reports STA. QGIS desktop (qgis-ltr-bin.exe): 1 run passed the same checks |
| V-04 | Clean process exit after RhinoCore | M1 | adjust disposal order | 2026-11-28, **standalone QGIS Python only, not yet QGIS desktop**: 10 of 10 consecutive runs exited 0 after explicit Dispose (7-8 s each); no python or Rhino process left. QGIS desktop: 1 clean close (user-confirmed). Automated: 10/10 exit code 0, core disposed on aboutToQuit, no leftover process |
| V-05 | Qt's loop is enough for Rhino windows; else `DoEvents`/`DoIdle` timer works | M2 | F-1 | 2026-11-28, QGIS desktop, automated: Qt's loop kept the window responsive but raised **0** RhinoApp.Idle events in 8 s. A 50 ms QTimer calling DoIdle() produced them (26 in one run), so the pump is **required**. DoEvents was not needed by the automated checks; confirm by hand. Hands-on: not tested (deferred to the final test). M3: idle CPU about 2.7% of one core with the 50 ms pump, 0.9% without (single sample, documents idle) |
| V-06 | Focus, shortcuts, modals and DPI are usable | M2 | document or work around | Partly: hands-on 2026-11-29 found Delete dead in viewports and wheel scrolling in the Rhino UI failing at times. Delete, Ctrl+A/C/V fixed in `host/rhino_keys.py`, checked with posted key messages (g27); Ctrl+X/Z/Y/S use the same path, not tested. Wheel: open. Dialogs and DPI: not tested |
| V-07 | Rhino window can hide and re-show; whether the core can restart in-process (assumed not) | M2 | require QGIS restart | 2026-11-28, QGIS desktop, automated: WM_CLOSE hid the Rhino window; the same window re-showed and the core still worked (document marked unmodified first). Closing with unsaved work, and restarting the core in-process, untested. M3: the core survives plugin reload and unload and is adopted by the new plugin instance |
| V-08 | Grasshopper, its Python components and a Python-built Eto form work with QGIS owning CPython | M2/M3 | limit components, or bring the C# plugin forward | 2026-11-28, QGIS desktop, automated: Grasshopper editor opened, a code-built definition solved 2+3=5 (94 libraries listed) and an Eto form showed. Grasshopper Python/ScriptEditor components untested. Hands-on: not tested (deferred to the final test) |
| V-09 | Serialization preserves every type, notably SubD, extrusion, instances; compatibility across Rhino service releases | M5 | use the other candidate or File3dm | 2026-11-28 (M5): ToJSON keeps all 20 tested types, including SubD creases and extrusions, and geometry user text. Compatibility across Rhino service releases untested |
| V-10 | QGIS curve types plus GeoPackage keep Z arcs well enough for exact round trip | M5 | keep arcs Class B | |
| V-11 | Rhino licence and terms allow this use; plugin licensing (GPL QGIS with RhinoCommon; plugin repository rules) | M1, M10 | **stop and ask the user**; may limit distribution | 2026-11-28 reviewed, **not resolved**. The project is GPL-3.0 (2026-11-29); GPL with RhinoCommon is still open: see [11](11-LICENSING.md#open-questions) |
| V-12 | GeoPackage and QGIS stay responsive with large BLOB fields (edit buffer, attribute table, memory) | M5 | move payloads to a side table or compressed sidecar, with transaction design | 2026-11-28: 500 solids plus a 200k-face mesh gave a 31 MB GeoPackage; commit 0.8 s; unchanged preview of 500 solids 0.5–0.7 s; first pull about 27 s. Larger data and attribute-table use untested |
| V-13 | Detect-and-restore of Class B geometry edits is reliable with QGIS undo | M5 | warn and block at commit | 2026-11-28: a moved solid proxy is detected, not sent, and restored on push. Interaction with QGIS undo untested |
| V-14 | Which meshing/serialization work is safe off the main thread | M5 | stay on main thread, slice | 2026-11-28: not attempted; all work stays on the main thread |
| V-15 | Best way to show surface proxy and 2D footprint together | M5 | one mode per layer | 2026-11-28: decided one proxy mode per link (surface or footprint); footprint area verified on a box |
| V-16 | Empty user strings, geometry user text edits and their events behave as designed | M6 | track in `rq_raw`; hash scan | 2026-11-28 (M4): Rhino did **not** keep an empty-string user text value; QGIS keeps it, and the per-side baseline stops it bouncing. Presence tracking in rq_raw is M6. Geometry user text untested. 2026-11-28 (M6): **object user-text keys are case-insensitive** (first spelling kept, later value wins); empty values are dropped; padded keys and values are kept; attribute changes via ModifyAttributes work on a fresh object reference |
| V-17 | GeoPackage field add, rename, delete behave safely with an open project | M6 | recreate layer with backup | 2026-11-28 (M6): add, rename, delete and type change (copy to a new column, then swap) worked on GeoPackage layers open in the project, through committed edit sessions on clean layers, after a SQLite-level backup. Interrupted operations untested |
| V-18 | How copy, split, join, boolean, explode and undo treat user text and object IDs | M7 | adjust identity rules | 2026-11-28 (M4): Rhino _Copy duplicates user text (including rq_uuid) for single objects and grouped multipart sets; copies are re-identified. Split, join, boolean, explode, undo untested. 2026-11-28 (M7): live sync stayed consistent, without duplicate identities, through _Explode (two lines), _Join (one), _BooleanUnion (one solid), _Undo and _Redo. Split untested |
| V-19 | Which QGIS writes bypass layer signals | M7 | rescan triggers | 2026-11-28 (M7): layer dataChanged is connected to a full comparison; writes that bypass the edit buffer were not tested |
| V-20 | A canonical geometry hash is stable across save, reload and round trip | M5 | per-type canonicalization | 2026-11-28 (M5): serialized bytes are unstable; the geometry-based hash was stable through serialize, document, meshing and a second round trip for all 20 types (text uses plain text), and changed when moved |
| V-21 | C# panel can call the Python controller safely through a .NET interface | M8 | JSON message bridge, or keep Eto form | 2026-11-28 (M8): the compiled panel, loaded by assembly in hosted Rhino, called the Python controller through a JSON delegate in AppDomain data, both directions of data, including disconnect and reconnect. Loading through Rhino's plug-in loader untested Then with user permission: Rhino's own plug-in loader loaded the .rhp; docked panel and RQ commands reached the controller; registration persisted to a second session |
| V-22 | Tested Rhino 8 service releases and QGIS LTR versions | M10 | state a narrow matrix | 2026-11-28 (M10): tested only QGIS 3.40.15 with Rhino 8.32.26160 on one Windows 11 machine; other versions warn at start. Single source: `core/versions.py`. 2026-11-30: plugins now built for .NET 7 against the RhinoCommon and Grasshopper 8.12 packages, installer minimum 8.12. Both compile, and by member name the Python code uses nothing added between 8.12 and 8.32. **Not run on any Rhino older than 8.32** |
| V-23 | A C# `.gha` loads in hosted Grasshopper and calls the controller; deferred writes and scheduled solutions work | M9 | reconsider D-10 | 2026-11-28 (M9): a net8.0 .gha loaded into hosted Grasshopper 8.32 for the session through the non-public LoadGHA, without entries in the user's Libraries folder; components called the Python controller; writes deferred with ScheduleSolution worked |
| V-24 | Player-style inputs can be driven from QGIS | M9 | defer Player | Closed 2026-11-28: the user removed Grasshopper Player from scope |
| V-25 | Per-user install locations work for QGIS profiles, `.rhp` and `.gha` loading in hosted Rhino | M11 | adjust paths or require admin | 2026-11-28: Rhino records the .rhp path it was loaded from, so the installer must put it in a stable folder, not a temporary one; per-user install locations still untested. 2026-11-28 (M10): plugin ZIP install, upgrade and uninstall in a temporary profile work with Rhino running; binaries are staged under the profile |

## Measurements
2026-11-28, `tests/e2e/g6_gui.py`, 10,000 objects × 50 keys on one Windows 11 machine. Each time is how long the shared interface thread is busy.

| Action | Seconds |
|---|---|
| Attribute Table component, 2 keys: first / unchanged / after 1 edit | 0.37 / 0.04 / 0.04 |
| table_read, all keys, first | 2.6 |
| Write one column into QGIS (10,000 cells) | 0.74 |
| Old Query Features, all keys, with geometry | 3.4 |
| First pull of the whole model into QGIS | 18 |
| Push one changed key on every object to Rhino | 16–18 (78 before the 2026-11-28 speed work) |
| Live link, field calculator rewriting every row: whole batch (25 steps, longest freeze 1.1 s) | 22 |

After the live-step changes (`tests/e2e/g7_gui.py`, 10,000 objects × 5 keys): one edit Rhino → QGIS froze the interface 0.2 s and was visible after 0.5–0.6 s; QGIS → Rhino 0.5–0.7 s and 0.9–1.1 s (both include the 0.3 s settle time). 2,000 changed objects: 4.3 s in 5 steps, longest 1.2 s. Manual pushes that change every object of a 50-key model still take tens of seconds.

**QGIS curve storage (2026-11-28, headless probe, QGIS 3.40.15):** arcs, circles, compound curves and curve polygons survive GeoPackage save and reload with exact vertices and exact lengths; vertex edits, translate, rotate and reprojection keep the curve type. Vector export to Shapefile, DXF and GeoJSON segmentizes.

## Risks

| ID | Risk | Likelihood / impact (estimate) | Mitigation |
|---|---|---|---|
| K-01 | In-process hosting does not work | unknown / very high | gates M1, M2; core independent of transport; F-1 |
| K-02 | Native crash loses work in both apps | medium / high | crash marker, reconciliation, save prompts |
| K-03 | Silent data loss | medium / very high | previews, baselines, mass-delete guard, backups, fidelity tests |
| K-04 | Echo loops or duplicates | high / high | state-based coalescing, hashes, soak tests |
| K-05 | Large data freezes the UI | high / medium | limits, slicing, proxy decimation, progress |
| K-06 | Users expect to edit Brep shape in QGIS | high / medium | clear class labels in UI |
| K-07 | 3D proxies mislead 2D GIS analysis | medium / medium | footprint mode, warnings |
| K-08 | Rhino, QGIS or pythonnet updates break the host | medium / high | pinned versions, preflight, compatibility matrix |
| K-09 | QGIS 4 / Qt6 migration | high / medium | `qgis.PyQt`, isolated Qt code; also recheck Python version |
| K-10 | Scope is large | high / medium | milestone gates; S and L items can slip |

## Open questions for the user
| ID | Question | Default if unanswered |
|---|---|---|
| Q-01 | Is Rhino-only shape editing for Brep, SubD, mesh and NURBS acceptable? | **Answered 2026-11-28: yes, accepted by user** |
| Q-02 | Is a GeoPackage as the linked store acceptable, with PostGIS later? | yes |
| Q-03 | Open source or private? Which licence? | decided 2026-11-29: free and open source, GPL-3.0 |
| Q-04 | Are Grasshopper components required for v1.0? | should (S) |
| Q-05 | Which CRS, units and typical data sizes will you use? | metres, test with 10,000 features and 1M-face mesh |
| Q-06 | New Rhino keys: ask first or auto-add? | ask |
| Q-07 | Will you buy a code-signing certificate for the installer? | decide at M11 |
| Q-08 | Rhino 9 is now available. Stay on Rhino 8 first, or target 9 too? Rhino 9 hosting is untested and its .NET runtime requirement unconfirmed | stay on 8 through M2, then spike 9 |
