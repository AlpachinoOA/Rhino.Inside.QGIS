# 11 Licensing and sellability (V-11)

Reviewed 2026-11-28 from the sources below. **This is an engineering review, not legal advice.** Get a lawyer's opinion, and McNeel's answer in writing, before selling or distributing anything.

## Short answer

| Question | Answer |
|---|---|
| Can we sell it? | Selling is not forbidden by what we read |
| Can the whole product be **closed source**? | **Not safely with the current design.** Do not assume it |
| Do the bundled Python packages block selling? | No. Their metadata shows permissive licenses |
| May we ship Rhino or RhinoCommon? | No |
| Do customers need Rhino? | Yes, each with their own license (McNeel forum statement) |

## Findings

### QGIS and PyQt: the main constraint
- The [QGIS.org blog (2016)](https://blog.qgis.org/2016/05/29/licensing-requirements-for-qgis-plugins/) says plugins distributed through plugins.qgis.org must be GPL v2 or later with source available, and that selling is allowed if each purchaser gets the source under the same license as QGIS. A search summary indicates it applies this to other repositories too; confirm in the post.
- The [GPL FAQ](https://www.gnu.org/licenses/gpl-faq.html) says charging money is allowed. A buyer of GPL software may also redistribute it, so **per-seat restrictions on GPL code are not enforceable**.
- The same FAQ distinguishes plug-ins that share function calls and data structures (generally one combined program) from separate programs communicating at arm's length (pipes, sockets). Only part of the page was read verbatim; this point comes from a summary of the rest.
- PyQt is dual licensed. [Riverbank's FAQ](https://riverbankcomputing.com/commercial/license-faq) requires a commercial license for GPL-incompatible products. Buying one would **not** remove QGIS's own GPL terms.

### GPL plus proprietary RhinoCommon: unresolved
Our design combines, in one process, a plugin that uses GPL QGIS with proprietary RhinoCommon. GPL code linked with GPL-incompatible libraries normally needs an exception from the copyright holders. We found no such QGIS exception, but did not search the QGIS sources or ask the project. This can affect **distribution even as open source**. It needs legal advice.

### Publishing on plugins.qgis.org
The [publishing rules](https://plugins.qgis.org/docs/publish) require GPL v2+ compatibility, a public repository and tracker, respect for dependency licenses, a 25 MB limit and **no binaries**. Our design ships `.pyd` and `.dll` files, so plan to distribute through our own [installer](10-INSTALLER.md), not the official repository. Using our own channel does not remove GPL duties.

### McNeel
- The [EULA](https://www.rhino3d.com/eula/) (page dated March 6, 2026) forbids distributing any portion of the software or accompanying materials and ties use to licensed machines and users. The reviewed text did not mention Rhino.Inside or embedding.
- McNeel's [rhino.inside](https://github.com/mcneel/rhino.inside) samples and [rhino.inside-cpython](https://github.com/mcneel/rhino.inside-cpython) are MIT. That covers their code, not Rhino.
- A [2021 forum reply](https://discourse.mcneel.com/t/explanation-of-licensing/126175) from McNeel says each user of a Rhino.Inside product needs a licensed Rhino installation.
- A [2026 forum thread](https://discourse.mcneel.com/t/does-rhino-inside-use-the-same-licensing-scheme-as-rhino-compute/221976) quotes an earlier McNeel post: the normal licensing applies in the same user context; Windows Server and containers need core-hour billing. **No server or cloud product** without a separate review.
- Forum replies are not contract terms.

### Third-party packages
See [THIRD_PARTY_NOTICES](../THIRD_PARTY_NOTICES.md). Source: installed package metadata. Before release, include full license texts (some wheels ship none), check the licenses of the resolver DLLs and of transitive or compiled-in code (for example libffi in `cffi`).

### Our own code
Current code is three spike scripts in `spikes/`, written for this project, with no code pasted from another project. `m1_load.py` follows the load sequence of `rhinoinside` (MIT) and loads its resolver DLL. It imports PyQGIS, so assume GPL terms would apply if it were distributed. Spikes are not product code and will not ship. Much of this repository is AI-generated: ask the lawyer how that affects copyright ownership.

**No one can currently guarantee that all of the codebase is sellable as closed source.** What we can do is keep the options open.

## Business options

| Option | Shape | Closed value | Cost |
|---|---|---|---|
| A. Open core, paid product | All GPL; sell installer, support, updates, training | none | simplest technically; buyers may redistribute; GPL/RhinoCommon question remains |
| B. Two programs | Open GPL QGIS plugin; separate proprietary Rhino-side program (sync, UI, Grasshopper) over a documented pipe protocol | most of the product, **if** legal review agrees they are separate | gives up the in-process design (fallback F-1) |
| C. In-process, closed C# assemblies | GPL Python adapter loads proprietary DLLs | uncertain | likely one combined program; do not rely on it |
| D. In-process, everything closed | | | conflicts with QGIS's stated position; **rejected** |

**Current decision (user, 2026-11-28):** decide the business model later; build a polished version now.
**Before M8 (user, 2026-11-28): stay in-process** (D-01 unchanged). The legal questions stay open; the sellability rules keep option B possible at extra cost.
**Recommendation:** continue in-process (D-01) but follow the rules below, so B remains affordable. Decide **before M8**, when the C# contracts are fixed.

## Sellability rules (apply from now)
1. Only permissive dependencies (MIT, BSD, Apache-2.0, similar). No GPL, LGPL, AGPL, non-commercial or unlicensed packages without user approval. QGIS and PyQt are the unavoidable platform exception.
2. Do not copy code from QGIS plugins, forums or repositories with unclear or copyleft licenses. MIT samples may be used only with the notice recorded.
3. Never ship Rhino files, including RhinoCommon.
4. `core/` imports no QGIS, PyQt, `clr` or Rhino. Its inputs and outputs are **serializable plain data**, so it can move to another process or be rewritten in C#.
5. Keep QGIS-dependent code thin, in `qgis_adapter/` and `ui_qgis/`. The adapter talks to the controller only through the [ports](02-ARCHITECTURE.md#ports-interfaces-in-coreportspy).
6. Update THIRD_PARTY_NOTICES with every dependency change.
7. Add no project license file and publish no code until the business model is chosen. **Open conflict (2026-11-29):** the owner created the private GitHub repository with a GPL-3 `LICENSE` and asked for the code to be pushed there. The file was left as it is; whether GPL-3 is intended is the owner's decision, and it affects the sellability points above.
8. Before accepting outside contributors, require a written contributor agreement.

These rules preserve choices; they do not make code closed-source compatible by themselves. Code running in the same process as the GPL plugin may be treated as combined with it.

## Questions to send
**McNeel:** Is a commercial product that hosts Rhino 8/9 inside QGIS via Rhino.Inside allowed? May we redistribute the resolver assemblies? Any conditions for QGIS (GPL) hosts? Which license types work?
**Lawyer:** Is the in-process plugin distributable at all with GPL QGIS and proprietary RhinoCommon? Does option B create separate programs, given how much data the two exchange? What must be released under GPL? Does AI authorship affect ownership?
