# 13 Requirement traceability (M10)

Status of every requirement in [01](01-REQUIREMENTS.md), as of 2026-11-28. **Met** means shown by an automated test on the development machine. No requirement has been verified by hand; see the [final hands-on test](07-MILESTONES.md#final-hands-on-test). Suites are `tests/e2e/mN_gui.py` (milestones M) and `gN_gui.py` (gap closure, G).

| ID | P | Status | Evidence and limits |
|---|---|---|---|
| R-01 | M | Met | M3 |
| R-02 | M | Met | M2 spike; hand use untested |
| R-03 | M | Met | M2, M9 |
| R-04 | M | Met | M3 wrong-path retry |
| R-05 | M | Partly | QGIS close is blocked (M3). Closing the Rhino window hides it; closing it with unsaved work was not tested |
| R-10 | M | Met | M4, M5; point cloud colors untested |
| R-11 | M | Met | M5 |
| R-12 | M | Met | M5 with 200,000 faces; 1 million untested |
| R-13 | M | Met | M5 including creases |
| R-14 | S | Met | hatches, text, text dots (M5); blocks, leaders, linear, angular and radial dimensions (G1). Ordinate dimensions and centre marks are reported |
| R-15 | M | Met | M5, 20 types |
| R-16 | M | Met | blocks and leaders reported (M5); lights, clipping planes untested |
| R-17 | M | Met | M4 |
| R-20 | M | Met | M4, M6, M7 |
| R-21 | M | Met | M6, G4: alias, description, unit, required, default, permitted values, order; directions both, one-way or off |
| R-22 | M | Partly | all actions in QGIS (M6). Compiled Rhino panel: list, edit values, rename (M8); its add and change-type buttons untested. Simple Rhino window has no add or change type |
| R-23 | M | Met | object user text (M6) and geometry user text (G4). Rhino refuses geometry text on block instances (reported) |
| R-24 | S | Partly | G4: name (two-way), layer, color, material, linetype, visible, locked, length, area, volume. Moving objects between Rhino layers from QGIS is not built |
| R-25 | S | Met | G4: layer and document user text in the table *Rhino layer and document text* |
| R-26 | S | Met | M6 |
| R-30 | M | Met | M7 |
| R-31 | M | Met | M7 |
| R-32 | M | Met | M7 |
| R-33 | M | Met | M7 including undo, rollback, copy and 1,004 random operations (points) |
| R-34 | M | Met | M7 |
| R-35 | M | Met | M7 |
| R-36 | M | Met | M7 reopen |
| R-37 | M | Met | M4, metres and US feet |
| R-40 | M | Met | M8, G10: link wizard, linking in place, add, move and unlink layers, per-layer direction, history. Dialogs were not used by mouse |
| R-41 | M | Met | M8 and M8 plug-in test |
| R-42 | M | Met | M3, M8 |
| R-43 | S | Met | M8 plug-in test |
| R-50 | S | Met | M9 |
| R-51 | S | Met | M9 |
| R-52 | S | Met | M9; Replace and Disabled in unit tests only |
| R-53 | S | Met | M9, G11: expression, rectangle and kind filters, Add Layer |
| R-54 | S | Met | G11: Bake selected, with preview, through the QGIS menu |
| R-55 | L | Not built | |
| R-60 | M | Met for single edits | G7, 10,000 objects: a live edit is visible in 0.5–1.1 s including the 0.3 s wait (freeze 0.2–0.7 s). A push that changes every object still takes about 17 s (G6) |
| R-61 | M | Met | 10,000 points: push about 11 s, pull about 5 s; progress and cancel (M8) |
| R-62 | M | **Not met** | work stays on the main thread without 50 ms slices; slow reads, writes and saves show staged progress; measured freezes are in the [user guide](USER-GUIDE.md#known-limits) |
| R-63 | M | Partly | timestamped logs and diagnostics export (M3, M8); most log lines carry no object UUID |
| R-64 | M | Met | unit tests in `tests/unit` |
| R-65 | M | Met | upgrade, uninstall, reinstall while Rhino runs (M10 install). **Not tried on a clean machine** |
| R-70 | S | Partly | test setup `.exe`, checked in throwaway folders and by G12; not tried on a clean machine, unsigned |

## Added after the first pass (2026-11-28)
Not separate requirements: height and vertical coordinate systems with Set and Change (G2); XY and Z accuracy (G3); anchoring the model on the map (G5); attribute tables for Grasshopper (G6); true arcs and arcify (G8); curve display accuracy in millimetres (G9).

## Release blockers
1. R-62 is **not met**, and the **Partly** must-requirements (R-05, R-22, R-63) need a fix or a user decision to accept them.
2. The [open licensing question](11-LICENSING.md#open-questions) about GPL and RhinoCommon is unanswered.
3. No clean-machine install and no hands-on test.
4. Licenses of code compiled into bundled binaries are unchecked ([notices](../THIRD_PARTY_NOTICES.md)).
5. No 4-hour session has been run, and the long stress run predates the 2026-11-28 changes.
