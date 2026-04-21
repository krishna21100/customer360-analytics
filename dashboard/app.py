"""
Customer 360 + Churn Analytics — Streamlit Dashboard
=====================================================
Run:  streamlit run dashboard/app.py
      (from project root, with .venv activated)
"""

import os
import pathlib
import re

import duckdb
import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from PIL import Image

# ---------------------------------------------------------------------------
# Paths & mode
# ---------------------------------------------------------------------------
SCRIPT_DIR   = pathlib.Path(__file__).parent
PROJECT_ROOT = SCRIPT_DIR.parent
DB_PATH      = PROJECT_ROOT / "warehouse" / "customer360.duckdb"
FI_IMG_PATH  = PROJECT_ROOT / "ml" / "models" / "feature_importance.png"

# When ATHENA_MODE=true, read from Amazon Athena via PyAthena instead of DuckDB.
ATHENA_MODE    = os.environ.get("ATHENA_MODE", "").lower() in ("1", "true", "yes")
ATHENA_REGION  = os.environ.get("AWS_DEFAULT_REGION", "ap-south-1")
ATHENA_STAGING = os.environ.get(
    "ATHENA_S3_STAGING_DIR",
    "s3://customer360-krishna-datalake/athena-results/",
)
ATHENA_SCHEMA  = os.environ.get("ATHENA_SCHEMA", "customer360")

# ---------------------------------------------------------------------------
# Palette & style constants
# ---------------------------------------------------------------------------
RISK_COLORS = {
    "High":   "#ef4444",   # red-500
    "Medium": "#f59e0b",   # amber-500
    "Low":    "#22c55e",   # green-500
}

PLAN_PALETTE = px.colors.qualitative.Set2

CHART_LAYOUT = dict(
    font_family="Inter, system-ui, sans-serif",
    plot_bgcolor="rgba(0,0,0,0)",
    paper_bgcolor="rgba(0,0,0,0)",
)

# ---------------------------------------------------------------------------
# Custom CSS
# ---------------------------------------------------------------------------
CUSTOM_CSS = """
<style>
    .block-container { padding-top: 1.5rem; }
    [data-testid="stMetric"] {
        background: linear-gradient(135deg, #f8fafc 0%, #f1f5f9 100%);
        border: 1px solid #e2e8f0;
        border-radius: 0.75rem;
        padding: 0.75rem 1rem;
    }
    .query-example {
        background: #f1f5f9;
        border-left: 3px solid #2563eb;
        padding: 0.4rem 0.8rem;
        margin: 0.25rem 0;
        border-radius: 0 0.4rem 0.4rem 0;
        font-size: 0.85rem;
        color: #334155;
    }
</style>
"""

# ---------------------------------------------------------------------------
# Data loading — cached per session
# ---------------------------------------------------------------------------

@st.cache_data(ttl=300)
def load_data(plan_filter: tuple, region_filter: tuple) -> dict:
    """Load all mart tables from DuckDB (default) or Athena (ATHENA_MODE=true)."""
    plan_clause   = _in_clause("plan_type",   plan_filter)
    region_clause = _in_clause("region",      region_filter)
    where_360     = _where(plan_clause, region_clause)

    ltv_plan  = _in_clause("plan_type", plan_filter)
    ltv_where = f"WHERE {ltv_plan}" if ltv_plan else ""
    bill_plan  = _in_clause("plan_type", plan_filter)
    bill_where = f"WHERE {bill_plan}" if bill_plan else ""

    if ATHENA_MODE:
        from pyathena import connect
        con = connect(
            s3_staging_dir=ATHENA_STAGING,
            region_name=ATHENA_REGION,
            schema_name=ATHENA_SCHEMA,
        )
        c360 = pd.read_sql(
            f"SELECT * FROM {ATHENA_SCHEMA}.mart_customer_360 {where_360}",
            con,
        )
        cohort = pd.read_sql(
            f"SELECT * FROM {ATHENA_SCHEMA}.mart_ltv_cohort {ltv_where} ORDER BY cohort_month",
            con,
        )
        billing = pd.read_sql(
            f"SELECT * FROM {ATHENA_SCHEMA}.billing_transactions {bill_where}",
            con,
        )
        con.close()
        return {"c360": c360, "cohort": cohort, "billing": billing}

    con = duckdb.connect(str(DB_PATH), read_only=True)

    # mart_customer_360 is built by dbt BEFORE ML scoring runs, so its
    # churn_probability / risk_bucket columns are NULL / 'Unknown'. Left-join
    # with marts.churn_scores (written by ml/score_churn.py) so downstream
    # pages always see real ML scores when they are available.
    has_ml_scores = bool(
        con.execute(
            "SELECT COUNT(*) FROM information_schema.tables "
            "WHERE table_schema = 'marts' AND table_name = 'churn_scores'"
        ).fetchone()[0]
    )

    if has_ml_scores:
        c360 = con.execute(
            f"""
            SELECT
                c.* EXCLUDE (churn_probability, risk_bucket),
                COALESCE(s.churn_probability, c.churn_probability) AS churn_probability,
                COALESCE(s.risk_bucket,      c.risk_bucket)       AS risk_bucket
            FROM main_marts.mart_customer_360 c
            LEFT JOIN marts.churn_scores s USING (customer_id)
            {where_360}
            """
        ).df()
    else:
        c360 = con.execute(
            f"SELECT * FROM main_marts.mart_customer_360 {where_360}"
        ).df()

    cohort = con.execute(
        f"SELECT * FROM main_marts.mart_ltv_cohort {ltv_where} ORDER BY cohort_month"
    ).df()

    billing = con.execute(
        f"SELECT * FROM raw.billing_transactions {bill_where}"
    ).df()

    con.close()
    return {"c360": c360, "cohort": cohort, "billing": billing}


def _in_clause(col: str, values: tuple) -> str:
    if not values:
        return ""
    quoted = ", ".join(f"'{v}'" for v in values)
    return f"{col} IN ({quoted})"


def _where(*clauses) -> str:
    active = [c for c in clauses if c]
    return ("WHERE " + " AND ".join(active)) if active else ""


# ---------------------------------------------------------------------------
# Export helpers — CSV only (kaleido/PNG export removed to avoid runtime errors)
# ---------------------------------------------------------------------------

def export_dataframe_button(df: pd.DataFrame, filename: str, key: str):
    """Render a download button that exports a DataFrame as CSV."""
    st.download_button(
        "⬇ Download data as CSV",
        data=df.to_csv(index=False).encode(),
        file_name=filename,
        mime="text/csv",
        key=key,
    )


def export_report_section(figs: list, tables: list, page_name: str):
    """Render CSV download buttons for every chart's underlying data plus any
    standalone tables on the page. PNG export has been removed.

    `figs` — list of (fig, name) tuples; each fig must have a `_export_df`
             attribute set to the dataframe used to build it, OR a name that
             matches a table. If `_export_df` is absent the fig is skipped.
    `tables` — list of (dataframe, name) tuples exported as CSV.
    """
    # Collect everything that can be exported as CSV
    csv_items: list[tuple[pd.DataFrame, str]] = []
    for fig, name in figs:
        df = getattr(fig, "_export_df", None)
        if df is not None:
            csv_items.append((df, name))
    csv_items.extend(tables)

    if not csv_items:
        return

    st.divider()
    st.subheader("📥 Export Report")
    cols = st.columns(len(csv_items))
    for idx, (df, name) in enumerate(csv_items):
        with cols[idx]:
            export_dataframe_button(
                df,
                f"{page_name}_{name}.csv",
                key=f"exp_{page_name}_{name}_csv",
            )


def _attach_df(fig, df: pd.DataFrame):
    """Attach the source dataframe to a Plotly figure for CSV export."""
    try:
        fig._export_df = df
    except Exception:
        pass
    return fig


# ---------------------------------------------------------------------------
# Trendline helper — linear regression via numpy (replaces plotly OLS)
# ---------------------------------------------------------------------------

def _add_linear_trendline(fig, x_values, y_values, line_color: str = "#ef4444"):
    """Fit a simple linear regression with numpy.polyfit and overlay it.

    Returns the R² as a float (0.0 when degenerate). Does not require statsmodels
    or plotly.express.trendline_functions (both of which break on some installs).
    """
    y = np.asarray(pd.Series(y_values).astype(float).values)
    # Convert x to a float array — handles datetimes via .astype("int64")
    x_ser = pd.Series(x_values)
    if np.issubdtype(x_ser.dtype, np.datetime64):
        x_num = x_ser.astype("int64").to_numpy().astype(float)
    else:
        x_num = x_ser.astype(float).to_numpy()

    mask = ~(np.isnan(x_num) | np.isnan(y))
    x_num, y = x_num[mask], y[mask]
    x_plot = x_ser[mask].to_numpy()

    if len(x_num) < 2:
        return 0.0

    slope, intercept = np.polyfit(x_num, y, 1)
    y_fit = slope * x_num + intercept

    ss_res = float(np.sum((y - y_fit) ** 2))
    ss_tot = float(np.sum((y - y.mean()) ** 2))
    r2 = 1 - ss_res / ss_tot if ss_tot > 0 else 0.0

    fig.add_trace(
        go.Scatter(
            x=x_plot,
            y=y_fit,
            mode="lines",
            name="Linear fit",
            line=dict(color=line_color, dash="dash", width=2),
            hoverinfo="skip",
            showlegend=False,
        )
    )
    return r2


# ---------------------------------------------------------------------------
# Page: Overview
# ---------------------------------------------------------------------------

def page_overview(data: dict):
    """Render the Overview page: KPI metrics, plan/region breakdowns, and churn probability histogram."""
    c360 = data["c360"]

    st.header("Overview")
    st.caption("High-level health of the customer base after applying sidebar filters.")

    # Safely coerce numeric columns: NaN/None → 0 for aggregation and guard
    # against empty dataframes so the KPI cards never render blank.
    total       = len(c360)
    if total == 0:
        st.warning("No customers match the current filters.")
        return

    churned      = int(pd.Series(c360["is_churned"]).fillna(False).astype(bool).sum())
    active       = total - churned
    avg_ltv      = float(pd.to_numeric(c360["lifetime_value"], errors="coerce").fillna(0).mean())
    churn_probs  = pd.to_numeric(c360["churn_probability"], errors="coerce")
    avg_churn_p  = float(churn_probs.dropna().mean()) if churn_probs.notna().any() else float("nan")
    failed_rate  = float(pd.to_numeric(c360["failed_payment_rate"], errors="coerce").fillna(0).mean())

    def _pct(x: float) -> str:
        return "—" if x != x else f"{x:.1%}"  # NaN-safe

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total Customers",     f"{total:,}")
    c2.metric("Active",              f"{active:,}",   delta=f"{active/total:.0%} of total")
    c3.metric("Churned",             f"{churned:,}",  delta=f"{churned/total:.0%} of total", delta_color="inverse")
    c4.metric("Avg Churn Probability", _pct(avg_churn_p))

    c5, c6 = st.columns(2)
    c5.metric("Avg Lifetime Value",  f"${avg_ltv:,.2f}")
    c6.metric("Avg Failed Payment Rate", _pct(failed_rate))

    st.divider()

    col_a, col_b = st.columns(2)
    report_figs = []

    with col_a:
        st.subheader("Customers by Plan")
        plan_counts = (
            c360.groupby("plan_type")
            .agg(count=("customer_id", "count"), avg_ltv=("lifetime_value", "mean"))
            .reset_index()
        )
        fig = px.bar(
            plan_counts, x="plan_type", y="count",
            color="plan_type",
            color_discrete_sequence=PLAN_PALETTE,
            text="count",
            labels={"plan_type": "Plan", "count": "Customers"},
        )
        fig.update_traces(textposition="outside")
        fig.update_layout(showlegend=False, margin=dict(t=20, b=10), **CHART_LAYOUT)
        st.plotly_chart(fig, width="stretch")
        report_figs.append((fig, "customers_by_plan"))

    with col_b:
        st.subheader("Customers by Region")
        region_counts = c360["region"].value_counts().reset_index()
        region_counts.columns = ["region", "count"]
        fig2 = px.pie(
            region_counts, names="region", values="count",
            color_discrete_sequence=px.colors.qualitative.Pastel,
            hole=0.4,
        )
        fig2.update_traces(textposition="inside", textinfo="percent+label")
        fig2.update_layout(showlegend=False, margin=dict(t=20, b=10), **CHART_LAYOUT)
        st.plotly_chart(fig2, width="stretch")
        report_figs.append((fig2, "customers_by_region"))

    st.subheader("Churn Probability Distribution")
    fig3 = px.histogram(
        c360, x="churn_probability", nbins=30,
        color_discrete_sequence=["#2563eb"],
        labels={"churn_probability": "Churn Probability"},
    )
    fig3.update_layout(bargap=0.05, margin=dict(t=20, b=10), **CHART_LAYOUT)
    st.plotly_chart(fig3, width="stretch")
    report_figs.append((fig3, "churn_distribution"))

    export_report_section(report_figs, [], "overview")


# ---------------------------------------------------------------------------
# Page: Churn Risk
# ---------------------------------------------------------------------------

def page_churn_risk(data: dict):
    """Render the Churn Risk page: risk bucket bar chart, box plot by plan, and top-15 high-risk table."""
    c360 = data["c360"]

    st.header("Churn Risk Analysis")

    col1, col2 = st.columns([1, 2])
    report_figs = []

    with col1:
        st.subheader("Risk Distribution")
        risk_counts = (
            c360["risk_bucket"]
            .value_counts()
            .reindex(["High", "Medium", "Low"])
            .reset_index()
        )
        risk_counts.columns = ["risk_bucket", "count"]

        fig = px.bar(
            risk_counts, x="risk_bucket", y="count",
            color="risk_bucket",
            color_discrete_map=RISK_COLORS,
            text="count",
            labels={"risk_bucket": "Risk Bucket", "count": "Customers"},
        )
        fig.update_traces(textposition="outside")
        fig.update_layout(showlegend=False, margin=dict(t=20, b=10), **CHART_LAYOUT)
        st.plotly_chart(fig, width="stretch")
        report_figs.append((fig, "risk_distribution"))

        total = len(c360)
        for bucket in ["High", "Medium", "Low"]:
            n = int((c360["risk_bucket"] == bucket).sum())
            pct = n / total if total else 0
            color = RISK_COLORS[bucket]
            st.markdown(
                f"<span style='color:{color}; font-weight:600'>{bucket}</span>: "
                f"{n} customers ({pct:.0%})",
                unsafe_allow_html=True,
            )

    with col2:
        st.subheader("Churn Probability by Plan")
        fig2 = px.box(
            c360, x="plan_type", y="churn_probability",
            color="plan_type",
            color_discrete_sequence=PLAN_PALETTE,
            labels={"plan_type": "Plan", "churn_probability": "Churn Probability"},
            points="outliers",
        )
        fig2.update_layout(showlegend=False, margin=dict(t=20, b=10), **CHART_LAYOUT)
        st.plotly_chart(fig2, width="stretch")
        report_figs.append((fig2, "churn_by_plan"))

    st.divider()
    st.subheader("Top 15 High-Risk Customers")

    high_risk = (
        c360[c360["risk_bucket"] == "High"]
        .sort_values("churn_probability", ascending=False)
        .head(15)[
            [
                "full_name", "email", "plan_type", "region",
                "churn_probability", "days_since_last_activity", "failed_payments",
                "lifetime_value",
            ]
        ]
        .copy()
    )

    hr_export = high_risk.copy()
    high_risk["churn_probability"] = (high_risk["churn_probability"] * 100).round(1).astype(str) + "%"
    high_risk["lifetime_value"]    = high_risk["lifetime_value"].apply(lambda x: f"${x:,.0f}")
    high_risk.columns = [
        "Name", "Email", "Plan", "Region",
        "Churn Prob", "Days Inactive", "Failed Payments", "LTV",
    ]
    high_risk.index = range(1, len(high_risk) + 1)

    st.dataframe(high_risk, width="stretch", height=450)

    export_report_section(report_figs, [(hr_export, "high_risk_customers")], "churn_risk")


# ---------------------------------------------------------------------------
# Page: Feature Importance
# ---------------------------------------------------------------------------

def page_feature_importance():
    """Render the Feature Importance page: SHAP bar chart image and feature description table."""
    st.header("Feature Importance")
    st.caption("SHAP mean |value| — top 10 features most predictive of churn.")

    if FI_IMG_PATH.exists():
        img = Image.open(FI_IMG_PATH)
        st.image(img, width="stretch")

        with open(FI_IMG_PATH, "rb") as f:
            st.download_button(
                "⬇ Download feature importance chart",
                data=f.read(),
                file_name="feature_importance.png",
                mime="image/png",
                key="exp_fi_png",
            )
    else:
        st.warning(f"Feature importance image not found at `{FI_IMG_PATH}`.")
        st.info("Run `python ml/train_churn_model.py` to generate it.")

    st.divider()
    st.subheader("Feature Descriptions")
    st.markdown(
        """
| Feature | Category | Description |
|---|---|---|
| `days_since_last_activity` | Recency | Days since the customer last logged in or used a feature |
| `login_count_last_30d` | Frequency | Logins in the trailing 30-day window |
| `feature_use_last_30d` | Frequency | Feature-use events in the trailing 30-day window |
| `failed_payment_rate` | Billing | Fraction of transactions that failed |
| `failed_payments` | Billing | Absolute count of failed payment attempts |
| `lifetime_value` | Monetary | Total revenue from successful transactions |
| `avg_transaction_amount` | Monetary | Mean transaction size |
| `account_age_days` | Tenure | Days since account creation |
| `plan_type_*` | Plan | One-hot encoded plan tier |
| `region_*` | Geography | One-hot encoded region |
"""
    )


# ---------------------------------------------------------------------------
# Page: LTV Cohort
# ---------------------------------------------------------------------------

def page_ltv_cohort(data: dict):
    """Render the LTV Cohort page: avg LTV line chart, cohort size/churn bar charts, and summary table."""
    cohort = data["cohort"]

    st.header("LTV Cohort Analysis")
    st.caption("Average Lifetime Value grouped by signup-month cohort and plan type.")

    if cohort.empty:
        st.info("No cohort data available for the selected filters.")
        return

    cohort["cohort_month"] = pd.to_datetime(cohort["cohort_month"])
    cohort["cohort_label"] = cohort["cohort_month"].dt.strftime("%b %Y")

    cohort_agg = (
        cohort.groupby(["cohort_month", "cohort_label", "plan_type"], as_index=False)
        .agg(avg_ltv=("avg_ltv", "mean"), cohort_size=("cohort_size", "sum"))
        .sort_values("cohort_month")
    )

    fig = px.line(
        cohort_agg, x="cohort_label", y="avg_ltv",
        color="plan_type",
        markers=True,
        color_discrete_sequence=PLAN_PALETTE,
        labels={"cohort_label": "Signup Cohort", "avg_ltv": "Avg LTV ($)", "plan_type": "Plan"},
        title="Avg LTV by Signup Month Cohort",
    )
    fig.update_layout(xaxis_tickangle=-45, legend_title_text="Plan", margin=dict(t=40, b=60), **CHART_LAYOUT)
    st.plotly_chart(fig, width="stretch")

    st.divider()
    report_figs = [(fig, "ltv_by_cohort")]

    col1, col2 = st.columns(2)

    with col1:
        st.subheader("Cohort Size Over Time")
        size_agg = (
            cohort.groupby(["cohort_month", "cohort_label"], as_index=False)
            .agg(cohort_size=("cohort_size", "sum"))
            .sort_values("cohort_month")
        )
        fig2 = px.bar(
            size_agg, x="cohort_label", y="cohort_size",
            color_discrete_sequence=["#2563eb"],
            labels={"cohort_label": "Signup Cohort", "cohort_size": "New Customers"},
        )
        fig2.update_layout(xaxis_tickangle=-45, margin=dict(t=20, b=60), **CHART_LAYOUT)
        st.plotly_chart(fig2, width="stretch")
        report_figs.append((fig2, "cohort_size"))

    with col2:
        st.subheader("Churn Rate by Cohort")
        churn_agg = (
            cohort.groupby(["cohort_month", "cohort_label"], as_index=False)
            .agg(churned=("churned_count", "sum"), total=("cohort_size", "sum"))
            .sort_values("cohort_month")
        )
        churn_agg["churn_rate"] = churn_agg["churned"] / churn_agg["total"]

        fig3 = px.bar(
            churn_agg, x="cohort_label", y="churn_rate",
            color_discrete_sequence=["#ef4444"],
            labels={"cohort_label": "Signup Cohort", "churn_rate": "Churn Rate"},
            text=churn_agg["churn_rate"].apply(lambda x: f"{x:.0%}"),
        )
        fig3.update_traces(textposition="outside")
        fig3.update_layout(yaxis_tickformat=".0%", xaxis_tickangle=-45, margin=dict(t=20, b=60), **CHART_LAYOUT)
        st.plotly_chart(fig3, width="stretch")
        report_figs.append((fig3, "churn_by_cohort"))

    st.divider()
    st.subheader("Cohort Table")
    display_cols = ["cohort_label", "plan_type", "cohort_size", "avg_ltv", "churned_count", "active_count"]
    tbl = cohort[display_cols].copy()
    tbl.columns = ["Cohort", "Plan", "Size", "Avg LTV ($)", "Churned", "Active"]
    tbl["Avg LTV ($)"] = tbl["Avg LTV ($)"].round(0).astype(int)
    tbl = tbl.sort_values(["Cohort", "Plan"]).reset_index(drop=True)
    st.dataframe(tbl, width="stretch", height=350)

    export_report_section(report_figs, [(tbl, "cohort_table")], "ltv_cohort")


# ---------------------------------------------------------------------------
# Page: Billing Health
# ---------------------------------------------------------------------------

def page_billing_health(data: dict):
    """Render the Billing Health page: revenue KPIs, plan breakdown, monthly trend, and failed-rate heatmap."""
    c360    = data["c360"]
    billing = data["billing"]

    st.header("Billing Health")

    total_revenue   = billing[billing["status"] == "success"]["amount"].sum()
    total_failed    = (billing["status"] == "failed").sum()
    total_txn       = len(billing)
    failed_rate     = total_failed / total_txn if total_txn else 0
    avg_txn_amount  = billing[billing["status"] == "success"]["amount"].mean()

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Total Revenue",         f"${total_revenue:,.0f}")
    k2.metric("Total Transactions",    f"{total_txn:,}")
    k3.metric("Failed Payment Rate",   f"{failed_rate:.1%}", delta_color="inverse")
    k4.metric("Avg Transaction ($)",   f"${avg_txn_amount:,.2f}")

    st.divider()
    report_figs = []

    col1, col2 = st.columns(2)

    with col1:
        st.subheader("Revenue by Plan Type")
        rev_by_plan = (
            billing[billing["status"] == "success"]
            .groupby("plan_type")["amount"]
            .sum()
            .reset_index()
            .rename(columns={"amount": "revenue"})
            .sort_values("revenue", ascending=False)
        )
        fig = px.bar(
            rev_by_plan, x="plan_type", y="revenue",
            color="plan_type",
            color_discrete_sequence=PLAN_PALETTE,
            text=rev_by_plan["revenue"].apply(lambda x: f"${x:,.0f}"),
            labels={"plan_type": "Plan", "revenue": "Revenue ($)"},
        )
        fig.update_traces(textposition="outside")
        fig.update_layout(showlegend=False, yaxis_tickprefix="$", margin=dict(t=20, b=10), **CHART_LAYOUT)
        st.plotly_chart(fig, width="stretch")
        report_figs.append((fig, "revenue_by_plan"))

    with col2:
        st.subheader("Transaction Status Breakdown")
        status_counts = billing["status"].value_counts().reset_index()
        status_counts.columns = ["status", "count"]
        status_colors = {
            "success":  "#22c55e",
            "failed":   "#ef4444",
            "refunded": "#f59e0b",
        }
        fig2 = px.pie(
            status_counts, names="status", values="count",
            color="status",
            color_discrete_map=status_colors,
            hole=0.4,
        )
        fig2.update_traces(textposition="inside", textinfo="percent+label")
        fig2.update_layout(showlegend=True, margin=dict(t=20, b=10), **CHART_LAYOUT)
        st.plotly_chart(fig2, width="stretch")
        report_figs.append((fig2, "txn_status"))

    st.subheader("Monthly Revenue Trend")
    billing["month"] = pd.to_datetime(billing["created_at"]).dt.to_period("M").dt.to_timestamp()
    monthly = (
        billing[billing["status"] == "success"]
        .groupby(["month", "plan_type"])["amount"]
        .sum()
        .reset_index()
    )
    fig3 = px.line(
        monthly, x="month", y="amount",
        color="plan_type",
        markers=True,
        color_discrete_sequence=PLAN_PALETTE,
        labels={"month": "Month", "amount": "Revenue ($)", "plan_type": "Plan"},
    )
    fig3.update_layout(yaxis_tickprefix="$", margin=dict(t=20, b=10), **CHART_LAYOUT)
    st.plotly_chart(fig3, width="stretch")
    report_figs.append((fig3, "monthly_revenue"))

    st.divider()
    st.subheader("Failed Payment Rate by Plan & Region")
    risk_summary = (
        c360.groupby(["plan_type", "region"])
        .agg(avg_failed_rate=("failed_payment_rate", "mean"), customers=("customer_id", "count"))
        .reset_index()
    )
    fig4 = px.density_heatmap(
        risk_summary, x="plan_type", y="region",
        z="avg_failed_rate",
        color_continuous_scale="Reds",
        text_auto=".1%",
        labels={"plan_type": "Plan", "region": "Region", "avg_failed_rate": "Avg Failed Rate"},
    )
    fig4.update_layout(margin=dict(t=20, b=10), **CHART_LAYOUT)
    st.plotly_chart(fig4, width="stretch")
    report_figs.append((fig4, "failed_heatmap"))

    export_report_section(report_figs, [], "billing_health")


# ---------------------------------------------------------------------------
# Page: Trend Analysis  (NEW)
# ---------------------------------------------------------------------------

def _annotate_r2(fig, r2: float, color: str = "#ef4444", size: int = 13) -> None:
    """Add an R² annotation in the top-left of the plot area."""
    fig.add_annotation(
        text=f"R² = {r2:.3f}",
        xref="paper", yref="paper",
        x=0.02, y=0.95, showarrow=False,
        font=dict(size=size, color=color),
        bgcolor="rgba(255,255,255,0.8)",
    )


def page_trend_analysis(data: dict):
    """Render the Trend Analysis page with numpy.polyfit trendlines on all
    time-series charts. Replaces the old plotly-OLS/statsmodels dependency."""
    c360    = data["c360"]
    billing = data["billing"]

    st.header("📈 Trend Analysis")
    st.caption(
        "Time-series trends with a linear-regression overlay (numpy polyfit). "
        "Use these to identify directional changes in key business metrics."
    )

    report_figs = []
    tables      = []

    # -- 1. Monthly Revenue Trend with Trendline --------------------------------
    st.subheader("Monthly Revenue Trend")
    billing_ts = billing.copy()
    billing_ts["month"] = pd.to_datetime(billing_ts["created_at"]).dt.to_period("M").dt.to_timestamp()
    monthly_rev = (
        billing_ts[billing_ts["status"] == "success"]
        .groupby("month", as_index=False)["amount"]
        .sum()
        .sort_values("month")
    )

    fig1 = px.line(
        monthly_rev, x="month", y="amount",
        markers=True,
        labels={"month": "Month", "amount": "Revenue ($)"},
        color_discrete_sequence=["#2563eb"],
    )
    fig1.update_traces(line=dict(width=2), marker=dict(size=8))
    r2_1 = _add_linear_trendline(fig1, monthly_rev["month"], monthly_rev["amount"], "#ef4444")
    _annotate_r2(fig1, r2_1, color="#ef4444", size=13)
    fig1.update_layout(
        yaxis_tickprefix="$", margin=dict(t=30, b=10),
        showlegend=False, **CHART_LAYOUT,
    )
    st.plotly_chart(fig1, width="stretch")
    tables.append((monthly_rev, "revenue_trend"))

    st.divider()

    # -- 2. Customer Growth (Signups by Month) ----------------------------------
    col1, col2 = st.columns(2)

    with col1:
        st.subheader("Customer Signups by Month")
        c360_ts = c360.copy()
        c360_ts["signup_month"] = pd.to_datetime(c360_ts["signup_date"]).dt.to_period("M").dt.to_timestamp()
        signups = (
            c360_ts.groupby("signup_month", as_index=False)["customer_id"]
            .count()
            .rename(columns={"customer_id": "new_customers"})
            .sort_values("signup_month")
        )
        fig2 = px.line(
            signups, x="signup_month", y="new_customers",
            markers=True,
            labels={"signup_month": "Month", "new_customers": "New Signups"},
            color_discrete_sequence=["#22c55e"],
        )
        fig2.update_traces(line=dict(width=2), marker=dict(size=8))
        r2_2 = _add_linear_trendline(
            fig2, signups["signup_month"], signups["new_customers"], "#ef4444",
        )
        _annotate_r2(fig2, r2_2, color="#ef4444", size=12)
        fig2.update_layout(margin=dict(t=30, b=10), showlegend=False, **CHART_LAYOUT)
        st.plotly_chart(fig2, width="stretch")
        tables.append((signups, "signup_trend"))

    # -- 3. Churn Rate Trend by Month ------------------------------------------
    with col2:
        st.subheader("Monthly Churn Rate Trend")
        churn_monthly = (
            c360_ts.groupby("signup_month", as_index=False)
            .agg(total=("customer_id", "count"), churned=("is_churned", "sum"))
            .sort_values("signup_month")
        )
        churn_monthly["churn_rate"] = churn_monthly["churned"] / churn_monthly["total"]

        fig3 = px.line(
            churn_monthly, x="signup_month", y="churn_rate",
            markers=True,
            labels={"signup_month": "Month", "churn_rate": "Churn Rate"},
            color_discrete_sequence=["#f59e0b"],
        )
        fig3.update_traces(line=dict(width=2), marker=dict(size=8))
        r2_3 = _add_linear_trendline(
            fig3, churn_monthly["signup_month"], churn_monthly["churn_rate"], "#ef4444",
        )
        _annotate_r2(fig3, r2_3, color="#ef4444", size=12)
        fig3.update_layout(
            yaxis_tickformat=".0%", margin=dict(t=30, b=10),
            showlegend=False, **CHART_LAYOUT,
        )
        st.plotly_chart(fig3, width="stretch")
        tables.append((churn_monthly, "churn_rate_trend"))

    st.divider()

    # -- 4. Failed Payment Rate Trend ------------------------------------------
    st.subheader("Failed Payment Rate Trend")
    fail_monthly = (
        billing_ts.groupby("month", as_index=False)
        .agg(total=("transaction_id", "count"),
             failed=("status", lambda s: (s == "failed").sum()))
        .sort_values("month")
    )
    fail_monthly["fail_rate"] = fail_monthly["failed"] / fail_monthly["total"]

    fig4 = px.line(
        fail_monthly, x="month", y="fail_rate",
        markers=True,
        labels={"month": "Month", "fail_rate": "Failed Payment Rate"},
        color_discrete_sequence=["#ef4444"],
    )
    fig4.update_traces(line=dict(width=2), marker=dict(size=8))
    r2_4 = _add_linear_trendline(
        fig4, fail_monthly["month"], fail_monthly["fail_rate"], "#6366f1",
    )
    _annotate_r2(fig4, r2_4, color="#6366f1", size=13)
    fig4.update_layout(
        yaxis_tickformat=".1%", margin=dict(t=30, b=10),
        showlegend=False, **CHART_LAYOUT,
    )
    st.plotly_chart(fig4, width="stretch")
    tables.append((fail_monthly, "failed_payment_trend"))

    export_report_section(report_figs, tables, "trend_analysis")


# ---------------------------------------------------------------------------
# Page: Smart Query Assistant  (NEW)
# ---------------------------------------------------------------------------

# -- Query pattern definitions -----------------------------------------------

QUERY_PATTERNS = [
    # 1. average <metric> by <dimension>
    {
        "pattern": r"(?:show\s+)?(?:the\s+)?(?:average|avg|mean)\s+([\w\s]+?)\s+(?:by|per|for each|grouped by)\s+([\w\s]+)",
        "builder": "_build_avg_by",
        "chart": "bar",
        "examples": ["show average churn probability by plan type", "avg lifetime value by region"],
    },
    # 2. total <metric> by <dimension>
    {
        "pattern": r"(?:show\s+)?(?:the\s+)?(?:total|sum)\s+([\w\s]+?)\s+(?:by|per|for each|grouped by)\s+([\w\s]+)",
        "builder": "_build_sum_by",
        "chart": "bar",
        "examples": ["total revenue by region", "sum failed payments by plan type"],
    },
    # 3. count customers by <dimension>
    {
        "pattern": r"(?:show\s+)?(?:the\s+)?count\s+(?:of\s+)?customers?\s+(?:by|per|for each|grouped by)\s+([\w\s]+)",
        "builder": "_build_count_by",
        "chart": "bar",
        "examples": ["count customers by risk bucket", "count of customers by plan type"],
    },
    # 4. top N <metric> customers
    {
        "pattern": r"(?:show\s+)?(?:the\s+)?top\s+(\d+)\s+([\w\s]+?)\s+customers?",
        "builder": "_build_top_n",
        "chart": "table",
        "examples": ["top 10 highest risk customers", "top 5 highest ltv customers"],
    },
    # 5. monthly revenue trend
    {
        "pattern": r"(?:show\s+)?(?:the\s+)?monthly\s+revenue\s+trend",
        "builder": "_build_monthly_revenue",
        "chart": "line",
        "examples": ["monthly revenue trend", "show monthly revenue trend"],
    },
    # 6. churn rate by <dimension>
    {
        "pattern": r"(?:show\s+)?(?:the\s+)?churn\s+rate\s+(?:by|per|for each)\s+([\w\s]+)",
        "builder": "_build_churn_rate_by",
        "chart": "bar",
        "examples": ["churn rate by plan", "churn rate by region"],
    },
    # 7. customers with <metric> > N
    {
        "pattern": r"(?:show\s+)?customers?\s+(?:with|where|having)\s+([\w\s]+?)\s*(?:>|greater than|more than|above)\s*(\d+)",
        "builder": "_build_filter_gt",
        "chart": "table",
        "examples": ["customers with failed payments > 2", "customers with days since last activity > 30"],
    },
    # 8. compare <plan1> vs <plan2> churn rate
    {
        "pattern": r"compare\s+([\w]+)\s+(?:vs|versus|and|to)\s+([\w]+)\s+(?:churn\s+rate|churn)",
        "builder": "_build_compare_plans_churn",
        "chart": "bar",
        "examples": ["compare basic vs premium churn rate", "compare free and premium churn rate"],
    },
    # 9. billing trend (last N months)
    {
        "pattern": r"(?:show\s+)?(?:the\s+)?billing\s+trend(?:\s+last\s+(\d+)\s+months?)?",
        "builder": "_build_billing_trend",
        "chart": "line",
        "examples": ["billing trend last 6 months", "billing trend"],
    },
    # 10. distribution of <metric>
    {
        "pattern": r"(?:show\s+)?(?:the\s+)?distribution\s+(?:of\s+)?([\w\s]+)",
        "builder": "_build_distribution",
        "chart": "histogram",
        "examples": ["distribution of churn probability", "distribution of lifetime value"],
    },
    # 11. revenue by <dimension>
    {
        "pattern": r"(?:show\s+)?(?:the\s+)?revenue\s+(?:by|per|for each)\s+([\w\s]+)",
        "builder": "_build_revenue_by",
        "chart": "bar",
        "examples": ["revenue by plan type", "revenue by region"],
    },
    # 12. how many customers are churned / active
    {
        "pattern": r"(?:how\s+many|number\s+of|count)\s+(?:customers?\s+(?:are\s+)?)?(churned|active|high\s*risk|low\s*risk|medium\s*risk)",
        "builder": "_build_count_status",
        "chart": "metric",
        "examples": ["how many customers are churned", "number of high risk customers"],
    },
    # 13. average ltv by <dimension>  (alias)
    {
        "pattern": r"(?:show\s+)?(?:the\s+)?(?:average|avg)\s+ltv\s+(?:by|per|for each)\s+([\w\s]+)",
        "builder": "_build_avg_ltv_by",
        "chart": "bar",
        "examples": ["average ltv by region", "avg ltv by plan type"],
    },
    # 14. plan breakdown / plan split / plan summary
    {
        "pattern": r"(?:show\s+)?(?:the\s+)?plan\s+(?:breakdown|split|summary|distribution)",
        "builder": "_build_plan_breakdown",
        "chart": "pie",
        "examples": ["plan breakdown", "show plan distribution"],
    },
    # 15. risk breakdown / risk summary
    {
        "pattern": r"(?:show\s+)?(?:the\s+)?risk\s+(?:breakdown|split|summary|distribution)",
        "builder": "_build_risk_breakdown",
        "chart": "pie",
        "examples": ["risk breakdown", "show risk distribution"],
    },
    # 16. customer details for <name or email>
    {
        "pattern": r"(?:show\s+)?(?:customer\s+)?details?\s+(?:for|of)\s+(.+)",
        "builder": "_build_customer_lookup",
        "chart": "table",
        "examples": ["details for john", "customer details of smith"],
    },
    # 17. correlation between <metric1> and <metric2>
    {
        "pattern": r"(?:show\s+)?(?:the\s+)?correlation\s+(?:between|of)\s+([\w\s]+?)\s+(?:and|vs|versus)\s+([\w\s]+)",
        "builder": "_build_correlation",
        "chart": "scatter",
        "examples": ["correlation between lifetime value and churn probability"],
    },
]

# -- Column name resolution --------------------------------------------------

COLUMN_ALIASES = {
    "churn probability": "churn_probability",
    "churn prob": "churn_probability",
    "churn score": "churn_probability",
    "churn rate probability": "churn_probability",
    "churn risk": "churn_probability",
    "churn rate": "churn_probability",
    "risk score": "churn_probability",
    "risk probability": "churn_probability",
    "probability": "churn_probability",
    "churn": "churn_probability",
    "ltv": "lifetime_value",
    "lifetime value": "lifetime_value",
    "lifetime_value": "lifetime_value",
    "revenue": "lifetime_value",
    "value": "lifetime_value",
    "failed payments": "failed_payments",
    "failed payment": "failed_payments",
    "failed payment rate": "failed_payment_rate",
    "fail rate": "failed_payment_rate",
    "days inactive": "days_since_last_activity",
    "days since last activity": "days_since_last_activity",
    "inactivity": "days_since_last_activity",
    "last activity": "days_since_last_activity",
    "logins": "login_count_last_30d",
    "login count": "login_count_last_30d",
    "login count last 30d": "login_count_last_30d",
    "feature use": "feature_use_last_30d",
    "feature usage": "feature_use_last_30d",
    "transactions": "total_transactions",
    "total transactions": "total_transactions",
    "avg transaction": "avg_transaction_amount",
    "avg transaction amount": "avg_transaction_amount",
    "average transaction": "avg_transaction_amount",
    "account age": "account_age_days",
    "account age days": "account_age_days",
    "tenure": "account_age_days",
    "support tickets": "total_support_tickets",
    "tickets": "total_support_tickets",
    "sessions": "total_sessions",
    "total sessions": "total_sessions",
    "events": "total_events",
    "total events": "total_events",
}

# Ordered list of known-valid metric columns. _resolve_col falls back
# to substring matching against these when no alias matches, so queries
# like "churn rate probability" still resolve to churn_probability.
_KNOWN_METRIC_COLS = [
    "churn_probability",
    "lifetime_value",
    "failed_payment_rate",
    "failed_payments",
    "days_since_last_activity",
    "login_count_last_30d",
    "feature_use_last_30d",
    "avg_transaction_amount",
    "total_transactions",
    "total_sessions",
    "total_events",
    "account_age_days",
    "total_support_tickets",
]

DIMENSION_ALIASES = {
    "plan": "plan_type",
    "plan type": "plan_type",
    "plans": "plan_type",
    "region": "region",
    "regions": "region",
    "risk": "risk_bucket",
    "risk bucket": "risk_bucket",
    "risk level": "risk_bucket",
}


def _resolve_col(text: str) -> str:
    """Map natural language to a column name.

    Resolution order:
      1. Exact alias match in COLUMN_ALIASES.
      2. Direct snake_case match against _KNOWN_METRIC_COLS.
      3. Keyword fallback — if the text contains 'churn' or 'risk',
         assume churn_probability; if it contains 'revenue'/'ltv'/'value',
         assume lifetime_value; etc. This makes the Smart Query Assistant
         tolerate phrasings like 'churn rate probability' or 'revenue ltv'
         that don't appear verbatim in COLUMN_ALIASES.
      4. Last resort: snake_case the raw input (may not be a real column).
    """
    text = text.strip().lower()
    if text in COLUMN_ALIASES:
        return COLUMN_ALIASES[text]
    clean = text.replace(" ", "_")
    if clean in _KNOWN_METRIC_COLS:
        return clean
    # Keyword fallbacks
    if "churn" in text or "risk" in text or "probability" in text:
        return "churn_probability"
    if "ltv" in text or "lifetime" in text or "revenue" in text:
        return "lifetime_value"
    if "fail" in text and "rate" in text:
        return "failed_payment_rate"
    if "fail" in text:
        return "failed_payments"
    if "inactiv" in text or "last activity" in text:
        return "days_since_last_activity"
    if "login" in text:
        return "login_count_last_30d"
    if "feature" in text:
        return "feature_use_last_30d"
    if "ticket" in text:
        return "total_support_tickets"
    if "session" in text:
        return "total_sessions"
    if "transaction" in text:
        return "total_transactions"
    if "age" in text or "tenure" in text:
        return "account_age_days"
    return clean


def _resolve_dim(text: str) -> str:
    """Map natural language to a grouping dimension."""
    text = text.strip().lower()
    if text in DIMENSION_ALIASES:
        return DIMENSION_ALIASES[text]
    clean = text.replace(" ", "_")
    return clean


def _nice_name(col: str) -> str:
    """Convert column_name to Title Name."""
    return col.replace("_", " ").title()


# -- Query builder functions -------------------------------------------------

def _build_avg_by(c360, billing, match):
    metric = _resolve_col(match.group(1))
    dim = _resolve_dim(match.group(2))
    df = c360.groupby(dim, as_index=False)[metric].mean().sort_values(metric, ascending=False)
    title = f"Average {_nice_name(metric)} by {_nice_name(dim)}"
    return df, title, "bar", dim, metric


def _build_sum_by(c360, billing, match):
    metric = _resolve_col(match.group(1))
    dim = _resolve_dim(match.group(2))
    df = c360.groupby(dim, as_index=False)[metric].sum().sort_values(metric, ascending=False)
    title = f"Total {_nice_name(metric)} by {_nice_name(dim)}"
    return df, title, "bar", dim, metric


def _build_count_by(c360, billing, match):
    dim = _resolve_dim(match.group(1))
    df = c360.groupby(dim, as_index=False)["customer_id"].count().rename(columns={"customer_id": "count"})
    df = df.sort_values("count", ascending=False)
    title = f"Customer Count by {_nice_name(dim)}"
    return df, title, "bar", dim, "count"


def _build_top_n(c360, billing, match):
    n = int(match.group(1))
    metric_text = match.group(2).strip().lower()
    # Determine sort column and order
    if "risk" in metric_text or "churn" in metric_text:
        sort_col = "churn_probability"
        asc = False
    elif "ltv" in metric_text or "value" in metric_text or "revenue" in metric_text:
        sort_col = "lifetime_value"
        asc = False
    elif "inactive" in metric_text or "activity" in metric_text:
        sort_col = "days_since_last_activity"
        asc = False
    else:
        sort_col = "churn_probability"
        asc = False

    df = (
        c360.sort_values(sort_col, ascending=asc)
        .head(n)[["full_name", "email", "plan_type", "region", sort_col, "risk_bucket"]]
        .reset_index(drop=True)
    )
    df.index = range(1, len(df) + 1)
    title = f"Top {n} Customers by {_nice_name(sort_col)}"
    return df, title, "table", None, None


def _build_monthly_revenue(c360, billing, match):
    billing_ts = billing.copy()
    billing_ts["month"] = pd.to_datetime(billing_ts["created_at"]).dt.to_period("M").dt.to_timestamp()
    df = (
        billing_ts[billing_ts["status"] == "success"]
        .groupby("month", as_index=False)["amount"]
        .sum()
        .sort_values("month")
    )
    title = "Monthly Revenue Trend"
    return df, title, "line", "month", "amount"


def _build_churn_rate_by(c360, billing, match):
    dim = _resolve_dim(match.group(1))
    agg = c360.groupby(dim, as_index=False).agg(
        total=("customer_id", "count"), churned=("is_churned", "sum")
    )
    agg["churn_rate"] = (agg["churned"] / agg["total"]).round(4)
    title = f"Churn Rate by {_nice_name(dim)}"
    return agg, title, "bar", dim, "churn_rate"


def _build_filter_gt(c360, billing, match):
    col = _resolve_col(match.group(1))
    threshold = int(match.group(2))
    df = (
        c360[c360[col] > threshold]
        .sort_values(col, ascending=False)
        [["full_name", "email", "plan_type", "region", col, "risk_bucket"]]
        .head(50)
        .reset_index(drop=True)
    )
    df.index = range(1, len(df) + 1)
    title = f"Customers with {_nice_name(col)} > {threshold}  ({len(df)} results)"
    return df, title, "table", None, None


def _build_compare_plans_churn(c360, billing, match):
    plan_a = match.group(1).strip().lower()
    plan_b = match.group(2).strip().lower()
    subset = c360[c360["plan_type"].str.lower().isin([plan_a, plan_b])]
    agg = subset.groupby("plan_type", as_index=False).agg(
        total=("customer_id", "count"), churned=("is_churned", "sum"),
        avg_churn_prob=("churn_probability", "mean"),
    )
    agg["churn_rate"] = (agg["churned"] / agg["total"]).round(4)
    title = f"Churn Comparison: {plan_a.title()} vs {plan_b.title()}"
    return agg, title, "bar", "plan_type", "churn_rate"


def _build_billing_trend(c360, billing, match):
    billing_ts = billing.copy()
    billing_ts["month"] = pd.to_datetime(billing_ts["created_at"]).dt.to_period("M").dt.to_timestamp()
    df = (
        billing_ts.groupby(["month", "status"], as_index=False)["amount"]
        .sum()
        .sort_values("month")
    )
    n_months = match.group(1)
    if n_months:
        cutoff = df["month"].max() - pd.DateOffset(months=int(n_months))
        df = df[df["month"] >= cutoff]
    title = f"Billing Trend{' (last ' + n_months + ' months)' if n_months else ''}"
    return df, title, "line_color", "month", "amount"


def _build_distribution(c360, billing, match):
    col = _resolve_col(match.group(1))
    title = f"Distribution of {_nice_name(col)}"
    return c360[[col]].dropna(), title, "histogram", col, None


def _build_revenue_by(c360, billing, match):
    dim = _resolve_dim(match.group(1))
    df = c360.groupby(dim, as_index=False)["lifetime_value"].sum().sort_values("lifetime_value", ascending=False)
    title = f"Revenue by {_nice_name(dim)}"
    return df, title, "bar", dim, "lifetime_value"


def _build_count_status(c360, billing, match):
    status = match.group(1).strip().lower()
    if status == "churned":
        n = int(c360["is_churned"].sum())
    elif status == "active":
        n = int((~c360["is_churned"].astype(bool)).sum())
    elif "high" in status:
        n = int((c360["risk_bucket"] == "High").sum())
    elif "medium" in status:
        n = int((c360["risk_bucket"] == "Medium").sum())
    elif "low" in status:
        n = int((c360["risk_bucket"] == "Low").sum())
    else:
        n = len(c360)
    df = pd.DataFrame({"status": [status.title()], "count": [n]})
    title = f"{status.title()} Customers: {n:,}"
    return df, title, "metric", None, None


def _build_avg_ltv_by(c360, billing, match):
    dim = _resolve_dim(match.group(1))
    df = c360.groupby(dim, as_index=False)["lifetime_value"].mean().sort_values("lifetime_value", ascending=False)
    title = f"Average LTV by {_nice_name(dim)}"
    return df, title, "bar", dim, "lifetime_value"


def _build_plan_breakdown(c360, billing, match):
    df = c360["plan_type"].value_counts().reset_index()
    df.columns = ["plan_type", "count"]
    title = "Customer Distribution by Plan"
    return df, title, "pie", "plan_type", "count"


def _build_risk_breakdown(c360, billing, match):
    df = c360["risk_bucket"].value_counts().reindex(["High", "Medium", "Low"]).reset_index()
    df.columns = ["risk_bucket", "count"]
    title = "Customer Distribution by Risk Level"
    return df, title, "pie", "risk_bucket", "count"


def _build_customer_lookup(c360, billing, match):
    term = match.group(1).strip().lower()
    mask = (
        c360["full_name"].str.lower().str.contains(term, na=False)
        | c360["email"].str.lower().str.contains(term, na=False)
    )
    df = c360[mask][
        ["full_name", "email", "plan_type", "region", "lifetime_value",
         "churn_probability", "risk_bucket", "days_since_last_activity", "failed_payments"]
    ].head(20).reset_index(drop=True)
    df.index = range(1, len(df) + 1)
    title = f"Customer Lookup: '{term}' ({len(df)} results)"
    return df, title, "table", None, None


def _build_correlation(c360, billing, match):
    col_x = _resolve_col(match.group(1))
    col_y = _resolve_col(match.group(2))
    df = c360[[col_x, col_y]].dropna()
    title = f"{_nice_name(col_x)} vs {_nice_name(col_y)}"
    return df, title, "scatter", col_x, col_y


# Map builder name → function
_BUILDERS = {
    "_build_avg_by": _build_avg_by,
    "_build_sum_by": _build_sum_by,
    "_build_count_by": _build_count_by,
    "_build_top_n": _build_top_n,
    "_build_monthly_revenue": _build_monthly_revenue,
    "_build_churn_rate_by": _build_churn_rate_by,
    "_build_filter_gt": _build_filter_gt,
    "_build_compare_plans_churn": _build_compare_plans_churn,
    "_build_billing_trend": _build_billing_trend,
    "_build_distribution": _build_distribution,
    "_build_revenue_by": _build_revenue_by,
    "_build_count_status": _build_count_status,
    "_build_avg_ltv_by": _build_avg_ltv_by,
    "_build_plan_breakdown": _build_plan_breakdown,
    "_build_risk_breakdown": _build_risk_breakdown,
    "_build_customer_lookup": _build_customer_lookup,
    "_build_correlation": _build_correlation,
}


def _match_query(query: str):
    """Try each pattern; return (builder_func, match) or None."""
    q = query.strip().lower()
    for pat in QUERY_PATTERNS:
        m = re.search(pat["pattern"], q, re.IGNORECASE)
        if m:
            return _BUILDERS[pat["builder"]], m
    return None, None


def _render_chart(df, chart_type, x_col, y_col, title):
    """Render the appropriate Plotly chart and return the figure."""
    fig = None

    if chart_type == "bar":
        fig = px.bar(
            df, x=x_col, y=y_col,
            color=x_col,
            color_discrete_sequence=PLAN_PALETTE,
            text=y_col,
            title=title,
            labels={x_col: _nice_name(x_col), y_col: _nice_name(y_col)},
        )
        fig.update_traces(textposition="outside", texttemplate="%{text:.4s}")
        fig.update_layout(showlegend=False, margin=dict(t=50, b=20), **CHART_LAYOUT)

    elif chart_type == "line":
        fig = px.line(
            df, x=x_col, y=y_col,
            markers=True, title=title,
            color_discrete_sequence=["#2563eb"],
            labels={x_col: _nice_name(x_col), y_col: _nice_name(y_col)},
        )
        fig.update_layout(margin=dict(t=50, b=20), **CHART_LAYOUT)

    elif chart_type == "line_color":
        fig = px.line(
            df, x=x_col, y=y_col, color="status",
            markers=True, title=title,
            color_discrete_sequence=PLAN_PALETTE,
            labels={x_col: _nice_name(x_col), y_col: _nice_name(y_col)},
        )
        fig.update_layout(margin=dict(t=50, b=20), **CHART_LAYOUT)

    elif chart_type == "pie":
        fig = px.pie(
            df, names=x_col, values=y_col,
            title=title,
            color_discrete_sequence=px.colors.qualitative.Pastel,
            hole=0.4,
        )
        fig.update_traces(textposition="inside", textinfo="percent+label")
        fig.update_layout(margin=dict(t=50, b=20), **CHART_LAYOUT)

    elif chart_type == "histogram":
        fig = px.histogram(
            df, x=x_col, nbins=30, title=title,
            color_discrete_sequence=["#2563eb"],
            labels={x_col: _nice_name(x_col)},
        )
        fig.update_layout(bargap=0.05, margin=dict(t=50, b=20), **CHART_LAYOUT)

    elif chart_type == "scatter":
        fig = px.scatter(
            df, x=x_col, y=y_col,
            title=title,
            color_discrete_sequence=["#2563eb"],
            labels={x_col: _nice_name(x_col), y_col: _nice_name(y_col)},
            opacity=0.6,
        )
        # Add numpy-polyfit trendline (replaces plotly OLS which requires statsmodels)
        try:
            r2 = _add_linear_trendline(fig, df[x_col], df[y_col], "#ef4444")
            _annotate_r2(fig, r2, color="#ef4444", size=12)
        except Exception:
            pass
        fig.update_layout(margin=dict(t=50, b=20), **CHART_LAYOUT)

    elif chart_type == "table":
        pass  # handled separately

    elif chart_type == "metric":
        pass  # handled separately

    return fig


def page_query_assistant(data: dict):
    """Render the Smart Query Assistant page."""
    c360    = data["c360"]
    billing = data["billing"]

    st.header("🔍 Smart Query Assistant")
    st.caption(
        "Type a natural language question about your customer data. "
        "The assistant translates it to SQL, runs the query, and visualizes the results."
    )

    # -- Example queries in an expander -----------------------------------------
    with st.expander("💡 Example queries you can try", expanded=False):
        examples = [
            "show average churn probability by plan type",
            "total revenue by region",
            "count customers by risk bucket",
            "top 10 highest risk customers",
            "monthly revenue trend",
            "churn rate by plan",
            "average ltv by region",
            "customers with failed payments > 2",
            "compare basic vs premium churn rate",
            "billing trend last 6 months",
            "distribution of lifetime value",
            "plan breakdown",
            "risk breakdown",
            "how many customers are churned",
            "correlation between lifetime value and churn probability",
            "details for smith",
            "customers with days inactive > 30",
        ]
        cols = st.columns(2)
        for i, ex in enumerate(examples):
            with cols[i % 2]:
                st.markdown(f"<div class='query-example'>📝 {ex}</div>", unsafe_allow_html=True)

    st.divider()

    # -- Query input ------------------------------------------------------------
    query = st.text_input(
        "Ask a question about your data:",
        placeholder="e.g., show average churn probability by plan type",
        key="nl_query",
    )

    if not query:
        st.info("👆 Type a question above to get started, or expand the examples for inspiration.")
        return

    # -- Match and execute ------------------------------------------------------
    builder, match = _match_query(query)

    if builder is None:
        st.error(
            "❌ Sorry, I couldn't understand that query. Try rephrasing or check the examples above."
        )
        st.markdown(
            "**Tip:** Use patterns like *\"average X by Y\"*, *\"top N ... customers\"*, "
            "*\"count customers by ...\"*, *\"churn rate by ...\"*, etc."
        )
        return

    try:
        df, title, chart_type, x_col, y_col = builder(c360, billing, match)
    except KeyError as e:
        st.error(f"❌ Column not found: {e}. Try using a different metric or dimension name.")
        return
    except Exception as e:
        st.error(f"❌ Error executing query: {e}")
        return

    # -- Results header ---------------------------------------------------------
    st.success(f"✅ **{title}**")

    # -- Render chart -----------------------------------------------------------
    if chart_type == "metric":
        val = df["count"].iloc[0]
        st.metric(title, f"{val:,}")
    elif chart_type == "table":
        st.dataframe(df, width="stretch", height=min(400, 40 + 35 * len(df)))
        export_dataframe_button(df, f"query_result.csv", key="exp_query_table")
    else:
        fig = _render_chart(df, chart_type, x_col, y_col, title)
        if fig:
            st.plotly_chart(fig, width="stretch")
            export_dataframe_button(df, "query_data.csv", key="exp_query_data")

    # -- Always show data table below chart ------------------------------------
    if chart_type not in ("table", "metric"):
        with st.expander("📊 View raw data", expanded=False):
            st.dataframe(df, width="stretch")


# ---------------------------------------------------------------------------
# Sidebar & routing
# ---------------------------------------------------------------------------

def main():
    """Configure Streamlit page, render the sidebar filters, load data, and route to the active page."""
    st.set_page_config(
        page_title="Customer 360 Analytics",
        page_icon="📊",
        layout="wide",
        initial_sidebar_state="expanded",
    )

    st.markdown(CUSTOM_CSS, unsafe_allow_html=True)

    # ---- Sidebar -----------------------------------------------------------
    with st.sidebar:
        st.title("📊 Customer 360")
        st.caption("IT-302 Data Engineering & Analytics")
        st.divider()

        st.subheader("Filters")

        all_plans   = ["basic", "free", "premium"]
        all_regions = ["APAC", "EU", "LATAM", "MEA", "NA"]

        plan_filter = st.multiselect(
            "Plan Type",
            options=all_plans,
            default=all_plans,
            help="Filter all pages by plan type.",
        )

        region_filter = st.multiselect(
            "Region",
            options=all_regions,
            default=all_regions,
            help="Filter all pages by region.",
        )

        st.divider()
        page = st.radio(
            "Page",
            [
                "Overview",
                "Churn Risk",
                "Feature Importance",
                "LTV Cohort",
                "Billing Health",
                "📈 Trend Analysis",
                "🔍 Smart Query Assistant",
            ],
            index=0,
        )

        st.divider()
        if ATHENA_MODE:
            st.caption(f"Data: Athena ({ATHENA_REGION} · {ATHENA_SCHEMA})")
            st.caption(f"Staging: `{ATHENA_STAGING}`")
        else:
            st.caption("Data: `warehouse/customer360.duckdb`")
            if DB_PATH.exists():
                size_mb = DB_PATH.stat().st_size / 1_048_576
                st.caption(f"DB size: {size_mb:.1f} MB")
        st.caption("Refresh: every 5 min (cached)")

    # ---- Load data ---------------------------------------------------------
    if not plan_filter:
        st.warning("No plan types selected — showing all plans.")
        plan_filter = all_plans
    if not region_filter:
        st.warning("No regions selected — showing all regions.")
        region_filter = all_regions

    data = load_data(tuple(sorted(plan_filter)), tuple(sorted(region_filter)))

    # ---- Route pages -------------------------------------------------------
    if page == "Overview":
        page_overview(data)
    elif page == "Churn Risk":
        page_churn_risk(data)
    elif page == "Feature Importance":
        page_feature_importance()
    elif page == "LTV Cohort":
        page_ltv_cohort(data)
    elif page == "Billing Health":
        page_billing_health(data)
    elif page == "📈 Trend Analysis":
        page_trend_analysis(data)
    elif page == "🔍 Smart Query Assistant":
        page_query_assistant(data)


if __name__ == "__main__":
    main()
