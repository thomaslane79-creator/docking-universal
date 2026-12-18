"""Translate the shared figure theme to each renderer without importing GUI dependencies."""

from functools import lru_cache, wraps

from .figure_theme import Common, Contact, Diagram, Layout, Plot, Scene


def text(size, *, legend=False):
    return size * Common.text_scale * (Common.legend_scale if legend else 1)


def gap(size):
    return round(size * Common.spacing_scale)


def stroke(width):
    return width * Common.line_scale


def pixels(width):
    return max(1, round(stroke(width)))


def marker_area(area):
    # Matplotlib takes an area, Qt and Pillow take lengths.
    return area * Common.marker_scale ** 2


def rgb(color):
    return tuple(int(color[i:i + 2], 16) / 255 for i in (1, 3, 5))


def pymol_color(color):
    if color == "#ffffff":
        return "white"
    if color == "#000000":
        return "black"
    return "0x" + color[1:] if color.startswith("#") else color


def pymol_output_settings():
    return [f"bg_color {pymol_color(Common.background)}",
            f"set ray_shadows, {Scene.ray_shadows}", f"set antialias, {Scene.antialias}"]


def themed_plot(draw):
    """Use the same defaults for every chart without changing the host's rcParams."""
    @wraps(draw)
    def render(*args, **kwargs):
        import matplotlib
        import sys
        if "matplotlib.pyplot" not in sys.modules:
            matplotlib.use("Agg")
        settings = {
            "figure.facecolor": Common.background, "axes.facecolor": Common.background,
            "savefig.facecolor": Common.background, "text.color": Common.ink,
            "font.size": text(10), "legend.fontsize": text(10, legend=True),
            "axes.edgecolor": Common.axis, "axes.labelcolor": Common.ink,
            "xtick.color": Common.axis, "ytick.color": Common.axis,
            "grid.color": Plot.grid, "grid.linewidth": stroke(.8),
            "axes.linewidth": stroke(.8), "lines.linewidth": stroke(1.5),
            "xtick.major.width": stroke(.8), "ytick.major.width": stroke(.8),
            "axes.labelpad": gap(4), "savefig.dpi": Plot.dpi,
        }
        if Common.font_family:
            settings["font.family"] = Common.font_family
        with matplotlib.rc_context(settings):
            return draw(*args, **kwargs)
    return render


@themed_plot
def reference_score_plot(path, scores, clusters, scoring_function):
    from matplotlib import pyplot as plt

    figure, axis = plt.subplots(figsize=(6.8, 2.4), layout="constrained")
    try:
        axis.axvspan(min(scores), max(scores), color=Common.axis, alpha=.10)
        axis.scatter(scores, [0] * len(scores), color=Common.axis, s=marker_area(20), alpha=.7)
        labels = ["Recovered references"]
        for index, cluster in enumerate(clusters, 1):
            labels.append(f"Cluster {cluster['cluster_id']}")
            score = cluster.get("energy_kcal_per_mol")
            if score is not None:
                axis.scatter([score], [index], color=Common.ranks[index - 1],
                             marker="D", s=marker_area(48), zorder=3)
        axis.set_yticks(range(len(labels)), labels)
        axis.set_ylim(len(labels) - .5, -.5)
        axis.set_xlabel(f"{scoring_function} docking score (kcal/mol)")
        axis.set_axisbelow(True)
        axis.grid(axis="x")
        axis.spines[["top", "right"]].set_visible(False)
        figure.savefig(path, dpi=Plot.reference_preview_dpi)
    finally:
        plt.close(figure)


@lru_cache(maxsize=16)
def _font_file(family, bold):
    from matplotlib.font_manager import FontProperties, findfont
    return findfont(FontProperties(family=family, weight="bold" if bold else "normal"))


def image_font(size, *, bold=False, legend=False):
    """Keep sizes meaningful on platforms without the macOS system fonts."""
    from PIL import ImageFont
    size = max(1, round(text(size, legend=legend)))
    if not Common.font_family:
        native = ("/System/Library/Fonts/Supplemental/Arial Bold.ttf" if bold
                  else "/System/Library/Fonts/Helvetica.ttc")
        try:
            return ImageFont.truetype(native, size)
        except OSError:
            pass
    try:
        return ImageFont.truetype(_font_file(Common.font_family or "DejaVu Sans", bold), size)
    except ImportError:  # A standalone viewer can have Pillow without Matplotlib.
        for path in (("arialbd.ttf", "DejaVuSans-Bold.ttf") if bold else ("arial.ttf", "DejaVuSans.ttf")):
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                pass
        return ImageFont.load_default()


def diagram_theme(kinds):
    """Pass the same style to the browser drawing, label packer and legend."""
    return {
        "colors": {kind: Contact.styles[kind][1] for kind in kinds},
        "labels": {kind: Contact.styles[kind][0] for kind in kinds},
        "background": Common.background, "ink": Common.ink, "font": Common.font_family or "Arial",
        "drawing": {"textSize": text(Diagram.text_size), "lineWidth": stroke(Diagram.line_width)},
        "residueScale": Diagram.residue_scale,
        "padding": [v * Common.spacing_scale for v in Diagram.label_padding],
        "radius": Diagram.label_radius, "outline": stroke(Diagram.label_width),
        "legendSize": text(Diagram.legend_size, legend=True),
        "legendGap": gap(18), "legendLine": stroke(2), "legendDouble": stroke(3),
        "legendColor": Diagram.legend_color, "legendBackground": Diagram.legend_background,
        "legendBorder": Diagram.legend_border,
    }


def style_molecule(options):
    """Style a fresh RDKit drawer while preserving the atom and bond identities."""
    options.setBackgroundColour(rgb(Common.background))
    options.setLegendColour(rgb(Common.ink))
    options.updateAtomPalette({6: rgb(Common.ink)})
    options.bondLineWidth = stroke(options.bondLineWidth)
    options.legendFontSize = round(text(options.legendFontSize, legend=True))
    options.padding *= Common.spacing_scale
    if Common.text_scale != 1:
        options.baseFontSize = text(.6)
    if Common.font_family:
        options.fontFile = _font_file(Common.font_family, False)
    return options


def flatten_image(image):
    """Composite transparent artwork before measuring its margins or exporting."""
    if "A" not in image.getbands() and "transparency" not in image.info:
        return image.convert("RGB")
    from PIL import Image
    result = Image.new("RGB", image.size, Common.background)
    rgba = image.convert("RGBA")
    result.paste(rgba, mask=rgba.getchannel("A"))
    return result


def add_report_figure_styles(styles):
    """Register the same figure headings and numbered captions for every PDF."""
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle
    regular, bold = "Helvetica", "Helvetica-Bold"
    if Common.font_family:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        regular, bold = "DUFigure", "DUFigure-Bold"
        for name, weight in ((regular, False), (bold, True)):
            pdfmetrics.registerFont(TTFont(name, _font_file(Common.font_family, weight)))
        pdfmetrics.registerFontFamily(regular, normal=regular, bold=bold)
    styles.add(ParagraphStyle(name="FigureHeadingDU", parent=styles["BodyText"],
                              fontName=bold if Layout.heading_bold else regular,
                              fontSize=text(Layout.title_points), leading=text(Layout.title_points + 3),
                              textColor=colors.HexColor(Common.heading), spaceBefore=0,
                              spaceAfter=gap(4), keepWithNext=True))
    styles.add(ParagraphStyle(name="CaptionDU", parent=styles["BodyText"], fontName=regular,
                              fontSize=text(Layout.caption_points), leading=text(Layout.caption_points + 2),
                              textColor=colors.HexColor(Common.ink), spaceBefore=0, spaceAfter=0))
