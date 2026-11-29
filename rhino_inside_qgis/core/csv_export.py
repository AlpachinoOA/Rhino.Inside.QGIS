"""CSV export of the attribute list and values (R-26)."""
import csv

_FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(value) -> str:
    """Stops spreadsheet programs from running a cell as a formula. Plain numbers stay."""
    text = "" if value is None else str(value)
    if text.startswith(_FORMULA_STARTS):
        try:
            float(text)
        except ValueError:
            return "'" + text
    return text


def write_csv(path, header, rows) -> None:
    # utf-8 with BOM so that spreadsheet programs read non-ASCII text correctly
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow([safe_cell(v) for v in header])
        writer.writerows([safe_cell(v) for v in row] for row in rows)
