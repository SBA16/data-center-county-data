"""Collect Census SAIPE county estimates for 9 counties, 2000-2024.

Measures (both pulled in the same request, one county-year at a time):
  median_household_income   SAEMHI_PT       dollars
  poverty_rate_all_ages     SAEPOVRTALL_PT  percent of all people in poverty

Install: nothing extra (standard library only)
Run:     python3 collect_saipe.py

REQUIRED: a free Census API key (the API answers "Missing Key" without one).
  1. Request one at https://api.census.gov/data/key_signup.html (arrives by email)
  2. Run with the key either way:
       export CENSUS_API_KEY=your_key_here ; python3 collect_saipe.py
       python3 collect_saipe.py your_key_here
Or paste it into API_KEY near the top of this file (then keep the file private).
The script makes 225 requests (9 counties x 25 years).

Outputs (next to this script):
  saipe_county_data.csv    TIDY layout: one row per county / year / measure
  saipe_source_notes.txt   source, cautions, and rows to review
"""
import csv
import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

# ---------------------------------------------------------------- settings
# Paste your Census API key between the quotes. Keep this file private if you do
# (do not share or upload this copy). Leave "" to use the command line or environment.
API_KEY = ""

SITES = {
    "41013": "PRIN", "32031": "RENO", "04013": "MESA", "48027": "TEMP",
    "19153": "ALTO", "37161": "FORC", "51117": "BOYD", "36063": "LOCK",
    "29047": "KCMO",
}
COUNTIES = list(SITES)
FIRST_YEAR, LAST_YEAR = 2000, 2024      # SAIPE 2025 is not published yet
INCOME_SWING = 0.15                      # flag income changes over 15% in one year
POVERTY_SWING_POINTS = 3.0               # flag poverty-rate moves over 3 points

OUTPUT = Path(__file__).with_name("saipe_county_data.csv")
NOTES = Path(__file__).with_name("saipe_source_notes.txt")

API = "https://api.census.gov/data/timeseries/poverty/saipe"
VARIABLES = ["NAME", "STABREV", "SAEMHI_PT", "SAEMHI_MOE",
             "SAEPOVRTALL_PT", "SAEPOVRTALL_MOE"]

MEASURES = {
    "median_household_income": {"pt": "SAEMHI_PT", "moe": "SAEMHI_MOE",
                                "units": "USD", "label": "Median household income"},
    "poverty_rate_all_ages": {"pt": "SAEPOVRTALL_PT", "moe": "SAEPOVRTALL_MOE",
                              "units": "percent", "label": "Poverty rate, all ages"},
}


# ---------------------------------------------------------------- helpers
def api_key():
    raw = sys.argv[1] if len(sys.argv) > 1 else API_KEY or os.environ.get("CENSUS_API_KEY", "")
    # remove spaces, line breaks and straight or curly quotes that sneak in when pasting
    key = "".join(ch for ch in raw if not ch.isspace() and ch not in "\"'\u201c\u201d\u2018\u2019")
    if not key:
        raise SystemExit("No Census API key found. Get a free one at "
                         "https://api.census.gov/data/key_signup.html, then run:\n"
                         "  python3 collect_saipe.py YOUR_KEY\n"
                         "or paste it into API_KEY near the top of this file.")
    return key


def show_key():
    key = api_key()
    source = ("the command line" if len(sys.argv) > 1 else
              "API_KEY in the file" if API_KEY.strip() else "the CENSUS_API_KEY environment variable")
    print(f"Using key {key[:4]}...{key[-4:]} ({len(key)} characters) from {source}")
    if len(key) != 40 or not key.isalnum():
        print("  WARNING: Census keys are normally 40 letters/numbers. Check for a typo or a missing character.")


def build_url(fips, year):
    params = {"get": ",".join(VARIABLES), "for": f"county:{fips[2:]}",
              "in": f"state:{fips[:2]}", "YEAR": str(year)}
    params["key"] = api_key()
    return API + "?" + urlencode(params, safe=":,")


def public_url(fips, year):
    """Same URL without any API key, safe to write into the CSV."""
    params = {"get": ",".join(VARIABLES), "for": f"county:{fips[2:]}",
              "in": f"state:{fips[:2]}", "YEAR": str(year)}
    return API + "?" + urlencode(params, safe=":,")


def fetch_json(url):
    """Download JSON with 3 tries on network errors. A reply that is not JSON stops at once."""
    last_error, text = None, None
    for attempt in range(1, 4):
        try:
            request = Request(url, headers={"User-Agent": "Research SAIPE collector / Python urllib"})
            with urlopen(request, timeout=60) as response:
                text = response.read().decode("utf-8", errors="replace")
            break
        except Exception as error:
            last_error = error
            print(f"  attempt {attempt} failed: {error}")
            time.sleep(2 * attempt)
    if text is None:
        raise RuntimeError(f"Could not download {url.split('&key=')[0]}: {last_error}")
    try:
        return json.loads(text)
    except ValueError:
        snippet = " ".join(text.split())[:300] or "(empty reply)"
        hint = " Check that your API key is valid and activated." if "key" in text.lower() else ""
        raise ValueError(f"Census did not return JSON for {url.split('&key=')[0]}.{hint} "
                         f"Reply began: {snippet}")


def parse_number(value, label):
    text = str(value).strip().replace(",", "")
    if text in ("", "null", "None", "-", "NA", "N"):
        raise ValueError(f"{label} is blank")
    return float(text)


def get_county_year(fips, year):
    data = fetch_json(build_url(fips, year))
    if not isinstance(data, list) or len(data) != 2:
        raise ValueError(f"{fips} {year}: expected a header row plus exactly 1 data row, "
                         f"got {len(data) if isinstance(data, list) else type(data).__name__}. "
                         f"Census may have changed the API or this year is not published.")
    header = [str(h) for h in data[0]]
    row = dict(zip(header, data[1]))
    needed = [v for v in VARIABLES]
    missing = [v for v in needed if v not in row]
    if missing:
        raise ValueError(f"{fips} {year}: response is missing {missing}. Header was {header}.")
    got = str(row.get("state", fips[:2])).zfill(2) + str(row.get("county", fips[2:])).zfill(3)
    if got != fips:
        raise ValueError(f"{fips} {year}: response was for county {got}")
    if "YEAR" in row and str(row["YEAR"]).strip() not in ("", str(year)):
        raise ValueError(f"{fips} {year}: response was for year {row['YEAR']}")
    return row


# ---------------------------------------------------------------- collection
def collect():
    records = {}
    for fips in COUNTIES:
        for year in range(FIRST_YEAR, LAST_YEAR + 1):
            print(f"SAIPE {SITES[fips]} {fips} {year}")
            row = get_county_year(fips, year)
            for measure, spec in MEASURES.items():
                label = f"{fips} {year} {spec['pt']}"
                records[(measure, fips, year)] = {
                    "county": str(row["NAME"]).strip(), "state": str(row["STABREV"]).strip(),
                    "val": parse_number(row[spec["pt"]], label),
                    "moe": parse_number(row[spec["moe"]], f"{fips} {year} {spec['moe']}"),
                    "var": spec["pt"],
                }
            time.sleep(0.15)
    return records


# ---------------------------------------------------------------- checks
def validate(records):
    problems = []
    for measure in MEASURES:
        for fips in COUNTIES:
            for year in range(FIRST_YEAR, LAST_YEAR + 1):
                rec = records.get((measure, fips, year))
                if rec is None:
                    problems.append(f"missing {measure}: {fips} {year}")
                    continue
                if measure == "median_household_income" and rec["val"] < 10000:
                    problems.append(f"income under $10,000: {fips} {year} = {rec['val']}")
                if measure == "poverty_rate_all_ages" and not 0 < rec["val"] < 100:
                    problems.append(f"poverty rate outside 0-100: {fips} {year} = {rec['val']}")
    if problems:
        raise ValueError(f"{len(problems)} problems, first 15: {problems[:15]}. No CSV written.")


# ---------------------------------------------------------------- output
def fmt(measure, value):
    return int(round(value)) if measure == "median_household_income" else round(value, 2)


def build_rows(records):
    rows, swings = [], []
    for measure, spec in MEASURES.items():
        for fips in COUNTIES:
            previous = None
            for year in range(FIRST_YEAR, LAST_YEAR + 1):
                rec = records[(measure, fips, year)]
                change, flag = "", ""
                if previous is not None:
                    if measure == "median_household_income":
                        pct = (rec["val"] - previous) / previous
                        change = round(pct * 100, 2)
                        if abs(pct) > INCOME_SWING:
                            flag = "REVIEW: change over 15%"
                    else:
                        diff = rec["val"] - previous
                        change = round(diff, 2)   # percentage points
                        if abs(diff) > POVERTY_SWING_POINTS:
                            flag = "REVIEW: change over 3 points"
                    if flag:
                        swings.append((measure, fips, rec["county"], year, change))
                rows.append({
                    "Site_ID": SITES[fips], "County_FIPS": fips,
                    "State": rec["state"], "County": rec["county"],
                    "Year": year, "Measure": measure,
                    "Value": fmt(measure, rec["val"]),
                    "MOE_90": fmt(measure, rec["moe"]),
                    "Units": spec["units"],
                    "Source_File": "SAIPE API (timeseries/poverty/saipe)",
                    "Source_Change": "START: SAIPE" if year == FIRST_YEAR else "",
                    "YoY_Change": change, "Flag": flag,
                    "Variable_or_Filter": f"{rec['var']}; YEAR={year}",
                    "Source_URL": public_url(fips, year),
                })
                previous = rec["val"]
    return rows, swings


def write_notes(records, swings):
    out = ["SAIPE COUNTY DATA: SOURCE NOTES", "=" * 64, "",
           "Source: Census Small Area Income and Poverty Estimates (SAIPE),",
           f"  API: {API}",
           f"  Years pulled: {FIRST_YEAR}-{LAST_YEAR} (SAIPE 2025 is not published yet)", "",
           "Variables", "-" * 64]
    for measure, spec in MEASURES.items():
        out.append(f"  {measure}: {spec['label']} ({spec['pt']}, margin of error {spec['moe']}), {spec['units']}")
    out += ["", "Cautions", "-" * 64,
            "  SAIPE values are model-based estimates, not direct survey counts. They combine",
            "    survey, census and administrative data.",
            "  MOE_90 is the 90% margin of error. Differences smaller than the margin of error",
            "    between years or counties may not be meaningful.",
            "  Income is in dollars for that year (not adjusted for inflation) as far as I know.",
            "    Confirm on the SAIPE methodology page before comparing across years in real terms.",
            "  Census revises SAIPE with each release. Re-pull before final submission if the",
            "    release date has passed. Check the SAIPE methodology page for any year where",
            "    the input data or model changed.",
            "  These are calendar-year estimates, so they line up with QCEW and BEA years.", ""]
    out.append("Latest year values (" + str(LAST_YEAR) + ")")
    out.append(f"{'Site':<6}{'FIPS':<7}{'Median HH income':>18}{'+/-':>9}{'Poverty %':>11}{'+/-':>7}")
    for fips in COUNTIES:
        a = records[("median_household_income", fips, LAST_YEAR)]
        b = records[("poverty_rate_all_ages", fips, LAST_YEAR)]
        out.append(f"{SITES[fips]:<6}{fips:<7}{a['val']:>18,.0f}{a['moe']:>9,.0f}{b['val']:>11.1f}{b['moe']:>7.1f}")
    out.append("")
    if swings:
        out.append("Year-over-year changes to check (income over 15%, poverty over 3 points):")
        for measure, fips, county, year, change in swings:
            out.append(f"  {measure:<26}{SITES[fips]:<6}{fips} {county} {year}: {change}")
    else:
        out.append("No year-over-year changes over the review thresholds.")
    NOTES.write_text("\n".join(out) + "\n", encoding="utf-8")


def main():
    api_key()   # stop right away if no key
    records = collect()
    validate(records)
    rows, swings = build_rows(records)
    with OUTPUT.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    write_notes(records, swings)
    print()
    if swings:
        print(f"{len(swings)} year-over-year change(s) to review, listed in {NOTES.name}")
    print(f"Saved {len(rows)} rows to {OUTPUT.name} and notes to {NOTES.name}")


if __name__ == "__main__":
    main()