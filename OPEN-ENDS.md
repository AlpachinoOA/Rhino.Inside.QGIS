# Open ends

Everything not finished, not tested or not decided, gathered from all the documents and from the last work sessions (2026-12-04). Finished work is not listed. If an item here is done, delete it.

## Before a public release
1. **GPL and RhinoCommon.** The plugin runs in one process with GPL QGIS and loads RhinoCommon, which is not GPL-compatible. This needs legal advice before releases are published ([licensing](docs/11-LICENSING.md#open-questions)).
2. **Bundled binaries are not audited.** Licenses of code compiled into the bundled files (pythonnet, clr_loader, SharpProj and the PROJ and SQLite code inside it) are checked only by their package metadata ([notices](THIRD_PARTY_NOTICES.md)).
3. **Little hands-on use.** Tested by automation on one development PC, plus one more PC that reported installer problems (fixed, not confirmed there). Not run at all: Rhino 8.12 to 8.31, any QGIS other than 3.40.15, a second clean PC.
4. **The setup program is not code-signed**, so Windows may warn. A hand-clicked pass through the wizard was not done.
5. **The update check finds nothing while the repository's releases are private.** A public release page is needed for it to work.
6. **No 4-hour session has been run.** The long stress run predates the 2026-11-28 changes.
7. **One QGIS crash seen during hands-on use has no known cause.**

## Known faults and limits
- Mouse-wheel scrolling in Rhino panels sometimes fails (cause unknown).
- In Rhino viewports only Delete and Ctrl+A, C, X, V, Z, Y, S are supplied by the plugin; other shortcuts, your own included, may not work.
- Rhino on **.NET Framework** skips the Rhino plugin, the Grasshopper components and the map-file commands (they are built for .NET 7 and newer). The link started from QGIS is not affected.
- QGIS older than 3.40, and QGIS 4, are not supported (the bundled files are for Python 3.12 and Qt 5).
- The very first QGIS start after a fresh install: once, in a test, QGIS stopped at a save-project prompt when closing. Not explained.
- Curved faces (a cylinder's side) reach QGIS as small flat pieces. Flat faces with round edges are true arcs.
- Positions are exact to about one nanometre; a change smaller than 0.001 mm is not treated as an edit.
- Importing is slowest on very large models: most of the time is change detection (hashing) in Python. A C# version that gives byte-identical hashes would remove about a quarter of the import time; not done.
- Rhino runs on QGIS's thread, so long operations pause both.
- Without compact mode, a model with hundreds of Rhino layers is slow to link.

## Map files without QGIS (`RQImportGis`, `RQExportGis`)
- Rhino on its own can start QGIS (**Open QGIS**) but cannot be linked live to it: the live link needs Rhino opened from QGIS.
- DWG and DXF: tested with an ASCII DXF only (import in map coordinates, export written as map coordinates). A binary DWG, Rhino's own DXF/DWG options window, and a file in another coordinate system (reprojected by a fitted rotation, scale and shift: exact for points only, the largest error is shown) are not tested.
- Reprojecting layers or CAD files does not carry Rhino's Earth Anchor Point or vertical datums; heights follow the origin height and the unit.
- Commands use the command line (prompts) and a file picker; there is no dialog window and no panel buttons yet.
- No Grasshopper components for reading and writing map files without QGIS.
- A GeoPackage is written one layer per file (one file per kind of shape). GeometryCollection in GeoJSON is not supported. Shapefile text values longer than 254 bytes are cut (reported).
- Solids are written as their footprint (their flat faces at the bottom); meshes, SubDs and blocks are not written (reported).
- Heights move only by the origin height and the unit; vertical datums are not converted without QGIS.
- Not tested: Rhino older than 8.32 for these commands, non-ASCII file paths, shapefiles with M values or MultiPatch, files over a few hundred thousand shapes.

## Not built (from the design documents)
- Pending-change list, viewport overlay, translations; the fallback Eto window lacks the newer controls ([UI](docs/06-UI.md)).
- Start-editing setting ([sync](docs/05-SYNC.md)).
- Feature Geometry as its own Grasshopper component, and separate attribute and selection filter components ([Grasshopper](docs/09-GRASSHOPPER.md)).
- Choosing the vertical system from Rhino's own window ([sync](docs/05-SYNC.md#heights)).
- Moving objects between Rhino layers from QGIS (R-24); logs with an object UUID on most lines (R-63); the compiled Rhino panel's add and change-type buttons are untested (R-22).
- "Fork as new" for an edited display shape; the centroid display shape; moving a feature between layers when its kind of shape changes (refused and reported).
- Semantic-style typed attribute sets (keys with types, defaults, lists and units, playing with Semantic's data): planned for later, needs a look at how Semantic stores its data.

## Never tested (from the build log)
- Geometry: mesh or cloud vertex colours and texture coordinates, nested blocks, a 1M-face mesh (200k tested), point clouds over the 100k display limit, lights and clipping planes.
- Sync: split, locked objects, objects on removed layers during live sync, Grasshopper-driven changes while live, a long-running or interactive Rhino command, writes that bypass the QGIS edit buffer, interaction with QGIS undo.
- Closing the Rhino window with unsaved work (R-05); work on the main thread has no 50 ms slices (R-62: staged progress instead, measured pauses are in the [user guide](docs/USER-GUIDE.md#known-limits)).
- Whether meshing or serialisation can safely run off the main thread (not attempted, V-14).
- A GeoPackage's Z arcs round trip exactly (V-10 has no recorded result).
