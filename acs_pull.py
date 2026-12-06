#!/usr/bin/env python3
"""acs_pull.py: ACS 5-year county pull for the 9 data center audit sites.

    export CENSUS_API_KEY=...        # never put the key in this file
    python acs_pull.py --vintage 2009 2014 2019 2024     # one file, all four windows
    python acs_pull.py --vintage 2024 --sites PRIN MESA  # one vintage, subset

Pulls three tables for one 5-year vintage (2024 = survey years 2020-2024):
    B25077 median home value, B25064 median gross rent, B19013 median household income
Each estimate comes with its 90% margin of error as a +/- range in the same units.
Output is long format, one row per site and measure. FIPS stays text.
"""
import argparse, csv, json, os, sys, time
import urllib.error, urllib.parse, urllib.request

SITES = {  # Site_ID: (5-digit county FIPS as text, label)
    "PRIN": ("41013", "Meta Prineville, Crook County OR"),
    "RENO": ("32031", "Apple Reno, Washoe County NV"),
    "MESA": ("04013", "Apple Mesa, Maricopa County AZ"),
    "TEMP": ("48027", "Meta Temple, Bell County TX"),
    "ALTO": ("19153", "Meta Altoona, Polk County IA"),
    "FORC": ("37161", "Meta Forest City, Rutherford County NC"),
    "BOYD": ("51117", "Microsoft Boydton, Mecklenburg County VA"),
    "LOCK": ("36063", "Yahoo/H5 Lockport, Niagara County NY"),
    "KCMO": ("29047", "Edged Kansas City, Clay County MO"),
}

MEASURES = [  # name, estimate variable, MOE variable, units
    ("median_home_value", "B25077_001E", "B25077_001M", "USD"),
    ("median_gross_rent", "B25064_001E", "B25064_001M", "USD per month"),
    ("median_household_income_acs", "B19013_001E", "B19013_001M", "USD"),
]

# Census annotation codes. Any negative number in an ACS estimate or MOE is one of these, not data.
ANNOTATIONS = {
    -666666666: "estimate not computable (sample too small, or open-ended median, or MOE larger than median)",
    -999999999: "too few sample cases",
    -888888888: "not applicable or not available",
    -222222222: "MOE not computable (sample too small)",
    -333333333: "MOE not computable (median in open-ended interval)",
    -555555555: "MOE not appropriate (controlled estimate; treat as zero)",
}


def fetch(url, shown, tries=3):
    for i in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403, 404):
                sys.exit(f"HTTP {e.code} from {shown}. Check the key, vintage and FIPS.")
            time.sleep(2 * (i + 1))
        except (urllib.error.URLError, TimeoutError):
            time.sleep(2 * (i + 1))
    sys.exit(f"Failed after {tries} tries: {shown}")


def clean(v):
    """Return (value, note). Negative codes become None plus a note. Never kept as numbers."""
    if v is None or str(v).strip() == "":
        return None, "blank"
    try:
        f = float(v)
    except ValueError:
        return None, f"non-numeric: {v}"
    if f < 0:
        return None, ANNOTATIONS.get(int(f), f"negative code {int(f)}")
    return (int(f) if f.is_integer() else f), None


def pull_site(site, vintage, key):
    fips, label = SITES[site]
    state2, county3 = fips[:2], fips[2:]
    get = "NAME," + ",".join(f"{e},{m}" for _, e, m, _ in MEASURES)
    base = f"https://api.census.gov/data/{vintage}/acs/acs5"
    params = {"get": get, "for": f"county:{county3}", "in": f"state:{state2}"}
    q = lambda p: "&".join(f"{k}={urllib.parse.quote(v, safe=':,')}" for k, v in p.items())
    shown = f"{base}?{q(params)}"                       # this URL goes in the output: no key
    data = fetch(f"{base}?{q({**params, 'key': key})}", shown)
    if len(data) != 2:
        sys.exit(f"{site}: {len(data) - 1} rows returned, expected 1. URL: {shown}")
    rec = dict(zip(data[0], data[1]))
    if rec["state"] + rec["county"] != fips:
        sys.exit(f"{site}: API returned FIPS {rec['state']}{rec['county']}, expected {fips}")
    rows = []
    for name, evar, mvar, units in MEASURES:
        est, enote = clean(rec.get(evar))
        moe, mnote = clean(rec.get(mvar))
        notes = "; ".join(n for n in (enote and f"estimate: {enote}", mnote and f"MOE: {mnote}") if n)
        rows.append({
            "Site_ID": site, "County_FIPS": fips, "County": rec["NAME"],
            "Vintage": f"ACS 5-year {vintage} (survey years {vintage - 4}-{vintage})",
            "Window_Start": vintage - 4, "Window_End": vintage,
            "Dollar_Year": vintage,                              # dollars are adjusted to the end year
            "Measure": name, "Estimate": est, "MOE_90": moe, "Units": units,
            "Flag": f"CHECK: {notes}" if notes else None,
            "Census_Table": evar.split("_")[0],                  # search this on data.census.gov
            "API_Variable": f"{evar} / {mvar}", "Source_URL": shown,
        })
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--vintage", type=int, nargs="+", required=True,
                    help="end year(s) of the 5-year window(s), e.g. 2024 or 2009 2014 2019 2024")
    ap.add_argument("--out-dir", default=".", help="where to save the CSV (default: current folder)")
    ap.add_argument("--sites", nargs="*", default=list(SITES))
    a = ap.parse_args()
    bad = [s for s in a.sites if s not in SITES]
    if bad:
        sys.exit(f"Unknown site IDs: {bad}. Valid: {list(SITES)}")
    key = os.environ.get("CENSUS_API_KEY")
    if not key:
        sys.exit("Set CENSUS_API_KEY in your environment. Do not put the key in any file.")
    vintages = sorted(set(a.vintage))
    early = [v for v in vintages if v < 2009]
    if early:
        sys.exit(f"ACS 5-year estimates start with the 2009 vintage (2005-2009). Not available: {early}")
    out = []
    for s in a.sites:
        for v in vintages:
            out += pull_site(s, v, key)
    mnames = [m[0] for m in MEASURES]
    sites = list(SITES)
    out.sort(key=lambda r: (sites.index(r["Site_ID"]), mnames.index(r["Measure"]), r["Window_End"]))
    os.makedirs(a.out_dir, exist_ok=True)
    tag = "_".join(str(v) for v in vintages)
    path = os.path.join(a.out_dir, f"acs5_{tag}_county_data.csv")
    cols = list(out[0])
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader(); w.writerows(out)
    flagged = [r for r in out if r["Flag"]]
    print(f"Wrote {len(out)} rows ({len(a.sites)} sites x {len(MEASURES)} measures x {len(vintages)} vintages) to {path}")
    print(f"Rows needing a look: {len(flagged)}")
    for r in flagged:
        print(f"  {r['Site_ID']} {r['Measure']}: {r['Flag']}")


if __name__ == "__main__":
    main()