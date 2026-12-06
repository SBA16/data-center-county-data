from pathlib import Path
from urllib.request import Request, urlopen
from zipfile import ZipFile
from io import BytesIO
from openpyxl import Workbook, load_workbook

# PILOT SETTINGS
YEARS = list(range(2017, 2026))
COUNTIES = {"48027": "TEMP"}

OUTPUT = Path("qcew_results_TEMP.xlsx")

CORE = [
    "Area Code", "Annual Average Employment",
    "Annual Total Wages", "Annual Average Pay",
]


def norm(value):
    """Normalize a cell to a clean string; 10.0 -> '10', None -> ''."""
    if value is None:
        return ""
    text = str(value).strip()
    if text.endswith(".0"):
        text = text[:-2]
    return text


def to_number(value):
    """Return int/float if the cell is numeric text, else the value unchanged."""
    if isinstance(value, str):
        text = value.strip().replace(",", "")
        try:
            return int(text)
        except ValueError:
            try:
                return float(text)
            except ValueError:
                return value
    return value


def find_sheet_and_headers(wb, max_scan=30):
    """Return (worksheet, header_names, row_iterator) for the first sheet
    whose top rows contain every core column."""
    seen = {}
    for ws in wb.worksheets:
        rows = ws.iter_rows(values_only=True)
        preview = []
        for i, row in enumerate(rows):
            if i >= max_scan:
                break
            headers = [" ".join(str(v).split()) if v is not None else "" for v in row]
            if len(preview) < 8:
                preview.append([h for h in headers if h])
            if all(name in headers for name in CORE):
                return ws, headers, rows
        seen[ws.title] = preview
    detail = "\n".join(f"  {k}: {v}" for k, v in seen.items())
    raise ValueError(
        f"No sheet has all core columns {CORE}. First rows seen:\n{detail}"
    )


def build_filters(columns):
    """Prefer code columns; fall back to title columns. Qtr only if present."""
    checks = []

    if "Own" in columns:
        checks.append(("Own", lambda v: v == "0"))
    elif "Ownership" in columns:
        checks.append(("Ownership", lambda v: v.lower() == "total covered"))
    else:
        raise ValueError(f"No Own or Ownership column. Headers: {list(columns)}")

    if "NAICS" in columns:
        checks.append(("NAICS", lambda v: v == "10"))
    elif "Industry" in columns:
        checks.append(("Industry", lambda v: "total, all industries" in v.lower()))
    else:
        raise ValueError(f"No NAICS or Industry column. Headers: {list(columns)}")

    if "Qtr" in columns:
        checks.append(("Qtr", lambda v: v.upper() == "A"))

    print("Filters:", [name for name, _ in checks])
    return checks


def extract(wb, year, url):
    ws, headers, rows = find_sheet_and_headers(wb)
    print(f"Sheet: {ws.title}")
    print(f"Headers: {[h for h in headers if h]}")
    columns = {name: i for i, name in enumerate(headers) if name}
    checks = build_filters(columns)
    needed = max(
        [columns[n] for n in CORE] + [columns[name] for name, _ in checks]
    )
    out = []

    for row in rows:
        if not row or len(row) <= needed:
            continue

        fips = norm(row[columns["Area Code"]]).zfill(5)
        if fips not in COUNTIES:
            continue
        if not all(test(norm(row[columns[name]])) for name, test in checks):
            continue

        employment = to_number(row[columns["Annual Average Employment"]])
        if not isinstance(employment, (int, float)) or employment <= 0:
            print(f"WARNING: {fips} {year} employment is {employment!r} "
                  f"(suppressed or zero?)")

        out.append({
            "Site_ID": COUNTIES[fips],
            "County_FIPS": fips,
            "Year": year,
            "Employment": employment,
            "Total_Wages": to_number(row[columns["Annual Total Wages"]]),
            "Average_Annual_Pay": to_number(row[columns["Annual Average Pay"]]),
            "Source_URL": url,
        })
    return out


def main():
    results = []

    for year in YEARS:
        print(f"Downloading QCEW {year}...")

        url = (
            f"https://data.bls.gov/cew/data/files/"
            f"{year}/xls/{year}_all_county_high_level.zip"
        )

        request = Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urlopen(request, timeout=120) as response:
            zip_data = BytesIO(response.read())

        with ZipFile(zip_data) as archive:
            expected = f"allhlcn{str(year)[-2:]}.xlsx"

            matches = [
                name for name in archive.namelist()
                if Path(name).name.lower() == expected
            ]

            if len(matches) != 1:
                raise ValueError(
                    f"Expected {expected}, found: {archive.namelist()}"
                )

            with archive.open(matches[0]) as excel_file:
                wb = load_workbook(
                    BytesIO(excel_file.read()),
                    read_only=True,
                    data_only=True,
                )
                try:
                    results.extend(extract(wb, year, url))
                finally:
                    wb.close()

    if len(results) != len(YEARS) * len(COUNTIES):
        raise ValueError(
            f"Expected {len(YEARS) * len(COUNTIES)} rows; "
            f"found {len(results)}. Check filters."
        )

    out_wb = Workbook()
    out_ws = out_wb.active
    out_ws.title = "QCEW"
    fields = list(results[0].keys())
    out_ws.append(fields)
    for record in results:
        out_ws.append([record[f] for f in fields])
    for col, name in enumerate(fields, start=1):
        width = max(len(name), *(len(str(r[name])) for r in results)) + 2
        out_ws.column_dimensions[out_ws.cell(row=1, column=col).column_letter].width = min(width, 60)
    out_wb.save(OUTPUT)

    for record in results:
        print(record)

    print(f"\nSaved: {OUTPUT.resolve()}")


if __name__ == "__main__":
    main()