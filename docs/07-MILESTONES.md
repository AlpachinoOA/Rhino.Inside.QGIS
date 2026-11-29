# 07 Milestones

## Progress tracker
Update this after each work session. Status: `todo`, `doing`, `blocked`, `done`.

| M | Name | Depends on | Status | Evidence / notes |
|---|---|---|---|---|
| M0 | Planning | | done | plan approved and planning ended 2026-11-28; license deferred (Q-03) |
| M1 | Headless host (gate) | M0 | done | technical gate passed 2026-11-28: 10/10 automated QGIS desktop cycles, clean temporary profile (`summary-20261128-140110.json`), plus 2 manual loads; wrong-path error tested standalone only. License review in [11](11-LICENSING.md); legal questions stay open |
| M2 | Rhino UI and Grasshopper (gate) | M1 | done | automated checks 6/6 cycles passed 2026-11-28 (`summary-m2-20261128-141335.json`, `summary-m2-20261128-141505.json`); **hands-on test not done**, deferred by user to the end; plugin reload moved to M3 |
| M3 | Skeleton and UI shells | M2 | done | 4/4 end-to-end runs from the ZIP on new profiles (`summary-m3-20261128-142817.json`, `summary-m3-20261128-142951.json`); unit tests pass. CI file added but never run (no remote). The in-memory fake Side arrives with the M4 core |
| M4 | Simple geometry, manual push/pull | M3 | done | 2026-11-28: end-to-end on real QGIS, GeoPackage and Rhino data passed (latest `summary-m4-20261128-150050.json`), 45 unit tests. 10,000 points: push 9.5 s, pull 3.9 s; 2,000 polygons push 3.1 s. Gaps are listed under M4 below |
| M5 | All geometry | M4 | done | 2026-11-28: 20 types Rhino → GeoPackage → empty Rhino rebuilt with identical type, structure and change hash (`summary-m5-20261128-151312.json`, `summary-m5-20261128-151713.json`). Blocks moved to M10. Gaps are listed under M5 below |
| M6 | Attributes and attribute list | M4 | done | 2026-11-28: end-to-end on real data passed (`summary-m6-20261128-153253.json`), 61 unit tests. Object user text only; gaps are listed under M6 below |
| M7 | Live link | M5, M6 | done | 2026-11-28: live test through real QGIS signals and Rhino events passed (`summary-m7-20261128-155005.json`), including 1,004 random operations. Single edit under 0.5 s on a small link; **R-60 missed at 10,000 objects: 2.5 s (QGIS edit), 1.75 s (Rhino edit)** |
| M8 | Full UI and Rhino plugin | M7 | done | 2026-11-28: automated tests passed, including the plug-in loaded by Rhino in two sessions (`summary-m8plugin-20261128-162136.json`, `summary-m8plugin-20261128-162222.json`). Loading was approved by the user. Mouse-driven dialogs and a usability pass are in the final hands-on test |
| M9 | Grasshopper components | M7 | done | 2026-11-28: end-to-end in hosted Grasshopper passed (`summary-m9-20261128-164949.json`), 102 unit tests. Several designed components not built ([09, As built](09-GRASSHOPPER.md#as-built-m9)) |
| M10 | Hardening and v1.0 release (ZIP) | M8 (M9 if included) | doing | technical hardening done 2026-11-28; **not release-ready**: see [release blockers](13-TRACEABILITY.md#release-blockers) |
| M11 | Setup `.exe` | M10 | doing | 2026-11-28: test build made and checked in throwaway folders ([10, As built](10-INSTALLER.md#as-built-2026-11-28-test-build)); clean-machine pass not done; not for release |

## Gap closure (2026-11-28)
The items left open under M5–M9 below were built afterwards, at the user's request, with these suites (`tests/e2e`). Where the older "Not built" notes below disagree, this table and the specs win. Grasshopper Player was removed from scope.

| Suite | Covers |
|---|---|
| g1 | blocks, leaders, dimensions, centre-point display, features moving between layers |
| g2 | heights, vertical coordinate systems, set and change |
| g3 | independent XY and Z accuracy in five unit and coordinate combinations |
| g4 | geometry, layer and document text, Rhino properties, one-way keys, merge, list settings |
| g5 | placing the model on the map |
| g6 | attribute tables: 10,000 objects × 50 keys, field calculator round trip |
| g7 | live speed at 10,000 objects, Save As, crash marker, auto-save, per-layer direction |
| g8 | true arcs and arcify |
| g9 | curve display accuracy |
| g10 | link wizard, linking in place, layer changes, history, bulk conflicts |
| g11 | added Grasshopper components and bake |
| g12 | the copy installed by the setup `.exe` |

## Working mode (user, 2026-11-28)
Continue through milestones without waiting for hands-on testing. Verify automatically; never record a hands-on result the user has not given. All hands-on checks are collected in the [final hands-on test](#final-hands-on-test). Still ask before downloading or installing into the user's own QGIS or Rhino, and before committing or publishing.

## Definition of done (every milestone)
Acceptance tests pass with evidence recorded here · listed `V-xx` results recorded in [08](08-VERIFICATION.md) · specs match what was built · automated tests pass · no known silent data loss · user shown the result before the next gate.

---

## M0 Planning
- [x] Research and specs
- [x] User accepts the Class B editing limit (Q-01, 2026-11-28)
- [x] User approves scope and decisions D-01 to D-11 (2026-11-28)
- [x] User ends planning mode (2026-11-28)
- [x] Initialize Git; add `.gitignore` (no commit yet)
- [ ] Choose license (deferred to before release, Q-03)

## M1 Headless host (gate) · R-01, R-04 · V-01..V-04, V-11
Tasks:
1. Create an isolated dependency folder; record exact pythonnet and clr_loader versions.
2. `spikes/m1_load.py` for the QGIS Python console: load CoreCLR, resolver, RhinoCommon, `RhinoCore(NoWindow)`.
3. Create a headless document; add a line, a box Brep and a SubD; read them back.
4. Print thread apartment state, loaded runtime and versions.
5. Open and use GDAL, PROJ and network features in QGIS afterwards, to detect DLL clashes.
6. Close QGIS; check for hang, crash or leftover process. Repeat 10 times.
7. Read McNeel licensing terms for this use.

Repeat the cycles with: `python spikes/m1_run_cycles.py 10 <temporary profile folder>`.

**Pass:** 10 of 10 clean start-and-exit cycles; geometry created; QGIS functions unaffected; failure message when the Rhino path is wrong.
**Fail:** record the cause, then ask the user about fallback F-1.

## M2 Rhino UI and Grasshopper (gate) · R-02, R-03, R-05 · V-05..V-08
Tasks: `spikes/m2_ui.py` using `WindowStyle.Normal` and the QGIS HWND; test message pumping; open Grasshopper and solve a definition; run Rhino commands, ScriptEditor/Python components; test focus, shortcuts, dialogs, DPI, minimize, long commands; subscribe to a RhinoDoc event and a QGIS signal and let each act on the other; build a trivial Eto form; test closing each window and then QGIS; test plugin reload.

**Pass:** 30 minutes of mixed use without hang or crash; Grasshopper solves; both event directions fire on the main thread; unsaved Rhino work is protected; limitations written down.
**Fail:** if only Grasshopper Python fails, document it and continue; if the UI is unusable, propose F-1.

### M2 automated
`python spikes/m1_run_cycles.py 5 <temporary profile folder> m2` covers: window owned by QGIS, idle pump, Rhino command, events both directions on the main thread, Grasshopper open and solve, Eto form, QGIS-close guard (answer simulated), Rhino window close and re-show.

### M2 manual checklist
**Not tested.** Deferred by the user (2026-11-28) to the [final hands-on test](#final-hands-on-test). An earlier "All worked" entry was withdrawn.

Fresh QGIS, no important project. In the Python console:

```python
import sys; sys.path.insert(0, r"<repo>\spikes"); import m2_ui; m2_ui.main()
```

- [ ] Rhino window appears; draw, orbit, zoom, pan, select
- [ ] Typing in Rhino's command line works; Ctrl+Z, Ctrl+S, Delete, Esc act in the focused app only
- [ ] Switch between QGIS and Rhino repeatedly; type and click in both
- [ ] Open and close dialogs in both (Rhino Options; QGIS layer properties)
- [ ] Minimize and restore each; move across monitors with different scaling if available
- [ ] `_Grasshopper`: build a slider definition, drag the slider, preview updates
- [ ] Grasshopper Python 3 component runs; `_ScriptEditor` opens and runs a script
- [ ] A long command (heavy mesh or boolean): note whether QGIS waits and recovers
- [ ] Close the Rhino window with unsaved work: note any prompt and whether it returns via `import ctypes, Rhino; ctypes.windll.user32.ShowWindow(Rhino.RhinoApp.MainWindowHandle().ToInt64(), 5)`
- [ ] Close QGIS with unsaved Rhino work: warning appears; Cancel keeps QGIS open; Discard closes
- [ ] 30 minutes of mixed use with no hang or crash
- [ ] Plugin reload test (deferred to M3, which creates the plugin)

## M3 Skeleton and UI shells · R-40..R-42 · V-08
Tasks: repository layout from [02](02-ARCHITECTURE.md); plugin metadata and install; host state machine, preflight, shutdown guards; logging; `core` types, ports, controller; in-memory fake `Side`; QGIS dock with Session tab; Eto form with Link status; test runner and CI for `core`.

**Pass:** install from ZIP on a clean QGIS profile; plugin loads **without** Rhino started; Start Rhino from the UI; both UIs reflect the same state; unit tests pass without QGIS or Rhino.

### Running the tests
- Unit: `python -m unittest discover -s tests/unit -t .`
- ZIP: `python tools/build_zip.py`
- End to end: `python spikes/m1_run_cycles.py 1 <new temporary folder> m3` (or `m4` to `m9`)

## M4 Simple geometry, manual push/pull · R-10 (simple), R-17, R-20 (text), R-37
Tasks: GeoPackage schema v1 and migrations; link wizard (basic); CRS, origin, units; points, lines, polylines, planar polygons with holes, multiparts; UUIDs; basic text attributes; push and pull with dry-run preview; edit-buffer writes.

**Built differently or still open:**
- New Rhino keys are added as **text fields automatically**; the ask-first flow is M6.
- Conflicts are counted and left untouched; resolving them in the UI is M7/M8.
- No progress bar or cancel for large batches yet (R-61 asks for both; M8). `rq_` fields are not yet hidden in forms (M8).
- Copies in either app get new identities (tested with Rhino `Copy` and a duplicated QGIS feature). Split, join and boolean are M7.
- A pulled change that cannot be converted leaves the QGIS feature unchanged and raises an issue.
- Z uses the map's horizontal unit. Schema is version 1; there is no migration yet.
- The new-link dialog was constructed and its origin suggestion tested; accepting it with the mouse was not.

**Pass:** known coordinates match within tolerance in metre and foot cases, far from the CRS origin; QGIS → Rhino → QGIS is unchanged for fixtures; running push twice makes no duplicates; 10,000-feature timing recorded against R-61.

## M5 All geometry · R-10..R-16 · V-09, V-10, V-12..V-15, V-20
Order (each with fidelity tests before the next):
1. Serialization choice and stable hashing.
2. Arcs, circles, NURBS, polycurves.
3. Surfaces, Breps, extrusions.
4. Meshes, point clouds.
5. SubD.
6. Proxy modes, quality, limits.
7. Class B detect-and-restore in QGIS.
8. Hatches, text, text dots; blocks (S, may move to M10).
9. Skip reporting for class C and unknown types.

**Result and open items:**
- Verified types: point, point cloud, line, arc, circle, ellipse, NURBS, polycurve, surface, sphere, capped cylinder, trimmed Brep, extrusion, two meshes, two SubDs (one creased), hatch, text dot, text. Blocks and leaders are reported and left in Rhino.
- **Not tested:** mesh or cloud vertex colors and texture coordinates, nested blocks, 1M-face mesh (200k tested), point cloud over the 100k proxy limit, lights and clipping planes, text formatting.
- Not built: centroid proxy, "fork as new" for an edited proxy, moving a feature between layers when its type changes family (it is refused and reported).
- QGIS undo of a proxy restore is untested.
- First pull of 500 solids: about 27 s, with no progress bar (M8). GeoPackage grew to about 31 MB with those solids and one 200k-face mesh. Payloads may carry render meshes; stripping them is an M10 size task.

**Pass:** all [fidelity tests](03-GEOMETRY.md#fidelity-tests-r-15) pass for shipped types; every object in a mixed test file is either linked or listed with a reason; limits behave as specified.

## M6 Attributes and attribute list · R-20..R-26 · V-16, V-17
Tasks: registry; naming and collision rules; types and canonical formatting; raw-value preservation; null/empty/missing; pending-key flow; schema operations with preview and backup; properties, layer and document text (S); attribute list in both UIs; CSV export.

**Result and open items:**
- Verified: exact text through typed fields, unicode, 5,600-character values, reserved names, keys with backslashes and padded spaces, leading zeros, invalid typed values, all eight types; add, rename, retype, ignore, delete (keep or remove), approve; blocked by unsaved edits or locked objects; removed fields; rollback; CSV export; version 1 upgrade; Rhino window actions.
- **Not built:** object properties (R-24), layer and document user text (R-25), **geometry user text** as an attribute, merging keys, extra list columns, one-way directions.
- QGIS dialogs that ask for names and types were not clicked through; confirmations were answered by the test.
- Each list action copies the whole GeoPackage as a backup; backups are never pruned. The list is recalculated by scanning both sides, untimed on large links.

**Pass:** round trip of unicode keys, case collisions, `rq_` keys, long text, empty values, leading zeros, invalid typed values with zero loss; rename, delete, retype verified on both sides.

## M7 Live link · R-05, R-30..R-36, R-60, R-62 · V-18, V-19
Order:
1. Queue, coalescing, hashing, reconcile table in `core` with unit and property-based tests against fake sides.
2. QGIS → Rhino live. 3. Rhino → QGIS live. 4. Echo guard under both.
5. Selection. 6. Undo, redo, rollback, commit, ID remap. 7. Duplicates, split, join.
8. Conflicts. 9. Persistence, reopen, crash recovery, mass-delete guard.

**Result and open items:**
- Verified: add, move, attribute, delete both ways; commit; undo and redo; copy, explode, join, Boolean union; proxy restore; selection both ways; pause and resume; rollback pause; conflicts (all three choices); one-way; mass-delete pause; reopen; plugin unload while linked. All 14 reconciliation rows are unit tests.
- Soak: objects were checked after each of 213 batches; both sides were fully compared every 25 batches and at the end. Each batch touched an object on one side only, so the soak does not exercise conflicts. Points only.
- **Speed:** at 10,000 objects the Rhino document scan (about 0.9 s) dominates. Meeting 1 s needs an event-maintained index: an M10 task, with care, because a stale index could miss edits.
- **Not tested:** split, locked objects and removed layers during live sync, Grasshopper-driven changes, a long-running or interactive Rhino command, provider writes that bypass the edit buffer, crash recovery.
- Not built: see [05, As built](05-SYNC.md#as-built-m7). The 1 s target at 10,000 objects was met on 2026-11-28 for single edits ([measurements](08-VERIFICATION.md#measurements)).

**Pass:** every row of the [reconciliation table](05-SYNC.md#reconciliation-open-resume-recover) tested; scripted soak of 1,000 random operations ends with both sides equal, no duplicates and an empty queue; latency recorded against R-60.

## M8 Full UI and Rhino plugin · R-40..R-43 · V-21
Precondition met: the user chose to [stay in-process](11-LICENSING.md#business-options) (2026-11-28).

Tasks: all QGIS tabs and the wizard; C# `RhinoQgis.rhp`, dock panel, commands, controller bridge; Rhino object and attribute editor; conflicts and issues in both; diagnostics export; usability pass.

**Result and open items:**
- Verified: six QGIS tabs, layer menu action, diagnostics without values or home paths, progress and cancel with the Rhino window disabled, every bridge path used by the test against real applications, the compiled panel's state, object, attribute-list, layer and conflict behaviour.
- A first progress design re-read the model per chunk and raised a 10,000-object push to 67 s; the M4 timing check caught it. Fixed: 12 s.
- With permission (2026-11-28): Settings switch loads the plug-in, the panel docks, closes and reopens; RQPanel, RQPush, RQPull, RQPause, RQSelectInQgis, RQZoomQgis, RQUnlink work; a new session loads it on demand. (Since M9 QGIS connects the bridge as soon as Rhino starts, so a command without a link answers "No link is open" in a dialog; the test was updated in M10 after hanging on that dialog.)
- **On the development machine the plug-in is registered** from `dotnet/bin/RhinoQgis.Rhino.rhp`. Moving or deleting the repository breaks that entry; remove it in Rhino's Plug-ins options. `tests/e2e/m8_plugin_gui.py` registers the plug-in: run it only with permission.
- **Untested:** RQLink and RQDiagnostics (file dialogs), panel buttons that open dialogs, the QGIS new-link and attribute dialogs by mouse, standalone Rhino beyond the on-demand load. No usability pass has been done.
- 500 solids with progress: first pull about 36 s.
- Not built: see [06, As built](06-UI.md#as-built-m8).
- Build: `cd dotnet` then `dotnet build RhinoQgis.Rhino/RhinoQgis.Rhino.csproj -c Release` (needs .NET SDK 9, the installed .NET 8 targeting packs and Rhino 8; `nuget.config` blocks downloads). Then `python tools/build_zip.py`.

**Pass:** every action in [06](06-UI.md) works from the stated UI; a full workflow (link, edit both sides, resolve a conflict, save, reopen) needs no Python console.

## M9 Grasshopper (S) · R-50..R-55 · V-23, V-24
Spec: [09](09-GRASSHOPPER.md). Order, each with its own check:
1. Contracts assembly, `.gha` loading, custom types.
2. M9a read: Link Info, layer, filter, feature and attribute queries.
3. M9b write: Add/Delete Feature, Set/Define Attribute, Preview, Commit, deferred batch.
4. M9c tracking: modes, slot keys, persistence, copy safety.
5. M9d change reaction with cycle stop.
6. M9e QGIS toolbar, bake, script folders.
7. Three example definitions.

**Result and open items:**
- Verified: 14 components load without installing; queries with filter, limit and bad expression; preview writes nothing; solving again writes nothing; tracked update and removal; manual edit kept until "Apply again"; tracking after save and reopen; pasted copy gets its own features; define, set, commit trigger rules; delete with the large-deletion guard; wrong geometry refused; coordinates; selection; update on change; QGIS menu actions; three examples (volumes 480, 960, 1920 m³ as expected).
- The pasted copy was simulated by reloading and giving new instance IDs, not through the clipboard. Component menus were driven by calling their code, not clicked.
- Replace and Disabled modes and the cycle stop are covered by unit tests only.
- Verified through the QGIS edit buffer and push; Grasshopper writes while the link is **live** were not tested.
- Not built: see [09, As built](09-GRASSHOPPER.md#as-built-m9).

**Pass:** examples run; repeated solves create no writes or duplicates; tracking survives save and reopen; a copied component cannot take over features; nothing commits without an explicit action.

## M10 Hardening and release · R-61..R-65 · V-11, V-22
Also: live-link speed on large links (R-60).
Also: block instances (R-14, moved from M5), payload size reduction.
Precondition: business model chosen and the [licensing questions](11-LICENSING.md#questions-to-send) answered.

Tasks: performance profiling; large data; clean-machine install and uninstall; version compatibility matrix; user guide and troubleshooting; license notices; threat check on untrusted GeoPackages; release package; remaining S items.

**Done so far (2026-11-28):**
- Link files from others: strict checks of every stored value (11 of 12 probe cases had been accepted, one would have silently disabled geometry change detection; deep nesting crashed). Tests in `tests/unit/test_hostile_files.py`.
- Upgrade, uninstall and reinstall while Rhino and Grasshopper run (`summary-m10install-20261128-172654.json`): three loaded files had been locking the plugin folder; binaries now load from copies in the QGIS profile.
- Display meshes removed from stored solids (500 cylinders: 0.9 MB stored geometry). The GeoPackage stays about 30 MB in that test because **QGIS display shapes take 24 MB**.
- Live-link stress run (`summary-m10soak-20261128-170132.json`): 20.9 minutes, 13,052 operations, 13 fresh links, no crash. Private memory 1,496 → 1,531 MB, about 3 MB per round: **possible slow leak, not investigated**.
- Version consistency test; warning on untested QGIS or Rhino versions; [user guide](USER-GUIDE.md); [traceability](13-TRACEABILITY.md).
- All suites M3–M10, including the registered-plug-in test, passed on the final code after one outdated plug-in test step was fixed; 113 unit tests.

- 2026-11-28, with permission: downloaded the `pythonnet` 3.0.5 and `clr_loader` 0.2.10 license texts into `licenses/`; every bundled package now has one.

**Still open:** release blockers in [13](13-TRACEABILITY.md#release-blockers); block instances (R-14); live speed on large links; display-shape size; clean-machine install; 4-hour session.

**Pass:** all M requirements verified in a traceability checklist; 4-hour session without a link-caused crash; clean install documented.

## M11 Setup `.exe` · R-65, R-70 · V-11, V-25
Spec: [10](10-INSTALLER.md).

**Pass:** install, upgrade and uninstall on a clean Windows machine with QGIS and Rhino; unsupported setups explained; no user data removed.

## Final hands-on test
Done by the user at the end, before release. Nothing here is verified yet.

- Every item of the [M2 manual checklist](#m2-manual-checklist)
- Install the ZIP in your own QGIS profile (other plugins enabled)
- New link dialog by mouse; push, edit on both sides, pull, save and discard layer edits
- Confirm and cancel the mass-delete question in both interfaces
- Push, pull and preview buttons in the Rhino window
- Live link while modelling by hand: drag with the gumball, draw interactively, use long commands, vertex-tool edits in QGIS, undo in both
- Go live, pause, direction and selection controls; resolve conflicts from both interfaces
- Switch on the Rhino plug-in in Settings: dock the panel, try each tab and button and each RQ command
- Grasshopper by hand: place the QGIS components from the ribbon, use their right-click menus, copy and paste one, run the three examples, and use them while the link is live
- Usability pass: a full workflow (link, edit both sides, resolve a conflict, save, reopen) using only the interfaces
- Attributes tab by mouse: every button and dialog; approve and rename from the Rhino window; edit key-values of a Rhino selection
- Open a CSV export in your spreadsheet program
- Follow the [user guide](USER-GUIDE.md) from a clean install and note anything wrong or unclear
- Real project geometry (your own Breps, meshes, SubD), checked by eye in Rhino and in the QGIS 2D and 3D views

## Test strategy
| Level | Runs in | Covers |
|---|---|---|
| Unit | plain Python | core, naming, types, reconcile, queue, transforms |
| Property-based | plain Python | random operation sequences converge |
| QGIS integration | QGIS Python | GeoPackage, signals, edit buffer, CRS |
| Rhino integration | Rhino or hosted | serialization, tessellation, events |
| End-to-end | QGIS with hosted Rhino | scripted workflows |
| Manual | both UIs | focus, dialogs, DPI, closing |

A pass in standalone Rhino does not prove the hosted case.
