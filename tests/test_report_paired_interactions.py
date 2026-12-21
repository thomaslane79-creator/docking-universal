import importlib.util
import tempfile
import unittest
from pathlib import Path
from PIL import Image

script = Path(__file__).resolve().parents[1] / 'libexec/docking-universal-pdf-report.py'
spec = importlib.util.spec_from_file_location('paired_pdf_test', script)
report = importlib.util.module_from_spec(spec)
spec.loader.exec_module(report)

class PairedInteractionTests(unittest.TestCase):
    def test_contact_measurements_load_in_the_report_runtime(self):
        from docking_universal.viewer.plip_contacts import contact_measurements

        with tempfile.TemporaryDirectory() as directory:
            report_path = Path(directory) / 'report.xml'
            report_path.write_text(
                '<report><bindingsite><interactions><hydrogen_bonds><hydrogen_bond>'
                '<dist_d-a>2.8</dist_d-a><donoridx>149</donoridx><acceptoridx>1755</acceptoridx>'
                '<protisdon>True</protisdon></hydrogen_bond></hydrogen_bonds></interactions></bindingsite></report>'
            )
            measurement, = contact_measurements(report_path)
            self.assertEqual((measurement.donor_atom_id, measurement.acceptor_atom_id, measurement.protein_role),
                             ('149', '1755', 'Donor'))
            self.assertEqual(measurement.distances, (('D–A', 2.8),))

    def style(self, scene, diagram, xml, **crop):
        from PIL.PngImagePlugin import PngInfo
        from docking_universal.pose_visuals import PAIRED_CONTACT_PALETTE
        from docking_universal.poseedit_renderer import LAYOUT_REVISION
        from docking_universal.report_figure_style import renderer_fingerprint

        with Image.open(scene) as image:
            rendered = image.copy()
        info = PngInfo()
        info.add_text('du_contact_palette', PAIRED_CONTACT_PALETTE)
        info.add_text('du_renderer_sha256', renderer_fingerprint("contact_scene"))
        rendered.save(scene, pnginfo=info)
        diagram.with_suffix('.manifest.json').write_text(report.json.dumps({
            'schema_name': 'docking-universal-poseedit-render',
            'renderer_policy': 'approved-poseedit-local-v1',
            'layout_revision': LAYOUT_REVISION,
            'renderer_sha256': renderer_fingerprint("diagram"),
            'plip_xml': str(xml),
            'crop': crop or {'height': 60, 'diagramOnlyHeight': 60},
        }))

    def test_large_report_image_keeps_display_size_and_source_resolution(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'large.png'
            Image.new('RGBA', (3000, 1500), (77, 132, 175, 160)).save(source)
            original = source.read_bytes()
            item = report.report_image(source, 432, 288)
            width, height = item.wrap(432, 288)
            self.assertAlmostEqual(width, 432)
            self.assertAlmostEqual(height, 216)
            self.assertEqual((item.imageWidth, item.imageHeight), (1800, 900))
            full = report.report_image(source, 432, 288, quality="high-resolution")
            self.assertEqual(full.wrap(432, 288), (width, height))
            self.assertEqual((full.imageWidth, full.imageHeight), (3000, 1500))
            self.assertEqual(source.read_bytes(), original)

    def test_pair_keeps_both_images_and_requires_both(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            a, b, out = root/'scene.png', root/'diagram.png', root/'out.png'
            Image.new('RGB', (80, 80), (255, 0, 255)).save(a)
            Image.new('RGB', (80, 80), (0, 255, 0)).save(b)
            pair = {'scene': str(a), 'diagram': str(b), 'color': '#d62728',
                    'energy_rank': 1, 'cluster_id': 6, 'score': '-13.574'}
            self.assertFalse(report.combine_paired_interaction(pair, out))
            xml = root / 'report.xml'
            xml.write_text('<report><bindingsite><interactions><hydrogen_bonds>'
                           '<hydrogen_bond/></hydrogen_bonds></interactions></bindingsite></report>')
            self.style(a, b, xml)
            self.assertTrue(report.combine_paired_interaction(pair, out))
            with Image.open(out) as result:
                colors = set(result.getdata())
                self.assertIn((255, 0, 255), colors)
                self.assertIn((0, 255, 0), colors)
                self.assertIn((116, 59, 181), colors)
                self.assertIn((140, 154, 168), colors)
                self.assertEqual(result.getpixel((15, result.height // 2)), (214, 39, 40))
            self.assertTrue(report.combine_paired_interaction(pair, out, screening_control_reference=True))
            with Image.open(out) as result:
                self.assertEqual(result.getpixel((15, result.height // 2)), (255, 255, 255))
                self.assertEqual(result.getpixel((95, 72)), (255, 255, 255))
            b.unlink()
            self.assertFalse(report.combine_paired_interaction(pair, out))

    def test_legend_uses_only_detected_contact_types_and_matched_colors(self):
        from PIL.PngImagePlugin import PngInfo

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scene, diagram, output = (root / name for name in ('scene.png', 'diagram.png', 'out.png'))
            style = PngInfo()
            style.add_text('du_contact_palette', 'poseedit-v3')
            Image.new('RGB', (40, 40), 'black').save(scene, pnginfo=style)
            artwork = Image.new('RGB', (40, 40), 'white')
            artwork.paste((255, 0, 255), (0, 30, 40, 40))
            artwork.save(diagram)
            xml = root / 'report.xml'
            xml.write_text('<report><bindingsite><interactions><hydrogen_bonds>'
                           '<hydrogen_bond/></hydrogen_bonds></interactions></bindingsite></report>')
            self.style(scene, diagram, xml, height=40, diagramOnlyHeight=30)
            pair = {'scene': str(scene), 'diagram': str(diagram), 'color': '#d62728',
                    'energy_rank': 1, 'cluster_id': 1}
            self.assertTrue(report.combine_paired_interaction(pair, output))
            with Image.open(output) as figure:
                self.assertIn((71, 126, 199), {pixel for _, pixel in figure.getcolors(maxcolors=100000)})
                colors = figure.getcolors(maxcolors=100000)
                self.assertFalse({(0, 155, 73), (51, 204, 204), (255, 0, 255)}
                                 & {pixel for _, pixel in colors})

    def test_control_pair_uses_explicit_pose_heading(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            a, b = root/'scene.png', root/'diagram.png'
            Image.new('RGB', (20, 20), 'blue').save(a)
            Image.new('RGB', (20, 20), 'red').save(b)
            pair = {'scene': str(a), 'diagram': str(b), 'color': '#b638a0',
                    'energy_rank': 1, 'heading': 'Experimental reference'}
            xml = root / 'report.xml'
            xml.write_text('<report><bindingsite><interactions/></bindingsite></report>')
            self.style(a, b, xml)
            self.assertTrue(report.combine_paired_interaction(pair, root/'control.png'))

    def test_verified_empty_site_does_not_show_plip_contact_swatch(self):
        from PIL.PngImagePlugin import PngInfo

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scene, diagram, output = (root / name for name in ('scene.png', 'diagram.png', 'out.png'))
            palette = PngInfo()
            palette.add_text('du_contact_palette', 'poseedit-v3')
            Image.new('RGB', (60, 60), 'black').save(scene, pnginfo=palette)
            Image.new('RGB', (90, 60), 'black').save(diagram)
            xml = root / 'report.xml'
            xml.write_text('<report><bindingsite><interactions><hydrogen_bonds/>'
                           '</interactions></bindingsite></report>')
            self.style(scene, diagram, xml)
            pair = {'scene': str(scene), 'diagram': str(diagram), 'color': '#d62728',
                    'energy_rank': 1, 'cluster_id': 1}
            self.assertEqual(report.paired_plip_contact_kinds(diagram), set())
            self.assertTrue(report.combine_paired_interaction(pair, output))
            with Image.open(output) as figure:
                colors = {pixel for _, pixel in figure.getcolors(maxcolors=100000)}
                self.assertNotIn((116, 59, 181), colors)
                self.assertIn((140, 154, 168), colors)
