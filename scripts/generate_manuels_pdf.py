# -*- coding: utf-8 -*-
"""Génère doc/NPOAP-MANUEL.pdf et doc/HOPS-MANUEL.pdf depuis les sources Markdown."""

from __future__ import annotations

import re
from pathlib import Path

from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import (
    HRFlowable,
    ListFlowable,
    ListItem,
    KeepTogether,
    PageBreak,
    Paragraph,
    Preformatted,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from reportlab.lib import colors
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parent.parent
DOC = ROOT / "doc"
SOURCES = {
    "NPOAP-MANUEL.pdf": ROOT / "docs" / "MANUEL_NPOAP.md",
    "HOPS-MANUEL.pdf": ROOT / "docs" / "MANUEL_HOPS_MODIFIE.md",
}


def _escape(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def _inline_md(text: str) -> str:
    text = _escape(text)
    text = re.sub(r"`([^`]+)`", r"<font face='Courier' size='9'>\1</font>", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<i>\1</i>", text)
    def _link_repl(m: re.Match[str]) -> str:
        label, href = m.group(1), m.group(2)
        # Ignore Markdown fragment-only anchors (TOC) — not valid PDF destinations
        if href.startswith("#"):
            return label
        return f'<link href="{href}" color="blue"><u>{label}</u></link>'

    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", _link_repl, text)
    return text


def _styles():
    base = getSampleStyleSheet()
    styles = {
        "title": ParagraphStyle(
            "DocTitle",
            parent=base["Title"],
            fontName="Helvetica-Bold",
            fontSize=18,
            leading=22,
            alignment=TA_CENTER,
            spaceAfter=16,
        ),
        "h1": ParagraphStyle(
            "H1",
            parent=base["Heading1"],
            fontName="Helvetica-Bold",
            fontSize=14,
            leading=18,
            spaceBefore=14,
            spaceAfter=8,
        ),
        "h2": ParagraphStyle(
            "H2",
            parent=base["Heading2"],
            fontName="Helvetica-Bold",
            fontSize=12,
            leading=15,
            spaceBefore=10,
            spaceAfter=6,
        ),
        "body": ParagraphStyle(
            "Body",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=10,
            leading=13,
            alignment=TA_JUSTIFY,
            spaceAfter=6,
        ),
        "bullet": ParagraphStyle(
            "BulletBody",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=10,
            leading=13,
            leftIndent=4,
        ),
        "code": ParagraphStyle(
            "CodeBlock",
            parent=base["Code"],
            fontName="Courier",
            fontSize=8,
            leading=10,
            backColor=colors.Color(0.95, 0.95, 0.95),
            spaceBefore=4,
            spaceAfter=8,
        ),
        "meta": ParagraphStyle(
            "Meta",
            parent=base["Normal"],
            fontName="Helvetica-Oblique",
            fontSize=9,
            leading=11,
            alignment=TA_CENTER,
            textColor=colors.Color(0.25, 0.25, 0.25),
            spaceAfter=18,
        ),
        "cell": ParagraphStyle(
            "Cell",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=8,
            leading=10,
            alignment=TA_LEFT,
        ),
    }
    return styles


def md_to_flowables(md_text: str, styles) -> list:
    lines = md_text.splitlines()
    story: list = []
    i = 0
    first_h1 = True
    bullet_buf: list[str] = []
    table_buf: list[list[str]] = []

    def flush_bullets():
        nonlocal bullet_buf
        if not bullet_buf:
            return
        items = [
            ListItem(Paragraph(_inline_md(b), styles["bullet"]), leftIndent=12)
            for b in bullet_buf
        ]
        story.append(
            ListFlowable(items, bulletType="bullet", start="•", leftIndent=15, spaceAfter=8)
        )
        bullet_buf = []

    def flush_table():
        nonlocal table_buf
        if not table_buf:
            return
        # Drop markdown separator rows (|---|---|)
        rows = []
        for row in table_buf:
            if all(re.fullmatch(r":?-{3,}:?", c.strip()) for c in row if c.strip()):
                continue
            rows.append([Paragraph(_inline_md(c.strip()), styles["cell"]) for c in row])
        if rows:
            tbl = Table(rows, hAlign="LEFT", colWidths=None)
            tbl.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.Color(0.88, 0.90, 0.93)),
                        ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("LEFTPADDING", (0, 0), (-1, -1), 4),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                        ("TOPPADDING", (0, 0), (-1, -1), 3),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                    ]
                )
            )
            story.append(tbl)
            story.append(Spacer(1, 8))
        table_buf = []

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if stripped.startswith("|") and stripped.endswith("|"):
            flush_bullets()
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            table_buf.append(cells)
            i += 1
            continue
        else:
            flush_table()

        if stripped.startswith("```"):
            flush_bullets()
            i += 1
            code_lines = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            i += 1
            story.append(Preformatted("\n".join(code_lines) or " ", styles["code"]))
            continue

        if stripped == "---":
            flush_bullets()
            story.append(Spacer(1, 4))
            story.append(HRFlowable(width="100%", thickness=0.6, color=colors.grey))
            story.append(Spacer(1, 6))
            i += 1
            continue

        if stripped.startswith("> "):
            flush_bullets()
            note = ParagraphStyle(
                "Note",
                parent=styles["body"],
                leftIndent=10,
                textColor=colors.Color(0.15, 0.15, 0.15),
                backColor=colors.Color(0.94, 0.95, 0.97),
                borderPadding=4,
            )
            story.append(Paragraph(_inline_md(stripped[2:].strip()), note))
            i += 1
            continue

        if stripped.startswith("# "):
            flush_bullets()
            title = stripped[2:].strip()
            if first_h1:
                story.append(Paragraph(_inline_md(title), styles["title"]))
                story.append(
                    Paragraph(
                        "NPOAP Rev. 1.0 — documentation utilisateur",
                        styles["meta"],
                    )
                )
                first_h1 = False
            else:
                story.append(Paragraph(_inline_md(title), styles["h1"]))
            i += 1
            continue

        if stripped.startswith("## "):
            flush_bullets()
            story.append(Paragraph(_inline_md(stripped[3:].strip()), styles["h1"]))
            i += 1
            continue

        if stripped.startswith("### "):
            flush_bullets()
            story.append(Paragraph(_inline_md(stripped[4:].strip()), styles["h2"]))
            i += 1
            continue

        if re.match(r"^[-*] ", stripped) or re.match(r"^\d+\.\s+", stripped):
            flush_table()
            bullet_buf.append(re.sub(r"^([-*] |\d+\.\s+)", "", stripped))
            i += 1
            continue

        if stripped == "":
            flush_bullets()
            i += 1
            continue

        flush_bullets()
        story.append(Paragraph(_inline_md(stripped), styles["body"]))
        i += 1

    flush_bullets()
    flush_table()
    return story


def _add_page_number(canv: canvas.Canvas, doc: SimpleDocTemplate) -> None:
    canv.saveState()
    canv.setFont("Helvetica", 8)
    canv.setFillColor(colors.Color(0.35, 0.35, 0.35))
    canv.drawCentredString(A4[0] / 2.0, 1.1 * cm, f"{doc.page}")
    canv.restoreState()


def build_pdf(md_path: Path, pdf_path: Path) -> None:
    styles = _styles()
    md = md_path.read_text(encoding="utf-8")
    # Insert page breaks before major parts for the merged HOPS manual
    md = md.replace("\n# Partie A", "\n<<<PAGEBREAK>>>\n# Partie A")
    md = md.replace("\n# Partie B", "\n<<<PAGEBREAK>>>\n# Partie B")
    raw_parts = md.split("<<<PAGEBREAK>>>")
    story: list = []
    for idx, part in enumerate(raw_parts):
        if idx:
            story.append(PageBreak())
        story.extend(md_to_flowables(part, styles))
        # visual separator after front matter TOC if present
        if idx == 0 and "Table des matières" in part:
            story.append(Spacer(1, 6))
            story.append(HRFlowable(width="100%", thickness=0.5, color=colors.grey))
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(
        str(pdf_path),
        pagesize=A4,
        leftMargin=2 * cm,
        rightMargin=2 * cm,
        topMargin=1.8 * cm,
        bottomMargin=1.8 * cm,
        title=pdf_path.stem,
        author="NPOAP",
    )
    doc.build(story, onFirstPage=_add_page_number, onLaterPages=_add_page_number)
    print(f"OK {pdf_path} ({pdf_path.stat().st_size} octets)")


def main() -> int:
    DOC.mkdir(parents=True, exist_ok=True)
    for name, src in SOURCES.items():
        if not src.is_file():
            raise SystemExit(f"Source manquante: {src}")
        build_pdf(src, DOC / name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
