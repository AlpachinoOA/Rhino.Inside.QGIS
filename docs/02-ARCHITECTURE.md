# 02 Architecture

API usage here is a design intent. Items tagged `V-xx` are unproven (08).

## Runtime

```
qgis-ltr-bin.exe  (one process)
 ├─ QGIS + Qt5                     main thread and Qt event loop
 └─ Python 3.12
     └─ plugin rhino_inside_qgis
         ├─ ui_qgis   (PyQt dock)
         ├─ app       (controller, state, commands)
         ├─ core      (pure sync logic)
         ├─ qgis_adapter  ── PyQGIS
         ├─ rhino_adapter ── pythonnet ─┐
         ├─ ui_rhino  (Eto)  ───────────┤
         └─ host      (loader) ─────────┤
                                        ▼
                    .NET 8 · RhinoCommon · RhinoCore · Rhino UI · Grasshopper
                                        └─ later: RhinoQgis.rhp (C#: dock panel, commands)
```

## Repository layout

```
rhino_inside_qgis/            # the installable QGIS plugin
  __init__.py  metadata.txt  plugin.py
  host/         runtime.py  rhino_core.py  window.py  preflight.py  shutdown.py
  app/          controller.py  state.py  commands.py  jobs.py
  core/         model.py  ports.py  geometry.py  transform.py  hashing.py  reconcile.py  session.py
                (later) changequeue.py  schema.py  naming.py  types.py
  qgis_adapter/ project.py  layers.py  events.py  geometry.py  gpkg.py  crs.py
  rhino_adapter/document.py  events.py  geometry.py  serialize.py  tessellate.py  attributes.py
  ui_qgis/      dock.py  views/  icons/
  ui_rhino/     panel.py  views/
  vendor/       # pinned third-party packages (see Packaging)
dotnet/RhinoQgis.Rhino/       # C# .rhp (M8)
dotnet/RhinoQgis.GH/          # Grasshopper .gha (M9)
dotnet/RhinoQgis.Gis/         # shapefile, GeoJSON and GeoPackage reading and writing, and PROJ conversions; no Rhino code; loaded only when RQImportGis or RQExportGis runs
installer/                    # setup .exe (M11)
examples/                     # Grasshopper definitions and sample data
spikes/                       # the test runner (m1_run_cycles.py) and the early host proofs
tests/  unit/  integration_qgis/  integration_rhino/  fixtures/
```

**Dependency rule:** `ui_*` → `app` → `core`. Adapters implement `core/ports.py`. Only `rhino_adapter`, `ui_rhino` and `host` import `clr` or `Rhino`, and only after the host has loaded Rhino (lazy imports; the plugin must load in QGIS without Rhino).

## Host

### Preflight (before loading anything)
Windows 64-bit; Rhino 8 located via registry or a user-set path; compatible .NET Desktop Runtime; pythonnet and clr_loader importable; no incompatible CLR already loaded in this process; license state surfaced if Rhino reports it. Each failure has a code and a suggested fix.

### Load sequence
1. Select the CoreCLR runtime (`clr_loader.get_coreclr`, Windows Desktop 8) and set it in pythonnet **before** `import clr`. A process can host only the runtime already chosen, so detect a runtime loaded by another plugin.
2. Install the Rhino assembly resolver (as `rhinoinside` does) for `C:\Program Files\Rhino 8\System`.
3. Reference RhinoCommon.
4. Check the thread: main thread, apartment state STA (V-03).
5. Create the core:
   ```python
   RhinoCore(args, WindowStyle.Normal, host_hwnd)
   # args: .NET string[] such as ["/nosplash"]
   # host_hwnd: System.IntPtr(int(iface.mainWindow().winId()))
   ```
   M1 uses `WindowStyle.NoWindow`.
6. Keep a single module-level reference. It must survive plugin reload, so keep it outside reloadable modules.

States (`app/state.py`): `NotStarted → Starting → Running`, plus `Failed` (retry allowed: nothing .NET was loaded), `RestartRequired` (failed after .NET began loading) and `Stopped`.

### Threading
- RhinoCore, RhinoDoc, QGIS layers and both UIs are used **only on the main thread**.
- Event callbacks only record a change and return. Processing happens later from a `QTimer`.
- Worker threads may only handle plain Python data or detached geometry copies, and only after thread safety is verified (V-14).
- Never call `RhinoCore.Run()`. The host **must** call `DoIdle()` from a `QTimer` (50 ms in the M2 spike): without it `RhinoApp.Idle` did not fire (V-05). Add `DoEvents()` only if manual testing shows stalls. Measure idle CPU use in M3.
- .NET event handlers and Qt slots must catch all exceptions. Keep strong references to .NET delegates and unsubscribe on shutdown.

### Window behavior
Rhino stays a separate top-level window, owned by or associated with the QGIS window. Embedding the Rhino viewport inside a Qt widget is **not** in scope. Verify focus, keyboard shortcuts, modal dialogs, minimize/restore and mixed DPI (V-06).

### Closing and unloading
- Rhino window close: hide it rather than dispose the core, if the API allows (V-07).
- QGIS close: block until the user handles an unsaved `.3dm`, uncommitted layer edits created by the link, and pending queue items. Then unsubscribe, close Grasshopper, dispose the core.
- Plugin unload while Rhino runs: stop sync and remove the UI, but keep the core, the idle pump and the exit guard (held in `sys`). A reloaded plugin adopts the running core; no restart is needed (proven in M3).

## Ports (interfaces in `core/ports.py`)

```python
class Side(Protocol):                       # implemented by both adapters
    def snapshot(self, uuids=None) -> Iterable[ObjectRecord]: ...
    def apply(self, ops: list[Operation]) -> list[OpResult]: ...
    def subscribe(self, sink: Callable[[ChangeEvent], None]) -> None: ...
    def unsubscribe(self) -> None: ...
    def get_selection(self) -> set[UUID]: ...
    def set_selection(self, uuids: set[UUID]) -> None: ...
    def zoom_to(self, uuids: set[UUID]) -> None: ...
```

Core data types (plain Python, no host objects):

| Type | Fields |
|---|---|
| `ObjectRecord` | uuid, native_ref, geom_kind, payload bytes, proxy (WKB), attributes `{key: TypedValue}`, layer_path, geom_hash, attr_hash |
| `ChangeEvent` | side, kind (add/modify/delete/attrs/select), native_ref, uuid?, sequence, origin_tx? |
| `Operation` | op (create/update_geom/update_attrs/delete), uuid, record, expected_baseline, attribute_changes (key → value, None removes) |
| `OpResult` | uuid, ok, issue?, new_native_ref, resulting hashes |
| `Issue` | severity, code, uuid?, message, suggested_action |

`app.Controller` is the single owner of state. It exposes commands (`start_rhino`, `create_link`, `push`, `pull`, `pause`, `resolve_conflict`, `edit_schema`…) and publishes state-change notifications. Both UIs call only the controller (R-42).

## Packaging
- Dependencies (`pythonnet`, `clr_loader`, their dependencies, resolver DLLs) are pinned with recorded versions and hashes, and placed in a plugin-local `vendor/` or a user-profile folder added to `sys.path`. Nothing goes into Program Files (R-65).
- RhinoCommon is **not** redistributed; it loads from the installed Rhino.
- Distribution: plugin ZIP during development; final [setup `.exe`](10-INSTALLER.md).
- Check licences of all vendored files before release (see [11](11-LICENSING.md): V-11).

## Errors and logging
- Log to the QGIS message log and a rotating file in the QGIS profile.
- Each sync batch has a transaction ID; logs carry UUIDs but not attribute values by default.
- An error on one object adds an Issue and the batch continues. A host or storage error pauses the link.
- Native crashes cannot be caught: write a crash marker at start, remove it at clean shutdown, and offer reconciliation on the next start.

## Security
As built (M10): every value read from a link file is validated (`core/validate.py`); damaged files are refused. Stored geometry is size-limited, then parsed by Rhino itself, which remains a residual risk with untrusted files.

Payloads are deserialized only from links the user opens. Treat a GeoPackage from someone else as untrusted: validate size and format, and load nothing executable from it. No network listener exists in the in-process route.

## Fallback F-1: two processes
If D-01 fails: Rhino runs normally with the C# plugin; QGIS keeps `core`, `app` and its UI. A `RemoteSide` implements `Side` over a named pipe restricted to the current user, using versioned, length-prefixed messages. The geometry, attribute and sync specs stay valid. This changes R-01/R-02 wording, so **ask the user before switching**.
