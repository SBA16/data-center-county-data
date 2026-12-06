# Data Center Before/After Impact Analysis

## Project Overview

This analysis examines changes in county-level economic and socioeconomic indicators before and after the opening of major data centers across the United States.

Developed as part of the MIS 6399 graduate project at The University of Texas at Dallas, the analysis uses historical data from 2005–2025 to evaluate whether observed changes exceed expected historical trends.

## Key Performance Indicators

- Average Employment
- Total Wages
- Average Annual Pay
- Real GDP
- Population
- Housing Units
- Median Household Income
- Poverty Rate

Median home value and gross rent are included when sufficient historical data is available.

## Methodology

- **Data Preprocessing:** Extracts, cleans, and consolidates county-level annual economic data.
- **Regression Counterfactual Modeling:** Estimates expected economic outcomes based on pre-opening trends.
- **State-Level Controls:** Integrates FRED data to account for broader statewide economic changes.
- **A/B Hypothesis Testing:** Uses paired t-tests to compare actual and projected post-opening outcomes.
- **Before/After Analysis:** Compares pre-opening and post-opening averages using Welch's t-test.
- **Correlation Analysis:** Examines relationships between data center openings, KPI growth rates, and economic indicators.
- **Placebo Testing:** Evaluates whether observed changes are uniquely associated with the actual opening year.

## Visualizations

- Actual vs. projected economic trends with 95% prediction intervals
- Before-and-after KPI comparisons
- Economic impact heatmaps
- Indexed KPI trajectories
- Percentage change analysis
- Correlation heatmaps
- Placebo test visualizations

## Technologies Used

- Python
- Pandas
- NumPy
- Matplotlib
- SciPy
- Statsmodels
- FRED (Federal Reserve Economic Data)
- Google Colab

## How to Run

1. Open `MIS6399_Before_After_Analysis.ipynb` in Google Colab.
2. Select **Runtime → Run all**.
3. Upload the latest `Data_Center_Site_Audit` Excel workbook when prompted.
4. The notebook automatically selects sites marked as KEEP in the `Site_Screening` worksheet.
5. Review the generated statistical results and visualizations.
6. Download the generated `before_after_outputs.zip` file.

An internet connection is required to retrieve state-level FRED data. The notebook uses historical trend projections when state-level controls are unavailable.

## Outputs

- Cleaned county-year panel dataset
- Statistical analysis results in Excel and CSV formats
- KPI percentage change summaries
- Correlation and placebo test results
- Exportable PNG visualizations

## Limitations

The analysis identifies associations rather than definitive causal effects. Short historical periods, overlapping economic events, limited control variables, and multiple statistical comparisons may affect the reliability of the estimates.

## Academic Project

**Course:** MIS 6399  
**University:** The University of Texas at Dallas
