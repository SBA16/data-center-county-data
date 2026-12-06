"""AIR QUALITY VALUES (EPA AQS): PM2.5 and ozone for 9 counties, 2000-2025.

Install: nothing extra (standard library only)
Run:     python3 collect_aqs_air.py
Needs:   internet access to aqs.epa.gov (no API key). Downloads one zip per year.

Two measures, each defined exactly (no other pollutants):
  air_pm25_annual_mean      Annual average of daily (24-hour) PM2.5 readings, one value per monitor,
                            then averaged across the county's monitors. Units as EPA reports them
                            (micrograms per cubic meter).
  air_ozone_4th_max_8hr     Each monitor's 4th-highest daily maximum 8-hour ozone average in the year
                            (the number EPA's ozone standard is built on), then averaged across the
                            county's monitors. Units as EPA reports them (parts per million).

Only monitors that meet EPA's completeness rule for that year are used. Readings that EPA has
marked as excluded exceptional events (for example, wildfire smoke) are NOT removed unless EPA
excluded them itself; rows whose Event Type says "Excluded" are skipped.

Extra columns that help keep the series honest:
  Anchor_Monitor_ID / Value_Anchor_Monitor   the one monitor with the longest record in that county,
                                             and its own value (use this for before/after comparisons)
  Monitor_Set_Changed                        Y when the group of monitors differs from the previous year
  Certification_Status                       EPA's own certification label for the records used

Outputs (next to this script):
  aqs_air_data.csv     one row per county / year / measure (tidy layout)
  aqs_air_notes.txt    definitions, coverage, monitor changes, and things to check

IMPORTANT, how missing data is shown: when a county has no usable monitor, Value is BLANK and
Data_Status explains why. A blank means "not measured". It does not mean clean air. Never enter
it as zero.
"""
import csv
import io
import time
import zipfile
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

# ---------------------------------------------------------------- settings
SITES = {
    "41013": "PRIN", "32031": "RENO", "04013": "MESA", "48027": "TEMP",
    "19153": "ALTO", "37161": "FORC", "51117": "BOYD", "36063": "LOCK",
    "29047": "KCMO",
}
COUNTIES = list(SITES)
FIRST_YEAR, LAST_YEAR = 2000, 2025

MEASURES = {
    "air_pm25_annual_mean": {
        "pollutant": "PM2.5",
        "codes_preferred": "88101",     # regulatory monitors (FRM/FEM)
        "codes_fallback": "88502",      # non-regulatory monitors, used only if no regulatory one qualifies
        "durations": {"24 HOUR", "24-HR BLK AVG"},
        "value_column": "Arithmetic Mean",
        "definition": "Annual mean of 24-hour PM2.5 readings; mean across complete monitors in the county",
    },
    "air_ozone_4th_max_8hr": {
        "pollutant": "Ozone",
        "codes_preferred": "44201",
        "codes_fallback": None,
        "durations": {"8-HR RUN AVG BEGIN HOUR"},
        "value_column": "4th Max Value",
        "definition": "4th-highest daily max 8-hour ozone average in the year; mean across complete monitors in the county",
    },
}

# Certification values that need no warning (compared in lower case)
GOOD_CERTIFICATION = {"certified", "certification not required"}
# Statuses that suggest a real data-quality concern (everything else not in the list above is
# just a paperwork gap, e.g. "Uncertified (past due)" means the agency never submitted its certification)
CAUTION_CERTIFICATION = {"certified - qa issues identified", "was certified but data changed"}

URL = "https://aqs.epa.gov/aqsweb/airdata/annual_conc_by_monitor_{year}.zip"
REQUIRED = ["State Code", "County Code", "Site Num", "Parameter Code", "POC",
            "Sample Duration", "Completeness Indicator", "Units of Measure",
            "Arithmetic Mean", "4th Max Value"]

OUTPUT = Path(__file__).with_name("aqs_air_data.csv")
NOTES = Path(__file__).with_name("aqs_air_notes.txt")


# ---------------------------------------------------------------- helpers
def fetch_bytes(url):
    """Download with 3 tries. Returns None if the file does not exist (HTTP 404)."""
    last_error = None
    for attempt in range(1, 4):
        try:
            request = Request(url, headers={"User-Agent": "Research AQS air collector / Python urllib"})
            with urlopen(request, timeout=120) as response:
                return response.read()
        except HTTPError as error:
            if error.code == 404:
                return None
            last_error = error
        except Exception as error:
            last_error = error
        print(f"  attempt {attempt} failed: {last_error}")
        time.sleep(2 * attempt)
    raise RuntimeError(f"Could not download {url}: {last_error}")


def county_fips(state, county):
    """5-digit county FIPS, or None for rows that are not a U.S. county (blank or non-numeric codes)."""
    state, county = str(state).strip(), str(county).strip()
    if not (state.isdigit() and county.isdigit()):
        return None
    return state.zfill(2) + county.zfill(3)


def read_year(year):
    url = URL.format(year=year)
    print("Downloading:", url)
    raw = fetch_bytes(url)
    if raw is None:
        return None
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        names = [n for n in z.namelist() if n.lower().endswith(".csv")]
        if len(names) != 1:
            raise ValueError(f"{url}: expected 1 CSV inside the zip, found {names}")
        text = io.TextIOWrapper(z.open(names[0]), encoding="utf-8-sig", errors="replace")
        reader = csv.DictReader(text)
        missing = [c for c in REQUIRED if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"{url} is missing expected columns {missing}. "
                             f"EPA may have changed the file layout.")
        return list(reader)


def to_float(text):
    try:
        return float(str(text).strip())
    except ValueError:
        return None


# ---------------------------------------------------------------- collection
def summarize_year(rows, extras):
    """Return {(fips, measure): result dict} for one year's rows."""
    wanted = set(COUNTIES)
    # monitors[(fips, measure)][(code, site, poc)] = {"complete", "values", "units", "cert"}
    monitors = {}
    for r in rows:
        fips = county_fips(r["State Code"], r["County Code"])
        if fips not in wanted:
            continue
        code = str(r["Parameter Code"]).strip()
        duration = r["Sample Duration"].strip()
        event = str(r.get("Event Type", "")).strip()
        if "excluded" in event.lower():
            continue
        for measure, spec in MEASURES.items():
            if code not in (spec["codes_preferred"], spec["codes_fallback"]):
                continue
            if duration not in spec["durations"]:
                continue
            if event:
                extras["events"].add(event)
            cert = str(r.get("Certification Indicator", "")).strip()
            if cert:
                extras["cert"].add(cert)
            key = (code, r["Site Num"].strip(), str(r["POC"]).strip())
            entry = monitors.setdefault((fips, measure), {}).setdefault(
                key, {"complete": False, "values": set(), "units": set(), "cert": set()})
            if r["Completeness Indicator"].strip().upper() == "Y":
                entry["complete"] = True
            value = to_float(r[spec["value_column"]])
            if value is not None:
                entry["values"].add(round(value, 4))
            entry["units"].add(r["Units of Measure"].strip())
            if cert:
                entry["cert"].add(cert)

    results = {}
    for fips in COUNTIES:
        for measure, spec in MEASURES.items():
            found = monitors.get((fips, measure), {})
            if not found:
                results[(fips, measure)] = {"status": "NO_MONITOR_IN_COUNTY"}
                continue
            chosen_code = None
            for code in (spec["codes_preferred"], spec["codes_fallback"]):
                if code and any(k[0] == code and v["complete"] and v["values"] for k, v in found.items()):
                    chosen_code = code
                    break
            if chosen_code is None:
                results[(fips, measure)] = {"status": "MONITOR_BUT_NOT_COMPLETE"}
                continue
            used = {k: v for k, v in found.items() if k[0] == chosen_code and v["complete"] and v["values"]}
            per_monitor, by_id, conflicts = [], {}, 0
            for k, v in used.items():
                if len(v["values"]) > 1:
                    conflicts += 1
                value = sum(v["values"]) / len(v["values"])
                per_monitor.append(value)
                by_id[f"{k[1]}-{k[2]}"] = value
            units = sorted({u for v in used.values() for u in v["units"]})
            certs = {c for v in used.values() for c in v["cert"]}
            results[(fips, measure)] = {
                "status": "OK",
                "value": sum(per_monitor) / len(per_monitor),
                "max": max(per_monitor), "min": min(per_monitor),
                "n": len(used), "code": chosen_code, "units": "; ".join(units),
                "ids": ";".join(sorted(f"{k[1]}-{k[2]}" for k in used)),
                "conflicts": conflicts, "by_id": by_id,
                "cert": "; ".join(sorted(certs)),
                "cert_level": ("CAUTION" if any(c.lower() in CAUTION_CERTIFICATION for c in certs)
                               else "INFO" if any(c.lower() not in GOOD_CERTIFICATION for c in certs) else ""),
            }
    return results


def collect():
    all_results, extras = {}, {"events": set(), "cert": set()}
    for year in range(FIRST_YEAR, LAST_YEAR + 1):
        rows = read_year(year)
        if rows is None:
            for fips in COUNTIES:
                for measure in MEASURES:
                    all_results[(fips, year, measure)] = {"status": "YEAR_FILE_NOT_AVAILABLE"}
            continue
        for (fips, measure), result in summarize_year(rows, extras).items():
            all_results[(fips, year, measure)] = result
    return all_results, extras


# ---------------------------------------------------------------- output
def anchor_monitors(results):
    """For each county and measure, the single monitor that reported in the most years
    (ties go to the lower ID). Its values give a series from one instrument."""
    anchors = {}
    for measure in MEASURES:
        for fips in COUNTIES:
            counts = {}
            for year in range(FIRST_YEAR, LAST_YEAR + 1):
                res = results[(fips, year, measure)]
                if res["status"] == "OK":
                    for monitor_id in res["by_id"]:
                        counts[monitor_id] = counts.get(monitor_id, 0) + 1
            if counts:
                anchors[(fips, measure)] = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0]
    return anchors


def build_rows(results):
    anchors = anchor_monitors(results)
    rows, changed = [], {}
    for measure, spec in MEASURES.items():
        for fips in COUNTIES:
            previous_ids = None
            anchor_id = anchors.get((fips, measure), ("", 0))[0]
            for year in range(FIRST_YEAR, LAST_YEAR + 1):
                res = results[(fips, year, measure)]
                ok = res["status"] == "OK"
                flags, set_changed, anchor_value = [], "", None
                if ok:
                    if previous_ids is not None and res["ids"] != previous_ids:
                        set_changed = "Y"
                        changed[(fips, measure)] = changed.get((fips, measure), 0) + 1
                    previous_ids = res["ids"]
                    if spec["codes_fallback"] and res["code"] == spec["codes_fallback"]:
                        flags.append("NOTE: non-regulatory monitors (code %s) used because no regulatory monitor qualified"
                                     % spec["codes_fallback"])
                    if res["cert_level"] == "CAUTION":
                        flags.append("CAUTION: EPA notes a data-quality issue (" + res["cert"] + ")")
                    elif res["cert_level"] == "INFO":
                        flags.append("INFO: not fully certified by the agency (" + res["cert"] + ")")
                    anchor_value = res["by_id"].get(anchor_id)
                rows.append({
                    "Site_ID": SITES[fips], "County_FIPS": fips, "Year": year,
                    "Domain": "air", "Measure": measure,
                    "Value": round(res["value"], 4) if ok else "",
                    "Value_Highest_Monitor": round(res["max"], 4) if ok else "",
                    "Value_Lowest_Monitor": round(res["min"], 4) if ok else "",
                    "Anchor_Monitor_ID": anchor_id if ok else "",
                    "Value_Anchor_Monitor": round(anchor_value, 4) if anchor_value is not None else "",
                    "Units": res["units"] if ok else "",
                    "N_Monitors_Used": res["n"] if ok else 0,
                    "Monitor_IDs_Used": res["ids"] if ok else "",
                    "Monitor_Set_Changed": set_changed,
                    "Parameter_Code_Used": res["code"] if ok else "",
                    "Certification_Status": res["cert"] if ok else "",
                    "Data_Status": res["status"], "Flag": "; ".join(flags),
                    "Time_Basis": "annual (calendar year)",
                    "Metric_Definition": spec["definition"],
                    "Source_File": f"annual_conc_by_monitor_{year}.zip",
                    "Source_URL": URL.format(year=year),
                })
    return rows, anchors, changed


def write_notes(results, extras, anchors, changed):
    years = [y for y in range(FIRST_YEAR, LAST_YEAR + 1)
             if results[(COUNTIES[0], y, "air_pm25_annual_mean")]["status"] != "YEAR_FILE_NOT_AVAILABLE"]
    out = ["AIR QUALITY (EPA AQS): SOURCE NOTES", "=" * 64, "",
           "Measures", "-" * 64]
    for measure, spec in MEASURES.items():
        out.append(f"  {measure}: {spec['definition']}")
    out += ["", "  Only monitors meeting EPA's completeness rule are used.",
            "  A blank Value means NOT MEASURED (no usable monitor). It never means zero or clean air.",
            f"  Years published by EPA: {years[0]}-{years[-1]}.", "",
            "Years with data (out of %d published)" % len(years), "-" * 64,
            f"{'Site':<6}{'FIPS':<8}{'PM2.5 mean':>12}{'Ozone 4th max':>16}"]
    for fips in COUNTIES:
        cells = []
        for measure in MEASURES:
            n = sum(1 for y in years if results[(fips, y, measure)]["status"] == "OK")
            cells.append(f"{n}/{len(years)}")
        out.append(f"{SITES[fips]:<6}{fips:<8}{cells[0]:>12}{cells[1]:>16}")

    out += ["", "How stable is each series? (monitor continuity)", "-" * 64,
            "  The county Value averages whichever monitors qualified that year, and that group changes.",
            "  The ANCHOR monitor is the one that reported in the most years. Its own values",
            "  (Value_Anchor_Monitor) come from one instrument, so use them for before/after comparisons.", "",
            f"{'Site':<6}{'Measure':<24}{'Years w/ data':>14}{'Anchor monitor':>16}{'Anchor yrs':>11}{'Set changed':>12}"]
    for measure in MEASURES:
        for fips in COUNTIES:
            if (fips, measure) not in anchors:
                continue
            n = sum(1 for y in years if results[(fips, y, measure)]["status"] == "OK")
            aid, ayears = anchors[(fips, measure)]
            out.append(f"{SITES[fips]:<6}{measure:<24}{n:>14}{aid:>16}{ayears:>11}{changed.get((fips, measure), 0):>12}")

    cert_counts = {}
    for res in results.values():
        if res["status"] == "OK":
            cert_counts[res["cert"]] = cert_counts.get(res["cert"], 0) + 1
    conflicts = sum(r.get("conflicts", 0) for r in results.values())
    out += ["", "Certification status of the data used (rows with data)", "-" * 64]
    for cert, count in sorted(cert_counts.items(), key=lambda kv: -kv[1]):
        out.append(f"  {count:>4}  {cert or '(blank)'}")
    caution = sum(1 for r in results.values() if r["status"] == "OK" and r["cert_level"] == "CAUTION")
    info = sum(1 for r in results.values() if r["status"] == "OK" and r["cert_level"] == "INFO")
    out += [f"  Rows flagged CAUTION (EPA notes QA issues or changed data): {caution}",
            f"  Rows flagged INFO (certification not submitted/complete, a paperwork gap): {info}",
            "  These are EPA's own labels for each record. INFO does not mean the numbers are wrong.", "",
            "Cautions", "-" * 64,
            "  Monitors may sit far from any data center inside the county.",
            f"  Monitor-years where one monitor showed more than one value (averaged): {conflicts}",
            "  Units come straight from EPA's file (see the Units column).",
            "  Years with wildfire smoke keep their smoke-affected readings unless EPA excluded them.", ""]
    out.append("Event types seen in the rows used: " + (", ".join(sorted(extras["events"])) or "(none listed)"))
    NOTES.write_text("\n".join(out) + "\n", encoding="utf-8")


def main():
    results, extras = collect()
    rows, anchors, changed = build_rows(results)
    with OUTPUT.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    write_notes(results, extras, anchors, changed)
    print()
    print("\n".join(NOTES.read_text(encoding="utf-8").splitlines()[:30]))
    print(f"\nSaved {len(rows)} rows to {OUTPUT.name} and notes to {NOTES.name}")


if __name__ == "__main__":
    main()