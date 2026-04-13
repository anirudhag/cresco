# Google Sheet Dashboard

Interactive Streamlit dashboard wired to this Google Sheet tab by default:

`https://docs.google.com/spreadsheets/d/1ZBN15FZKV_kZkgUq5_ygSFJoNIuqbWWRhfLZevTF04Y/edit?gid=857588260#gid=857588260`

## What it includes

- Automatic Google Sheet URL parsing (`spreadsheet id` + `gid`)
- CSV endpoint fallback logic (`export`, `gviz`, `pub`)
- KPI cards (rows, columns, numeric columns, missing values)
- Sidebar filters for categorical fields
- Interactive charts:
  - Time series
  - Category breakdown
  - Correlation heatmap
- Raw data table + filtered CSV download

## Run locally

1. Install dependencies:

   ```bash
   pip install -r requirements.txt
   ```

2. Start the dashboard:

   ```bash
   streamlit run app.py
   ```

3. Open the local Streamlit URL shown in your terminal (typically `http://localhost:8501`).

## Notes on Google Sheet access

If the sheet is private, Google returns a sign-in page instead of CSV data.

To load directly from URL, either:

- Share sheet as **Anyone with the link can view**, or
- Use **File -> Share -> Publish to web** for the target tab.

Alternative fallback:

- Paste raw CSV into the **Optional: paste CSV data here** box in the sidebar, then click **Load dashboard**.
