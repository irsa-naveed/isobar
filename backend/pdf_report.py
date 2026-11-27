"""News-ready PDF briefing generator (ReportLab)."""
import re
import time
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.shapes import Drawing, Rect, String
from reportlab.platypus import BaseDocTemplate, Frame, KeepTogether, PageTemplate, Paragraph, Spacer, Table, TableStyle

NAVY, SLATE, ROYAL, CYAN, ICE = (colors.HexColor(x) for x in ("#0B1120", "#172033", "#1D4ED8", "#38BDF8", "#F8FAFC"))
W, H = A4
S = {
    "h1": ParagraphStyle("h1", fontName="Helvetica-Bold", fontSize=25, leading=29, textColor=NAVY, spaceAfter=4),
    "by": ParagraphStyle("by", fontName="Helvetica", fontSize=9, leading=12, textColor=ROYAL, spaceAfter=10),
    "h2": ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=13, leading=16, textColor=ROYAL, spaceBefore=12, spaceAfter=4),
    "p": ParagraphStyle("p", fontName="Helvetica", fontSize=10.2, leading=14.5, textColor=SLATE, spaceAfter=5),
    "li": ParagraphStyle("li", fontName="Helvetica", fontSize=10.2, leading=14.5, textColor=SLATE, leftIndent=12, bulletIndent=2),
    "small": ParagraphStyle("small", fontName="Helvetica", fontSize=7.5, leading=10, textColor=colors.HexColor("#5b6b85")),
}


def clean(s):
    return str(s).encode("cp1252", "ignore").decode("cp1252")


def inline(s):
    s = clean(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)


def md_flow(text):
    out = []
    for raw in text.splitlines():
        l = raw.strip()
        if not l:
            continue
        if l.startswith("## "):
            out.append(Paragraph(inline(l[3:]), S["h2"]))
        elif l.startswith("# "):
            continue
        elif l[:2] in ("- ", "* "):
            out.append(Paragraph(inline(l[2:]), S["li"], bulletText="•"))
        else:
            out.append(Paragraph(inline(l), S["p"]))
    return out


def _chrome(c, doc):
    c.saveState()
    c.setFillColor(NAVY)
    c.rect(0, H - 24 * mm, W, 24 * mm, stroke=0, fill=1)
    c.setFillColor(CYAN)
    c.rect(0, H - 24.8 * mm, W, 0.8 * mm, stroke=0, fill=1)
    c.setFillColor(ICE)
    c.setFont("Helvetica-Bold", 17)
    c.drawString(18 * mm, H - 14.5 * mm, "Isobar")
    c.setFont("Helvetica", 8.5)
    c.setFillColor(CYAN)
    c.drawString(18 * mm, H - 19.5 * mm, "Weather and storm desk")
    c.setFillColor(ICE)
    c.drawRightString(W - 18 * mm, H - 14.5 * mm, time.strftime("%d %B %Y"))
    c.setFont("Helvetica", 7.5)
    c.setFillColor(colors.HexColor("#5b6b85"))
    c.drawString(18 * mm, 10 * mm, "Data: Open-Meteo. Model guidance for news use; defer to official meteorological warnings.")
    c.drawRightString(W - 18 * mm, 10 * mm, f"Page {doc.page}")
    c.restoreState()


def gauge(score, level, width):
    d = Drawing(width, 20 * mm)
    d.add(Rect(0, 6 * mm, width, 5 * mm, fillColor=SLATE, strokeColor=None))
    d.add(Rect(0, 6 * mm, max(2, width * score / 100), 5 * mm, fillColor=CYAN, strokeColor=None))
    d.add(Rect(max(0, width * score / 100 - 1), 4 * mm, 2, 9 * mm, fillColor=ROYAL, strokeColor=None))
    d.add(String(0, 14.5 * mm, f"Storm risk: {level}  ({score}/100)", fontName="Helvetica-Bold", fontSize=11, fillColor=NAVY))
    for i, lab in enumerate(("Quiet", "Unsettled", "Watch", "Warning", "Severe")):
        d.add(String(width * i / 5, 1 * mm, lab, fontName="Helvetica", fontSize=7, fillColor=SLATE))
    return d


def build_pdf(path, b, headline, narrative, mode):
    loc, c, r = b["location"], b["current"], b["risk"]
    doc = BaseDocTemplate(path, pagesize=A4, title=clean(headline), author="Isobar weather desk",
                          leftMargin=18 * mm, rightMargin=18 * mm, topMargin=32 * mm, bottomMargin=18 * mm)
    cw = W - 36 * mm
    doc.addPageTemplates([PageTemplate(id="p", frames=[Frame(18 * mm, 18 * mm, cw, H - 50 * mm, id="f")], onPage=_chrome)])
    place = ", ".join(x for x in (loc["name"], loc.get("admin1"), loc.get("country")) if x)
    f = [Paragraph(inline(headline), S["h1"]),
         Paragraph(inline(f"{place}  |  {loc['lat']:.2f}, {loc['lon']:.2f}  |  Local time {c['time'].replace('T', ' ')}  |  "
                          f"Analysis by {'LangChain Deep Agent' if mode == 'deep-agent' else 'rule-based desk'}"), S["by"]),
         gauge(r["score"], r["level"], cw), Spacer(1, 3 * mm)]
    snap = [["Temperature", f"{c['temp']} °C", "Wind", f"{c['wind']} km/h"],
            ["Feels like", f"{c['feels']} °C", "Gusts", f"{c['gust']} km/h"],
            ["Conditions", c["desc"], "Humidity", f"{c['humidity']} %"],
            ["Pressure", f"{c['pressure']} hPa", "Cloud cover", f"{c['cloud']} %"]]
    t = Table([[clean(x) for x in row] for row in snap], colWidths=[cw * .2, cw * .3, cw * .2, cw * .3])
    t.setStyle(TableStyle([("FONT", (0, 0), (-1, -1), "Helvetica", 9.5), ("FONT", (0, 0), (0, -1), "Helvetica-Bold", 9.5),
                           ("FONT", (2, 0), (2, -1), "Helvetica-Bold", 9.5), ("TEXTCOLOR", (0, 0), (-1, -1), SLATE),
                           ("TEXTCOLOR", (0, 0), (0, -1), ROYAL), ("TEXTCOLOR", (2, 0), (2, -1), ROYAL),
                           ("LINEBELOW", (0, 0), (-1, -1), .4, colors.HexColor("#cbd5e1")),
                           ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    f += [t, Spacer(1, 2 * mm)] + md_flow(narrative)
    hrs = b["hourly"][:12]
    hourly = [Paragraph("Hourly outlook", S["h2"])]
    rows = [["Time", "Temp", "Rain chance", "Rain", "Gusts", "Conditions"]] + [
        [x["time"][11:16], f"{x['temp']} °C", f"{x['prob']:.0f} %", f"{x['precip']} mm", f"{x['gust']:.0f} km/h", clean(x["desc"])] for x in hrs]
    ht = Table(rows, colWidths=[cw * k for k in (.12, .12, .17, .13, .16, .30)], repeatRows=1)
    ht.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), NAVY), ("TEXTCOLOR", (0, 0), (-1, 0), ICE),
                            ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8.5), ("FONT", (0, 1), (-1, -1), "Helvetica", 8.5),
                            ("TEXTCOLOR", (0, 1), (-1, -1), SLATE),
                            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [ICE, colors.HexColor("#e8eef7")]),
                            ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    hourly.append(ht)
    d = Drawing(cw, 62 * mm)
    ch = VerticalBarChart()
    ch.x, ch.y, ch.width, ch.height = 30, 18, cw - 40, 42 * mm
    ch.data = [[x["prob"] for x in hrs]]
    ch.categoryAxis.categoryNames = [x["time"][11:13] for x in hrs]
    ch.categoryAxis.labels.fontSize = 7
    ch.valueAxis.valueMin, ch.valueAxis.valueMax, ch.valueAxis.valueStep = 0, 100, 25
    ch.valueAxis.labels.fontSize = 7
    ch.bars[0].fillColor = CYAN
    ch.bars[0].strokeColor = None
    ch.barSpacing = 3
    d.add(ch)
    d.add(String(30, 62 * mm - 10, "Rain probability (%) by local hour", fontName="Helvetica-Bold", fontSize=8.5, fillColor=ROYAL))
    if max(x["prob"] for x in hrs) < 5:
        d.add(String(30 + (cw - 40) / 2, 18 + 21 * mm, "No rain expected in this window", textAnchor="middle",
                     fontName="Helvetica-Bold", fontSize=10, fillColor=CYAN))
    hourly += [Spacer(1, 4 * mm), d]
    f.append(KeepTogether(hourly))
    doc.build(f)
