# 12 Market research

Desk research, 2026-11-28. No interviews, surveys or sales data. **It does not size the market or prove that anyone will pay.** "Page" means the page was read; "search" means only a search summary was seen, so confirm before relying on it.

## Summary
- We found **no maintained product that hosts Rhino inside QGIS**. A short search cannot prove that none exists.
- Getting GIS data into Rhino is already served, often **free**. "Import GIS data" is not a product.
- The possible difference is a **two-way live link with attributes and all Rhino geometry stored beside the GIS features**.
- The pain of attributes lost between QGIS and Rhino appears in forum threads, but the evidence is thin and partly old.

## Platforms

| Item | Fact | Source |
|---|---|---|
| QGIS users | Author's rough estimate: perhaps 500,000 or more weekly active, based on news-feed requests | [Gispo, Nov 2025](https://www.gispo.fi/en/blog/how-big-is-the-qgis-community-in-2025/) (page) |
| Rhino | **Rhino 9 is available**; commercial US$995, upgrade US$595 (promo US$395), student US$195 | [rhino3d.com/9](https://www.rhino3d.com/9/) (page) |
| Rhino 9 on Windows | only Windows 11 listed as supported Windows | [requirements](https://www.rhino3d.com/9/system-requirements) (page) |
| QGIS | free, open source; our target is 3.40 LTR; QGIS 4 / Qt6 migration is a risk | [08](08-VERIFICATION.md#risks) |
| Overlap of Rhino and QGIS users | **unknown**, and the most important missing number | |

## Alternatives

| Product | What it does | Live two-way with QGIS? | Price / license | Evidence |
|---|---|---|---|---|
| File exchange (SHP, GeoJSON, DXF, DGN) | manual transfer | no | free | users report losing attributes in DXF |
| [Speckle](https://github.com/specklesystems/speckle-qgis) | hosted/self-hosted AEC data exchange | not a hosted link | free tier; paid plans quoted ([search](https://osarch.org/2026/01/21/speckle-announces-project-and-usage-based-plans/)) | legacy QGIS connector repo **archived May 12, 2026** (page); it points to newer repos; a current QGIS connector was not confirmed |
| [Heron](https://github.com/blueherongis/Heron) | GDAL-based GIS import and more in Grasshopper | no | listed free (search) | vendor listing refused automated reading |
| [ShrimpGIS](https://www.food4rhino.com/en/app/shrimpgis) | Shapefile/GeoJSON in Grasshopper | no | listed free (search) | |
| [GHopperGIS](https://www.food4rhino.com/en/app/ghoppergis) | GDAL vector/raster | no | free non-commercial (search) | |
| [@it](https://www.food4rhino.com/en/app/it), Urbano, Gismo | GIS/site data for Grasshopper | no link found | varies; some not checked | search |
| [CityEngine for Rhino](https://github.com/Esri/cityengine_for_rhino) | procedural rules in Rhino | no | CityEngine SDK terms | search |
| [Rhino.Inside-ArcGIS-Pro](https://github.com/nicoazel/Rhino.Inside-ArcGIS-Pro) | Rhino inside **ArcGIS Pro**, paired layers | ArcGIS, not QGIS | MIT, alpha; needs ArcGIS Pro | page |
| [Rhino.Inside.Revit](https://www.rhino3d.com/inside/revit/1.0/) | Rhino inside Revit | BIM, not GIS | McNeel project | our UX reference |

## Demand signals
| Signal | Date | Strength |
|---|---|---|
| [User wants QGIS attributes in Rhino](https://discourse.mcneel.com/t/export-file-from-qgis-with-data-associated/131572) | 2021 | one request; workarounds offered |
| [Asks for Rhino.Inside QGIS](https://discourse.mcneel.com/t/rhino-inside-qgis/108198) | 2020–21 | small thread, no result |
| [Keeping layer information from Shapefile](https://discourse.mcneel.com/t/how-to-retain-layer-information-in-shapefile-to-rhino/177488) | search | one user |
| Several GIS plugins exist for Grasshopper | | interest in GIS data, not proof of paying demand |
| Another developer built the ArcGIS Pro equivalent | current | someone sees value in the pattern |

## Likely users (hypotheses)

| Segment | Job | What would matter | Doubt |
|---|---|---|---|
| Urban design and planning studios | massing on real parcels, report metrics to GIS | live attributes, area and volume write-back | may accept file exchange |
| Landscape architects | terrain and site design | raster/DEM (currently L) | **our plan covers terrain late** |
| Computational design teams | Grasshopper on city data | components, tracking | strong free import tools |
| Municipal 3D city and zoning teams | envelopes tied to records | attribute integrity, audit | many use Esri; may need PostGIS (non-goal) |
| Universities | teaching and research | price, easy install | low budgets |
| Infrastructure and survey | CAD/GIS handoff | accuracy, vertical datums (non-goal) | may need more than v1.0 |

## Positioning (draft)
"Design in Rhino, keep your GIS data: a live, two-way link where every object keeps its attributes."

Possible strengths: two-way live editing · attribute list on both sides · Brep and SubD stored with GIS features · Grasshopper on live layers.
Weaknesses: Windows only · needs a paid Rhino · shape editing of complex geometry only in Rhino · new and unproven · [licensing limits](11-LICENSING.md).

## Pricing
No willingness-to-pay data exists. **Do not set a price yet.** Reference points: Rhino US$995; many Grasshopper GIS tools free. Candidate models, subject to [licensing](11-LICENSING.md): paid support and builds of open source; paid proprietary Rhino-side program (needs option B); sponsorship or funded development; consulting.

## Strategic risks
- Rhino 9 is out while we target Rhino 8. See Q-08.
- A newer Speckle QGIS connector, McNeel or someone else could close the gap.
- The overlap audience may be small.
- Support cost across QGIS, Rhino, .NET and plugin combinations.

## Validate before investing in selling
1. Interview 10–15 people who use both Rhino and QGIS (or tried to). Ask for their last real project and workaround, not opinions on our idea.
2. Show a short demo after M4 and again after M7.
3. Test commitment: pilot sign-ups, then paid pilots or letters of intent.
4. Ask whether they need Rhino 9, PostGIS, terrain or ArcGIS.
5. Suggested continue signal (our proposal, not a benchmark): at least 5 weekly pilot users and 3 willing to pay.
6. Check McNeel's forum, Food4Rhino and the QGIS plugin repository again for competitors before release.
