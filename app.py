import io
import re
from dataclasses import dataclass
from typing import Optional
from urllib.parse import parse_qs, urlparse

import pandas as pd
import plotly.express as px
import requests
import streamlit as st


DEFAULT_SHEET_URL = (
    "https://docs.google.com/spreadsheets/d/"
    "1ZBN15FZKV_kZkgUq5_ygSFJoNIuqbWWRhfLZevTF04Y/edit?gid=857588260#gid=857588260"
)


@dataclass
class SheetReference:
    spreadsheet_id: str
    gid: str


def parse_google_sheet_url(sheet_url: str) -> SheetReference:
    match = re.search(r"/spreadsheets/d/([a-zA-Z0-9-_]+)", sheet_url)
    if not match:
        raise ValueError("Could not find a valid Google Spreadsheet ID in the URL.")

    spreadsheet_id = match.group(1)
    parsed = urlparse(sheet_url)
    query_gid = parse_qs(parsed.query).get("gid", [None])[0]

    fragment_gid = None
    if parsed.fragment:
        fragment_values = parse_qs(parsed.fragment)
        fragment_gid = fragment_values.get("gid", [None])[0]

    gid = query_gid or fragment_gid or "0"
    return SheetReference(spreadsheet_id=spreadsheet_id, gid=gid)


def build_candidate_csv_urls(reference: SheetReference) -> list[str]:
    base = f"https://docs.google.com/spreadsheets/d/{reference.spreadsheet_id}"
    return [
        f"{base}/export?format=csv&gid={reference.gid}",
        f"{base}/gviz/tq?tqx=out:csv&gid={reference.gid}",
        f"{base}/pub?gid={reference.gid}&single=true&output=csv",
    ]


def looks_like_csv(payload: str) -> bool:
    sample = payload.strip()
    if not sample:
        return False
    if sample.lower().startswith("<!doctype html") or sample.lower().startswith("<html"):
        return False
    first_lines = [line for line in sample.splitlines()[:6] if line.strip()]
    if not first_lines:
        return False
    comma_lines = sum("," in line for line in first_lines)
    return comma_lines >= max(1, len(first_lines) // 2)


def fetch_sheet_csv(sheet_url: str, timeout: int = 20) -> tuple[str, str]:
    reference = parse_google_sheet_url(sheet_url)
    errors: list[str] = []

    with requests.Session() as session:
        session.headers.update(
            {
                "User-Agent": (
                    "Mozilla/5.0 (X11; Linux x86_64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0.0.0 Safari/537.36"
                )
            }
        )

        for candidate in build_candidate_csv_urls(reference):
            try:
                response = session.get(candidate, timeout=timeout, allow_redirects=True)
            except requests.RequestException as exc:
                errors.append(f"{candidate} -> request failed: {exc}")
                continue

            body = response.text
            content_type = response.headers.get("content-type", "").lower()

            if response.ok and ("text/csv" in content_type or looks_like_csv(body)):
                return body, candidate

            if (
                "Sign in to your Google Account" in body
                or "Allow Google Sheets access to your necessary cookies" in body
            ):
                errors.append(
                    f"{candidate} -> sheet is not publicly accessible from this environment."
                )
                continue

            errors.append(
                f"{candidate} -> unexpected response "
                f"(status={response.status_code}, content-type='{content_type}')."
            )

    raise RuntimeError("\n".join(errors) or "Could not fetch CSV data from the sheet URL.")


def clean_dataframe(raw_df: pd.DataFrame) -> pd.DataFrame:
    df = raw_df.copy()
    df.columns = [str(col).strip() for col in df.columns]
    df = df.dropna(axis=0, how="all").dropna(axis=1, how="all")
    return df


def coerce_column_types(df: pd.DataFrame) -> pd.DataFrame:
    converted = df.copy()

    for column in converted.columns:
        series = converted[column]
        if pd.api.types.is_numeric_dtype(series) or pd.api.types.is_datetime64_any_dtype(series):
            continue

        as_text = series.astype(str).str.strip()

        # Try numeric conversion first using lightweight currency/percent cleanup.
        numeric_candidate = (
            as_text.str.replace(",", "", regex=False)
            .str.replace("$", "", regex=False)
            .str.replace("%", "", regex=False)
            .str.replace(" ", "", regex=False)
        )
        as_number = pd.to_numeric(numeric_candidate, errors="coerce")
        numeric_ratio = as_number.notna().mean()
        if numeric_ratio >= 0.80 and as_number.notna().sum() >= 3:
            converted[column] = as_number
            continue

        as_datetime = pd.to_datetime(series, errors="coerce")
        datetime_ratio = as_datetime.notna().mean()
        if datetime_ratio >= 0.80 and as_datetime.notna().sum() >= 3:
            converted[column] = as_datetime

    return converted


def apply_filters(df: pd.DataFrame, categorical_columns: list[str]) -> pd.DataFrame:
    filtered = df.copy()
    filter_columns = [col for col in categorical_columns if filtered[col].nunique(dropna=True) <= 30]

    if not filter_columns:
        return filtered

    st.sidebar.subheader("Filters")
    for col in filter_columns[:4]:
        options = sorted([value for value in filtered[col].dropna().unique().tolist()])
        selected = st.sidebar.multiselect(f"{col}", options, default=options)
        if selected:
            filtered = filtered[filtered[col].isin(selected)]
        else:
            filtered = filtered.iloc[0:0]

    return filtered


def pick_optional_color_column(columns: list[str], key: str) -> Optional[str]:
    color_options = ["(None)"] + columns
    selected = st.selectbox("Color by", color_options, key=key)
    return None if selected == "(None)" else selected


def show_dashboard(df: pd.DataFrame, source_note: str) -> None:
    st.caption(source_note)

    numeric_columns = df.select_dtypes(include="number").columns.tolist()
    datetime_columns = df.select_dtypes(include=["datetime64[ns]", "datetime64[ns, UTC]"]).columns.tolist()
    categorical_columns = [col for col in df.columns if col not in set(numeric_columns + datetime_columns)]

    filtered = apply_filters(df, categorical_columns)
    if filtered.empty:
        st.warning("No rows match the active filters.")
        return

    missing_values = int(filtered.isna().sum().sum())

    kpi_1, kpi_2, kpi_3, kpi_4 = st.columns(4)
    kpi_1.metric("Rows", f"{len(filtered):,}")
    kpi_2.metric("Columns", f"{len(filtered.columns):,}")
    kpi_3.metric("Numeric Columns", f"{len(numeric_columns):,}")
    kpi_4.metric("Missing Values", f"{missing_values:,}")

    tab_overview, tab_charts, tab_data = st.tabs(["Overview", "Charts", "Data"])

    with tab_overview:
        st.subheader("Data Preview")
        st.dataframe(filtered.head(50), use_container_width=True)

        if numeric_columns:
            st.subheader("Numeric Summary")
            st.dataframe(
                filtered[numeric_columns].describe().transpose(),
                use_container_width=True,
            )
        else:
            st.info("No numeric columns were detected for summary stats.")

    with tab_charts:
        if datetime_columns and numeric_columns:
            st.subheader("Time Series")
            left, right, third = st.columns(3)
            with left:
                x_col = st.selectbox("Date column", datetime_columns, key="line_x")
            with right:
                y_col = st.selectbox("Metric", numeric_columns, key="line_y")
            with third:
                line_color = pick_optional_color_column(categorical_columns, "line_color")

            line_df = filtered.sort_values(x_col)
            fig = px.line(line_df, x=x_col, y=y_col, color=line_color, markers=True)
            st.plotly_chart(fig, use_container_width=True)
        else:
            st.info("Add at least one date column and one numeric column for time series charts.")

        if categorical_columns and numeric_columns:
            st.subheader("Category Breakdown")
            c1, c2, c3 = st.columns(3)
            with c1:
                category_col = st.selectbox("Category", categorical_columns, key="bar_category")
            with c2:
                metric_col = st.selectbox("Metric", numeric_columns, key="bar_metric")
            with c3:
                agg_fn = st.selectbox("Aggregation", ["sum", "mean", "median", "count"], key="bar_agg")

            grouped = (
                filtered.groupby(category_col, dropna=False)[metric_col]
                .agg(agg_fn)
                .sort_values(ascending=False)
                .reset_index()
            )
            top_n = st.slider("Top categories", min_value=5, max_value=40, value=12, step=1, key="bar_top_n")
            fig = px.bar(grouped.head(top_n), x=category_col, y=metric_col)
            st.plotly_chart(fig, use_container_width=True)
        else:
            st.info("Add at least one categorical and one numeric column for category charts.")

        if len(numeric_columns) >= 2:
            st.subheader("Correlation Heatmap")
            corr = filtered[numeric_columns].corr(numeric_only=True)
            fig = px.imshow(
                corr,
                text_auto=".2f",
                aspect="auto",
                color_continuous_scale="RdBu_r",
                zmin=-1,
                zmax=1,
            )
            st.plotly_chart(fig, use_container_width=True)
        else:
            st.info("At least two numeric columns are needed for correlations.")

    with tab_data:
        st.subheader("Full Dataset")
        st.dataframe(filtered, use_container_width=True)
        csv_data = filtered.to_csv(index=False).encode("utf-8")
        st.download_button(
            label="Download filtered data as CSV",
            data=csv_data,
            file_name="dashboard_filtered_data.csv",
            mime="text/csv",
        )


def main() -> None:
    st.set_page_config(page_title="Google Sheet Dashboard", layout="wide")
    st.title("Google Sheet Dashboard")
    st.write("Build interactive charts and KPIs directly from a Google Sheet tab.")

    st.sidebar.header("Source")
    sheet_url = st.sidebar.text_input("Google Sheet URL", value=DEFAULT_SHEET_URL)
    manual_csv = st.sidebar.text_area(
        "Optional: paste CSV data here",
        help="Useful when the sheet is private and not published publicly.",
        height=120,
    )
    refresh = st.sidebar.button("Load dashboard")

    if not refresh:
        st.info("Click **Load dashboard** in the sidebar to fetch and visualize the data.")
        return

    try:
        if manual_csv.strip():
            csv_text = manual_csv
            source_note = "Source: pasted CSV data"
        else:
            with st.spinner("Fetching data from Google Sheets..."):
                csv_text, source_url = fetch_sheet_csv(sheet_url)
            source_note = f"Source endpoint: {source_url}"

        df = pd.read_csv(io.StringIO(csv_text))
        df = clean_dataframe(df)
        if df.empty:
            st.warning("The loaded dataset is empty after removing blank rows/columns.")
            return
        df = coerce_column_types(df)
        show_dashboard(df, source_note)
    except Exception as exc:  # noqa: BLE001
        st.error(f"Failed to load data: {exc}")
        st.markdown(
            """
### If your sheet is private
- Share it as **Anyone with the link can view**, or
- Use **File -> Share -> Publish to web** and keep the same tab `gid`.

Then click **Load dashboard** again.
"""
        )


if __name__ == "__main__":
    main()
