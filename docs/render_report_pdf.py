"""
Render docs/project_report.md → docs/project_report.pdf (A4, page numbers).

Usage:
    python docs/render_report_pdf.py
"""

import os
import re
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles  import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units   import mm
from reportlab.lib         import colors
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    PageBreak,
    Table,
    TableStyle,
    Preformatted,
    KeepTogether,
)
from reportlab.lib.enums import TA_LEFT

HERE   = Path(__file__).parent
SRC_MD = HERE / "project_report.md"
OUT_PDF = HERE / "project_report.pdf"


# ---------------------------------------------------------------------------
# Styles
# ---------------------------------------------------------------------------

STYLES = getSampleStyleSheet()

TITLE_STYLE = ParagraphStyle(
    "Title", parent=STYLES["Title"], fontSize=18, spaceAfter=4, spaceBefore=0,
    textColor=colors.HexColor("#0f172a"), alignment=TA_LEFT,
)
META_STYLE = ParagraphStyle(
    "Meta", parent=STYLES["Normal"], fontSize=9, spaceAfter=10,
    textColor=colors.HexColor("#475569"),
)
H1 = ParagraphStyle(
    "H1", parent=STYLES["Heading1"], fontSize=13, spaceBefore=10, spaceAfter=4,
    textColor=colors.HexColor("#0f172a"),
)
H2 = ParagraphStyle(
    "H2", parent=STYLES["Heading2"], fontSize=11, spaceBefore=8, spaceAfter=3,
    textColor=colors.HexColor("#1e40af"),
)
BODY = ParagraphStyle(
    "Body", parent=STYLES["BodyText"], fontSize=9.2, leading=12.5, spaceAfter=4,
)
BULLET = ParagraphStyle(
    "Bullet", parent=BODY, leftIndent=12, bulletIndent=2, spaceAfter=2,
)
CODE = ParagraphStyle(
    "Code", parent=STYLES["Code"], fontSize=7.8, leading=9.5,
    backColor=colors.HexColor("#f1f5f9"), borderPadding=4,
    leftIndent=4, rightIndent=4, spaceBefore=3, spaceAfter=6,
)


# ---------------------------------------------------------------------------
# Page number footer
# ---------------------------------------------------------------------------

def on_page(canvas, doc):
    """Draw a footer with the page number on every page."""
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(colors.HexColor("#94a3b8"))
    canvas.drawRightString(
        A4[0] - 15 * mm, 10 * mm, f"Page {canvas.getPageNumber()}"
    )
    canvas.drawString(
        15 * mm, 10 * mm, "Customer 360 + Churn Analytics — IT-302"
    )
    canvas.restoreState()


# ---------------------------------------------------------------------------
# Markdown → Flowable converter (scoped to the subset we use)
# ---------------------------------------------------------------------------

INLINE_BOLD = re.compile(r"\*\*(.+?)\*\*")
INLINE_CODE = re.compile(r"`([^`]+)`")


def inline(text: str) -> str:
    """Convert **bold** and `code` markdown inline syntax to reportlab XML."""
    text = INLINE_BOLD.sub(r"<b>\1</b>", text)
    text = INLINE_CODE.sub(
        r'<font face="Courier" color="#b91c1c">\1</font>', text
    )
    return text


def build_table(header_row, data_rows):
    """Build a reportlab Table from parsed markdown header + rows."""
    tbl_data = [header_row] + data_rows
    col_widths = [A4[0] - 30 * mm] * 0  # auto
    tbl = Table(tbl_data, hAlign="LEFT", repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e40af")),
        ("TEXTCOLOR",  (0, 0), (-1, 0), colors.white),
        ("FONTNAME",   (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE",   (0, 0), (-1, -1), 8.5),
        ("BOTTOMPADDING", (0, 0), (-1, 0), 5),
        ("TOPPADDING",    (0, 0), (-1, 0), 5),
        ("GRID",       (0, 0), (-1, -1), 0.25, colors.HexColor("#cbd5e1")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1),
         [colors.white, colors.HexColor("#f8fafc")]),
        ("VALIGN",     (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING",  (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
    ]))
    return tbl


def parse_markdown(md: str) -> list:
    """Convert our markdown report into a list of reportlab Flowable objects."""
    flow = []
    lines = md.splitlines()
    i = 0
    in_code = False
    code_buf: list[str] = []

    while i < len(lines):
        line = lines[i]

        # Fenced code block
        if line.strip().startswith("```"):
            if in_code:
                flow.append(Preformatted("\n".join(code_buf), CODE))
                code_buf = []
                in_code = False
            else:
                in_code = True
            i += 1
            continue
        if in_code:
            code_buf.append(line)
            i += 1
            continue

        # Explicit page break directive (\newpage)
        if line.strip() == r"\newpage":
            flow.append(PageBreak())
            i += 1
            continue

        # Horizontal rule
        if re.match(r"^-{3,}\s*$", line):
            flow.append(Spacer(1, 4))
            i += 1
            continue

        # Markdown table
        if line.lstrip().startswith("|") and i + 1 < len(lines) and re.match(
            r"^\s*\|[\s\-:|]+\|\s*$", lines[i + 1]
        ):
            header = [c.strip() for c in line.strip().strip("|").split("|")]
            i += 2  # skip separator
            rows = []
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                rows.append([Paragraph(inline(c), BODY) for c in cells])
                i += 1
            flow.append(build_table([Paragraph(f"<b>{h}</b>", BODY) for h in header], rows))
            flow.append(Spacer(1, 4))
            continue

        # Headings
        m = re.match(r"^(#{1,3})\s+(.*)$", line)
        if m:
            level = len(m.group(1))
            text  = inline(m.group(2))
            if level == 1 and not flow:
                flow.append(Paragraph(text, TITLE_STYLE))
            elif level == 1:
                flow.append(Spacer(1, 4))
                flow.append(Paragraph(text, H1))
            elif level == 2:
                flow.append(Paragraph(text, H1))
            else:
                flow.append(Paragraph(text, H2))
            i += 1
            continue

        # Bulleted list
        if re.match(r"^\s*[-*]\s+", line):
            items = []
            while i < len(lines) and re.match(r"^\s*[-*]\s+", lines[i]):
                content = re.sub(r"^\s*[-*]\s+", "", lines[i])
                # checkbox support
                content = re.sub(r"^\[x\]\s*", "✅ ", content, flags=re.IGNORECASE)
                content = re.sub(r"^\[ \]\s*", "☐ ", content)
                items.append(Paragraph("• " + inline(content), BULLET))
                i += 1
            flow.extend(items)
            continue

        # Numbered list
        if re.match(r"^\s*\d+\.\s+", line):
            while i < len(lines) and re.match(r"^\s*\d+\.\s+", lines[i]):
                content = re.sub(r"^\s*\d+\.\s+", "", lines[i])
                flow.append(Paragraph(inline(content), BULLET))
                i += 1
            continue

        # Blank line
        if not line.strip():
            flow.append(Spacer(1, 3))
            i += 1
            continue

        # Plain paragraph (collect consecutive non-blank, non-special lines)
        para = [line]
        i += 1
        while (
            i < len(lines)
            and lines[i].strip()
            and not lines[i].lstrip().startswith(("#", "-", "*", "|", "```"))
            and not re.match(r"^\s*\d+\.\s+", lines[i])
            and lines[i].strip() != r"\newpage"
        ):
            para.append(lines[i])
            i += 1
        flow.append(Paragraph(inline(" ".join(p.strip() for p in para)), BODY))

    return flow


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    if not SRC_MD.exists():
        raise SystemExit(f"Source markdown not found: {SRC_MD}")
    md = SRC_MD.read_text(encoding="utf-8")

    doc = SimpleDocTemplate(
        str(OUT_PDF),
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=15 * mm,
        bottomMargin=18 * mm,
        title="Customer 360 + Churn Analytics — Project Report",
        author="Krishna Maheshwari, Parth Aggarwal",
    )

    flow = parse_markdown(md)

    # Meta line under the title (second flowable)
    meta = Paragraph(
        "Krishna Maheshwari (23/IT/084) · Parth Aggarwal (23/IT/116)   |   "
        "IT-302 Data Engineering &amp; Analytics   |   Evaluation: April 21–22, 2026",
        META_STYLE,
    )
    flow.insert(1, meta)

    doc.build(flow, onFirstPage=on_page, onLaterPages=on_page)
    print(f"Wrote {OUT_PDF}  ({OUT_PDF.stat().st_size / 1024:.1f} KB)")


if __name__ == "__main__":
    main()
