# 11 Licensing (V-11)

**This project is free and open source under GPL-3.0** ([LICENSE](../LICENSE); decided by the owner, 2026-11-29). This page is an engineering review, not legal advice.

## Rules
1. Dependencies must be compatible with GPL-3.0. Prefer permissive ones (MIT, BSD, Apache-2.0). Ask the user before adding any dependency.
2. Do not copy code without a clear, compatible licence. Record any adapted source in [THIRD_PARTY_NOTICES](../THIRD_PARTY_NOTICES.md).
3. Never ship Rhino files, including RhinoCommon. Rhino's [EULA](https://www.rhino3d.com/eula/) (read in its March 6, 2026 version) forbids redistributing them.
4. Update THIRD_PARTY_NOTICES with every dependency change.
5. `core/` imports no QGIS, PyQt, `clr` or Rhino; its inputs and outputs are plain data (see [ports](02-ARCHITECTURE.md#ports-interfaces-in-coreportspy)).

## Third-party packages
Bundled packages and their licences are in [THIRD_PARTY_NOTICES](../THIRD_PARTY_NOTICES.md), taken from installed package metadata. Before a release, check the licences of the resolver DLLs and of code compiled into bundled binaries (for example libffi in `cffi`).

## Open questions
- **GPL and RhinoCommon.** The plugin runs in one process with GPL QGIS and loads RhinoCommon, which is not GPL-compatible. GPL code combined with such a library normally needs an exception from the copyright holders. We found no such QGIS exception, but did not search the QGIS sources or ask the project. This matters for distribution even though the project is free; get advice before publishing releases. See the [GPL FAQ](https://www.gnu.org/licenses/gpl-faq.html).
- **plugins.qgis.org.** Its [publishing rules](https://plugins.qgis.org/docs/publish) ask for GPL v2+ compatibility and **no binaries**. This project ships binaries, so it is distributed through its own [installer](10-INSTALLER.md).

## What users need
Each user needs their own licensed Rhino installation (McNeel's [forum statement](https://discourse.mcneel.com/t/explanation-of-licensing/126175); forum replies are not contract terms). Server or cloud use of Rhino has different terms and is out of scope.
