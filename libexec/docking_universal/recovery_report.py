"""Formats for the same estimates shown in Results Review."""
from html import escape

from .figure_theme import Recovery
from .services import pose_recovery as recovery


def introduction(summary, rows):
    if summary.get("workflow") == "control":
        return recovery.CONTROL
    return recovery.benchmark_text(rows) or (recovery.NO_RANKING if summary.get("compounds") and not rows else "")


def pdf_introduction(panels, style):
    """Mark just this paragraph so a collected PDF can move it to the front."""
    from reportlab.platypus import Paragraph

    text = recovery.describe_panels(panels)
    # Only aggregate calibration keys travel with the block. Saved PDFs can be
    # combined without accessing the study, recomputing results or redocking.
    keys = " ".join(f"[/{site} /{method} {count} {families}]" for site, method, count, families in panels)

    class BenchmarkParagraph(Paragraph):
        def draw(self):
            self.canv.addLiteral(f"/DURecoveryV1 << /Panels [{keys}] >> BDC")
            super().draw()
            self.canv.addLiteral("EMC")

    return BenchmarkParagraph(f"<b>{recovery.CONTEXT_TITLE}</b><br/>{escape(text)}", style)


def calibration_links(panels):
    sources = recovery.calibration_references(panels)
    return ("<br/>" + " · ".join(f'<a href="{url}"><u>{escape(label)}</u></a>' for label, url in sources)
            if sources else "")


def pdf_table(rows, table):
    from reportlab.graphics.shapes import Circle, Drawing, Line, String
    from reportlab.lib.colors import HexColor, white
    from reportlab.lib.units import inch
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph
    from .figure_drawing import stroke, text

    def interval(band, color):
        ink = HexColor(color)
        graph = Drawing(106, 22)
        graph.add(String(0, 13, recovery.format_band(band), fontName="Helvetica-Bold",
                         fontSize=text(8), fillColor=ink))
        graph.add(Line(3, 5, 103, 5, strokeColor=HexColor(Recovery.axis), strokeWidth=stroke(.8)))
        low, high = (3 + 100 * band[key] for key in ("low", "high"))
        graph.add(Line(low, 5, high, 5, strokeColor=ink, strokeWidth=stroke(1.8)))
        for x in (low, high):
            graph.add(Line(x, 2.5, x, 7.5, strokeColor=ink, strokeWidth=stroke(1)))
        graph.add(Circle(3 + 100 * band["estimate"], 5, 2.8, fillColor=ink, strokeColor=white, strokeWidth=.65))
        return graph

    style = ParagraphStyle("Pose IDs and calibration", fontName="Helvetica", fontSize=7, leading=9)
    grid = [recovery.HEADERS]
    for row in rows:
        cells = recovery.columns(row)
        if row["status"] == "estimated":
            basis = escape(recovery.calibration_basis(row)).replace("\n", "<br/>")
            cells[2] = Paragraph(f"{escape(cells[2])}<br/>{basis}", style)
            cells[3] = interval(row["first"], Recovery.first)
            if row["depth"] > 1:
                cells[4] = interval(row["any"], Recovery.any_pose)
        grid.append(cells)
    return table(grid, [inch * w for w in (1.48, .65, 1.08, 1.74, 1.75)], compact=True, split_rows=True)


def html_table(rows):
    if not rows:
        return ""

    def interval(row, endpoint, color):
        band = row[endpoint]
        x, low, high = (4 + 100 * band[key] for key in ("estimate", "low", "high"))
        return (f'<strong style="color:{color}">{recovery.format_band(band)}</strong>'
                '<svg aria-hidden="true" viewBox="0 0 108 12" style="display:block;width:100%;max-width:190px">'
                f'<path stroke="{Recovery.axis}" d="M4 6 H104"/>'
                f'<path stroke="{color}" stroke-width="1.5" d="M{low} 3 V9 M{low} 6 H{high} M{high} 3 V9"/>'
                f'<circle cx="{x}" cy="6" r="3" fill="{color}" stroke="white"/></svg>'
                '<details><summary>Explain this estimate</summary>'
                f'<p>{escape(recovery.endpoint_description(row, endpoint))}</p>'
                '<p>The range is the 95% confidence interval for recovering an experimental '
                'pose within 2 Å, assuming the compound binds at this site.</p></details>')

    body = []
    for row in rows:
        cells = [escape(str(c)) for c in recovery.columns(row)]
        if row["status"] == "estimated":
            cells[3] = interval(row, "first", Recovery.first)
            if row["depth"] > 1:
                cells[4] = interval(row, "any", Recovery.any_pose)
        body.append("<tr><td>" + "</td><td>".join(cells) + "</td></tr>")
    return (f"<h2>{recovery.HEADING}</h2><table><thead><tr><th>"
            + "</th><th>".join(recovery.HEADERS) + "</th></tr></thead><tbody>" + "".join(body) + "</tbody></table>")
