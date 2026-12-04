# 10 Installer (.exe)

Final delivery is a Windows setup `.exe`, built in M11, **after** the product works from a plugin ZIP. Nothing here is built earlier, but earlier milestones must keep it possible.

It is an **installer**, not a standalone application: QGIS and Rhino 8 (with the user's own license) must already be installed. They and RhinoCommon are not bundled.

## As built (2026-11-28, test build)
This section wins over the design below where they differ.
- `python tools/build_installer.py` makes `dist/RhinoInsideQGIS-Setup-<version>.exe`: a wizard (`installer/Setup.cs`, compiled with the C# compiler of Windows' .NET Framework; nothing downloaded) holding the plugin ZIP and a **Rhino package** (`.yak`, built offline by Rhino's `Yak.exe`) with the `.rhp` and `.gha`.
- Per user, no administrator rights. Install pages: welcome and detection, components and QGIS profiles, ready, progress, finish. Uninstall: confirm, progress, finish.

| Installs | Where | Uninstall |
|---|---|---|
| QGIS plugin, switched on (one line in `QGIS3.ini`) | chosen profiles | folder, the plugin's binary copies, the line |
| Rhino plug-in, Grasshopper components and the map-file library (SharpProj with PROJ and `proj.db`, SQLite) | Rhino package `rhino-inside-qgis`, with `Yak.exe install <local file>` (as DayKit does) | `Yak.exe uninstall` |
| Guide, notices, licenses, examples, uninstaller | `%LOCALAPPDATA%\Programs\Rhino.Inside.QGIS` | these files; the folder only if nothing else is in it |
| Shortcuts: guide, examples, uninstall | Start menu | removed |
| Entry in Settings → Apps | `HKCU\...\Uninstall\RhinoInsideQGIS` | removed |

- Needs QGIS 3.40+ for the plugin and Rhino 8.12+ for the package (Yak tags the package with the RhinoCommon release it was built against). Refuses while QGIS or Rhino runs. If Windows will not rename the new folder (another program holds a file in it), setup retries for about 10 s, then copies the files. Upgrades by unpacking beside and swapping; refuses a downgrade unless allowed. What was installed is recorded step by step, so a half-finished setup can be uninstalled or repeated.
- An earlier registration of **this plug-in's own ID** (such as a developer's) is removed before the package is installed, so the two cannot compete. The QGIS plugin loads the registered or packaged `.rhp` by ID before trying its own copy, and does not reload Grasshopper components that are already there.
- **Updates** (`installer/Updates.cs`, `rhino_inside_qgis/core/updates.py`, `app/updater.py`): the wizard asks `api.github.com` in the background for the latest release and, if newer, shows a banner on the Welcome page that downloads that setup instead. The QGIS plugin asks once a day (option in Settings) and shows the green *Update available* button; it starts the new setup with `/wait-for-pid`. Only a setup named `RhinoInsideQGIS-Setup-<version>.exe` whose version is the release's, from GitHub's own https hosts, with a size and SHA-256 that GitHub names, is offered; a download that differs in size or hash is deleted and never run. Drafts and prereleases are ignored. **A private repository answers 404, so there is nothing to find until the repository's releases are public.** Test switches: `/check-update`, `/fetch-update=DIR`, `/update-url=`, `/current-version=`; normal switches: `/no-update-check`, `/wait-for-pid=N`.
- Switches: `/silent`, `/profiles=a,b`, `/no-qgis`, `/no-rhino`, `/no-enable`, `/uninstall`, `/allow-downgrade`, `/force`; exit codes 0 done, 1 failed, 2 unsupported, 3 QGIS or Rhino running, 4 bad switch. Test switches: `/profiles-root=`, `/install-dir=`, `/start-menu=`, `/yak=`, `/registry-root=`, `/no-registry`, `/ignore-running`, `/log=`, `/screenshot=`, `/page=`.
- **Verified** (`tests/installer/test_setup.py`, 30 checks) with throwaway folders, a test registry branch and a stand-in for `Yak.exe`; wizard pages viewed as pictures; the installed QGIS plugin works end to end (`tests/e2e/g12_gui.py`, without the Rhino package).
- **Verified on the developer PC (2026-11-29 to 12-04):** the real `Yak.exe` installing the package, Rhino loading it on .NET Core (inside QGIS) and Rhino on .NET Framework skipping it without an error, the real registry entry, Start menu and a silent install, a first start after a fresh install, a profile path with non-ASCII letters and spaces, and a very long one. **Not verified:** clicking through the wizard by hand, a machine that has never had a Rhino.Inside.QGIS build on it, Rhino older than 8.32, QGIS other than 3.40.15. Not code-signed.

## Payload and destinations (verify in V-25)

| Component | Destination |
|---|---|
| QGIS plugin | `%APPDATA%\QGIS\QGIS3\profiles\<profile>\python\plugins\rhino_inside_qgis` |
| Pinned Python dependencies and resolver DLLs | the plugin's `vendor/` |
| `RhinoQgis.Contracts`, `RhinoQgis.rhp`, `RhinoQgis.gha` | one versioned folder or a Yak package, so each assembly loads once |
| Examples, licenses (the user guide stays in the repository: removed from setup on 2026-11-29) | install folder |

## Notes from the build
- The plugin copies its binaries to `<QGIS profile>/rhino_inside_qgis/runtime/` and loads them from there; the `.rhp` copy has a fixed path. Uninstall should offer to remove that folder.
- The `.gha` is currently loaded per session through a non-public Grasshopper method; the installer should install it (Grasshopper Libraries or a Yak package).
- Rhino records the path of a loaded `.rhp`: install it in a stable folder.

## Installer behavior
- Per-user, no administrator rights if the destinations allow.
- Detect QGIS versions, profiles, Rhino 8 version and .NET runtime; show results; let the user pick profiles; block unsupported combinations with the reason.
- Require QGIS and Rhino to be closed.
- Offer links for missing prerequisites; download or install nothing silently.
- Silent switches for deployment.
- Upgrade in place; keep user settings; block downgrade over a newer link schema without warning.
- Uninstall removes only what it installed, never user GeoPackages or `.3dm` files.
- Version number shared by all components; mismatches are detected at startup.

## Choices for M11
Tool: Inno Setup is the first candidate; WiX/MSI if managed deployment is needed. Code signing is recommended to reduce Windows SmartScreen warnings and needs a certificate (user decision, Q-07). Distribution terms depend on V-11.

Licensing limits what may be distributed: see [11](11-LICENSING.md).

## Rules for earlier milestones
No hard-coded developer paths · no writes to Program Files · all paths resolved from the plugin location or settings · single version source · dependency versions, hashes and licenses recorded.
