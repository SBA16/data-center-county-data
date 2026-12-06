"""Collect Census county population AND housing-unit estimates for 9 counties, 2000-2025.

Install: nothing extra (standard library only)
Run:     python3 collect_pep_population.py

Outputs (next to this script):
  pep_county_data.csv     TIDY layout: one row per county / year / measure
                          (Measure = population or housing_units, number in Value)
  pep_source_notes.txt    which file each year came from, where the source changes,
                          how big the jump is at each change, and rows to review

Both measures come from THREE different Census files each. Where one file hands
off to the next is marked in the Source_Change column and listed in the notes.
Nothing is smoothed or adjusted across those handoffs.
"""
import csv
import io
import re
import time
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.request import Request, urlopen

# ---------------------------------------------------------------- settings
# County FIPS -> Site_ID used in the audit workbook
SITES = {
    "41013": "PRIN", "32031": "RENO", "04013": "MESA", "48027": "TEMP",
    "19153": "ALTO", "37161": "FORC", "51117": "BOYD", "36063": "LOCK",
    "29047": "KCMO",
}
COUNTIES = list(SITES)
FIRST_YEAR, LAST_YEAR = 2000, 2025
SWING_THRESHOLD = 0.15          # flag year-over-year changes bigger than 15%
PERSONS_PER_UNIT = (0.5, 8.0)   # sanity range for population / housing units

OUTPUT = Path(__file__).with_name("pep_county_data.csv")
NOTES = Path(__file__).with_name("pep_source_notes.txt")

BASE = "https://www2.census.gov/programs-surveys/popest/"
URLS = {
    "population": {
        "A": BASE + "datasets/2000-2010/intercensal/county/co-est00int-tot.csv",
        "B": BASE + "datasets/2010-2020/intercensal/county/asrh/cc-est2020int-alldata-{state}.csv",
        "C": BASE + "datasets/2020-2025/counties/totals/co-est2025-alldata.csv",
    },
    "housing_units": {
        "A": BASE + "datasets/2000-2010/intercensal/housing/hu-est00int-tot.csv",
        "B": BASE + "datasets/2010-2020/housing/HU-EST2020_ALL.csv",
        "C": BASE + "tables/2020-2025/housing/totals/CO-EST2025-HU-{state}.xlsx",
    },
}

YEARS = {"A": (2000, 2009), "B": (2010, 2019), "C": (2020, 2025)}

SEGMENTS = {
    "population": {
        "A": ("co-est00int-tot.csv", "2000s intercensal estimates (reconciled to the 2010 Census)"),
        "B": ("cc-est2020int-alldata-{state}.csv", "2010s intercensal estimates (reconciled to the 2020 Census)"),
        "C": ("co-est2025-alldata.csv", "Vintage 2025 estimates (provisional, will be revised)"),
    },
    "housing_units": {
        "A": ("hu-est00int-tot.csv", "2000s housing unit estimates (intercensal, reconciled to the 2010 Census)"),
        "B": ("HU-EST2020_ALL.csv", "Vintage 2020 housing unit estimates (NOT reconciled to the 2020 Census)"),
        "C": ("CO-EST2025-HU-{state}.xlsx", "Vintage 2025 housing unit estimates (provisional, will be revised)"),
    },
}
MEASURES = ["population", "housing_units"]
UNITS = {"population": "persons", "housing_units": "housing units"}


# ---------------------------------------------------------------- helpers
def fetch_bytes(url):
    """Download raw bytes with 3 tries."""
    last_error = None
    for attempt in range(1, 4):
        try:
            print("Downloading:", url)
            request = Request(url, headers={"User-Agent": "Research PEP collector / Python urllib"})
            with urlopen(request, timeout=90) as response:
                return response.read()
        except Exception as error:
            last_error = error
            print(f"  attempt {attempt} failed: {error}")
            time.sleep(2 * attempt)
    raise RuntimeError(f"Could not download {url}: {last_error}")


def download(url, needed_columns):
    """Download a CSV and confirm the columns we rely on exist."""
    raw = fetch_bytes(url)
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig", errors="replace")))
    missing = [c for c in needed_columns if c not in (reader.fieldnames or [])]
    if missing:
        raise ValueError(f"{url} is missing expected columns {missing}. "
                         f"Census may have changed the file layout.")
    return list(reader)


def download_xlsx(url):
    """Download an .xlsx and return its first sheet as a list of rows (lists of text)."""
    return read_xlsx_rows(fetch_bytes(url))


def read_xlsx_rows(raw):
    """Minimal .xlsx reader using only the standard library (first sheet only)."""
    def local(tag):
        return tag.rsplit("}", 1)[-1]

    def col_index(ref):
        letters = re.match(r"[A-Z]+", ref).group(0)
        n = 0
        for ch in letters:
            n = n * 26 + (ord(ch) - 64)
        return n - 1

    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        names = z.namelist()
        shared = []
        if "xl/sharedStrings.xml" in names:
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")):
                shared.append("".join(t.text or "" for t in si.iter() if local(t.tag) == "t"))
        sheets = sorted(n for n in names if re.match(r"xl/worksheets/sheet\d+\.xml$", n))
        if not sheets:
            raise ValueError("No worksheet found inside the .xlsx file.")
        rows = []
        for row in ET.fromstring(z.read(sheets[0])).iter():
            if local(row.tag) != "row":
                continue
            cells = {}
            for c in row:
                if local(c.tag) != "c":
                    continue
                kind, text = c.get("t"), ""
                if kind == "inlineStr":
                    text = "".join(t.text or "" for t in c.iter() if local(t.tag) == "t")
                else:
                    v = next((x for x in c if local(x.tag) == "v"), None)
                    text = (v.text or "") if v is not None else ""
                    if kind == "s" and text != "":
                        text = shared[int(text)]
                cells[col_index(c.get("r"))] = text
            if cells:
                rows.append([cells.get(i, "") for i in range(max(cells) + 1)])
        return rows


def fips_part(value, digits):
    return str(int(float(str(value).strip()))).zfill(digits)


def row_fips(r):
    """5-digit county FIPS for a data row, or None for blank/footer/state-total rows."""
    state, county = str(r.get("STATE", "")).strip(), str(r.get("COUNTY", "")).strip()
    if not state or not county:
        return None
    return fips_part(state, 2) + fips_part(county, 3)


def to_int(value):
    return int(float(str(value).replace(",", "").strip()))


def put(records, measure, fips, year, state, county, seg, value, url, variable):
    key = (measure, fips, year)
    if key in records:
        raise ValueError(f"Duplicate measure/county/year: {key}")
    records[key] = {"state": state, "county": county, "seg": seg,
                    "val": to_int(value), "url": url, "var": variable}


def norm_name(text):
    return re.sub(r"\s+", " ", str(text).strip().lstrip(".").strip()).lower()


# ---------------------------------------------------------------- collection
def collect_population(records, wanted):
    ids = ["STATE", "COUNTY", "STNAME", "CTYNAME"]
    urls = URLS["population"]

    ya = range(YEARS["A"][0], YEARS["A"][1] + 1)
    for r in download(urls["A"], ids + [f"POPESTIMATE{y}" for y in ya]):
        fips = row_fips(r)
        if fips is None:
            continue
        if fips in wanted:
            for y in ya:
                put(records, "population", fips, y, r["STNAME"], r["CTYNAME"], "A",
                    r[f"POPESTIMATE{y}"], urls["A"], f"POPESTIMATE{y}")

    for state in sorted({f[:2] for f in wanted}):
        url = urls["B"].format(state=state)
        for r in download(url, ids + ["YEAR", "AGEGRP", "TOT_POP"]):
            fips = row_fips(r)
            if fips is None:
                continue
            if fips not in wanted or int(r["AGEGRP"]) != 0:
                continue
            code = int(r["YEAR"])
            # YEAR 1 = April 2010 base, 2..11 = July 2010..July 2019, 12 = April 2020 census
            if 2 <= code <= 11:
                put(records, "population", fips, 2008 + code, r["STNAME"], r["CTYNAME"], "B",
                    r["TOT_POP"], url, f"YEAR={code}; AGEGRP=0; TOT_POP")

    yc = range(YEARS["C"][0], YEARS["C"][1] + 1)
    for r in download(urls["C"], ids + [f"POPESTIMATE{y}" for y in yc]):
        fips = row_fips(r)
        if fips is None:
            continue
        if fips in wanted:
            for y in yc:
                put(records, "population", fips, y, r["STNAME"], r["CTYNAME"], "C",
                    r[f"POPESTIMATE{y}"], urls["C"], f"POPESTIMATE{y}")


def collect_housing(records, wanted, overlap):
    ids = ["SUMLEV", "STATE", "COUNTY", "STNAME", "CTYNAME"]
    urls = URLS["housing_units"]

    # A: 2000-2009. HUEST_YYYY are July 1 values. HUEST_2010 is read ONLY to
    # measure how far source B's 2010 differs from it (overlap).
    ya = range(YEARS["A"][0], YEARS["A"][1] + 1)
    cols = ["STATE", "COUNTY", "CTYNAME"] + [f"HUEST_{y}" for y in ya] + ["HUEST_2010"]
    for r in download(urls["A"], cols):
        fips = row_fips(r)
        if fips is None:
            continue
        if fips not in wanted:
            continue
        name = records[("population", fips, 2000)]["county"] if ("population", fips, 2000) in records else r["CTYNAME"]
        st = records[("population", fips, 2000)]["state"] if ("population", fips, 2000) in records else ""
        for y in ya:
            put(records, "housing_units", fips, y, st, name, "A",
                r[f"HUEST_{y}"], urls["A"], f"HUEST_{y}")
        overlap[fips] = to_int(r["HUEST_2010"])

    # B: 2010-2019, July 1 values (HUESTIMATE2010..2019). Skips the 2010 base,
    # the 2010 census count and the April 2020 value.
    yb = range(YEARS["B"][0], YEARS["B"][1] + 1)
    cols = ids + [f"HUESTIMATE{y}" for y in yb]
    for r in download(urls["B"], cols):
        if str(r["SUMLEV"]).strip().zfill(3) != "050":
            continue  # county rows only (drops state totals)
        fips = row_fips(r)
        if fips is None:
            continue
        if fips not in wanted:
            continue
        for y in yb:
            put(records, "housing_units", fips, y, r["STNAME"], r["CTYNAME"], "B",
                r[f"HUESTIMATE{y}"], urls["B"], f"HUESTIMATE{y}")

    # C: 2020-2025, one Excel file per state. Layout was NOT verified against a
    # real file, so this parser checks everything and fails loudly.
    yc = list(range(YEARS["C"][0], YEARS["C"][1] + 1))
    for state in sorted({f[:2] for f in wanted}):
        url = urls["C"].format(state=state)
        rows = download_xlsx(url)
        year_cols = find_year_columns(rows, yc, url)
        for fips in sorted(f for f in wanted if f.startswith(state)):
            pop_rec = records[("population", fips, 2020)]
            target = norm_name(f"{pop_rec['county']}, {pop_rec['state']}")
            match = [r for r in rows if r and norm_name(r[0]) == target]
            if len(match) != 1:
                raise ValueError(f"{url}: expected exactly 1 row named '{target}', found {len(match)}. "
                                 f"Check the file layout and edit collect_housing().")
            for y in yc:
                col = year_cols[y]
                cell = match[0][col] if col < len(match[0]) else ""
                put(records, "housing_units", fips, y, pop_rec["state"], pop_rec["county"], "C",
                    cell, url, f"Excel column '{y}'")


def find_year_columns(rows, years, url):
    """Find the header row of the .xlsx and return {year: column index}."""
    pattern = re.compile(r"^(?:July 1,?\s*)?(20\d\d)(?:\.0)?$")
    for row in rows[:30]:
        found = {}
        for i, cell in enumerate(row):
            m = pattern.match(str(cell).strip())
            if m and int(m.group(1)) in years:
                found[int(m.group(1))] = i
        if len(found) == len(years):
            return found
    raise ValueError(f"{url}: could not find a header row with columns for {years[0]}-{years[-1]}. "
                     f"Census may have changed the file layout; open the file and adjust find_year_columns().")


def collect():
    wanted = set(COUNTIES)
    records, overlap = {}, {}
    collect_population(records, wanted)
    collect_housing(records, wanted, overlap)
    return records, overlap


# ---------------------------------------------------------------- checks
def validate(records):
    problems = []
    for measure in MEASURES:
        for fips in COUNTIES:
            for year in range(FIRST_YEAR, LAST_YEAR + 1):
                rec = records.get((measure, fips, year))
                if rec is None:
                    problems.append(f"missing {measure}: {fips} {year}")
                elif rec["val"] <= 0:
                    problems.append(f"non-positive {measure}: {fips} {year} = {rec['val']}")
    if problems:
        raise ValueError(f"{len(problems)} problems, first 15: {problems[:15]}. No CSV written. "
                         "(A county whose FIPS code changed shows up here as missing years.)")


def ratio_warnings(records):
    out = []
    lo, hi = PERSONS_PER_UNIT
    for fips in COUNTIES:
        for year in range(FIRST_YEAR, LAST_YEAR + 1):
            ratio = records[("population", fips, year)]["val"] / records[("housing_units", fips, year)]["val"]
            if not lo <= ratio <= hi:
                out.append(f"{fips} {year}: {ratio:.2f} persons per housing unit")
    return out


def source_change_label(year):
    if year == FIRST_YEAR:
        return "START: source A"
    if year == YEARS["B"][0]:
        return "SOURCE CHANGE: A -> B"
    if year == YEARS["C"][0]:
        return "SOURCE CHANGE: B -> C"
    return ""


# ---------------------------------------------------------------- output
def build_rows(records):
    rows, swings = [], []
    for measure in MEASURES:
        for fips in COUNTIES:
            previous = None
            for year in range(FIRST_YEAR, LAST_YEAR + 1):
                rec = records[(measure, fips, year)]
                change, flag = "", ""
                if previous:
                    pct = (rec["val"] - previous) / previous
                    change = round(pct * 100, 2)
                    if abs(pct) > SWING_THRESHOLD:
                        flag = "REVIEW: change over 15%"
                        swings.append((measure, fips, rec["county"], year, change))
                rows.append({
                    "Site_ID": SITES[fips], "County_FIPS": fips,
                    "State": rec["state"], "County": rec["county"],
                    "Year": year, "Measure": measure, "Value": rec["val"],
                    "Units": UNITS[measure], "Source_Segment": rec["seg"],
                    "Source_File": SEGMENTS[measure][rec["seg"]][0].format(state=fips[:2]),
                    "Source_Change": source_change_label(year),
                    "YoY_Pct_Change": change, "Flag": flag,
                    "Variable_or_Filter": rec["var"], "Source_URL": rec["url"],
                })
                previous = rec["val"]
    return rows, swings


def seam_lines(records, measure):
    lines = [f"{'Site':<6}{'FIPS':<7}{'County':<32}{'Seam':<12}{'Before':>12}{'After':>12}{'Change':>9}"]
    for fips in COUNTIES:
        for before, after in ((2009, 2010), (2019, 2020)):
            b, a = records[(measure, fips, before)], records[(measure, fips, after)]
            pct = (a["val"] - b["val"]) / b["val"] * 100
            name = f"{a['county']}, {a['state']}"[:30]
            lines.append(f"{SITES[fips]:<6}{fips:<7}{name:<32}{before}->{after:<3}{b['val']:>12,}{a['val']:>12,}{pct:>8.1f}%")
    return lines


def overlap_lines(records, overlap):
    lines = [f"{'Site':<6}{'FIPS':<7}{'2010 in file A':>16}{'2010 in file B':>16}{'Difference':>12}"]
    for fips in COUNTIES:
        a, b = overlap[fips], records[("housing_units", fips, 2010)]["val"]
        lines.append(f"{SITES[fips]:<6}{fips:<7}{a:>16,}{b:>16,}{(b - a) / a * 100:>11.1f}%")
    return lines


def write_notes(records, overlap, swings, ratios):
    out = ["CENSUS COUNTY DATA: SOURCE NOTES", "=" * 64, "",
           "Two measures (population, housing_units), each built from three Census",
           "files. Source A = 2000-2009, B = 2010-2019, C = 2020-2025.", ""]
    for measure in MEASURES:
        out.append(measure.upper().replace("_", " "))
        out.append("-" * 64)
        for seg in "ABC":
            first, last = YEARS[seg]
            fname, desc = SEGMENTS[measure][seg]
            out += [f"Source {seg}: {first}-{last}", f"  {desc}", f"  File: {fname}"]
        out.append("")
    out += ["WHERE THE SOURCE CHANGES (mention these in your write-up)", "-" * 64,
            "  2010: switches from source A to source B",
            "  2020: switches from source B to source C", "",
            "Jumps across those two seams reflect different estimation methods,",
            "not necessarily real change. Do not compute growth across a seam;",
            "calculate growth within a segment (2000-09, 2010-19, 2020-25).", ""]
    for measure in MEASURES:
        out += [f"Seam sizes: {measure}", ""] + seam_lines(records, measure) + [""]
    out += ["Housing overlap check (2010 value in the 2000s file vs the 2010s file)", ""]
    out += overlap_lines(records, overlap)
    out += ["", "Other cautions", "-" * 64,
            "  Population 2021-2025 and housing 2020-2025 are provisional (will be revised).",
            "  Housing 2010-2019 is Vintage 2020: it is NOT revised to match the 2020",
            "    Census, so expect a larger jump at the 2019->2020 seam than for population.",
            "  All values are Census estimates (July 1), not decennial census counts.",
            "  July 1 vs annual data: population and housing units are July 1 snapshots",
            "    (mid-year counts). QCEW, BEA and similar are full calendar-year totals or",
            "    averages. For per-capita ratios, divide the full-year value by the July 1",
            "    count. Do not treat the two as the same kind of number.",
            "  Housing 2020-2025 comes from Excel files; its parsing was written without",
            "    a sample file. Spot check a couple of values against census.gov.", ""]
    if ratios:
        out.append("Population per housing unit outside the sanity range (check these):")
        out += [f"  {r}" for r in ratios]
        out.append("")
    if swings:
        out.append(f"Year-over-year changes over {SWING_THRESHOLD:.0%} (check these):")
        for measure, fips, county, year, pct in swings:
            out.append(f"  {measure:<14}{SITES[fips]:<6}{fips} {county} {year}: {pct}%")
    else:
        out.append(f"No year-over-year changes over {SWING_THRESHOLD:.0%}.")
    NOTES.write_text("\n".join(out) + "\n", encoding="utf-8")


def main():
    records, overlap = collect()
    validate(records)
    rows, swings = build_rows(records)
    ratios = ratio_warnings(records)
    with OUTPUT.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    write_notes(records, overlap, swings, ratios)
    for measure in MEASURES:
        print(f"\nSeam sizes: {measure}")
        print("\n".join(seam_lines(records, measure)))
    print()
    if ratios:
        print(f"{len(ratios)} population-per-housing-unit value(s) outside the sanity range, see {NOTES.name}")
    if swings:
        print(f"{len(swings)} year-over-year change(s) over {SWING_THRESHOLD:.0%}, listed in {NOTES.name}")
    print(f"Saved {len(rows)} rows to {OUTPUT.name} and notes to {NOTES.name}")


if __name__ == "__main__":
    main()