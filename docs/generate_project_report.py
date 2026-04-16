#!/usr/bin/env python3
"""
Generate a comprehensive PDF report for the Customer 360 project.
Run:  .venv/bin/python docs/generate_project_report.py
"""

from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.lib.colors import HexColor, white, black
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_JUSTIFY
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
    PageBreak, HRFlowable, KeepTogether,
)
from reportlab.platypus.flowables import Flowable
import pathlib, datetime

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
OUTPUT_PDF = PROJECT_ROOT / "docs" / "Customer360_Project_Report.pdf"

# ---------------------------------------------------------------------------
# Color palette
# ---------------------------------------------------------------------------
NAVY       = HexColor("#1e293b")
BLUE       = HexColor("#2563eb")
LIGHT_BLUE = HexColor("#dbeafe")
SLATE      = HexColor("#334155")
GRAY       = HexColor("#64748b")
LIGHT_GRAY = HexColor("#f1f5f9")
GREEN      = HexColor("#22c55e")
RED        = HexColor("#ef4444")
AMBER      = HexColor("#f59e0b")
WHITE      = white

# ---------------------------------------------------------------------------
# Styles
# ---------------------------------------------------------------------------
styles = getSampleStyleSheet()

styles.add(ParagraphStyle(
    "CoverTitle", parent=styles["Title"],
    fontSize=32, leading=40, textColor=NAVY,
    alignment=TA_CENTER, spaceAfter=8,
    fontName="Helvetica-Bold",
))
styles.add(ParagraphStyle(
    "CoverSub", parent=styles["Normal"],
    fontSize=16, leading=22, textColor=BLUE,
    alignment=TA_CENTER, spaceAfter=4,
    fontName="Helvetica",
))
styles.add(ParagraphStyle(
    "CoverInfo", parent=styles["Normal"],
    fontSize=11, leading=16, textColor=GRAY,
    alignment=TA_CENTER, spaceAfter=2,
))
styles.add(ParagraphStyle(
    "SectionHead", parent=styles["Heading1"],
    fontSize=20, leading=26, textColor=NAVY,
    spaceBefore=18, spaceAfter=10,
    fontName="Helvetica-Bold",
    borderPadding=(0, 0, 4, 0),
))
styles.add(ParagraphStyle(
    "SubHead", parent=styles["Heading2"],
    fontSize=14, leading=19, textColor=BLUE,
    spaceBefore=14, spaceAfter=6,
    fontName="Helvetica-Bold",
))
styles.add(ParagraphStyle(
    "SubSubHead", parent=styles["Heading3"],
    fontSize=12, leading=16, textColor=SLATE,
    spaceBefore=10, spaceAfter=4,
    fontName="Helvetica-Bold",
))
styles.add(ParagraphStyle(
    "Body", parent=styles["Normal"],
    fontSize=10.5, leading=15, textColor=SLATE,
    alignment=TA_JUSTIFY, spaceAfter=6,
    fontName="Helvetica",
))
styles.add(ParagraphStyle(
    "BodyBold", parent=styles["Normal"],
    fontSize=10.5, leading=15, textColor=SLATE,
    alignment=TA_JUSTIFY, spaceAfter=6,
    fontName="Helvetica-Bold",
))
styles.add(ParagraphStyle(
    "BulletCustom", parent=styles["Normal"],
    fontSize=10.5, leading=15, textColor=SLATE,
    leftIndent=20, spaceAfter=3, bulletIndent=8,
    fontName="Helvetica",
))
styles.add(ParagraphStyle(
    "CodeCustom", parent=styles["Normal"],
    fontSize=9, leading=12, textColor=HexColor("#1e1e1e"),
    fontName="Courier", backColor=LIGHT_GRAY,
    leftIndent=12, rightIndent=12,
    spaceBefore=2, spaceAfter=2,
    borderPadding=4,
))
styles.add(ParagraphStyle(
    "Caption", parent=styles["Normal"],
    fontSize=9, leading=12, textColor=GRAY,
    alignment=TA_CENTER, spaceAfter=10,
    fontName="Helvetica-Oblique",
))
styles.add(ParagraphStyle(
    "TableCell", parent=styles["Normal"],
    fontSize=9, leading=12, textColor=SLATE,
    fontName="Helvetica",
))
styles.add(ParagraphStyle(
    "TableHeader", parent=styles["Normal"],
    fontSize=9, leading=12, textColor=WHITE,
    fontName="Helvetica-Bold",
))
styles.add(ParagraphStyle(
    "TOCEntry", parent=styles["Normal"],
    fontSize=11, leading=18, textColor=SLATE,
    leftIndent=10, fontName="Helvetica",
))
styles.add(ParagraphStyle(
    "TOCSection", parent=styles["Normal"],
    fontSize=12, leading=20, textColor=NAVY,
    leftIndent=0, fontName="Helvetica-Bold",
    spaceBefore=4,
))

# ---------------------------------------------------------------------------
# Custom flowables
# ---------------------------------------------------------------------------

class ColorBar(Flowable):
    """A colored horizontal bar used as a section separator."""
    def __init__(self, color=BLUE, width=None, height=3):
        Flowable.__init__(self)
        self._color = color
        self._bar_width = width
        self._bar_height = height

    def wrap(self, availWidth, availHeight):
        self.width = self._bar_width or availWidth
        self.height = self._bar_height
        return self.width, self.height

    def draw(self):
        self.canv.setFillColor(self._color)
        self.canv.roundRect(0, 0, self.width, self.height, 1.5, fill=1, stroke=0)


class HighlightBox(Flowable):
    """A rounded highlight box with text inside."""
    def __init__(self, text, bg=LIGHT_BLUE, border=BLUE, width=None, style=None):
        Flowable.__init__(self)
        self._text = text
        self._bg = bg
        self._border = border
        self._box_width = width
        self._style = style or styles["Body"]

    def wrap(self, availWidth, availHeight):
        self.width = self._box_width or availWidth
        self._para = Paragraph(self._text, self._style)
        pw, ph = self._para.wrap(self.width - 24, availHeight)
        self.height = ph + 16
        return self.width, self.height

    def draw(self):
        self.canv.setFillColor(self._bg)
        self.canv.setStrokeColor(self._border)
        self.canv.setLineWidth(1)
        self.canv.roundRect(0, 0, self.width, self.height, 6, fill=1, stroke=1)
        self._para.drawOn(self.canv, 12, 8)


# ---------------------------------------------------------------------------
# Table helper
# ---------------------------------------------------------------------------

def make_table(headers, rows, col_widths=None):
    """Build a styled Table flowable."""
    hdr = [Paragraph(h, styles["TableHeader"]) for h in headers]
    body = []
    for row in rows:
        body.append([Paragraph(str(c), styles["TableCell"]) for c in row])
    data = [hdr] + body

    t = Table(data, colWidths=col_widths, repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND",    (0, 0), (-1, 0), NAVY),
        ("TEXTCOLOR",     (0, 0), (-1, 0), WHITE),
        ("FONTNAME",      (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE",      (0, 0), (-1, 0), 9),
        ("BOTTOMPADDING", (0, 0), (-1, 0), 6),
        ("TOPPADDING",    (0, 0), (-1, 0), 6),
        ("BACKGROUND",    (0, 1), (-1, -1), WHITE),
        ("ROWBACKGROUNDS",(0, 1), (-1, -1), [WHITE, LIGHT_GRAY]),
        ("GRID",          (0, 0), (-1, -1), 0.5, HexColor("#cbd5e1")),
        ("VALIGN",        (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING",   (0, 0), (-1, -1), 6),
        ("RIGHTPADDING",  (0, 0), (-1, -1), 6),
        ("TOPPADDING",    (0, 1), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 1), (-1, -1), 4),
    ]))
    return t


def bullet(text):
    return Paragraph(f"\u2022  {text}", styles["BulletCustom"])


def body(text):
    return Paragraph(text, styles["Body"])


def bold_body(text):
    return Paragraph(text, styles["BodyBold"])


def section(text):
    return Paragraph(text, styles["SectionHead"])


def sub(text):
    return Paragraph(text, styles["SubHead"])


def subsub(text):
    return Paragraph(text, styles["SubSubHead"])


def code(text):
    return Paragraph(text, styles["CodeCustom"])


def spacer(h=6):
    return Spacer(1, h)


def divider():
    return ColorBar(HexColor("#e2e8f0"), height=1)


# ---------------------------------------------------------------------------
# Page template callbacks
# ---------------------------------------------------------------------------
def _header_footer(canvas, doc):
    canvas.saveState()
    # Header line
    canvas.setStrokeColor(LIGHT_BLUE)
    canvas.setLineWidth(2)
    canvas.line(54, letter[1] - 45, letter[0] - 54, letter[1] - 45)
    # Header text
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(GRAY)
    canvas.drawString(54, letter[1] - 40, "Customer 360 Analytics Platform  |  Project Documentation")
    canvas.drawRightString(letter[0] - 54, letter[1] - 40, "IT-302 Data Engineering")
    # Footer
    canvas.setStrokeColor(LIGHT_BLUE)
    canvas.line(54, 42, letter[0] - 54, 42)
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(GRAY)
    canvas.drawString(54, 30, f"Generated {datetime.date.today().strftime('%B %d, %Y')}")
    canvas.drawRightString(letter[0] - 54, 30, f"Page {doc.page}")
    canvas.restoreState()


# ===================================================================
# BUILD THE DOCUMENT
# ===================================================================

def build():
    doc = SimpleDocTemplate(
        str(OUTPUT_PDF),
        pagesize=letter,
        leftMargin=0.75 * inch,
        rightMargin=0.75 * inch,
        topMargin=0.8 * inch,
        bottomMargin=0.7 * inch,
        title="Customer 360 Analytics Platform — Project Report",
        author="Krishna Maheshwari",
    )
    story = []
    W = doc.width  # usable width

    # ===================================================================
    # COVER PAGE
    # ===================================================================
    story.append(Spacer(1, 1.8 * inch))
    story.append(ColorBar(BLUE, height=5))
    story.append(Spacer(1, 18))
    story.append(Paragraph("Customer 360", styles["CoverTitle"]))
    story.append(Paragraph("Analytics Platform", styles["CoverTitle"]))
    story.append(Spacer(1, 8))
    story.append(ColorBar(NAVY, height=2))
    story.append(Spacer(1, 14))
    story.append(Paragraph("Complete Project Documentation", styles["CoverSub"]))
    story.append(Spacer(1, 6))
    story.append(Paragraph("End-to-End Data Engineering, ML &amp; BI Pipeline", styles["CoverSub"]))
    story.append(Spacer(1, 40))
    story.append(Paragraph("IT-302  Data Engineering &amp; Analytics", styles["CoverInfo"]))
    story.append(Paragraph("Krishna Maheshwari", styles["CoverInfo"]))
    story.append(Paragraph(f"Report Generated: {datetime.date.today().strftime('%B %d, %Y')}", styles["CoverInfo"]))
    story.append(Spacer(1, 60))
    story.append(ColorBar(BLUE, height=5))
    story.append(PageBreak())

    # ===================================================================
    # TABLE OF CONTENTS
    # ===================================================================
    story.append(Paragraph("Table of Contents", styles["CoverTitle"]))
    story.append(Spacer(1, 10))
    story.append(ColorBar(BLUE, height=3))
    story.append(Spacer(1, 16))

    toc_items = [
        ("1", "Executive Summary", "What this project is and why it matters"),
        ("2", "Architecture Overview", "How all the pieces fit together"),
        ("3", "Tech Stack", "Every tool and library we used"),
        ("4", "Data Generation", "How we created realistic synthetic data"),
        ("5", "Data Lake", "Raw file storage layer (Parquet)"),
        ("6", "Ingestion Simulators", "CDC and API data ingestion"),
        ("7", "Warehouse Loading", "Getting data into DuckDB"),
        ("8", "dbt Transformation Pipeline", "Staging, Intermediate, Core, and Mart layers"),
        ("9", "Machine Learning Pipeline", "XGBoost churn prediction model"),
        ("10", "Airflow Orchestration", "Automated daily pipeline DAG"),
        ("11", "Interactive Dashboard", "Streamlit + Plotly analytics UI"),
        ("12", "Smart Query Assistant", "Natural language to SQL"),
        ("13", "Trend Analysis", "Time-series trends with regression"),
        ("14", "Export &amp; Deployment", "Power BI export and AWS deployment"),
        ("15", "Data Quality &amp; Testing", "66 dbt tests and data contracts"),
        ("16", "Project Statistics", "Numbers at a glance"),
    ]
    for num, title_text, desc in toc_items:
        story.append(Paragraph(
            f"<b>{num}.</b>  {title_text}  "
            f"<font color='#94a3b8' size='9'> {desc}</font>",
            styles["TOCSection"] if True else styles["TOCEntry"],
        ))
    story.append(PageBreak())

    # ===================================================================
    # 1. EXECUTIVE SUMMARY
    # ===================================================================
    story.append(section("1.  Executive Summary"))
    story.append(ColorBar(BLUE, height=3))
    story.append(spacer(10))

    story.append(HighlightBox(
        "<b>In one sentence:</b>  We built a complete, production-grade data platform that ingests "
        "raw customer data, transforms it through a layered warehouse, trains a machine-learning "
        "model to predict customer churn, and surfaces everything in an interactive dashboard with "
        "natural-language querying and trend analysis.",
        bg=LIGHT_BLUE, border=BLUE,
    ))
    story.append(spacer(10))

    story.append(sub("What Problem Are We Solving?"))
    story.append(body(
        "Imagine you run a SaaS company with 500 customers across free, basic, and premium plans. "
        "Some customers are about to leave (churn), but you do not know which ones. You need a system that:"
    ))
    story.append(bullet("Collects data from multiple sources (database, CRM, billing, app events)"))
    story.append(bullet("Cleans and organizes it into a reliable warehouse"))
    story.append(bullet("Predicts which customers are at risk of leaving"))
    story.append(bullet("Lets business users explore the data visually and ask questions in plain English"))
    story.append(spacer(6))
    story.append(body(
        "This project does all of that. It is not just a script or a notebook. It is a full pipeline "
        "that mirrors how real companies like Netflix, Spotify, or any data-driven SaaS operate."
    ))

    story.append(sub("Key Achievements"))
    story.append(make_table(
        ["Metric", "Value"],
        [
            ["Synthetic customers generated", "500 with realistic churn signals"],
            ["Raw events processed", "228,000+ app events"],
            ["Billing transactions", "~4,900 across 3 plans"],
            ["dbt transformation models", "14 SQL models across 4 layers"],
            ["Data quality tests", "66 automated dbt tests"],
            ["ML model accuracy (ROC-AUC)", "0.804 test set, 0.848 cross-validated"],
            ["Dashboard pages", "7 interactive pages"],
            ["Query patterns supported", "17 natural language patterns"],
            ["Trend analysis charts", "4 with OLS regression trendlines"],
            ["Export formats", "CSV, Excel (.xlsx), PNG charts"],
        ],
        col_widths=[2.8 * inch, 4 * inch],
    ))
    story.append(PageBreak())

    # ===================================================================
    # 2. ARCHITECTURE OVERVIEW
    # ===================================================================
    story.append(section("2.  Architecture Overview"))
    story.append(ColorBar(BLUE, height=3))
    story.append(spacer(10))

    story.append(body(
        "Think of the project as a factory assembly line. Raw materials (data) come in at one end, "
        "get processed through several stations, and finished products (insights and predictions) "
        "come out the other end. Here is how the data flows:"
    ))
    story.append(spacer(8))

    # Architecture flow as a table
    arch_flow = [
        ["1. Data Generation", "Faker library creates 500 realistic customer profiles, transactions, CRM contacts, and app events. Saved as Parquet files."],
        ["2. Data Lake (Raw)", "Parquet files land in data_lake/raw/ organized by source: postgres_cdc/, crm/, billing/, events/. This is our single source of truth for raw data."],
        ["3. Ingestion", "CDC simulator mimics database change events (inserts, updates, deletes). API simulator mimics pulling data from a CRM like HubSpot."],
        ["4. DuckDB Warehouse", "A loader script reads the latest Parquet files and creates raw tables in DuckDB, our local analytical database."],
        ["5. dbt Transforms", "14 SQL models in 4 layers clean, join, and reshape the data: Staging (cleanup) to Intermediate (business logic) to Core (star schema) to Marts (analytics-ready)."],
        ["6. ML Pipeline", "XGBoost reads the feature table, trains a churn prediction model, scores all 500 customers, and writes predictions back to the warehouse."],
        ["7. Airflow DAG", "A daily pipeline automates the entire flow: ingest, load, transform, test, train, score. Runs at 2:00 AM UTC with automatic retries."],
        ["8. Dashboard + Query", "Streamlit serves 7 pages of interactive charts, an smart query assistant, trend analysis with trendlines, and export buttons for reports."],
    ]
    story.append(make_table(
        ["Stage", "What Happens (In Simple Terms)"],
        arch_flow,
        col_widths=[1.6 * inch, 5.2 * inch],
    ))
    story.append(spacer(12))

    story.append(HighlightBox(
        "<b>Key Design Pattern  -  Medallion Architecture:</b>  The data flows through Bronze (raw), "
        "Silver (cleaned/joined), and Gold (business-ready) layers. This is the same pattern used by "
        "Databricks, Snowflake, and most modern data platforms. In our project, dbt's staging layer "
        "is Bronze, intermediate is Silver, and core/marts are Gold.",
        bg=HexColor("#f0fdf4"), border=GREEN,
    ))
    story.append(PageBreak())

    # ===================================================================
    # 3. TECH STACK
    # ===================================================================
    story.append(section("3.  Tech Stack"))
    story.append(ColorBar(BLUE, height=3))
    story.append(spacer(10))

    story.append(body(
        "Every tool was chosen for a reason. Here is what we used and why, explained simply:"
    ))
    story.append(spacer(6))

    stack = [
        ["DuckDB", "Analytical Database", "Like SQLite but built for analytics. Runs as a single file (customer360.duckdb, 40 MB). No server needed. Blazing fast for column-based queries."],
        ["dbt (Data Build Tool)", "SQL Transformation", "Lets us write SQL models that reference each other, creating a dependency graph. Handles schema management, testing, and documentation automatically."],
        ["XGBoost", "Machine Learning", "Industry-standard gradient boosting library. Excellent for tabular data like customer features. Predicts churn probability as a number from 0 to 1."],
        ["SHAP", "ML Explainability", "Shows which features matter most for predictions. Produces the feature importance chart (e.g., days_since_last_activity is the #1 predictor)."],
        ["Apache Airflow", "Workflow Orchestration", "Schedules and monitors the entire pipeline as a DAG (Directed Acyclic Graph). Handles retries, dependencies, and logging."],
        ["Streamlit", "Web Dashboard", "Python framework that turns scripts into interactive web apps. No HTML/CSS/JS needed. Runs locally on port 8501."],
        ["Plotly", "Interactive Charts", "Creates publication-quality charts with hover tooltips, zoom, and pan. Supports bar, line, pie, scatter, box plots, heatmaps, and histograms."],
        ["Faker", "Synthetic Data", "Generates realistic names, emails, phone numbers, dates, and addresses. We used it with a propensity-based approach to ensure churn signals are learnable."],
        ["PyArrow / Parquet", "File Format", "Parquet is a columnar file format that compresses data 5-10x vs CSV. PyArrow reads/writes it from Python. Industry standard for data lakes."],
        ["scikit-learn", "ML Utilities", "Provides train/test splitting, cross-validation, ROC curves, confusion matrices, and preprocessing pipelines."],
        ["Kaleido", "Chart Export", "Converts Plotly charts to high-resolution PNG images for download/reports. Works headlessly (no browser needed)."],
        ["openpyxl", "Excel Export", "Writes .xlsx files with multiple sheets. Used to export all mart tables into a single Excel workbook for Power BI."],
    ]
    story.append(make_table(
        ["Tool", "Role", "Why We Chose It (Plain English)"],
        stack,
        col_widths=[1.2 * inch, 1.2 * inch, 4.4 * inch],
    ))
    story.append(PageBreak())

    # ===================================================================
    # 4. DATA GENERATION
    # ===================================================================
    story.append(section("4.  Data Generation"))
    story.append(ColorBar(BLUE, height=3))
    story.append(spacer(10))

    story.append(sub("Why Synthetic Data?"))
    story.append(body(
        "We do not have access to a real company's customer database (privacy, NDA, etc.), so we "
        "built a data generator that creates realistic data with intentional patterns. The key "
        "insight: we assign each customer a hidden \"churn propensity\" score, then derive all their "
        "features from it with noise. This means the ML model has something real to learn, but it "
        "is not trivially easy, just like real-world data."
    ))

    story.append(sub("How It Works"))
    story.append(bullet(
        "<b>500 customers</b> are created with realistic names, emails, phone numbers, plans "
        "(free / basic / premium), and regions (NA, EU, APAC, LATAM, MEA)."
    ))
    story.append(bullet(
        "Each customer gets a hidden <b>churn_propensity</b> from a Beta(1.5, 5) distribution, "
        "which naturally produces about 20% churned customers."
    ))
    story.append(bullet(
        "<b>Behavioral features</b> are derived from propensity with 35-60% noise: "
        "high-propensity customers have more days inactive, fewer logins, higher billing failure rates."
    ))
    story.append(bullet(
        "<b>~4,900 billing transactions</b> are generated per customer (1-12 each), with amounts "
        "tied to plan type (free: $0-15, basic: $20-80, premium: $80-300)."
    ))
    story.append(bullet(
        "<b>~228,000 app events</b> are generated (login, page_view, feature_use, export, api_call) "
        "with frequency inversely correlated to churn propensity."
    ))

    story.append(sub("Output Files"))
    story.append(make_table(
        ["File", "Format", "Rows", "Description"],
        [
            ["customers_YYYYMMDD.parquet", "Parquet", "500", "Customer profiles with plan, region, signup date, churn status"],
            ["crm_contacts_YYYYMMDD.parquet", "Parquet", "500", "HubSpot-style CRM records with lead source, lifecycle stage"],
            ["billing_transactions_YYYYMMDD.parquet", "Parquet", "~4,900", "Transactions with amount, status (success/failed/refunded)"],
            ["app_events_YYYYMMDD.parquet", "Parquet", "~228,000", "Clickstream events with type, timestamp, session ID"],
        ],
        col_widths=[2.2 * inch, 0.7 * inch, 0.7 * inch, 3.2 * inch],
    ))
    story.append(spacer(6))
    story.append(body(
        "<b>Script:</b>  data_generation/generate_data.py"
    ))
    story.append(body(
        "<b>Command:</b>  make generate"
    ))
    story.append(PageBreak())

    # ===================================================================
    # 5. DATA LAKE
    # ===================================================================
    story.append(section("5.  Data Lake"))
    story.append(ColorBar(BLUE, height=3))
    story.append(spacer(10))

    story.append(body(
        "A data lake is simply a folder structure where raw files land before any processing. "
        "Think of it as a filing cabinet. Our data lake lives at <b>data_lake/</b> and is organized by source:"
    ))
    story.append(spacer(6))

    story.append(make_table(
        ["Folder", "Source System", "Contents"],
        [
            ["raw/postgres_cdc/", "Main PostgreSQL DB (simulated)", "Customer snapshot + CDC change events"],
            ["raw/crm/", "HubSpot CRM (simulated)", "Contact records + API pull snapshots"],
            ["raw/billing/", "Billing system", "Monthly transaction exports"],
            ["raw/events/", "App event stream", "High-volume clickstream data (~22 MB)"],
            ["output/", "ML pipeline", "Churn prediction scores written back"],
        ],
        col_widths=[1.6 * inch, 2.2 * inch, 3 * inch],
    ))
    story.append(spacer(8))

    story.append(HighlightBox(
        "<b>Why Parquet instead of CSV?</b>  Parquet is a columnar format that compresses data "
        "5-10x smaller than CSV. It also stores data types (dates stay dates, numbers stay numbers), "
        "so we never have to guess. It is the standard format for data lakes at companies like Uber, "
        "Airbnb, and Netflix.",
        bg=LIGHT_BLUE, border=BLUE,
    ))
    story.append(PageBreak())

    # ===================================================================
    # 6. INGESTION SIMULATORS
    # ===================================================================
    story.append(section("6.  Ingestion Simulators"))
    story.append(ColorBar(BLUE, height=3))
    story.append(spacer(10))

    story.append(body(
        "In a real company, data arrives from many systems. We simulate two common ingestion patterns:"
    ))

    story.append(sub("CDC Simulator (Change Data Capture)"))
    story.append(body(
        "CDC tracks every change that happens in a database: when a row is inserted, updated, or "
        "deleted. Tools like Debezium do this in production. Our simulator creates 50 CDC events per "
        "run with a realistic mix: 40% inserts, 45% updates, 15% deletes. Each event has a before "
        "and after snapshot (like a git diff for database rows)."
    ))
    story.append(body("<b>Script:</b>  ingestion/cdc_simulator.py"))

    story.append(sub("API Simulator (CRM Pull)"))
    story.append(body(
        "Many systems expose data through REST APIs. Our simulator mimics pulling contact records "
        "from HubSpot CRM: 100 records per run with lead sources (organic, paid, referral, direct) "
        "and lifecycle stages (lead, customer, churned)."
    ))
    story.append(body("<b>Script:</b>  ingestion/api_simulator.py"))
    story.append(PageBreak())

    # ===================================================================
    # 7. WAREHOUSE LOADING
    # ===================================================================
    story.append(section("7.  Warehouse Loading"))
    story.append(ColorBar(BLUE, height=3))
    story.append(spacer(10))

    story.append(body(
        "The loader script takes the latest Parquet files from the data lake and creates tables in "
        "DuckDB. Think of it as moving files from the filing cabinet onto a proper desk where you "
        "can run SQL queries on them."
    ))
    story.append(spacer(4))

    story.append(sub("How It Works"))
    story.append(bullet("<b>Idempotent:</b> It drops and recreates tables every time, so you can run it repeatedly without duplicates."))
    story.append(bullet("<b>Latest-only:</b> It picks the most recent file per source using glob patterns and date stamps."))
    story.append(bullet("<b>Schema separation:</b> All raw tables go into the <b>raw</b> schema in DuckDB."))

    story.append(sub("Tables Created"))
    story.append(make_table(
        ["Table", "Rows", "Source File"],
        [
            ["raw.customers", "500", "customers_YYYYMMDD.parquet"],
            ["raw.crm_contacts", "500", "crm_contacts_YYYYMMDD.parquet"],
            ["raw.billing_transactions", "~4,900", "billing_transactions_YYYYMMDD.parquet"],
            ["raw.app_events", "~228,000", "app_events_YYYYMMDD.parquet"],
        ],
        col_widths=[2 * inch, 0.8 * inch, 4 * inch],
    ))
    story.append(spacer(6))
    story.append(body("<b>Script:</b>  loaders/load_to_duckdb.py  |  <b>Command:</b>  make load"))
    story.append(body("<b>Database:</b>  warehouse/customer360.duckdb (40 MB, single file)"))
    story.append(PageBreak())

    # ===================================================================
    # 8. DBT TRANSFORMATION PIPELINE
    # ===================================================================
    story.append(section("8.  dbt Transformation Pipeline"))
    story.append(ColorBar(BLUE, height=3))
    story.append(spacer(10))

    story.append(body(
        "dbt (data build tool) is the heart of our transformation layer. It lets us write SQL "
        "models that reference each other, automatically building a dependency graph. Think of it "
        "as a pipeline of SQL scripts that run in the right order, with tests built in."
    ))
    story.append(spacer(4))

    story.append(HighlightBox(
        "<b>14 SQL models across 4 layers,</b> with 66 automated data quality tests. "
        "Every column is documented. dbt handles the dependency graph so models always run in "
        "the correct order.",
        bg=HexColor("#f0fdf4"), border=GREEN,
    ))
    story.append(spacer(10))

    # --- Staging ---
    story.append(sub("Layer 1: Staging (Bronze)"))
    story.append(body(
        "Staging models are thin wrappers over raw tables. They rename columns for consistency, "
        "cast data types, and filter out garbage. They are created as <b>views</b> (not tables) "
        "because they are just a clean lens over raw data."
    ))
    story.append(make_table(
        ["Model", "Source", "What It Does"],
        [
            ["stg_customers", "raw.customers", "Standardizes column names, casts dates, adds consistent naming"],
            ["stg_crm_contacts", "raw.crm_contacts", "Maps CRM fields to standard names, normalizes email"],
            ["stg_billing_transactions", "raw.billing_transactions", "Renames created_at, validates status values"],
            ["stg_app_events", "raw.app_events", "Standardizes event types, parses timestamps"],
        ],
        col_widths=[1.8 * inch, 1.6 * inch, 3.4 * inch],
    ))
    story.append(spacer(8))

    # --- Intermediate ---
    story.append(sub("Layer 2: Intermediate (Silver)"))
    story.append(body(
        "Intermediate models join multiple staging tables and compute business metrics. This is "
        "where raw data becomes meaningful information."
    ))
    story.append(make_table(
        ["Model", "What It Does"],
        [
            ["int_customer_enriched", "Joins customers with CRM data on email. Adds HubSpot ID, lead source, account manager, lifecycle stage."],
            ["int_customer_billing_summary", "Aggregates all transactions per customer: total revenue, avg amount, failed payment count and rate."],
            ["int_customer_activity_summary", "Aggregates all events per customer: login count (last 30d), feature use (last 30d), days since last activity, total sessions."],
        ],
        col_widths=[2.2 * inch, 4.6 * inch],
    ))
    story.append(spacer(8))

    # --- Core ---
    story.append(sub("Layer 3: Core (Gold - Star Schema)"))
    story.append(body(
        "Core models create the classic star schema: dimension tables (who/what) and fact tables "
        "(events/transactions). These are materialized as <b>tables</b> for performance."
    ))
    story.append(make_table(
        ["Model", "Type", "What It Does"],
        [
            ["dim_customer", "Dimension (SCD Type 2)", "The master customer record. Joins enriched + billing + activity summaries. Has 47 columns covering identity, CRM, billing, and activity metrics. Implements Slowly Changing Dimension Type 2 with surrogate keys and valid_from/valid_to dates."],
            ["fct_transactions", "Fact", "Each billing transaction linked to the customer dimension via a surrogate key. Columns: amount, status, plan, billing period dates."],
            ["fct_events", "Fact", "Each app event (228K rows) linked to the customer dimension. Columns: event type, timestamp, session ID."],
        ],
        col_widths=[1.4 * inch, 1.2 * inch, 4.2 * inch],
    ))
    story.append(spacer(4))
    story.append(HighlightBox(
        "<b>What is SCD Type 2?</b>  Slowly Changing Dimension Type 2 keeps history. When a "
        "customer changes their plan from 'free' to 'premium', we do not overwrite the old row. "
        "Instead, we mark the old row as expired (valid_to = today) and insert a new row "
        "(valid_from = today). This lets us analyze how customers changed over time.",
        bg=LIGHT_BLUE, border=BLUE,
    ))
    story.append(spacer(8))

    # --- Marts ---
    story.append(sub("Layer 4: Marts (Gold - Business Ready)"))
    story.append(body(
        "Mart tables are the final, pre-computed datasets optimized for specific consumers "
        "(dashboard, ML model, business analysts)."
    ))
    story.append(make_table(
        ["Model", "Rows", "Consumer", "What It Contains"],
        [
            ["mart_customer_360", "500", "Dashboard", "The wide denormalized table with every metric per customer: identity, plan, region, LTV, churn probability, risk bucket, activity, billing."],
            ["mart_customer_churn_features", "500", "ML Model", "The feature table fed into XGBoost. 13 numeric + 2 categorical features plus the churn label (target variable)."],
            ["mart_churn_scores", "500", "Dashboard", "ML output: each customer's predicted churn probability and assigned risk bucket (High/Medium/Low)."],
            ["mart_ltv_cohort", "~90", "Dashboard", "Aggregated by signup month and plan: cohort size, avg LTV, churn count, active count."],
        ],
        col_widths=[1.6 * inch, 0.5 * inch, 0.9 * inch, 3.8 * inch],
    ))
    story.append(spacer(6))
    story.append(body("<b>Commands:</b>  make dbt-run  |  make dbt-test  |  make dbt-docs"))
    story.append(PageBreak())

    # ===================================================================
    # 9. MACHINE LEARNING PIPELINE
    # ===================================================================
    story.append(section("9.  Machine Learning Pipeline"))
    story.append(ColorBar(BLUE, height=3))
    story.append(spacer(10))

    story.append(body(
        "The ML pipeline has two scripts: one to <b>train</b> the model and one to <b>score</b> "
        "all customers. The model predicts how likely each customer is to churn (leave), "
        "outputting a probability between 0 (definitely staying) and 1 (definitely leaving)."
    ))

    story.append(sub("Training (ml/train_churn_model.py)"))

    story.append(subsub("Features Used (21 total)"))
    story.append(body("The model learns from 13 numeric features plus one-hot encoded plan type (3) and region (5):"))

    story.append(make_table(
        ["Feature", "Category", "What It Means"],
        [
            ["days_since_last_activity", "Recency", "How many days since the customer last did anything. Higher = more likely to churn."],
            ["login_count_last_30d", "Frequency", "How often they logged in recently. Lower = risk signal."],
            ["feature_use_last_30d", "Frequency", "How many features they used recently."],
            ["failed_payment_rate", "Billing", "What fraction of their payments failed. Higher = danger sign."],
            ["failed_payments", "Billing", "Absolute count of failed payments."],
            ["lifetime_value", "Monetary", "Total revenue from this customer. Losing high-LTV customers is costly."],
            ["avg_transaction_amount", "Monetary", "Average payment size."],
            ["account_age_days", "Tenure", "How long they have been a customer."],
            ["plan_type (3 columns)", "Plan", "One-hot encoded: is_free, is_basic, is_premium."],
            ["region (5 columns)", "Geography", "One-hot encoded: is_NA, is_EU, is_APAC, etc."],
        ],
        col_widths=[2 * inch, 1 * inch, 3.8 * inch],
    ))
    story.append(spacer(8))

    story.append(subsub("Model Configuration"))
    story.append(make_table(
        ["Parameter", "Value", "Why"],
        [
            ["Algorithm", "XGBoost (XGBClassifier)", "Best-in-class for tabular data, handles class imbalance well"],
            ["n_estimators", "150", "Number of boosting rounds (trees). Enough to learn, not so many we overfit."],
            ["max_depth", "3", "Shallow trees prevent overfitting on 500 rows."],
            ["learning_rate", "0.05", "Small steps for better generalization."],
            ["scale_pos_weight", "~4.0 (auto)", "Adjusts for class imbalance (only 20% churned)."],
            ["Train/Test Split", "80/20 stratified", "Stratified ensures both sets have 20% churn."],
        ],
        col_widths=[1.6 * inch, 1.6 * inch, 3.6 * inch],
    ))
    story.append(spacer(8))

    story.append(subsub("Model Performance"))
    story.append(make_table(
        ["Metric", "Value", "What It Means"],
        [
            ["ROC-AUC (test set)", "0.804", "The model correctly ranks churners above non-churners 80.4% of the time. Above 0.8 is considered good."],
            ["ROC-AUC (5-fold CV)", "0.848 +/- 0.04", "Cross-validated score is even better and stable across folds."],
            ["Risk Buckets", "Low < 0.301, Med 0.301-0.797, High >= 0.797", "Percentile-based thresholds: ~60% Low, ~25% Medium, ~15% High."],
        ],
        col_widths=[1.6 * inch, 1.8 * inch, 3.4 * inch],
    ))
    story.append(spacer(6))

    story.append(sub("Scoring (ml/score_churn.py)"))
    story.append(body(
        "Once the model is trained, the scoring script loads it, runs predictions on all 500 "
        "customers, assigns risk buckets, and writes results back to DuckDB (marts.churn_scores) "
        "and to the data lake (data_lake/output/churn_scores_YYYYMMDD.parquet)."
    ))

    story.append(sub("Artifacts Generated"))
    story.append(make_table(
        ["File", "What It Is"],
        [
            ["ml/models/churn_model.pkl", "The serialized trained model (152 KB). Can be loaded to make predictions."],
            ["ml/models/feature_importance.png", "SHAP bar chart showing top 10 most predictive features."],
            ["ml/models/roc_curve.png", "ROC curve plot (AUC = 0.804)."],
            ["ml/models/confusion_matrix.png", "True/false positive/negative breakdown."],
            ["ml/models/risk_thresholds.json", "The Low/High cutoff values for risk bucketing."],
            ["ml/models/model_card.md", "Full documentation: features, performance, limitations."],
        ],
        col_widths=[2.6 * inch, 4.2 * inch],
    ))
    story.append(body("<b>Commands:</b>  make ml"))
    story.append(PageBreak())

    # ===================================================================
    # 10. AIRFLOW ORCHESTRATION
    # ===================================================================
    story.append(section("10.  Airflow Orchestration"))
    story.append(ColorBar(BLUE, height=3))
    story.append(spacer(10))

    story.append(body(
        "Apache Airflow automates the entire pipeline so it runs on a schedule without human "
        "intervention. Our DAG (Directed Acyclic Graph) defines the exact order of operations "
        "and handles failures gracefully."
    ))

    story.append(sub("DAG: customer360_pipeline"))
    story.append(make_table(
        ["Setting", "Value"],
        [
            ["Schedule", "Daily at 02:00 UTC"],
            ["Retries per task", "2 (with 5-minute delay between retries)"],
            ["Max active runs", "1 (no overlapping days)"],
            ["Catchup", "Disabled (does not backfill missed days)"],
        ],
        col_widths=[2 * inch, 4.8 * inch],
    ))
    story.append(spacer(8))

    story.append(sub("Task Flow (Left to Right)"))
    story.append(make_table(
        ["Step", "Task Group", "Tasks", "What Happens"],
        [
            ["1", "Ingest", "ingest_cdc, ingest_api (parallel)", "Run CDC simulator + API simulator to generate fresh data files."],
            ["2", "Warehouse", "load_to_warehouse", "Load latest Parquet files into DuckDB raw tables."],
            ["3", "Transform", "dbt_run_staging, dbt_run_intermediate, dbt_run_core, dbt_run_marts (sequential)", "Run all 14 dbt models layer by layer. Each layer depends on the previous."],
            ["4", "Quality", "dbt_test", "Run all 66 data quality tests. Pipeline stops here if any test fails."],
            ["5", "ML", "ml_train, ml_score (sequential)", "Train the XGBoost model on fresh data, then score all customers."],
        ],
        col_widths=[0.4 * inch, 1 * inch, 1.8 * inch, 3.6 * inch],
    ))
    story.append(spacer(6))
    story.append(body("<b>DAG file:</b>  airflow/dags/customer360_dag.py"))
    story.append(body("<b>Setup:</b>  bash airflow/setup_airflow.sh (creates isolated Airflow venv)"))
    story.append(PageBreak())

    # ===================================================================
    # 11. INTERACTIVE DASHBOARD
    # ===================================================================
    story.append(section("11.  Interactive Dashboard"))
    story.append(ColorBar(BLUE, height=3))
    story.append(spacer(10))

    story.append(body(
        "The dashboard is a Streamlit web application that reads directly from DuckDB and renders "
        "interactive Plotly charts. It has 7 pages, each serving a different analytical purpose. "
        "Sidebar filters (Plan Type, Region) apply across all pages."
    ))
    story.append(spacer(6))

    story.append(sub("Page 1: Overview"))
    story.append(body(
        "High-level KPIs at a glance: total customers, active/churned counts, average churn probability, "
        "average LTV, and failed payment rate. Below: bar chart of customers by plan, donut chart of "
        "customers by region, and a churn probability histogram."
    ))

    story.append(sub("Page 2: Churn Risk"))
    story.append(body(
        "Risk distribution (High/Medium/Low bar chart), churn probability box plot by plan type "
        "(shows spread, median, and outliers), and a table of the top 15 highest-risk customers "
        "with name, email, plan, region, churn probability, days inactive, failed payments, and LTV."
    ))

    story.append(sub("Page 3: Feature Importance"))
    story.append(body(
        "Displays the SHAP feature importance chart generated during model training. Shows which "
        "features are most predictive of churn. Includes a table explaining each feature in plain English."
    ))

    story.append(sub("Page 4: LTV Cohort Analysis"))
    story.append(body(
        "Tracks how customer lifetime value changes by signup month (cohort). Line chart shows "
        "LTV trends per plan over time. Bar charts show cohort size and churn rate by month. "
        "Includes a sortable summary table."
    ))

    story.append(sub("Page 5: Billing Health"))
    story.append(body(
        "Revenue KPIs, revenue by plan (bar chart), transaction status breakdown (success/failed/refunded "
        "donut chart), monthly revenue trend (line chart by plan), and a failed payment rate heatmap "
        "by plan and region."
    ))
    story.append(spacer(6))
    story.append(body("<b>Command:</b>  make dashboard  (or: .venv/bin/streamlit run dashboard/app.py)"))
    story.append(PageBreak())

    # ===================================================================
    # 12. SMART QUERY ASSISTANT
    # ===================================================================
    story.append(section("12.  Smart Query Assistant"))
    story.append(ColorBar(BLUE, height=3))
    story.append(spacer(10))

    story.append(body(
        "The Smart Query Assistant lets users type natural language questions and get instant "
        "visualizations. It translates English into DuckDB queries using pattern matching, "
        "auto-detects the right chart type, and displays results as both a chart and a data table."
    ))
    story.append(spacer(4))

    story.append(HighlightBox(
        "<b>This replaces Power BI for the evaluation.</b>  Instead of dragging and dropping in a "
        "proprietary tool, users ask questions in plain English and get the same bar charts, "
        "line charts, pie charts, and tables that Power BI would produce, all running locally "
        "on a Mac with no license required.",
        bg=HexColor("#fef3c7"), border=AMBER,
    ))
    story.append(spacer(8))

    story.append(sub("Supported Query Patterns (17 total)"))
    story.append(make_table(
        ["#", "Pattern", "Example Query", "Chart Type"],
        [
            ["1", "Average metric by dimension", "show average churn probability by plan type", "Bar"],
            ["2", "Total metric by dimension", "total revenue by region", "Bar"],
            ["3", "Count customers by dimension", "count customers by risk bucket", "Bar"],
            ["4", "Top N customers", "top 10 highest risk customers", "Table"],
            ["5", "Monthly revenue trend", "monthly revenue trend", "Line"],
            ["6", "Churn rate by dimension", "churn rate by plan", "Bar"],
            ["7", "Filter customers (threshold)", "customers with failed payments > 2", "Table"],
            ["8", "Compare plans", "compare basic vs premium churn rate", "Bar"],
            ["9", "Billing trend", "billing trend last 6 months", "Line"],
            ["10", "Distribution", "distribution of lifetime value", "Histogram"],
            ["11", "Revenue by dimension", "revenue by plan type", "Bar"],
            ["12", "Count by status", "how many customers are churned", "Metric"],
            ["13", "Average LTV by dimension", "average ltv by region", "Bar"],
            ["14", "Plan breakdown", "plan breakdown", "Pie"],
            ["15", "Risk breakdown", "risk breakdown", "Pie"],
            ["16", "Customer lookup", "details for smith", "Table"],
            ["17", "Correlation", "correlation between LTV and churn probability", "Scatter"],
        ],
        col_widths=[0.3 * inch, 1.6 * inch, 2.8 * inch, 0.7 * inch],
    ))
    story.append(spacer(6))

    story.append(sub("How Pattern Matching Works"))
    story.append(body(
        "Each query is matched against 17 regex patterns in priority order. When a match is found, "
        "a builder function extracts the metric name and dimension from the captured groups, maps "
        "them to actual column names using an alias dictionary (e.g., 'ltv' maps to 'lifetime_value', "
        "'plan' maps to 'plan_type'), runs the aggregation on the DataFrame, and passes the result "
        "to a chart renderer that picks the right Plotly chart type."
    ))
    story.append(PageBreak())

    # ===================================================================
    # 13. TREND ANALYSIS
    # ===================================================================
    story.append(section("13.  Trend Analysis"))
    story.append(ColorBar(BLUE, height=3))
    story.append(spacer(10))

    story.append(body(
        "The Trend Analysis page provides four time-series charts, each fitted with an OLS "
        "(Ordinary Least Squares) regression trendline. The trendline shows the overall direction "
        "of the metric, and the R-squared value tells you how well the line fits the data "
        "(1.0 = perfect fit, 0.0 = no relationship)."
    ))
    story.append(spacer(6))

    story.append(make_table(
        ["Chart", "What It Shows", "Business Question It Answers"],
        [
            ["Monthly Revenue Trend", "Total successful billing revenue per month with a red dashed trendline.", "Is our revenue growing, flat, or declining over time?"],
            ["Customer Signups by Month", "New customer count per signup month with growth trendline.", "Are we acquiring customers faster or slower?"],
            ["Monthly Churn Rate", "Fraction of customers who churned, grouped by signup month.", "Is our churn problem getting better or worse?"],
            ["Failed Payment Rate", "Fraction of transactions that failed each month.", "Are billing issues increasing? Do we need to improve payment processing?"],
        ],
        col_widths=[1.6 * inch, 2.4 * inch, 2.8 * inch],
    ))
    story.append(spacer(8))

    story.append(HighlightBox(
        "<b>Why R-squared matters:</b>  An R-squared of 0.64 on the revenue trend means 64% of the "
        "variation in monthly revenue is explained by a simple linear time trend. If a professor "
        "asks \"is this statistically meaningful?\", R-squared is the answer.",
        bg=HexColor("#f0fdf4"), border=GREEN,
    ))
    story.append(PageBreak())

    # ===================================================================
    # 14. EXPORT & DEPLOYMENT
    # ===================================================================
    story.append(section("14.  Export &amp; Deployment"))
    story.append(ColorBar(BLUE, height=3))
    story.append(spacer(10))

    story.append(sub("Power BI Export"))
    story.append(body(
        "A standalone export script connects to DuckDB, reads 6 key tables, and exports them as "
        "individual CSV files and a single Excel workbook (one sheet per table). This is the "
        "bridge to any BI tool that accepts CSV or Excel."
    ))
    story.append(make_table(
        ["Table", "Rows", "CSV File", "Excel Sheet"],
        [
            ["mart_customer_360", "500", "mart_customer_360.csv", "mart_customer_360"],
            ["mart_churn_scores", "500", "mart_churn_scores.csv", "mart_churn_scores"],
            ["mart_ltv_cohort", "69", "mart_ltv_cohort.csv", "mart_ltv_cohort"],
            ["mart_customer_churn_features", "500", "mart_customer_churn_features.csv", "mart_customer_churn_features"],
            ["dim_customer", "500", "dim_customer.csv", "dim_customer"],
            ["fct_transactions", "4,865", "fct_transactions.csv", "fct_transactions"],
        ],
        col_widths=[1.8 * inch, 0.5 * inch, 2 * inch, 2.5 * inch],
    ))
    story.append(spacer(4))
    story.append(body("<b>Script:</b>  export/export_for_powerbi.py"))
    story.append(body("<b>Output CSV folder:</b>  export/powerbi/csv/"))
    story.append(body("<b>Output Excel:</b>  export/powerbi/customer360_data.xlsx (692 KB)"))
    story.append(spacer(8))

    story.append(sub("Dashboard Chart Export"))
    story.append(body(
        "Every dashboard page has download buttons: charts export as high-resolution PNG "
        "images (2x scale via Kaleido), and data tables export as CSV. This replaces the "
        "\"Export to PDF\" feature in Power BI."
    ))

    story.append(sub("AWS Cloud Deployment (Documented)"))
    story.append(body(
        "The docs/aws_deployment.md file provides a complete guide to deploying the pipeline on AWS: "
        "S3 for the data lake, Athena or Redshift Serverless for the warehouse, MWAA for Airflow, "
        "and a deploy script (deploy/upload_to_s3.py) that uploads Parquet files to S3 with "
        "dry-run and skip-existing modes. The dbt project has profiles for all three targets "
        "(DuckDB, Redshift, Athena)."
    ))
    story.append(PageBreak())

    # ===================================================================
    # 15. DATA QUALITY & TESTING
    # ===================================================================
    story.append(section("15.  Data Quality &amp; Testing"))
    story.append(ColorBar(BLUE, height=3))
    story.append(spacer(10))

    story.append(body(
        "Data quality is not an afterthought. We have 66 automated tests that run every time "
        "the pipeline executes. If any test fails, the pipeline stops before the ML model sees "
        "bad data. This is a data contract approach."
    ))

    story.append(sub("Types of Tests"))
    story.append(make_table(
        ["Test Type", "Count", "What It Checks", "Example"],
        [
            ["not_null", "~30", "Critical columns are never empty", "customer_id must never be NULL"],
            ["unique", "~12", "Primary keys have no duplicates", "transaction_id is unique"],
            ["accepted_values", "~18", "Enums only contain valid values", "plan_type in (free, basic, premium)"],
            ["custom: amount_not_negative", "~6", "Business rule enforcement", "Transaction amounts must be > 0"],
        ],
        col_widths=[1.6 * inch, 0.6 * inch, 2.2 * inch, 2.4 * inch],
    ))
    story.append(spacer(8))

    story.append(sub("Data Contracts (docs/data_contracts.md)"))
    story.append(body(
        "We document the expected schema for each source system: column names, data types, "
        "allowed values, and freshness SLAs. For example, all raw tables must be refreshed "
        "within 26 hours of the 03:00 UTC pipeline run. Any schema change requires a 3-business-day "
        "notice period. This is how mature data teams operate."
    ))
    story.append(PageBreak())

    # ===================================================================
    # 16. PROJECT STATISTICS
    # ===================================================================
    story.append(section("16.  Project Statistics"))
    story.append(ColorBar(BLUE, height=3))
    story.append(spacer(10))

    story.append(sub("At a Glance"))
    story.append(make_table(
        ["Component", "Type", "Count", "Details"],
        [
            ["Data Generation", "Python", "1 script", "500 customers, 4,900 txns, 228K events"],
            ["Ingestion Scripts", "Python", "2 scripts", "CDC simulator + API simulator"],
            ["Loaders", "Python", "1 script", "Idempotent DuckDB loader"],
            ["dbt Models", "SQL", "14 models", "4 staging + 3 intermediate + 3 core + 4 marts"],
            ["dbt Macros", "SQL", "2 macros", "audit_columns + amount_not_negative"],
            ["dbt Tests", "YAML", "66 tests", "not_null, unique, accepted_values, custom"],
            ["ML Scripts", "Python", "2 scripts", "train (XGBoost) + score (batch)"],
            ["Airflow DAG", "Python", "1 DAG", "8 tasks in 5 groups, daily at 02:00 UTC"],
            ["Dashboard", "Streamlit", "7 pages", "Overview, Churn Risk, Features, LTV, Billing, Trends, Smart Query"],
            ["Smart Query Patterns", "Regex", "17 patterns", "Natural language to chart/table"],
            ["Export Scripts", "Python", "2 scripts", "Power BI export + S3 upload"],
            ["Documentation", "Markdown", "4 docs", "README, data contracts, AWS guide, model card"],
            ["Makefile Targets", "Make", "15 targets", "Full pipeline orchestration"],
        ],
        col_widths=[1.4 * inch, 0.8 * inch, 0.9 * inch, 3.7 * inch],
    ))
    story.append(spacer(12))

    story.append(sub("How to Run Everything (Cheat Sheet)"))
    story.append(make_table(
        ["What", "Command", "Time"],
        [
            ["Set up Python environment", "make setup", "~2 min"],
            ["Generate synthetic data", "make generate", "~30 sec"],
            ["Load data into DuckDB", "make load", "~10 sec"],
            ["Run dbt transformations", "make dbt-run", "~15 sec"],
            ["Run data quality tests", "make dbt-test", "~10 sec"],
            ["Train + score ML model", "make ml", "~30 sec"],
            ["Launch dashboard", "make dashboard", "Runs until stopped"],
            ["Export for Power BI", "python export/export_for_powerbi.py", "~5 sec"],
            ["Run entire pipeline", "make generate load dbt-run dbt-test ml", "~2 min"],
        ],
        col_widths=[2 * inch, 3 * inch, 1.8 * inch],
    ))
    story.append(spacer(20))

    # Final note
    story.append(divider())
    story.append(spacer(8))
    story.append(HighlightBox(
        "<b>This project demonstrates end-to-end data engineering proficiency:</b>  "
        "from synthetic data generation through a medallion-architecture warehouse, automated "
        "testing with data contracts, machine learning with explainability, workflow orchestration "
        "with Airflow, and interactive analytics with natural language querying. Every component "
        "follows production best practices and is fully documented.",
        bg=HexColor("#f0fdf4"), border=GREEN,
    ))

    # ===================================================================
    # BUILD
    # ===================================================================
    doc.build(story, onFirstPage=_header_footer, onLaterPages=_header_footer)
    print(f"PDF generated: {OUTPUT_PDF}")
    print(f"Size: {OUTPUT_PDF.stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    build()
