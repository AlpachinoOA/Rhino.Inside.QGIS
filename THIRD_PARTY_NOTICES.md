# Third-party notices

Update with every dependency change. Licenses come from installed package metadata (2026-11-28). A license text is now present for every bundled package. **Still open before release:** check the contents of bundled binaries and code compiled into them ([11](docs/11-LICENSING.md#third-party-packages)).

Bundled in the plugin ZIP under `rhino_inside_qgis/vendor/` (installed in `vendor/` for development, not committed). Versions and hashes: [requirements](spikes/requirements-m1.txt). Where the wheel ships a license text, it is in that package's `.dist-info` folder.

| Package | Version | License | License text in wheel |
|---|---|---|---|
| rhinoinside (includes resolver DLLs) | 0.8.2 | MIT | yes |
| pythonnet | 3.0.5 | MIT | no: [added](licenses/pythonnet-LICENSE.txt), from tag [v3.0.5](https://github.com/pythonnet/pythonnet/blob/v3.0.5/LICENSE) |
| clr_loader | 0.2.10 | MIT | no: [added](licenses/clr_loader-LICENSE.txt), from tag [v0.2.10](https://github.com/pythonnet/clr-loader/blob/v0.2.10/LICENSE) |
| cffi | 2.1.1 | MIT-0 | yes |
| pycparser | 3.12 | BSD-3-Clause | yes |
| dnfile | 0.15.1 | MIT | yes |
| pefile | 2024.8.26 | MIT | yes |

Required on the user's machine and **never redistributed**: Rhino 8 with RhinoCommon (McNeel, proprietary), QGIS (GPL) with PyQt, .NET Desktop Runtime.

## Adapted source
| Source | License | What was adapted |
|---|---|---|
| DayKit (the user's own project) | MIT | the Rhino panel's palette and drawn controls (`dotnet/RhinoQgis.Rhino/Skin.cs`) |
