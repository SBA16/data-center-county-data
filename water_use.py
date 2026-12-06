"""WATER USE (USGS): irrigation and public-supply water withdrawals for 9 counties.

Install: nothing extra (standard library only)
Run:     python3 collect_water_use.py

Source: USGS ScienceBase data release "1985 to 2015 county-level data" (doi 10.5066/P9TA1DI9).
Put these two files in the SAME FOLDER as this script (download them by hand from
https://www.sciencebase.gov/catalog/item/607607ffd34e018b3201cb92 ):
    IRRIGATION_FinalTable.txt
    PUBLICSUPPLY_FinalTable.txt
(The script tries to download them itself if they are missing, but USGS may block scripts.)

IMPORTANT: USGS estimates county water use only every FIVE years: 2000, 2005, 2010, 2015.
This is NOT an annual series. 2020 is not in this release; its rows say NOT_COLLECTED.

Measures (million gallons per day, Mgal/d, a daily average for that year, FRESH water only):
  water_irrigation_groundwater_mgd       IR.WGWFr  groundwater withdrawn for irrigation
  water_irrigation_surface_water_mgd     IR.WSWFr  surface water withdrawn for irrigation
  water_irrigation_withdrawals_mgd       sum of the two above (the file has no total column)
  water_public_supply_withdrawals_mgd    PS.WGWFr + PS.WSWFr (fresh groundwater + fresh surface water)

Outputs: water_use_data.csv (one row per county / year / measure) and water_use_notes.txt.
A blank Value always has a Data_Status saying why. Blank never means zero.
USGS marks each number with a method code (Method_Code column); NZZZ means a normal estimate.
"""
import csv
import io
import time
from pathlib import Path
from urllib.request import Request, urlopen

# ---------------------------------------------------------------- settings
SITES = {
    "41013": "PRIN", "32031": "RENO", "04013": "MESA", "48027": "TEMP",
    "19153": "ALTO", "37161": "FORC", "51117": "BOYD", "36063": "LOCK",
    "29047": "KCMO",
}
COUNTIES = list(SITES)
STATE_ABBR = {"41": "OR", "32": "NV", "04": "AZ", "48": "TX", "19": "IA",
              "37": "NC", "51": "VA", "36": "NY", "29": "MO"}
ABBR_TO_FIPS = {v: k for k, v in STATE_ABBR.items()}

HERE = Path(__file__).parent
OUTPUT = HERE / "water_use_data.csv"
NOTES = HERE / "water_use_notes.txt"

SB = "https://www.sciencebase.gov/catalog/file/get/607607ffd34e018b3201cb92?f=__disk__"
FILES = {
    "irrigation": {"name": "IRRIGATION_FinalTable.txt", "url": SB + "c1%2Fbd%2Fd9%2Fc1bdd949b619a45236493c83d791b47df20f24e4"},
    "public": {"name": "PUBLICSUPPLY_FinalTable.txt", "url": SB + "bd%2Ff6%2F58%2Fbdf658010e1cfa419ec357b7c5446a1d38f84f3d"},
}
LANDING = "https://www.sciencebase.gov/catalog/item/607607ffd34e018b3201cb92"
YEARS = [2000, 2005, 2010, 2015, 2020]
SOURCE_YEARS = {2000, 2005, 2010, 2015}

# (measure, definition, file, components). Components are source columns summed (all must be numbers).
MEASURES = [
    ("water_irrigation_groundwater_mgd", "Fresh groundwater withdrawn for irrigation", "irrigation", ["IR.WGWFr"]),
    ("water_irrigation_surface_water_mgd", "Fresh surface water withdrawn for irrigation", "irrigation", ["IR.WSWFr"]),
    ("water_irrigation_withdrawals_mgd", "Fresh water withdrawn for irrigation, total (groundwater + surface water)", "irrigation", ["IR.WGWFr", "IR.WSWFr"]),
    ("water_public_supply_withdrawals_mgd", "Fresh water withdrawn by public water supply systems (groundwater + surface water)", "public", ["PS.WGWFr", "PS.WSWFr"]),
]
UNITS = "million gallons per day (Mgal/d)"
TIME_BASIS = "single-year estimate, published every 5 years (NOT annual)"


# ---------------------------------------------------------------- helpers
def fetch_bytes(url):
    last = None
    for attempt in range(1, 4):
        try:
            print("Downloading:", url)
            request = Request(url, headers={
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
                "Accept": "text/plain,*/*"})
            with urlopen(request, timeout=120) as response:
                return response.read()
        except Exception as error:
            last = error
            print(f"  attempt {attempt} failed: {error}")
            time.sleep(2 * attempt)
    raise RuntimeError(f"Could not download {url}: {last}")


def to_float(value):
    text = str(value or "").strip().replace(",", "")
    if text in ("", "#N/A", "NA", "N/A", "-", "--"):
        return None
    try:
        return float(text)
    except ValueError:
        return None


def load_table(key):
    spec = FILES[key]
    path = HERE / spec["name"]
    if path.exists():
        print("Using file in this folder:", path.name)
        raw = path.read_bytes()
    else:
        try:
            raw = fetch_bytes(spec["url"])
        except RuntimeError as error:
            raise RuntimeError(f"{error}\n\nWORKAROUND: download {spec['name']} from {LANDING} and save it in "
                               f"the same folder as this script, then run again.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    if text.lstrip()[:15].lower().startswith(("<!doctype", "<html")):
        raise RuntimeError(f"{spec['name']} is a web page, not the data file. Delete it and download it by hand "
                           f"from {LANDING} (click the file name on that page).")
    reader = csv.DictReader(io.StringIO(text), delimiter="\t")
    header = [h.strip() for h in (reader.fieldnames or [])]
    reader.fieldnames = header
    need = {"Year", "Area.Number", "State", "Area.Name"}
    for _, _, f, comps in MEASURES:
        if f == key:
            need.update(comps)
            need.update(c + ".M" for c in comps)
    if key == "irrigation":
        need.add("Irrigation Type")
    missing = sorted(need - set(header))
    if missing:
        raise ValueError(f"{spec['name']} is missing expected columns {missing}. Columns found: {header}")
    return list(reader)


def row_fips(row):
    state = ABBR_TO_FIPS.get((row.get("State") or "").strip())
    number = (row.get("Area.Number") or "").strip()
    if state and number.isdigit():
        return state + number.zfill(3)
    return None


# ---------------------------------------------------------------- collection
def collect():
    tables = {k: load_table(k) for k in FILES}
    index = {"irrigation": {}, "public": {}}   # (fips, year) -> list of rows
    irrigation_types = set()
    for key, rows in tables.items():
        for row in rows:
            fips = row_fips(row)
            if fips not in SITES:
                continue
            year = to_float(row.get("Year"))
            if year is None:
                continue
            if key == "irrigation":
                irrigation_types.add((row.get("Irrigation Type") or "").strip())
                if (row.get("Irrigation Type") or "").strip().lower() != "total":
                    continue
            index[key].setdefault((fips, int(year)), []).append(row)

    records = {}
    for fips in COUNTIES:
        for year in YEARS:
            for measure, _, key, comps in MEASURES:
                rec = {"value": None, "county": "", "column": " + ".join(comps), "method": "",
                       "file": FILES[key]["name"], "url": LANDING}
                if year not in SOURCE_YEARS:
                    rec["status"] = "NOT_COLLECTED"
                    rec["file"] = rec["url"] = rec["column"] = ""
                else:
                    rows = index[key].get((fips, year), [])
                    if not rows:
                        rec["status"] = "COUNTY_YEAR_NOT_IN_FILE"
                    elif len(rows) > 1:
                        rec["status"] = "DUPLICATE_ROWS_IN_SOURCE"
                        rec["county"] = rows[0].get("Area.Name", "").strip()
                    else:
                        row = rows[0]
                        rec["county"] = (row.get("Area.Name") or "").strip()
                        vals = [to_float(row.get(c)) for c in comps]
                        rec["method"] = "; ".join(f"{c}={(row.get(c + '.M') or '').strip()}" for c in comps)
                        if all(v is not None for v in vals):
                            rec["value"] = round(sum(vals), 4)
                            rec["status"] = "OK"
                        else:
                            rec["status"] = "NA_IN_SOURCE"
                records[(fips, year, measure)] = rec
    return records, irrigation_types


# ---------------------------------------------------------------- output
def build_rows(records):
    rows = []
    for fips in COUNTIES:
        for year in YEARS:
            for measure, definition, key, comps in MEASURES:
                rec = records[(fips, year, measure)]
                rows.append({
                    "Site_ID": SITES[fips], "County_FIPS": fips, "State": STATE_ABBR[fips[:2]],
                    "County": rec["county"], "Year": year, "Domain": "water", "Measure": measure,
                    "Value": "" if rec["value"] is None else rec["value"],
                    "Units": UNITS, "Water_Type": "fresh",
                    "Data_Status": rec["status"], "Method_Code": rec["method"],
                    "Time_Basis": TIME_BASIS, "Metric_Definition": definition,
                    "Source_File": rec["file"], "Variable_or_Filter": rec["column"] + (
                        " (Irrigation Type = Total)" if key == "irrigation" and rec["column"] else ""),
                    "Source_URL": rec["url"],
                })
    return rows


def write_notes(records, types):
    out = ["WATER USE (USGS): SOURCE NOTES", "=" * 64, "",
           "Source: USGS ScienceBase release '1985 to 2015 county-level data' (doi 10.5066/P9TA1DI9).",
           "USGS estimates county water use only every 5 years. This is NOT an annual series.",
           "Values are a daily average (million gallons per day) for that single year, fresh water only.",
           "2020 is not in this release (rows say NOT_COLLECTED).", "",
           "Counties matched (check these names against your sites)", "-" * 64]
    for fips in COUNTIES:
        name = next((records[(fips, y, m[0])]["county"] for y in YEARS for m in MEASURES
                     if records[(fips, y, m[0])]["county"]), "NOT FOUND")
        out.append(f"  {SITES[fips]}  {fips}  {STATE_ABBR[fips[:2]]}  {name}")
    out += ["", "Definitions", "-" * 64]
    for measure, definition, key, comps in MEASURES:
        out.append(f"  {measure}: {definition}   [source: {' + '.join(comps)}]")
    out.append(f"  Irrigation Type values seen for these counties: {sorted(t for t in types if t)}. Only 'Total' is used.")
    for measure, label in [("water_irrigation_withdrawals_mgd", "Irrigation withdrawals, total"),
                           ("water_public_supply_withdrawals_mgd", "Public supply withdrawals")]:
        out += ["", f"{label} (Mgal/d)", "-" * 64,
                f"{'Site':<6}{'FIPS':<8}" + "".join(f"{y:>12}" for y in YEARS)]
        for fips in COUNTIES:
            cells = []
            for y in YEARS:
                r = records[(fips, y, measure)]
                cells.append(f"{r['value']:.2f}" if r["value"] is not None else r["status"][:11])
            out.append(f"{SITES[fips]:<6}{fips:<8}" + "".join(f"{c:>12}" for c in cells))
    out += ["", "Status words", "-" * 64,
            "  OK                       value present",
            "  NA_IN_SOURCE             USGS shows #N/A for at least one part; no total is computed",
            "  COUNTY_YEAR_NOT_IN_FILE  that county/year has no row (or no 'Total' irrigation row)",
            "  DUPLICATE_ROWS_IN_SOURCE more than one matching row; not used, check the source file",
            "  NOT_COLLECTED            year not in this release",
            "A zero is a real zero reported by USGS. Blank is never zero.", "",
            "Cautions", "-" * 64,
            "  County totals include every user in the county, so a change cannot be attributed to a data center.",
            "  Only 4 data points per county (2000, 2005, 2010, 2015).",
            "  Method codes differ by state and year, so estimation methods may change between years.",
            "  Public supply here = fresh groundwater + fresh surface water withdrawals.", ""]
    NOTES.write_text("\n".join(out) + "\n", encoding="utf-8")
    return out


def main():
    records, types = collect()
    rows = build_rows(records)
    with OUTPUT.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    lines = write_notes(records, types)
    print()
    print("\n".join(lines))
    print(f"\nSaved {len(rows)} rows to {OUTPUT.name} and notes to {NOTES.name}")


if __name__ == "__main__":
    main()