from pathlib import Path

import altair as alt
import duckdb
import pandas as pd
import streamlit as st

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data" / "processed"
CLEAN_PARQUET = DATA_DIR / "service_requests_clean.parquet"
RUN_PARQUET = DATA_DIR / "pipeline_summary.parquet"
REJECT_PARQUET = DATA_DIR / "reject_summary.parquet"

SORT_OPTIONS = {
    "Total Requests": "total_requests DESC, site ASC",
    "Open Backlog": "open_backlog DESC, total_requests DESC, site ASC",
    "Median Resolution (hrs)": "median_hrs DESC NULLS LAST, site ASC",
    "Completion Rate (%)": "completion_pct DESC NULLS LAST, site ASC",
}


def _sql_path(path: Path) -> str:
    return path.resolve().as_posix().replace("'", "''")


def _build_where(start_date, end_date, categories, areas, priorities):
    clauses = ["request_date BETWEEN ? AND ?"]
    params = [start_date, end_date]

    if categories:
        placeholders = ", ".join(["?"] * len(categories))
        clauses.append(f"category_group IN ({placeholders})")
        params.extend(categories)

    if areas:
        placeholders = ", ".join(["?"] * len(areas))
        clauses.append(f"site IN ({placeholders})")
        params.extend(areas)

    if priorities:
        placeholders = ", ".join(["?"] * len(priorities))
        clauses.append(f"priority IN ({placeholders})")
        params.extend(priorities)

    return " AND ".join(clauses), params


@st.cache_data
def load_filter_options():
    src = _sql_path(CLEAN_PARQUET)
    con = duckdb.connect()
    try:
        min_date, max_date = con.execute(
            f"SELECT MIN(request_date), MAX(request_date) FROM read_parquet('{src}')"
        ).fetchone()
        categories = [
            r[0]
            for r in con.execute(
                f"SELECT DISTINCT category_group FROM read_parquet('{src}') ORDER BY 1"
            ).fetchall()
        ]
        areas = [
            r[0]
            for r in con.execute(
                f"SELECT DISTINCT site FROM read_parquet('{src}') ORDER BY 1"
            ).fetchall()
        ]
        priorities = [
            r[0]
            for r in con.execute(
                f"SELECT DISTINCT priority FROM read_parquet('{src}') ORDER BY 1"
            ).fetchall()
        ]
        return min_date, max_date, categories, areas, priorities
    finally:
        con.close()


@st.cache_data
def load_filtered_views(start_date, end_date, categories, areas, priorities, rank_by, granularity):
    src = _sql_path(CLEAN_PARQUET)
    where_sql, params = _build_where(start_date, end_date, categories, areas, priorities)
    order_sql = SORT_OPTIONS[rank_by]

    if granularity == "Monthly":
        period_expr = "CAST(date_trunc('month', request_date) AS DATE)"
    elif granularity == "Weekly":
        period_expr = "CAST(date_trunc('week', request_date) AS DATE)"
    else:
        period_expr = "request_date"

    con = duckdb.connect()
    try:
        kpis = con.execute(
            f"""
            SELECT
                COUNT(*) AS total_requests,
                COUNT(*) FILTER (WHERE is_completed) AS completed,
                COUNT(*) FILTER (WHERE NOT is_completed) AS open_backlog,
                ROUND(100.0 * COUNT(*) FILTER (WHERE is_completed) / NULLIF(COUNT(*), 0), 1) AS completion_pct,
                ROUND(MEDIAN(resolution_hrs) FILTER (WHERE is_completed), 1) AS median_hrs
            FROM read_parquet('{src}')
            WHERE {where_sql}
            """,
            params,
        ).fetchdf()

        ranking = con.execute(
            f"""
            WITH site_agg AS (
                SELECT
                    site,
                    COUNT(*) AS total_requests,
                    COUNT(*) FILTER (WHERE is_completed) AS completed,
                    COUNT(*) FILTER (WHERE NOT is_completed) AS open_backlog,
                    CAST(ROUND(100.0 * COUNT(*) FILTER (WHERE is_completed) / NULLIF(COUNT(*), 0), 1) AS DOUBLE) AS completion_pct,
                    CAST(ROUND(MEDIAN(resolution_hrs) FILTER (WHERE is_completed), 1) AS DOUBLE) AS median_hrs,
                    CAST(ROUND(AVG(resolution_hrs) FILTER (WHERE is_completed), 1) AS DOUBLE) AS avg_hrs,
                    MIN(hours_basis) AS hours_basis
                FROM read_parquet('{src}')
                WHERE {where_sql}
                GROUP BY site
            )
            SELECT
                ROW_NUMBER() OVER (ORDER BY {order_sql}) AS rank,
                site,
                total_requests,
                completed,
                open_backlog,
                completion_pct,
                median_hrs,
                avg_hrs,
                hours_basis
            FROM site_agg
            ORDER BY rank
            """,
            params,
        ).fetchdf()

        trend = con.execute(
            f"""
            SELECT
                {period_expr} AS period,
                COUNT(*) AS total_requests,
                COUNT(*) FILTER (WHERE is_completed) AS completed,
                COUNT(*) FILTER (WHERE NOT is_completed) AS open_backlog
            FROM read_parquet('{src}')
            WHERE {where_sql}
            GROUP BY 1
            ORDER BY 1
            """,
            params,
        ).fetchdf()

        by_category = con.execute(
            f"""
            SELECT
                category_group,
                COUNT(*) AS requests
            FROM read_parquet('{src}')
            WHERE {where_sql}
            GROUP BY category_group
            ORDER BY requests DESC
            """,
            params,
        ).fetchdf()

        by_status = con.execute(
            f"""
            SELECT
                status,
                COUNT(*) AS requests
            FROM read_parquet('{src}')
            WHERE {where_sql}
            GROUP BY status
            ORDER BY requests DESC
            """,
            params,
        ).fetchdf()

        return kpis, ranking, trend, by_category, by_status
    finally:
        con.close()


@st.cache_data
def load_pipeline_quality():
    if not (RUN_PARQUET.exists() and REJECT_PARQUET.exists()):
        return None, None
    run_src = _sql_path(RUN_PARQUET)
    rej_src = _sql_path(REJECT_PARQUET)
    con = duckdb.connect()
    try:
        run_df = con.execute(f"SELECT * FROM read_parquet('{run_src}')").fetchdf()
        rej_df = con.execute(f"SELECT * FROM read_parquet('{rej_src}')").fetchdf()
        return run_df, rej_df
    finally:
        con.close()


def main():
    st.set_page_config(
        page_title="CivicPulse - Aravali Estates",
        layout="wide",
    )

    st.title("CivicPulse: Aravali Estates Service Analytics")
    st.caption(
        "Interactive service-request dashboard powered by DuckDB over Parquet (PII-free analytical dataset)."
    )

    if not CLEAN_PARQUET.exists():
        st.error(
            f"Parquet dataset not found at `{CLEAN_PARQUET}`. Run `python -m src.export_parquet` first."
        )
        st.stop()

    min_date, max_date, all_categories, all_areas, all_priorities = load_filter_options()

    # Sidebar filters
    st.sidebar.header("Filters")
    date_selection = st.sidebar.date_input(
        "Date range",
        value=(min_date, max_date),
        min_value=min_date,
        max_value=max_date,
        format="DD/MM/YYYY",
    )
    if isinstance(date_selection, tuple):
        if len(date_selection) == 2:
            start_date, end_date = date_selection
        elif len(date_selection) == 1:
            start_date = end_date = date_selection[0]
        else:
            start_date, end_date = min_date, max_date
    else:
        start_date = end_date = date_selection

    selected_categories = st.sidebar.multiselect(
        "Category",
        options=all_categories,
        default=[],
        placeholder="All categories",
        help="Leave empty to include all service categories.",
    )
    selected_areas = st.sidebar.multiselect(
        "Area (Site)",
        options=all_areas,
        default=[],
        placeholder="All areas",
        help="Leave empty to include all sites.",
    )
    selected_priorities = st.sidebar.multiselect(
        "Priority",
        options=all_priorities,
        default=[],
        placeholder="All priorities",
        help="HIGH and UNSPECIFIED are preserved separately pending SLA clarification.",
    )

    st.sidebar.divider()
    rank_by = st.sidebar.selectbox("Rank areas by", list(SORT_OPTIONS.keys()), index=0)
    granularity = st.sidebar.radio("Trend interval", ["Monthly", "Weekly", "Daily"], index=0, horizontal=True)

    kpis_df, ranking_df, trend_df, cat_df, status_df = load_filtered_views(
        start_date,
        end_date,
        tuple(selected_categories),
        tuple(selected_areas),
        tuple(selected_priorities),
        rank_by,
        granularity,
    )

    cat_label = ", ".join(selected_categories) if len(selected_categories) in (1, 2) else (
        f"{len(selected_categories)} selected" if selected_categories else "All"
    )
    area_label = ", ".join(selected_areas) if len(selected_areas) in (1, 2) else (
        f"{len(selected_areas)} selected" if selected_areas else "All"
    )
    prio_label = ", ".join(selected_priorities) if selected_priorities else "All"

    # Active scope summary box
    with st.container(border=True):
        st.markdown(
            f"**Active scope:** `{start_date.strftime('%d %b %Y')}` to `{end_date.strftime('%d %b %Y')}`"
            f" &nbsp;|&nbsp; **Categories:** {cat_label}"
            f" &nbsp;|&nbsp; **Areas:** {area_label}"
            f" &nbsp;|&nbsp; **Priority:** {prio_label}"
        )

    total_req = int(kpis_df.loc[0, "total_requests"])
    if total_req == 0:
        st.info("No requests match the selected filters. Adjust the date range or clear a filter.")
        return

    completed_req = int(kpis_df.loc[0, "completed"])
    backlog_req = int(kpis_df.loc[0, "open_backlog"])
    completion_pct = float(kpis_df.loc[0, "completion_pct"]) if pd.notna(kpis_df.loc[0, "completion_pct"]) else 0.0
    backlog_pct = round(100.0 * backlog_req / total_req, 1)
    median_hrs = kpis_df.loc[0, "median_hrs"]
    active_areas = len(ranking_df)

    # KPI cards row
    c1, c2, c3, c4 = st.columns(4)
    c1.metric(
        "Total Requests",
        f"{total_req:,}",
        delta=f"{active_areas} active area{'s' if active_areas != 1 else ''}",
        delta_color="off",
        delta_arrow="off",
        border=True,
        height="stretch",
    )
    c2.metric(
        "Completed",
        f"{completed_req:,}",
        delta=f"{completion_pct:.1f}% completion",
        delta_color="green",
        delta_arrow="off",
        border=True,
        height="stretch",
    )
    c3.metric(
        "Open / Backlog",
        f"{backlog_req:,}",
        delta=f"{backlog_pct:.1f}% pending",
        delta_color="orange",
        delta_arrow="off",
        border=True,
        height="stretch",
    )
    c4.metric(
        "Median Resolution",
        f"{float(median_hrs):.1f} hrs" if pd.notna(median_hrs) else "N/A",
        delta="Elapsed clock hours",
        delta_color="off",
        delta_arrow="off",
        border=True,
        height="stretch",
    )

    st.caption(
        "Resolution times reflect elapsed clock hours for completed requests. "
        "Formal WORKING-hours SLA breach and penalty figures are excluded until shift/holiday rules are finalized."
    )

    # Trend chart box
    with st.container(border=True):
        st.subheader(f"Request Trends ({granularity})")
        trend_df["period"] = pd.to_datetime(trend_df["period"])
        trend_long = trend_df.melt(
            id_vars="period",
            value_vars=["total_requests", "completed", "open_backlog"],
            var_name="metric",
            value_name="requests",
        )
        metric_labels = {
            "total_requests": "Total",
            "completed": "Completed",
            "open_backlog": "Open / Backlog",
        }
        trend_long["metric"] = trend_long["metric"].map(metric_labels)
        axis_fmt = "%b %Y" if granularity == "Monthly" else "%d %b %Y"

        trend_chart = (
            alt.Chart(trend_long)
            .mark_line(point=True)
            .encode(
                x=alt.X("period:T", title="Period", axis=alt.Axis(format=axis_fmt)),
                y=alt.Y("requests:Q", title="Requests"),
                color=alt.Color("metric:N", title="Series"),
                tooltip=[
                    alt.Tooltip("period:T", title="Period", format=axis_fmt),
                    alt.Tooltip("metric:N", title="Series"),
                    alt.Tooltip("requests:Q", title="Requests", format=","),
                ],
            )
            .properties(height=320)
        )
        st.altair_chart(trend_chart, width="stretch")

    # Ranked table box
    with st.container(border=True):
        st.subheader(f"Ranked Areas Table (sorted by {rank_by})")
        st.dataframe(
            ranking_df,
            width="stretch",
            height="content",
            hide_index=True,
            column_config={
                "rank": st.column_config.NumberColumn("Rank", format="%d"),
                "site": st.column_config.TextColumn("Area (Site)"),
                "total_requests": st.column_config.NumberColumn("Total", format="%,d"),
                "completed": st.column_config.NumberColumn("Completed", format="%,d"),
                "open_backlog": st.column_config.NumberColumn("Open / Backlog", format="%,d"),
                "completion_pct": st.column_config.NumberColumn("Completion (%)", format="%.1f%%"),
                "median_hrs": st.column_config.NumberColumn("Median Hrs (Clock)", format="%.1f"),
                "avg_hrs": st.column_config.NumberColumn("Avg Hrs (Clock)", format="%.1f"),
                "hours_basis": st.column_config.TextColumn("Target SLA Basis"),
            },
        )
        st.download_button(
            "Download ranked table (CSV)",
            data=ranking_df.to_csv(index=False).encode("utf-8"),
            file_name="civicpulse_area_ranking.csv",
            mime="text/csv",
        )

    # Category & Status breakdown boxes
    col_left, col_right = st.columns(2)
    with col_left:
        with st.container(border=True):
            st.subheader("Requests by Category")
            cat_chart = (
                alt.Chart(cat_df)
                .mark_bar()
                .encode(
                    x=alt.X("requests:Q", title="Requests"),
                    y=alt.Y("category_group:N", sort="-x", title="Category"),
                    tooltip=[
                        alt.Tooltip("category_group:N", title="Category"),
                        alt.Tooltip("requests:Q", title="Requests", format=","),
                    ],
                )
                .properties(height=300)
            )
            st.altair_chart(cat_chart, width="stretch")

    with col_right:
        with st.container(border=True):
            st.subheader("Requests by Status")
            status_chart = (
                alt.Chart(status_df)
                .mark_bar()
                .encode(
                    x=alt.X("status:N", sort="-y", title="Status"),
                    y=alt.Y("requests:Q", title="Requests"),
                    tooltip=[
                        alt.Tooltip("status:N", title="Status"),
                        alt.Tooltip("requests:Q", title="Requests", format=","),
                    ],
                )
                .properties(height=300)
            )
            st.altair_chart(status_chart, width="stretch")

    # Data quality summary
    run_df, rej_df = load_pipeline_quality()
    if run_df is not None and rej_df is not None:
        with st.expander("Data Quality & Full-Year Ingestion Summary (12 monthly files)"):
            t_read = int(run_df["rows_read"].sum())
            t_loaded = int(run_df["rows_loaded"].sum())
            t_rej = int(run_df["rows_set_aside"].sum())
            m1, m2, m3 = st.columns(3)
            m1.metric("Rows Read", f"{t_read:,}", border=True, height="stretch")
            m2.metric("Rows Loaded", f"{t_loaded:,}", border=True, height="stretch")
            m3.metric("Rows Set Aside", f"{t_rej:,}", border=True, height="stretch")

            st.caption(
                "Personal identifiers (RESIDENT, MOBILE), flat numbers, and request IDs are excluded "
                "from the published Parquet files. Sub-categories for ELECTRICAL, LIFT, and PLUMBING "
                "are standardized into category groups while retaining raw labels in Parquet."
            )
            q1, q2 = st.columns(2)
            with q1:
                st.write("**Set-aside reasons**")
                st.dataframe(
                    rej_df,
                    width="stretch",
                    height="content",
                    hide_index=True,
                    column_config={
                        "reason_code": st.column_config.TextColumn("Reason Code"),
                        "row_count": st.column_config.NumberColumn("Rows", format="%,d"),
                    },
                )
            with q2:
                st.write("**Monthly file reconciliation**")
                st.dataframe(
                    run_df,
                    width="stretch",
                    height="content",
                    hide_index=True,
                    column_config={
                        "source_file": st.column_config.TextColumn("Source File"),
                        "rows_read": st.column_config.NumberColumn("Read", format="%,d"),
                        "rows_loaded": st.column_config.NumberColumn("Loaded", format="%,d"),
                        "rows_set_aside": st.column_config.NumberColumn("Set Aside", format="%,d"),
                    },
                )


if __name__ == "__main__":
    main()
