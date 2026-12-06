# Data Center Site Audit: County Data Collection

Python scripts and output files for the county-level data behind the data center site audit (MIS6399 research paper, UT Dallas). Everything comes from public Census and BLS sources, and each output row carries its source URL. The audit screened 10 data center sites and kept 5 for analysis (PRIN, RENO, ALTO, FORC, BOYD). LEBA was dropped after initial site screening, so this repo has no data for it. The collection scripts pull the other 9 counties, so the CSVs and workbooks also include 4 dropped sites (MESA, TEMP, LOCK, KCMO).

## Sites

| Site ID | County | FIPS | In final audit |
|---|---|---|---|
| PRIN | Crook County, OR | 41013 | Yes |
| RENO | Washoe County, NV | 32031 | Yes |
| ALTO | Polk County, IA | 19153 | Yes |
| FORC | Rutherford County, NC | 37161 | Yes |
| BOYD | Mecklenburg County, VA | 51117 | Yes |
| MESA | Maricopa County, AZ | 04013 | Dropped |
| TEMP | Bell County, TX | 48027 | Dropped |
| LOCK | Niagara County, NY | 36063 | Dropped |
| KCMO | Clay County, MO | 29047 | Dropped |
| LEBA | CyrusOne / Cincinnati Bell, Lebanon, OH | n/a | Dropped after initial site screening |

## Data manifest

### Used in the analysis

| Source | Script | Output | Years | What it measures |
|---|---|---|---|---|
| BLS QCEW | `qcew_collect_<SITE>.py` (one per site) | `qcew_results_<SITE>.xlsx` | 2005-2025 | Annual average employment, total wages, average annual pay (all industries, total covered) |
| Census PEP | `collect_pep_population.py` | `pep_county_data.csv`, `pep_source_notes.txt` | 2000-2025 | County population and housing units |
| Census SAIPE | `collect_saipe.py` | `saipe_county_data.csv`, `saipe_source_notes.txt` | 2000-2024 | Median household income and poverty rate (all ages), with 90% margins of error |
| Census ACS 5-year | `acs_pull.py` | `acs5_2009_2014_2019_2024_county_data.csv`, `acs5_2024_county_data.csv` | 5-year windows ending 2009, 2014, 2019, 2024 | Median home value (B25077), median gross rent (B25064), median household income (B19013), with 90% margins of error |

### Pulled but not used (environmental)

These were collected during screening. They are not part of the analysis, and environmental variables are reported as a limitation of the audit.

| Source | Script | Output | Coverage | What it measures |
|---|---|---|---|---|
| USGS county water use | `water_use.py` | `water_use_data.csv`, `water_use_notes.txt` | 2000, 2005, 2010, 2015 only (not annual) | Irrigation and public supply withdrawals, million gallons per day |
| EPA AQS air quality | `aqs_coverage.py` | `aqs_air_data.csv`, `aqs_air_notes.txt` | 2000-2025 | Annual mean PM2.5 and 4th-highest 8-hour ozone. Several counties have no usable monitor (see notes file) |

## Source notes

- **QCEW.** Each script downloads the BLS annual "all county high level" workbook for every year (`https://data.bls.gov/cew/data/files/<year>/xls/<year>_all_county_high_level.zip`), keeps the county's row for ownership = total covered and industry = total, all industries, and writes one row per year. No API key needed.
- **PEP.** Each measure is stitched from three Census files (2000-2009, 2010-2019, 2020-2025). Nothing is smoothed across the handoffs. The `Source_Change` column marks where the source switches, and `pep_source_notes.txt` lists the size of each jump. The 2020-2025 values are provisional and will be revised.
- **SAIPE.** Model-based estimates, not direct survey counts. Values are not adjusted for inflation. SAIPE 2025 is not published yet.
- **ACS.** Dollar values are in the dollar year of each 5-year window. The `Flag` column marks any estimate with a data quality concern. `acs5_2024_county_data.csv` is the 2024-only pull and is a subset of the four-window file for 2024.
- **Water and air.** A blank `Value` means "not measured", never zero. `Data_Status` says why it is blank.

Every output file carries the source URL or file name for each row, so each number can be traced back to where it came from.

## Setup

Requires Python 3.9 or newer.

```bash
pip install openpyxl     # only the QCEW scripts need this; everything else is standard library
```

SAIPE and ACS need a free Census API key ([request one here](https://api.census.gov/data/key_signup.html)). Set it as an environment variable. Never put it in a file that goes to GitHub.

```bash
export CENSUS_API_KEY=your_key_here
```

## Running

```bash
python qcew_collect_PRIN.py                      # repeat for each site script
python collect_pep_population.py
python collect_saipe.py
python acs_pull.py --vintage 2009 2014 2019 2024
python acs_pull.py --vintage 2024 --sites PRIN RENO ALTO FORC BOYD
python water_use.py                              # needs the two USGS files, see below
python aqs_coverage.py
```

Each script writes its output next to the script (the QCEW scripts write to the folder you run them from).

`water_use.py` needs two files downloaded by hand from the [USGS ScienceBase release](https://www.sciencebase.gov/catalog/item/607607ffd34e018b3201cb92) and placed in the same folder: `IRRIGATION_FinalTable.txt` and `PUBLICSUPPLY_FinalTable.txt`.

## What is and is not in this repo

| In the repo | Not in the repo |
|---|---|
| All `.py` scripts | `*_all_county_high_level/` folders (raw BLS workbooks, about 7 MB each, re-downloadable) |
| Per-site output files (`qcew_results_*.xlsx`) | `IRRIGATION_FinalTable.txt`, `PUBLICSUPPLY_FinalTable.txt` (USGS raw files, 2 to 4 MB each) |
| Combined output CSVs and `*_source_notes.txt` files | API keys |
| | Course and team documents (`.docx`, `.pptx`) |

## Known limitations

- QCEW values can be suppressed for small counties. The scripts print a warning when employment is zero or missing.
- PEP housing units for 2010-2019 are not reconciled to the 2020 Census.
- ACS and SAIPE estimates carry margins of error. Year-to-year differences smaller than the margin may not be meaningful.
- Water use is available only every five years and stops at 2015.
- Air quality coverage is incomplete. Several counties have no monitor for one or both pollutants.
