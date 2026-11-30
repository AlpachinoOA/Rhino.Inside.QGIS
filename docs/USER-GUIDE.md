# Rhino.Inside QGIS: user guide

Version 0.2.1, a test release: its full automated test run is not finished, and it has had limited hands-on use.

## What you need
- Windows 11, 64-bit
- QGIS 3.40 LTR
- Rhino 8.12 or newer with your own license, and the .NET 8 Desktop Runtime (also with Rhino releases that use .NET 7 by themselves)

Tested with QGIS 3.40.15 and Rhino 8.32. Other versions start with a warning; Rhino 8.12 to 8.31 have not been run at all.

## Install, upgrade, remove
Close QGIS and Rhino, then run `RhinoInsideQGIS-Setup-<version>.exe`. No administrator rights are needed. This test build is not code-signed, so Windows may warn you.

The wizard installs, as you choose:
- the **QGIS plugin** into your QGIS profiles, and switches it on;
- the **Rhino plug-in** (panel and `RQ` commands) and the **Grasshopper components**, as the Rhino package `rhino-inside-qgis`;
- this guide and the examples, with **Start menu** shortcuts.

**Upgrade:** run the newer setup. **Remove:** *Settings → Apps → Installed apps → Rhino.Inside.QGIS*, or *Uninstall* in the Start menu. It removes what setup installed. Your GeoPackages, `.3dm` files and Grasshopper definitions stay, as do the plugin's log files in your QGIS profile.

**Rhino says "Error loading - RhinoQgis.Rhino":** two copies of the plug-in are registered. Close QGIS and Rhino, run setup, press **Remove old installations**, then install.

You can instead install only the QGIS plugin from the ZIP (*Plugins → Install from ZIP*); it then loads its Rhino and Grasshopper parts itself.

## Start
1. Open the **Rhino.Inside** panel and press **Start Rhino**. QGIS pauses for a few seconds.
2. If a check shows **Problem**, follow its text. You can choose Rhino's *System* folder there.

Rhino can start once per QGIS session. If it fails after loading began, restart QGIS.

## Quick start: New link from Rhino
In Rhino started from QGIS, run `RQPanel` and press **New link from this model…** on the **Sync** tab. Everything is filled in; check it and press **Create link**.
- **Your own Rhino layers** are linked where they are. Nothing has to be moved. If you keep every layer ticked, **everything you draw later syncs too**, on any layer; unticking a layer turns that off.
- **Coordinate system box:** type a number or name (`326`, `TUREF TM30`) and click a suggestion to see its units and area. A dot marks systems made for the area on your QGIS map.
- For an existing link: QGIS **Layers** tab → **Sync everything drawn in Rhino, on any layer**.
- **Coordinate system:** your QGIS project's, if it is projected; otherwise a suggested UTM zone to check.
- **Rhino's 0,0,0:** the middle of the QGIS map, or 0,0 if your model is already in map coordinates. Place it exactly later on the **Place** tab.
- The link file is saved next to your `.3dm` (save the model first, or choose a file).

## Make a link in QGIS
A link connects one new GeoPackage with the open Rhino document.
1. **Link → New link…** opens a short step-by-step guide.
2. Choose a file name, a **projected** coordinate system and an origin (*Suggest origin* helps). Rhino uses the units of its open document.
3. Tick the layers to include. They are **copied**; your originals are not changed.
4. Tick *Points*, *Lines*, *Polygons* if you want to draw in Rhino: draw on the layers `QGIS::rhino_points`, `QGIS::rhino_lines`, `QGIS::rhino_polygons`.
5. Display: *3D faces* or *2D footprint*, and a quality. **Draft** gives much smaller files for many solids.
6. Heights: pick a vertical coordinate system, or state the unit your heights are in. Rhino's 0,0 is the link origin: never draw with map coordinates.

## Coordinates and accuracy
- Positions and heights transfer to within a few billionths of a metre; an edit of 0.001 mm or more is detected. Display copies of solids can differ from the true shape by up to about 0.001 mm for room-sized objects; the stored shape is exact.
- Rhino lengths are map-grid lengths, not ground lengths.
- Converting a layer between different datums is only as accurate as the operation QGIS uses; the warning states it.
- **Coordinate system…** can *set* (relabel) or *change* (reproject) the link. After a change, 3D shapes are placed approximately; check the stated error first.

## Link layers where they are
In **New link…**, choose *Use an existing GeoPackage* to link its layers without copying them. A backup is made first, and layers that cannot be linked are greyed out with the reason.

## Change which layers are linked
On the **Layers** tab: **Add layer…**, **Change Rhino layer…** or **Unlink…**. Unlinking keeps the objects on both sides. **Issues → Sync history…** shows what each sync did.

## Place your model on the map
Draw wherever you like, for example near 0,0,0. Then **Place model on map…**:
1. *Pick in Rhino*: a point you know, such as a building corner at ground level.
2. Its map position: *Pick on map* or type easting and northing, and the real height of that point.
3. Rotation: type it, or tick the second point and give two points; the plugin works out the turn and shows how much the two distances differ.
4. For objects already linked, choose whether the project moves on the map (default) or the Rhino model moves.

If the Rhino file has an Earth anchor, *From Rhino's Earth anchor* fills everything in.

## Key-values beyond objects
- Geometry user text appears as its own fields.
- **Rhino property…** shows color, material, name, area and more. Only *name* can be edited in QGIS.
- Layer and document text is in the table *Rhino layer and document text*.
- In the attribute list you can set a sync direction, merge two keys, and set an alias, unit, required value, default or permitted values.

## More Grasshopper tools
- **Terrain:** *DEM to Mesh* and *Raster Sample* read a QGIS raster; use *Active Extent* for the area. Set *Metres per value* if the raster is in feet.
- **Bake:** select components in Grasshopper, then QGIS **Grasshopper tools → Bake selected to a layer…**. Check the preview, then save and push.
- Also: *Add Layer*, *Filter Features*, *Layer Style Info*, *Convert Coordinates*, *Preview Changes*.

## Long attribute lists: QGIS, Grasshopper and Rhino
- In Grasshopper use **Attribute Table** (pick only the keys you need; turn on *Update on change* to follow QGIS) and **Write Attribute Table** (preview first, then *Apply*).
- Field Calculator edits reach Rhino with the next **Push**, or at once with the live link. For a new field, click **Send to Rhino** in the QGIS message bar.
- With thousands of objects, a sync into Rhino takes seconds, during which both programs wait.

## Import a shapefile
**In Rhino** (*File -> Import* and choose ESRI Shapefile, the Sync tab's **Import shapefile**, or command `RQImportShp`). Rhino must have been opened from QGIS. *File -> Import* offers the type after the new plug-in has loaded once:
- **With a link open**, the file becomes a new linked layer in the link's coordinate system, on the Rhino layer `Imported::<name>`.
- **Without a link**, its features become Rhino objects on `Imported::<name>`, each attribute written as a Rhino key-value. If the coordinates are far from 0,0, Rhino's 0,0 is moved to the data; this is saved in the Rhino file so that later imports line up.

Anything that could not be imported is listed, feature by feature. In QGIS the same button is on the **Layers** tab. The shapefile is only read.

## Rasters
- **QGIS to Rhino:** right-click a raster layer -> **Send to Rhino as a picture**. It appears under your model at its true position.
- **Rhino pictures to QGIS:** select pictures in Rhino -> QGIS *Plugins* menu -> **Rhino pictures to QGIS rasters**.
- **Rhino surfaces to an elevation raster:** select them -> *Plugins* menu -> **Rhino surfaces to elevation raster**, and give a cell size.

New raster files are saved in the folder `<link name>_rasters` next to the link file.

## Opening the link file elsewhere
The GeoPackage keeps each linked layer's look, including 3D. Opening it in another QGIS project shows the same layers; open *View -> 3D Map Views -> New 3D Map View* for 3D. Commit your edits first. Links made by earlier versions are brought up to date the next time you open them with the plugin.

## Working far from Rhino's 0,0
Coordinates stay exact at any distance, but Rhino draws and models poorly many kilometres from 0,0. Put Rhino's 0,0 at your site: **Place model on map**. If the objects are already far away in Rhino, choose to keep their **map** positions; that moves them next to 0,0.

## Keeping the link safe
- **Save As** in Rhino pauses the live link; choose **Use this Rhino file for the link** to continue with the new file.
- After a crash you are told on the next open. Preview before syncing.
- **Layers** tab: set a direction per layer, or turn on **Auto-save**. Your own unsaved edits are never saved for you.

## Curves and arcs
- Level arcs, circles and joined line-and-arc curves are real curves on both sides and can be edited in QGIS. Keep an arc's three points at one height.
- NURBS, ellipses and tilted arcs: edit them in Rhino; QGIS shows a copy made of short straight lines (use the *length* property for exact lengths).
- **Curve display accuracy** (Layers tab): how far QGIS's copy of a NURBS or other Rhino-only curve may stray from the true curve, in mm. *Automatic* scales with the curve's size (about 8 cm on a 100 m curve in testing). Smaller values add points. The stored Rhino curve is always exact. Push or pull until both sides match, and save, before changing it.
- **Arcify selection…** turns segmented polylines into arcs. Set the largest deviation you accept and check the preview. If nothing is found, the limit is smaller than the gap between your segments and a true arc.
- Exporting to DXF, Shapefile or GeoJSON turns curves into straight pieces; GeoPackage keeps them.

## What can be edited where
| Object | QGIS | Rhino |
|---|---|---|
| Points, lines, polylines, level arcs and circles, flat polygons with straight or level arc edges | shape and attributes | shape and attributes |
| Curves, surfaces, Breps, extrusions, meshes, SubD, point clouds, hatches, text | attributes only; the shape is a display copy | shape and attributes |
| Blocks | attributes only (each copy shows the block's contents, simplified when detailed) | shape and attributes |
| Leaders, dimensions | attributes only (shown as a point or line) | shape and attributes |
| Lights, clipping planes, ordinate dimensions | not linked; listed under *Issues* | unchanged |

If you move or reshape a display copy in QGIS, it is not sent to Rhino and is restored at the next sync. Do not use display copies of 3D shapes for area or overlay analysis.

## The Rhino panel
**QGIS Link** is docked in Rhino; it opens when you press **Start Rhino** or **Show Rhino** in QGIS (command `RQPanel`).

| Tab | Use it to |
|---|---|
| Sync | go live, sync once (QGIS → Rhino or Rhino → QGIS), start a link, import a shapefile |
| Place | put the model on the map, turn polylines into arcs |
| Objects | see and edit the key-values of the selected objects as a table: click a row, change the value, press Enter. A new name in the key box adds a key to all of them. Rename keeps each object's own value. |
| Key list | add, approve, rename, retype or delete the link's keys. Click a key, change it, **Save changes**. |
| Layers | linked layers, their directions, curve accuracy, auto-save |
| Review | conflicts and issues |

## Sync
- **Preview** shows what would change. **Push** sends QGIS to Rhino; **Pull** brings Rhino to QGIS.
- **Go live** syncs automatically in both directions, or one way. **Pause** remembers changes for later.
- Changes from Rhino wait in the **QGIS edit buffer**. Save or discard them as usual. Discarding pauses the live link.
- Undo in either application is passed on.
- Save both: the QGIS layers and the Rhino `.3dm` are saved separately.
- **Large deletions** are never done by themselves: the link pauses; Push or Pull asks you.

## Conflicts
When both sides changed the same thing, neither is touched. In *Link* (or the Rhino window) choose **Use QGIS**, **Use Rhino** or **Keep both**.

## Attributes
Rhino object **user text** and QGIS fields are the same attributes.
- New keys wait for your approval (*Attributes → Approve*), or are added automatically if you choose that. Nothing is lost while they wait.
- Each attribute has a type. Text that does not fit (such as `abc` in a number) leaves the field empty; the original is kept.
- Rhino ignores capitals in keys: `name` and `Name` are one key. Rhino does not keep empty values.
- Add, rename, change type, ignore and delete show a preview first and back up the link file. Backups are not removed automatically.
- Not synced: user text on geometry, layers or the whole document; object colors and materials.

## Grasshopper
Open Grasshopper **from QGIS** so that the **QGIS** tab is there. Start with **QGIS Samples** (group Help): right-click it for examples by topic, each with an explanation.

**Writing has two steps, as in QGIS.** **Apply** puts changes *into* QGIS: you see them and can undo them, but they are not yet in the file. To keep them, right-click the component and tick **Save after writing**, use **Save QGIS Edits**, or switch on auto-save for the link. A component only previews until Apply is on and never applies unchanged inputs twice; if its features were changed by hand it says so (*Apply again* overwrites).

- **QGIS Reference:** select features in QGIS and double-click it (right-click for the Rhino selection, or to add). The definition keeps hold of them, and their shapes and values follow edits.
- **Live Table:** give it a layer and double-click it. Edit cells; click a header to sort and see statistics; **Field calculator** (any QGIS expression, preview first, all rows or the selected ones); **Set value** on many rows; **New column**; **Select** or **Zoom** in QGIS; **Copy** to a spreadsheet.
- **Shapefile:** a file path gives its geometry, keys and values at once; **Import** brings it in.
- **Styling** (group Style): **Layer Style** (fill, outline, line type, hatch, point shape and size, opacity, visibility), **Colour by Value**, **Colour From Key** (single elements take the colour written in one of their keys), **Layer Labels**, **Layer 3D Style**. While Apply is on, changes show in QGIS at once. Only the look changes, never the data, and it is saved with the link file.
- **Rhino commands:** `RQPanel`, `RQImportShp`, `RQPush`, `RQPull`, `RQPause`, `RQSelectInQgis`, `RQZoomQgis`, `RQLink`, `RQUnlink`, `RQDiagnostics`.

## Adding and deleting keys and fields
| You do | The other side |
|---|---|
| Add a key in Rhino | a field appears in QGIS |
| Add a field in QGIS | the Rhino panel lists it for selected objects; objects get the key once it has a value |
| Delete a field in QGIS **and save the layer** | the key is removed from the Rhino objects |
| Remove a key from **all** Rhino objects of a layer | the field is removed from QGIS (keys you gave a type or settings stay) |
| Delete a key in the panel's Key list | both sides |

With the live link this happens at once; otherwise at the next push or pull. A new link made in QGIS now adds new keys automatically; an existing link keeps its setting (*Attributes* tab, "New keys and fields").

## Safety
- Open link files only from people you trust. The plugin checks their contents, but stored Rhino geometry is read by Rhino itself.
- Grasshopper definitions can run any code. Open only trusted ones.

## Known limits
- Large models: on a 14,400-object test model (2,100 blocks, 17,100 QGIS features) a new link took 27 s, going live 5 s, a preview 5 s, opening the attribute list 2 s, and a live edit froze both applications for 0.3 to 0.5 s (about 1 s after changing 550 objects at once; more the first time a Rhino layer is drawn on). A click took 0.2 to 0.3 s. A progress window shows during the long ones.
- Large transfers block both applications; **Cancel** keeps what was done, and the rest stays pending.
- A first pull of several hundred solids takes tens of seconds.
- One link and one Rhino document at a time. Opening another document stops the link.
- Grasshopper Player is not supported.
- Keys in the Rhino viewports: **Delete** and **Ctrl+A, C, X, V, Z, Y, S** work (the plugin supplies them, because QGIS runs the keyboard loop). Other Rhino shortcuts, including ones you defined yourself, are not checked and may do nothing; type the command instead. Mouse-wheel scrolling in Rhino panels sometimes fails; the cause is not yet known.

## Compact mode
Switch **Compact mode** on when you create a link (Rhino's **New link** window, or the QGIS wizard). Instead of one QGIS layer per Rhino layer you get three: points, lines and polygons. Use it for models with many layers (the window suggests it above 50).
- Each feature keeps its Rhino layer in the **Rhino layer** column (read-only: move objects between layers in Rhino; the column follows).
- The QGIS legend has one entry per Rhino layer, in its Rhino colour. Untick an entry to hide that layer. Filter or label by the column as with any field.
- The layers you ticked are the ones linked. With all ticked, new Rhino layers join by themselves. A feature you create in QGIS goes to the Rhino layer `QGIS::added`.
- Keys of all those Rhino layers share the columns of the three tables. Renaming a Rhino layer is not followed for layers that were left out or ticked by name: with some layers left out, a renamed layer counts as a new, unlinked one.
- It is chosen when the link is made and cannot be changed for an existing link.

## Large models
Use **compact mode** for models with many Rhino layers: otherwise each one becomes its own QGIS layer and QGIS slows down. Measured on a 165 MB model (2,300 linked objects on 264 Rhino layers):

| New link, compact mode | |
|---|---|
| Time | about 50 s |
| Peak memory | about 2 GB |
| Link file | 70 MB |
| Redrawing all surfaces in 2D | about 1.5 s |

A progress window shows each stage. Leaving out layers you do not need helps too. If Rhino shows a notice while opening the file, close it; it can hide behind QGIS.

**QGIS redraws when you select.** Selecting a feature makes QGIS redraw that layer, and in compact mode all surfaces are one layer. To only look at an object's values, use QGIS's **Identify Features** tool (Ctrl+Shift+I), which highlights without redrawing the map. Links made before 2026-11-29 hold much heavier shapes: **create the link again** to get the lighter ones.

## Draw by height
New links draw the 2D map like a top view: higher things on top. Switch it on or off with **Draw by height** on the **Layers** tab.
- With more than 60 linked layers the layers themselves are not reordered (it took too long); features are still sorted within each layer.
- Within a layer, features are drawn from low to high, by each feature's highest point. This follows edits by itself and is saved with the layer's style in the GeoPackage.
- Between layers QGIS can only draw one whole layer over another. At each push or pull (not during live edits) the linked layers are ordered by their typical height. If you rearrange them yourself, your order stays. When two layers' objects interleave in height, no layer order shows both correctly; use the 3D view.
- A drawing order you set on a layer is left alone, and layers over 50,000 features are not sorted.
- On the 17,100-feature test model: reordering the layers took 0.7 s per push or pull, and a redraw of the whole map 0.1 to 0.3 s longer (about 1.5 to 1.8 s in all).

## 3D view
Linked layers are already set up for 3D with real heights. Open it with *View -> 3D Map Views -> New 3D Map View*. Your own 3D settings on a layer are kept.

## Troubleshooting
**QGIS takes very long to close:** Rhino's *Update Available* reminder, hidden behind QGIS, used to hold up closing. The plugin now dismisses it while closing; Rhino shows it again next time.

**Grasshopper says it found two identical `RhinoQgis.GH.gha` files:** an older, separate registration of the Rhino plug-in is still there. Press *Load* on the copy in the `rhino-inside-qgis` package folder, then close Rhino and QGIS and run setup again; it removes that registration.

*Issues → Export diagnostics* makes a ZIP with logs and issue codes, without attribute values or geometry. Check it before sharing.

| Code | Meaning and fix |
|---|---|
| E_PLATFORM | Use 64-bit Windows |
| E_RHINO_PATH | Rhino 8 not found: install it or choose its System folder |
| E_DEPENDENCY | Bundled files missing: reinstall from the ZIP |
| E_DOTNET | Install the .NET 8 Desktop Runtime (x64) |
| E_CLR_LOADED | Another plugin loaded .NET first: disable it and restart QGIS |
| E_DOTNET_LOAD, E_RHINO_START | Check that Rhino starts by itself and is licensed; restart QGIS |
| E_RESTART | Restart QGIS before starting Rhino again |
| E_RUNTIME_COPY | Check free space and permissions of the QGIS profile |
| E_LINK_CREATE, E_LINK_OPEN | Read the message: file exists, wrong coordinate system, other Rhino units, damaged or newer link |
| E_NOT_APPLIED | A change did not take effect and will be retried: check for locked objects |
| E_NO_TARGET, E_GEOMETRY_KIND | No linked layer can hold that shape type; the other side was left unchanged |
| E_LOCKED, E_ATTRIBUTES | Unlock or unhide the Rhino object |
| W_RHINO_GEOMETRY | This Rhino object type cannot be linked; it stays in Rhino |
| W_PROXY_EDITED | A display copy was changed in QGIS; edit the shape in Rhino |
| W_INVALID_VALUE | Fix the value or change the attribute to text |
| I_NEW_KEYS | New Rhino keys wait for approval |
| W_ORPHANED_ATTRIBUTE | A linked field was removed outside the plugin: restore it or delete the attribute |
| W_LIVE_PAUSED, E_LIVE | Read the message, then go live again |
| W_UNTESTED_VERSION | Your QGIS or Rhino version has not been tested |
