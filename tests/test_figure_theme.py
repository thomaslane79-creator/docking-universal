"""A style edit must reach new artwork and supersede incompatible retained artwork."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, ImageColor, ImageDraw
from docking_universal.figure_drawing import (
    add_report_figure_styles, diagram_theme, flatten_image, pymol_output_settings, style_molecule,
)
from docking_universal.figure_theme import Common, Contact, Layout, Plot
from docking_universal.report_figure_layout import combine_docking_cluster_panels, combine_evidence_panels
from docking_universal.report_figure_style import (
    CONTROL_CLUSTER_STYLE, SCREENING_CLUSTER_STYLE, read_figure_style, renderer_fingerprint,
)
from docking_universal.viewer.plip_contacts import PAIRED_CONTACT_PREFIXES

SCRIPT = Path(__file__).resolve().parents[1] / "libexec" / "docking-universal-report-figures.py"
SPEC = importlib.util.spec_from_file_location("du_figure_theme_test", SCRIPT)
FIGURES = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(FIGURES)


class UniversalFigureThemeTests(unittest.TestCase):
    def test_one_edit_changes_a_plot_paired_panels_and_both_cluster_reports(self):
        import matplotlib

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plot, scene, overview = (root / name for name in ("plot.png", "scene.png", "overview.png"))
            control, screening = root / "control.png", root / "screening.png"
            panel = Image.new("RGBA", (180, 150))
            ImageDraw.Draw(panel).ellipse((20, 20, 140, 110), fill="gray")
            panel.save(scene)
            rows = [{"score": 7.5, "pocket_engine": "p2rank"}]
            original = matplotlib.rcParams["axes.facecolor"]
            with patch.object(Plot, "dpi", 60):
                with patch.object(Common, "background", "#f2e6dc"):
                    self.assertTrue(FIGURES.plot_evidence_overview(root, rows, [], plot, visible_indices=[1]))
                    self.assertTrue(combine_evidence_panels(plot, scene, overview, rows))
                    plot.with_suffix(".csv").write_text(
                        "energy_rank,cluster_id,pose_count,rmsd_angstrom,best_energy_kcal_per_mol\n"
                        "1,3,27,1.40,-8.0\n")
                    for path, is_control in ((control, True), (screening, False)):
                        self.assertTrue(combine_docking_cluster_panels(plot, scene, path, control=is_control))
                    for path in (plot, overview, control, screening):
                        with self.subTest(path=path.name), Image.open(path) as picture:
                            self.assertEqual(picture.getpixel((0, 0))[:3], ImageColor.getrgb(Common.background))
                    self.assertTrue(read_figure_style(control, CONTROL_CLUSTER_STYLE))
                    self.assertTrue(read_figure_style(screening, SCREENING_CLUSTER_STYLE))
                self.assertFalse(read_figure_style(control, CONTROL_CLUSTER_STYLE))
                self.assertFalse(read_figure_style(screening, SCREENING_CLUSTER_STYLE))
            self.assertEqual(matplotlib.rcParams["axes.facecolor"], original)

    def test_background_reaches_2d_3d_and_transparent_export(self):
        from rdkit.Chem.Draw import rdMolDraw2D
        with patch.object(Common, "background", "#f2e6dc"):
            self.assertIn("bg_color 0xf2e6dc", pymol_output_settings())
            self.assertEqual(diagram_theme(PAIRED_CONTACT_PREFIXES)["background"], Common.background)
            image = flatten_image(Image.new("RGBA", (1, 1)))
            self.assertEqual(image.getpixel((0, 0)), ImageColor.getrgb(Common.background))
            options = style_molecule(rdMolDraw2D.MolDrawOptions())
            self.assertEqual(tuple(round(v * 255) for v in options.getBackgroundColour()[:3]),
                             ImageColor.getrgb(Common.background))

    def test_typography_changes_the_composite_and_pdf_without_discarding_3d(self):
        from reportlab.lib.styles import getSampleStyleSheet
        panels = renderer_fingerprint("panels")
        composite = renderer_fingerprint("layout")
        with patch.object(Layout, "title_points", 14), patch.object(Layout, "caption_points", 9):
            self.assertNotEqual(renderer_fingerprint("layout"), composite)
            self.assertEqual(renderer_fingerprint("panels"), panels)
            styles = getSampleStyleSheet()
            add_report_figure_styles(styles)
            self.assertEqual(styles["FigureHeadingDU"].fontSize, 14)
            self.assertEqual(styles["CaptionDU"].fontSize, 9)
            self.assertEqual(styles["BodyText"].fontSize, 10)

    def test_contact_palette_cannot_reuse_the_old_2d_or_3d_panel(self):
        before = {name: renderer_fingerprint(name) for name in ("diagram", "contact_scene", "panels")}
        with patch.dict(Contact.styles, {"hydrogen_bond": ("Hydrogen bond", "#f6aa0b", True)}):
            self.assertEqual(diagram_theme(PAIRED_CONTACT_PREFIXES)["colors"]["hydrogen_bond"], "#f6aa0b")
            for name in ("diagram", "contact_scene"):
                self.assertNotEqual(renderer_fingerprint(name), before[name])
            self.assertEqual(renderer_fingerprint("panels"), before["panels"])
