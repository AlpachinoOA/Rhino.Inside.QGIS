# 04 Attributes: key-value pairs and the attribute list

## Sources

| Scope | Rhino API | QGIS side | Key in the core |
|---|---|---|---|
| Object user text (primary) | `obj.Attributes.GetUserStrings` | one field per key | the key |
| Geometry user text | `obj.Geometry.GetUserStrings` | one field per key | `@geometry:key` |
| Object properties (opt-in per layer) | name, layer, color, material, linetype, visible, locked, length, area, volume | field `rhino_<name>` | `@property:name` |
| [Layer and document text](#layer-and-document-text) | `layer.SetUserString`, `doc.Strings` | table `rhino_texts` | the key |
| QGIS fields | become object user text | | |

Geometry text survives a reshape from QGIS. Rhino does not allow editing it on block instances (reported).

## Layer and document text
The non-spatial table `rhino_texts` ("Rhino layer and document text") has one row per `target`, `key`, `value`. `target` is `document` or `layer:<full path>` of a linked layer. Each target syncs like one object without geometry (`core/texts.py`): per-key merge from the first sync, conflicts, live link and baselines all apply.

## Attribute list (the schema registry)
Stored in `rq_schema`, one entry per linked layer and key (`core/schema.py`). This is the **attribute list** shown in both UIs (R-21).

| Column | Meaning |
|---|---|
| attr_id | stable UUID |
| table | linked layer |
| key | exact original Rhino key, with its scope prefix |
| field | QGIS field name; empty while a new Rhino key is pending |
| type | text, integer, int64, real, bool, date, datetime, json |
| status | active / pending / orphaned |
| direction | both / to_qgis / to_rhino / ignore |
| alias, unit | shown as the QGIS field alias |
| description, order | shown and used in the attribute list |
| required, allowed | QGIS soft constraint and value list; values breaking them still sync and are reported (`W_VALUE_RULE`) |
| default | QGIS default for new features |

**One-way keys:** a change on the source side always travels, without a conflict. An edit on the receiving side stays there and is counted as drift; it is overwritten by the next source change.

**Pending** has two forms. A new **Rhino key** has no field; its values are stored with the features and keep syncing, so nothing is lost before approval. A new **QGIS field** is not sent until approved.

**Orphaned** (its field is missing) is not synced in either direction. When the field was deleted with QGIS's layer editing and **saved**, the next sync (at once when live) removes the key from the Rhino objects of that layer, after a backup of the link file; see [Deletes](#deletes). A field that goes missing any other way never deletes Rhino data.

Derived, not stored: number of objects, distinct count, sample values, invalid count, suggested type.

## Original text
Stored per feature in `rq_meta` → `raw` → attr_id = `{"t": original, "v": what the field showed}`. It is used when the field cannot show Rhino's text exactly: `007` or `1.50` in a number field, invalid text, an empty string, a pending key. It stays authoritative until the field changes. GeoPackage returns date-times converted to UTC, so date-times always keep the original and are compared as instants.

## Key to field naming
- Preserve the original key in `rq_schema`; it is what Rhino receives.
- The field name equals the key when valid and unique.
- Reserve the `rq_` prefix and `fid`, plus provider-reserved names (such as the geometry column).
- **Rhino user-text keys ignore case** (verified): `name` and `Name` are one key, so adding or renaming to a case twin is refused. A suffix (`_2`) is still needed when a key meets a reserved or existing field name.
- Replace characters the provider rejects; keep the original as alias.
- Rhino keys containing `\` form a hierarchy in Rhino's user text. Keep them verbatim; the UI may group them.
- The mapping is persisted and never recalculated differently.
- User keys starting with `rq_` are reported and left untouched in Rhino.

## Types
Rhino user text is a **string**. The type belongs to the registry.

| Type | Canonical text in Rhino | Parse rule |
|---|---|---|
| text | as is | |
| integer, int64 | `-123` | invariant culture, range checked |
| real | `.` decimal, shortest round-trip form | reject NaN and infinity |
| bool | `true` / `false` | accept `1/0`, `yes/no` on input |
| date | `YYYY-MM-DD` | ISO 8601 |
| datetime | ISO 8601 with offset when known | |
| json | compact JSON | must parse |

- **Inference** (new keys): default to `text`. Suggest a stronger type only when every sample matches, and apply it only on user approval. Leading zeros (`007`), long digit strings and ambiguous dates stay text.
- **Formatting is preserved** for values nobody changed ([original text](#original-text)), so `1.50` is not rewritten as `1.5`.
- **Invalid value** (e.g. `abc` in an integer key): keep the Rhino text as original text, set the field to NULL, add an Issue, and offer fix, change type to text, or revert. Never overwrite the Rhino value with NULL.

## Null, empty and missing
A QGIS layer gives every feature every field; Rhino objects have only their own keys.

| QGIS | Rhino |
|---|---|
| NULL (and no invalid-value record) | key absent |
| empty string | Rhino **drops** empty user text (verified): QGIS keeps `""`, Rhino has no key, and the per-side baseline stops it bouncing |
| value | key present |

A QGIS default value on a new feature is a normal value and is written to Rhino.

## Schema changes (R-22)
Every change shows a preview with affected object counts, and is applied as one transaction.

| Action | Effect |
|---|---|
| Add key | new field; objects gain the key only when a value exists |
| Rename | registry + field + all Rhino objects; refuse on collision |
| Delete | choose: delete both sides / stop syncing (keep data) |
| Retype | validate all values first; list failures; never truncate |
| Ignore | stays on its side, no transfer. The last synced value is forgotten, so resuming shows differences as conflicts |
| Merge keys | move one key's values into another of the same layer; choose which wins where an object has both |

- **New key discovered** in Rhino: policy per link, `ask` (default: pending, values kept in `rq_raw`) or `auto-add as text`.
- **New field added in QGIS:** pending or auto-add under the same policy.
## Deletes
Decided 2026-11-29 after hands-on use: a delete must show on both sides.
- **QGIS field deleted and saved:** the key leaves the Rhino objects of that layer and the key list (Rhino's Undo restores the values there). Keys that Rhino computes, one-way Rhino-to-QGIS keys and ignored keys leave Rhino unchanged. With locked or hidden objects nothing is removed and it is reported. Unsaved deletions do nothing yet.
- **Rhino key removed from every object of a layer:** its field is removed from QGIS. Only for plain text keys with no settings and two-way sync; a key set up on purpose (type, alias, required, default, permitted values, unit, description) stays. Clearing it on some objects only empties those cells. With unsaved QGIS edits the field goes after they are saved.
- **New:** a Rhino key becomes a field, and a QGIS field becomes a key once it has a value (Rhino stores no empty user text); the panel already lists it for selected objects. This follows the link's new-key setting, now "add automatically" by default.
Checked by `tests/e2e/g23_gui.py`.

- **External changes** (field renamed or removed with QGIS tools or another program): detect on load and on layer signals, mark orphaned, and ask. Never infer a rename silently.
- Provider schema changes may not be undoable like feature edits and may require no uncommitted edits (V-17). Require a clean layer and make a GeoPackage backup first.

## Object properties
Added per layer in the attribute list. `name` is two-way. All others are computed by Rhino and **mirrored**: a QGIS edit is overwritten at the next sync. `layer` is display only: moving objects between Rhino layers from QGIS is not built. Lengths, areas and volumes are in metres, m² and m³; a property that does not apply (volume of an open surface) is absent.

## QGIS specifics
- Virtual, joined and expression fields: to_rhino only, read at sync time; a change in a joined table does not raise the layer's change signal, so manual refresh is needed.
- Binary and complex field types: ignore with Issue.
- Provider constraints (not null, unique) can reject a Rhino-origin value: report and keep the object unsynced. `unique` fields conflict with copied Rhino objects.
- Value maps and relations: sync the stored value, not the label.

## CSV export (R-26)
Export the registry, or a long-format dump `uuid, layer, key, value, type`. Escape cells starting with `= + - @` to prevent spreadsheet formula injection.
