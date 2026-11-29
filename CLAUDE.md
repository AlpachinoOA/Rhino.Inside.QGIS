# Agent entry point: Rhino.Inside.QGIS

## Current mode: BUILDING
Planning ended on 2026-11-28 (user decision). Build in milestone order. Ask before downloading or installing anything. Never install into Program Files.

## What this is
Rhino 8 and Grasshopper running inside QGIS, with a live two-way link for all Rhino geometry and its key-value attributes, and a UI on both sides.

## Read in this order
1. `README.md`: overview, decisions, glossary
2. `docs/01-REQUIREMENTS.md`: what must be built (`R-xx`)
3. `docs/02-ARCHITECTURE.md`: processes, modules, interfaces
4. `docs/03-GEOMETRY.md`: every geometry type and its storage
5. `docs/04-ATTRIBUTES.md`: key-value pairs and the attribute list
6. `docs/05-SYNC.md`: identity, events, conflicts, persistence
7. `docs/06-UI.md`: QGIS and Rhino interfaces
8. `docs/07-MILESTONES.md`: build order, tasks, acceptance tests, **progress tracker**
9. `docs/08-VERIFICATION.md`: unproven assumptions (`V-xx`) and risks
10. `docs/09-GRASSHOPPER.md`: components and tracking (read before M9)
11. `docs/10-INSTALLER.md`: final `.exe`; read its rules for earlier milestones
12. `docs/11-LICENSING.md`: **follow its sellability rules in all code**
13. `docs/12-MARKET.md`: market context
14. `docs/13-TRACEABILITY.md`: requirement status and release blockers
15. `docs/USER-GUIDE.md`: keep in step with behaviour changes

## How to start work
Open the tracker in `docs/07-MILESTONES.md`, take the first unfinished milestone, and read the `V-xx` items it lists.

## Rules
- Never treat a `V-xx` item as fact until its result is recorded in `docs/08-VERIFICATION.md`.
- If a result contradicts the design, update the affected spec before writing more code.
- Do not skip a milestone gate. M1 and M2 decide whether the in-process route survives.
- Follow the [sellability rules](docs/11-LICENSING.md#sellability-rules-apply-from-now): permissive dependencies only, no copied copyleft or unclear code, never ship Rhino files, keep `THIRD_PARTY_NOTICES.md` current, add no project license yet.
- Working mode (user, 2026-11-28): keep going through milestones; hands-on testing happens at the end. Verify automatically and never record untested things as tested.
- Priority (user, 2026-11-28): a polished product; business model decided later.
- `core/` must not import `qgis`, `PyQt`, `clr` or `Rhino`.
- Never write directly to a QGIS data provider; use the layer edit buffer.
- Never lose geometry or attributes silently. Report it in the Issues list.
- Each fact lives in one document. Link to it instead of copying it.
