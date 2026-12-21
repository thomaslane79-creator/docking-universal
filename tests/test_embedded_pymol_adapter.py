from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from docking_universal.viewer.embedded_pymol import EmbeddedPymolAdapter


class ReviewPickTests(unittest.TestCase):
    def test_native_pick_dispatches_once_for_single_and_double_click(self):
        import sys
        from types import SimpleNamespace
        from unittest.mock import patch
        from PyQt6.QtTest import QSignalSpy, QTest
        from docking_universal.gui.qt import QtCore, QtWidgets
        from docking_universal.viewer.embedded_pymol import create_embedded_pymol_widget

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        class NativeViewport(QtWidgets.QWidget):
            def mousePressEvent(self, event, state=0):
                event.accept()

        modules = {
            'pymol': SimpleNamespace(invocation=SimpleNamespace(options=SimpleNamespace())),
            'pmg_qt.pymol_gl_widget': SimpleNamespace(PyMOLGLWidget=NativeViewport),
        }
        with patch.dict(sys.modules, modules):
            widget = create_embedded_pymol_widget()
        self.addCleanup(lambda app=app: widget.close())
        widget._du_expand_clipping = lambda: None
        widget._du_review_picking = True
        widget.show()
        app.processEvents()
        events = []
        widget.residuePicked.connect(lambda residue: events.append(('center', residue)))
        widget.residueDoublePicked.connect(lambda residue: events.append(('label', residue)))
        residue = {'name': 'ASP', 'chain': 'A', 'number': '30'}
        left = QtCore.Qt.MouseButton.LeftButton

        centers = QSignalSpy(widget.residuePicked)
        QTest.mouseClick(widget, left)
        widget._du_queue_review_pick(residue)
        self.assertEqual(events, [])
        self.assertTrue(centers.wait(app.doubleClickInterval() + 1000))
        self.assertEqual(events, [('center', residue)])

        for pick_arrives_first in (True, False):
            events.clear()
            QTest.mouseClick(widget, left)
            if pick_arrives_first:
                widget._du_queue_review_pick(residue)
            QTest.mouseDClick(widget, left)
            if not pick_arrives_first:
                widget._du_queue_review_pick(residue)
            QTest.qWait(app.doubleClickInterval() + 20)
            self.assertEqual(events, [('label', residue)])


class FakeCommand:
    def __init__(self):
        self.objects = ["receptor", "du_evidence_old"]
        self.view = tuple(float(value) for value in range(18))
        self.restored_view = None
        self.auto_zoom = 1
        self.background = "0x000000"
        self.background_gradient = False
        self.loads = []
        self.disabled = []
        self.enabled = []
        self.centers = []
        self.cgo_loads = []
        self.cgo_states = {}
        self.colors = []

    def get_view(self):
        return self.view

    def set_view(self, view, animate=0):
        self.last_view_animation = animate
        self.restored_view = tuple(view)
        self.view = tuple(view)

    def get_setting_int(self, name):
        assert name == "auto_zoom"
        return self.auto_zoom

    def get_setting_float(self, name):
        return 30.0

    def get_setting_text(self, name):
        assert name == "bg_rgb"
        return self.background

    def get_setting_boolean(self, name):
        assert name == "bg_gradient"
        return self.background_gradient

    def bg_color(self, color):
        self.background = color

    def set(self, name, value, *_args):
        if name == "auto_zoom":
            self.auto_zoom = int(value)
        elif name == "bg_rgb":
            self.background = value
        elif name == "bg_gradient":
            self.background_gradient = bool(value)

    def get_names(self, _kind, **_kwargs):
        return list(self.objects)

    def get_extent(self, selection, state=0):
        return None  # no coordinate model unless a test provides one

    def disable(self, name):
        self.disabled.append(name)

    def load(self, path, name, zoom=1):
        self.loads.append((path, name, zoom, self.auto_zoom))
        self.objects.append(name)
        # Simulate PyMOL changing the camera when a load is allowed to zoom.
        if zoom or self.auto_zoom:
            self.view = tuple(value + 100 for value in self.view)

    def hide(self, *_args):
        pass

    def show(self, *_args):
        pass

    def color(self, *args):
        self.colors.append(args)

    def enable(self, name):
        self.enabled.append(name)

    def delete(self, name):
        if name in self.objects:
            self.objects.remove(name)

    def load_cgo(self, value, name, zoom=1, state=0):
        self.cgo_loads.append((value, name, zoom, self.auto_zoom))
        states = self.cgo_states.setdefault(name, [])
        if state == 0:
            states.append(value)
        elif state == 1:
            states[:] = [value]
        self.objects.append(name)
        if zoom or self.auto_zoom:
            self.view = tuple(value + 100 for value in self.view)

    def center(self, name, animate=0):
        self.centers.append((name, animate))
        # Model a pan: translation/origin changes while rotation, camera depth,
        # clipping, and orthoscopic scale remain unchanged.
        changed = list(self.view)
        changed[9] += 5
        changed[10] -= 3
        changed[12:15] = [20, 30, 40]
        self.view = tuple(changed)


class FakeWidget:
    def __init__(self):
        self.cmd = FakeCommand()
        self.updates = 0

    def update(self):
        self.updates += 1


class EmbeddedEvidenceCameraTests(unittest.TestCase):
    def test_receptor_surface_reuses_the_mesh_until_the_box_or_map_changes(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from docking_universal.viewer.embedded_pymol import RECEPTOR_RAMP, RECEPTOR_SURFACE

        widget = FakeWidget()
        cmd = widget.cmd
        cmd.get_model = Mock(return_value=SimpleNamespace(atoms=[], atom=[
            SimpleNamespace(coord=(0., 0., 0.), index=1),
        ]))
        cmd.remove, cmd.select_list, cmd.rebuild = Mock(), Mock(), Mock()
        cmd.get_setting_float = Mock(return_value=0.0)
        cmd.ramp_new = Mock(side_effect=lambda name, *args: cmd.objects.append(name))
        cmd.set = Mock()
        adapter = EmbeddedPymolAdapter(widget)
        adapter.set_structure_context('receptor')
        view = cmd.get_view()
        manifest = dict(receptor_sha256='receptor', pqr_sha256='pqr-one',
                        grid_sha256='grid-one', pqr='one.pqr', grid='one.dx')
        geometry = {f'{field}_{axis}': 18. if field == 'size' else 0.
                    for field in ('center', 'size') for axis in 'xyz'}

        adapter.show_receptor_surface(manifest, mode='potential', geometry=geometry)
        initial_rebuilds = cmd.rebuild.call_count
        self.assertEqual(cmd.rebuild.call_args.args, (RECEPTOR_SURFACE,))
        self.assertEqual(len(cmd.loads), 2)
        self.assertEqual(cmd.get_view(), view)

        adapter.hide_receptor_surface()
        cmd.set.reset_mock()
        adapter.show_receptor_surface(manifest, mode='potential', geometry=dict(geometry))
        cmd.set.assert_not_called()
        adapter.show_receptor_surface(manifest, mode='combined', geometry=geometry)
        cmd.set.assert_called_once_with('surface_color', -1, RECEPTOR_SURFACE)
        adapter.show_receptor_surface(manifest, mode='potential', geometry=geometry)
        self.assertEqual(cmd.set.call_args.args, ('surface_color', RECEPTOR_RAMP, RECEPTOR_SURFACE))
        self.assertEqual(cmd.rebuild.call_count, initial_rebuilds)
        self.assertEqual(len(cmd.loads), 2)

        adapter.show_receptor_surface(manifest, mode='potential', geometry=dict(geometry, center_x=40.))
        self.assertEqual(cmd.rebuild.call_count, initial_rebuilds + 1)
        self.assertEqual(len(cmd.loads), 2)
        adapter.show_receptor_surface(dict(manifest, grid_sha256='grid-two'), mode='potential')
        self.assertEqual(len(cmd.loads), 4)
        self.assertEqual(cmd.get_view(), view)

    def test_pocket_labels_name_only_selected_surfaces(self):
        from unittest.mock import Mock
        widget = FakeWidget()
        widget.cmd.objects.extend(['du_pocket_space_1', 'du_pocket_space_35'])
        widget.cmd.label = Mock()
        adapter = EmbeddedPymolAdapter(widget)
        adapter.label_pockets([35], True)
        widget.cmd.label.assert_called_once_with('first (du_pocket_space_35)', repr('P35'))
        adapter.label_pockets([35], False)
        self.assertEqual(widget.cmd.label.call_args.args, ('first (du_pocket_space_35)', '""'))

    def test_site_label_style_uses_readable_opaque_background(self):
        from unittest.mock import Mock
        widget = FakeWidget()
        widget.cmd.set = Mock()
        adapter = EmbeddedPymolAdapter(widget)
        adapter._style_site_label('example')
        widget.cmd.set.assert_any_call('label_size', 25, 'example')
        widget.cmd.set.assert_any_call('label_font_id', 7, 'example')
        widget.cmd.set.assert_any_call('label_bg_color', 'white', 'example')
        widget.cmd.set.assert_any_call('label_bg_transparency', 0.15, 'example')
        widget.cmd.set.assert_any_call('label_connector', 0, 'example')

    def test_center_displayed_pose_uses_selected_overlay(self):
        from unittest.mock import Mock
        widget = FakeWidget()
        widget.cmd.objects.extend(['du_review_pose', 'du_multi_pose_1', 'du_multi_pose_2'])
        widget.cmd.count_atoms = Mock(return_value=5)
        adapter = EmbeddedPymolAdapter(widget)
        adapter.center_displayed_pose(1)
        self.assertEqual(widget.cmd.centers[-1][0], 'du_multi_pose_2')

    def test_center_pocket_uses_pocket_surface_and_preserves_zoom(self):
        from unittest.mock import Mock
        widget = FakeWidget()
        widget.cmd.objects.append('du_pocket_space_35')
        widget.cmd.count_atoms = Mock(return_value=10)
        adapter = EmbeddedPymolAdapter(widget)
        before = widget.cmd.view
        adapter.center_pocket(35)
        self.assertEqual(widget.cmd.centers[-1][0], 'du_pocket_space_35')
        self.assertEqual(before[:9], widget.cmd.view[:9])
        self.assertEqual(before[11], widget.cmd.view[11])
        self.assertEqual(before[15:], widget.cmd.view[15:])

    def test_center_evidence_ligand_preserves_zoom_and_rotation(self):
        import hashlib
        from unittest.mock import Mock
        widget = FakeWidget()
        path = Path('/tmp/example-ligand.pdb').resolve()
        name = 'du_evidence_' + hashlib.sha256(str(path).encode()).hexdigest()[:12]
        widget.cmd.objects.append(name)
        widget.cmd.count_atoms = Mock(return_value=3)
        adapter = EmbeddedPymolAdapter(widget)
        before = widget.cmd.view
        adapter.center_evidence_ligand(path)
        after = widget.cmd.view
        self.assertEqual(widget.cmd.centers[-1][0], name)
        self.assertEqual(before[:9], after[:9])
        self.assertEqual(before[11], after[11])
        self.assertEqual(before[15:], after[15:])

    def test_ligand_labels_use_selected_compound_names(self):
        import hashlib
        from unittest.mock import Mock
        widget = FakeWidget()
        path = Path('/tmp/example-ligand.pdb').resolve()
        name = 'du_evidence_' + hashlib.sha256(str(path).encode()).hexdigest()[:12]
        widget.cmd.objects.append(name)
        widget.cmd.label = Mock()
        adapter = EmbeddedPymolAdapter(widget)
        adapter.label_evidence_ligands([(path, 'Example compound')], True)
        widget.cmd.label.assert_called_once_with(f'first ({name})', repr('Example compound'))
        adapter.label_evidence_ligands([(path, 'Example compound')], False)
        self.assertEqual(widget.cmd.label.call_args.args, (f'first ({name})', '""'))

    def test_multiple_poses_use_exact_retained_records(self):
        from unittest.mock import Mock
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'receptor.pdb').write_text('ATOM receptor\n')
            (root / 'all_poses.sdf').write_text('first\nM  END\n$$$$\nsecond\nM  END\n$$$$\n')
            widget = FakeWidget()
            widget.cmd.read_molstr = Mock()
            adapter = EmbeddedPymolAdapter(widget)
            adapter.expand_scene_clipping = Mock()
            adapter.show_multiple_review_poses([(root, 2), (root, 1)])
            calls = widget.cmd.read_molstr.call_args_list
            self.assertEqual(calls[0].args[0], 'second\nM  END\n')
            self.assertEqual(calls[1].args[0], 'first\nM  END\n')
            self.assertEqual(widget.cmd.auto_zoom, 1)

    def test_animated_site_center_keeps_orientation_and_zoom(self):
        from docking_universal.gui.qt import QtWidgets
        from PyQt6.QtTest import QTest
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        widget = QtWidgets.QWidget()
        widget.cmd = FakeCommand()
        adapter = EmbeddedPymolAdapter(widget)
        before = widget.cmd.get_view()
        adapter._center_review_selection('site', animate=True)
        QTest.qWait(700)
        after = widget.cmd.get_view()
        self.assertNotEqual(after[12:15], before[12:15])
        self.assertEqual(after[:9], before[:9])
        self.assertEqual(after[11], before[11])
        self.assertFalse(widget._du_fast_animation)
        widget.close()

    def test_loading_saved_scene_restores_embedded_click_behavior(self):
        from unittest.mock import Mock, patch
        with TemporaryDirectory() as directory:
            scene = Path(directory) / 'saved.pse'
            scene.touch()
            widget = FakeWidget()
            widget.cmd.load = Mock()
            widget.cmd.button = Mock()
            widget.cmd.deselect = Mock()
            adapter = EmbeddedPymolAdapter(widget)
            adapter._protein_signature = Mock(return_value=None)
            adapter._frame_whole_protein = Mock()
            adapter.expand_scene_clipping = Mock()
            with patch('docking_universal.viewer.scene_style.apply_native_display_scale'):
                adapter.load_report_session(scene)
            widget.cmd.button.assert_called_with('single_left', 'none', 'cent')
            widget.cmd.deselect.assert_called_once()
            widget._du_interaction_review = True
            with patch('docking_universal.viewer.scene_style.apply_native_display_scale'):
                adapter.load_report_session(scene)
            widget.cmd.button.assert_called_with('single_left', 'none', 'pk1')

    def test_component_inspection_uses_exact_chain_residue_and_segment(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        widget = FakeWidget()
        command = widget.cmd
        command.count_atoms = Mock(return_value=2)
        command.orient, command.zoom, command.show = Mock(), Mock(), Mock()
        command.get_model = Mock(return_value=SimpleNamespace(atom=[
            SimpleNamespace(index=1, chain='A', resi='601', resn='ID8', segi='E'),
            SimpleNamespace(index=2, chain='A', resi='601', resn='ID8', segi='E'),
            SimpleNamespace(index=3, chain='B', resi='601', resn='ID8', segi='O'),
        ]))
        adapter = EmbeddedPymolAdapter(widget)
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / 'input.pdb'
            path.write_text('END\n')
            name = adapter.begin_input_preview(path)['object_name']
            adapter.focus_input_preview({'kind': 'component', 'chain': 'A', 'resi': '601',
                                         'resname': 'ID8', 'segment': 'E'})
            command.show.assert_any_call('sticks', name + ' and index 1+2')
            command.show.assert_any_call('cartoon', name + ' and polymer')
            command.zoom.assert_called_with(name + ' and index 1+2', buffer=2, complete=0, animate=0)
            command.show.assert_any_call('sticks', name + ' and not polymer and not solvent')
            self.assertIn(('cyan', f'({name} and index 1+2) and elem C'), command.colors)
            command.show.reset_mock()
            adapter.focus_input_preview({'kind': 'component', 'chain': 'A', 'resi': '601',
                                         'resname': 'ID8', 'segment': 'E'}, show_all_components=True)
            command.show.assert_any_call('sticks', name + ' and not polymer and not solvent')
            command.show.reset_mock()
            command.orient.reset_mock()
            command.zoom.reset_mock()
            adapter.focus_input_preview({'kind': 'component', 'chain': 'A', 'resi': '601',
                                         'resname': 'ID8', 'segment': 'E'}, preserve_view=True)
            command.orient.assert_not_called()
            command.zoom.assert_not_called()
            self.assertNotIn(('sticks', name + ' and not polymer and not solvent'),
                             [call.args for call in command.show.call_args_list])
            adapter.focus_input_preview({'kind': 'component', 'chain': 'A', 'resi': '601',
                                         'resname': 'ID8', 'segment': 'E'}, show_receptor=False)
            self.assertEqual(command.orient.call_args.args[0], name + ' and index 1+2')
            with self.assertRaisesRegex(ValueError, 'exact selected component'):
                adapter.focus_input_preview({'kind': 'component', 'chain': 'X', 'resi': '601',
                                             'resname': 'ID8', 'segment': 'E'})
            command.show.reset_mock()
            adapter.focus_input_preview({'kind': 'whole'}, visible_components=[
                dict(resname='ID8', chain='A', resi='601', segment='E')])
            command.show.assert_any_call('sticks', name + ' and index 1+2')
            self.assertNotIn(('sticks', name + ' and not polymer and not solvent'),
                             [call.args for call in command.show.call_args_list])
            command.show.reset_mock()
            adapter.focus_input_preview({'kind': 'whole'}, visible_components=[])
            command.show.assert_any_call('sticks', 'none')
            command.show.assert_any_call('cartoon', name + ' and polymer')
            adapter.end_input_preview()

    def test_input_picks_route_only_the_live_preview_and_restore_wizard_and_input(self):
        import sys
        from types import SimpleNamespace
        from unittest.mock import Mock, patch

        class Wizard:
            event_mask_pick = 1
            def __init__(self, _self):
                self.cmd = _self

        widget = FakeWidget()
        widget.inputMoleculePicked = Mock()
        widget._du_interaction_review = False
        command = widget.cmd
        command.count_atoms = Mock(return_value=20)
        command.orient, command.zoom = Mock(), Mock()
        previous_wizard = object()
        command.get_wizard_stack = Mock(return_value=[previous_wizard])
        command.set_wizard, command.set_wizard_stack, command.unpick = Mock(), Mock(), Mock()
        command.button = Mock()
        adapter = EmbeddedPymolAdapter(widget)
        with TemporaryDirectory() as temporary, patch.dict(sys.modules, {'pymol.wizard': SimpleNamespace(Wizard=Wizard)}):
            source = Path(temporary) / 'input.cif'
            source.write_text('data_test\n')
            name = adapter.begin_input_preview(source)['object_name']
            adapter.enable_input_preview_picking()
            adapter.enable_input_preview_picking()
            self.assertEqual(command.set_wizard.call_count, 1)
            command.button.assert_called_with('single_left', 'none', 'pk1')
            wizard = command.set_wizard.call_args.args[0]
            self.assertTrue(widget._du_interaction_review)
            self.assertEqual(wizard.get_event_mask(), Wizard.event_mask_pick)
            command.index = Mock(return_value=[(name, 7)])
            command.get_model = Mock(return_value=SimpleNamespace(atom=[
                SimpleNamespace(resn='ID8', chain='B', resi='602A', segi='O')]))
            wizard.do_pick(0)
            widget.inputMoleculePicked.emit.assert_called_once_with(dict(
                object=name, name='ID8', chain='B', number='602A', segment='O'))
            widget.inputMoleculePicked.emit.reset_mock()
            wizard.do_pick(1)
            command.index.return_value = [('original_receptor', 7)]
            wizard.do_pick(0)
            command.index.return_value = [(name, 7), (name, 8)]
            wizard.do_pick(0)
            widget.inputMoleculePicked.emit.assert_not_called()
            adapter.end_input_preview()
            command.set_wizard_stack.assert_called_once_with([previous_wizard])
            self.assertFalse(widget._du_interaction_review)
            command.button.assert_called_with('single_left', 'none', 'cent')
            command.index.return_value = [(name, 7)]
            wizard.do_pick(0)
            widget.inputMoleculePicked.emit.assert_not_called()
            self.assertEqual(command.unpick.call_count, 5)

    def test_input_preview_is_temporary_and_preserves_registered_scene_and_source(self):
        from unittest.mock import Mock
        with TemporaryDirectory() as temporary:
            source = Path(temporary) / 'original.cif'
            source.write_text('data_original\n')
            widget = FakeWidget()
            command = widget.cmd
            command.count_atoms = Mock(return_value=20)
            command.orient = Mock(side_effect=lambda *_args, **_kw: command.set_view((9.0,) * 18))
            command.zoom = Mock()
            command.show = Mock()
            adapter = EmbeddedPymolAdapter(widget)
            adapter.report_session = Path('retained-report.pse')
            original_names = command.get_names('objects')
            original_view = command.get_view()
            original_bytes = source.read_bytes()
            preview = adapter.begin_input_preview(source)
            self.assertIn(preview['object_name'], command.objects)
            self.assertEqual(command.disabled, original_names)
            self.assertEqual(command.auto_zoom, 1)
            self.assertEqual(adapter.structures, {})
            self.assertEqual(adapter.report_session, Path('retained-report.pse'))
            command.show.assert_any_call('cartoon', preview['object_name'] + ' and polymer')
            command.show.assert_any_call('sticks', preview['object_name'] + ' and not polymer and not solvent')
            adapter.end_input_preview()
            adapter.end_input_preview()
            self.assertEqual(command.objects, original_names)
            self.assertEqual(command.enabled, original_names)
            self.assertEqual(command.get_view(), original_view)
            self.assertEqual(source.read_bytes(), original_bytes)

    def test_compound_preview_uses_theme_background_before_launch(self):
        from unittest.mock import Mock

        widget = FakeWidget()
        command = widget.cmd
        command.count_atoms = Mock(return_value=3)
        command.orient, command.zoom = Mock(), Mock()
        command.read_molstr = Mock(side_effect=lambda _mol, name, **opts: command.load("", name, **opts))
        command.background = "0x204060"
        command.background_gradient = True
        adapter = EmbeddedPymolAdapter(widget)

        adapter.begin_compound_preview("ligand molblock")
        self.assertFalse(adapter._launched)
        self.assertEqual(command.background, "white")
        self.assertFalse(command.background_gradient)

        adapter.end_input_preview()
        self.assertEqual(command.background, "0x204060")
        self.assertTrue(command.background_gradient)

    def test_input_preview_restores_scene_after_a_failed_partial_load(self):
        from unittest.mock import Mock
        with TemporaryDirectory() as temporary:
            source = Path(temporary) / 'broken.pdb'
            source.write_text('invalid input')
            widget = FakeWidget()
            command = widget.cmd
            original_names = list(command.objects)
            original_view = command.get_view()
            load = command.load
            def fail(path, name, **kwargs):
                load(path, name, **kwargs)
                raise ValueError('Invalid structure')
            command.load = Mock(side_effect=fail)
            adapter = EmbeddedPymolAdapter(widget)
            with self.assertRaisesRegex(ValueError, 'Invalid structure'):
                adapter.begin_input_preview(source)
            self.assertEqual(command.objects, original_names)
            self.assertEqual(command.get_view(), original_view)
            self.assertEqual(command.auto_zoom, 1)
            self.assertIsNone(adapter._input_preview)

    def test_input_preview_rejects_missing_or_nonstructural_files_before_viewer_changes(self):
        with TemporaryDirectory() as temporary:
            wrong = Path(temporary) / 'not-a-structure.txt'
            wrong.write_text('text')
            widget = FakeWidget()
            adapter = EmbeddedPymolAdapter(widget)
            for path in (wrong, wrong.with_suffix('.pdb')):
                with self.assertRaises(ValueError):
                    adapter.begin_input_preview(path)
            self.assertFalse(widget.cmd.loads)
            self.assertFalse(widget.cmd.disabled)
            self.assertIsNone(adapter._input_preview)

    def test_linked_pose_rank_colors_survive_without_camera_or_atom_selection_changes(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            ligand, receptor = root / 'pose.sdf', root / 'receptor.pdb'
            ligand.write_text('pose')
            receptor.write_text('receptor')
            widget = FakeWidget()
            adapter = EmbeddedPymolAdapter(widget)
            camera = widget.cmd.get_view()
            from docking_universal.figure_theme import Common
            expected = Common.ranks + (Common.evidence, Common.experimental)
            for color, hex_value in zip(('red', 'marine', 'gold', 'green', 'magenta'), expected):
                adapter.show_linked_pose(ligand, receptor, frame_receptor=False, ligand_color=color)
                self.assertIn(('0x' + hex_value[1:], 'du_review_pose and elem C'), widget.cmd.colors)
                self.assertEqual(widget.cmd.get_view(), camera)
            with self.assertRaises(ValueError):
                adapter.show_linked_pose(ligand, receptor, ligand_color='invalid')
    def test_starting_scene_clipping_covers_complete_geometry_without_reframing(self):
        from docking_universal.viewer.scene_style import expand_scene_clipping
        from unittest.mock import Mock
        cmd = FakeCommand()
        view = [1., 0., 0., 0., 1., 0., 0., 0., 1., 2., 3., -80., 0., 0., 0., 79., 81., 1.]
        cmd.view = tuple(view)
        cmd.get_extent = Mock(return_value=[[-10., -10., -10.], [10., 10., 10.]])
        # A CGO outside the protein isn't included in PyMOL's atom extent.
        expand_scene_clipping(cmd, [[-60., -5., -5.], [60., 5., 5.]])
        self.assertEqual(cmd.view[:15], tuple(view[:15]))
        self.assertEqual(cmd.view[17], view[17])
        self.assertLess(cmd.view[15], 80 - 120)
        self.assertGreater(cmd.view[16], 80 + 120)
        cmd.get_extent.assert_called_once_with('enabled', state=0)
        initial = cmd.view
        expand_scene_clipping(cmd, [[-60., -5., -5.], [60., 5., 5.]])
        self.assertEqual(cmd.view, initial)
        cmd.view = tuple(view[:15] + [-1000., 1000., view[17]])
        wide = cmd.view
        expand_scene_clipping(cmd)
        self.assertEqual(cmd.view, wide)

    def test_residue_label_toggles_large_outline_and_foreground_without_selection(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        widget = FakeWidget()
        widget.cmd.label, widget.cmd.set = Mock(), Mock()
        adapter = EmbeddedPymolAdapter(widget)
        adapter._review_labels = set()
        adapter._contact_residue_atoms = Mock(return_value=[SimpleNamespace(name='CA', index=42)])
        residue = dict(name='ASP', chain='A', number='30', object='du_linked_receptor')
        self.assertTrue(adapter.toggle_review_residue_label(residue))
        widget.cmd.label.assert_called_with('du_linked_receptor and index 42', repr('ASP A:30'))
        for setting, value in [('label_size', 22), ('label_font_id', 7), ('label_outline_color', 'white')]:
            widget.cmd.set.assert_any_call(setting, value, 'du_linked_receptor')
        widget.cmd.set.assert_any_call('float_labels', 1)
        self.assertFalse(adapter.toggle_review_residue_label(residue))
        widget.cmd.label.assert_called_with('du_linked_receptor and index 42', '""')
        self.assertFalse(adapter._review_labels)
        self.assertEqual(widget.cmd.get_names('selections'), ['receptor', 'du_evidence_old'])

    def test_review_label_master_switch_is_scoped_idempotent_and_validates_first(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, call
        widget = FakeWidget()
        widget.cmd.label = Mock()
        widget.cmd.hide = Mock()
        adapter = EmbeddedPymolAdapter(widget)
        residues = [dict(name='ASP', chain=chain, number='30') for chain in ('A', 'B')]
        def atoms(residue):
            if residue['chain'] == 'X':
                raise ValueError('Missing source residue')
            return [SimpleNamespace(name='CA', index=42 if residue['chain'] == 'A' else 84)]
        adapter._contact_residue_atoms = Mock(side_effect=atoms)
        camera = widget.cmd.get_view()
        self.assertFalse(adapter.has_review_residue_labels())
        with self.assertRaises(ValueError):
            adapter.set_review_labels_visible([residues[0], dict(residues[1], chain='X')], True)
        widget.cmd.label.assert_not_called()
        self.assertTrue(adapter.set_review_labels_visible(residues, True))
        self.assertEqual(len(adapter._review_labels), 2)
        self.assertEqual(widget.cmd.label.call_args_list, [
            call('du_linked_receptor and index 42', repr('ASP A:30')),
            call('du_linked_receptor and index 84', repr('ASP B:30'))])
        adapter.set_review_labels_visible(residues, True)
        self.assertEqual(widget.cmd.label.call_count, 2)
        self.assertFalse(adapter.set_review_labels_visible([], False))
        self.assertFalse(adapter._review_label_anchors)
        widget.cmd.label.assert_has_calls([
            call('du_linked_receptor and index 42', '""'),
            call('du_linked_receptor and index 84', '""')])
        widget.cmd.hide.assert_has_calls([
            call('labels', 'du_linked_receptor and index 42'),
            call('labels', 'du_linked_receptor and index 84')])
        self.assertEqual(camera, widget.cmd.get_view())
        self.assertEqual(widget.cmd.get_names('selections'), ['receptor', 'du_evidence_old'])

    def test_contacts_are_thick_colored_cylinders_with_independent_type_gates(self):
        import sys
        from types import SimpleNamespace
        from unittest.mock import patch
        from docking_universal.viewer.plip_contacts import STYLES
        widget = FakeWidget()
        widget.cmd.auto_zoom = 0
        adapter = EmbeddedPymolAdapter(widget)
        residue = {'name': 'ASP', 'chain': 'A', 'number': '30'}
        adapter._contact_highlights[adapter._obstruction_key([residue])] = {'added': []}
        adapter._plip_contacts = [dict(kind=k, residue=residue, start=(0, 0, 0), end=(3, 0, 0))
                                  for k in ('hydrogen_bond', 'hydrophobic_interaction')]
        adapter._plip_types_visible = {c['kind']: True for c in adapter._plip_contacts}
        camera = widget.cmd.view
        with patch.dict(sys.modules, {'pymol': SimpleNamespace(cgo=SimpleNamespace(CYLINDER=7))}):
            adapter._refresh_review_contacts()
            data = widget.cmd.cgo_loads[-1][0]
            self.assertTrue(all(data[i] == 7 and data[i+7] == 0.12 for i in range(0, len(data), 14)))
            self.assertGreater(len(data), 14)  # dashed hydrogen bond plus solid hydrophobic contact
            adapter.set_review_contact_type_visible('hydrogen_bond', False)
            solid = widget.cmd.cgo_loads[-1][0]
            rgb = [int(STYLES['hydrophobic_interaction'][1][i:i+2], 16)/255 for i in (1, 3, 5)]
            self.assertEqual(solid, [7, 0, 0, 0, 3, 0, 0, .12, *rgb, *rgb])
            adapter.set_review_contacts_visible(False)
            self.assertEqual(widget.cmd.disabled[-1], 'du_review_plip_contacts')
            adapter.set_review_contacts_visible(True)
            self.assertEqual(widget.cmd.cgo_loads[-1][0], solid)
            self.assertFalse(adapter._plip_types_visible['hydrogen_bond'])
            adapter.set_review_contact_type_visible('hydrophobic_interaction', False)
            self.assertEqual(widget.cmd.disabled[-1], 'du_review_plip_contacts')
            adapter.set_review_contact_type_visible('hydrogen_bond', True)
            self.assertEqual(widget.cmd.enabled[-1], 'du_review_plip_contacts')
            with self.assertRaises(ValueError):
                adapter.set_review_contact_type_visible('made_up', True)
        self.assertEqual(widget.cmd.view, camera)
        self.assertEqual(len(widget.cmd.cgo_states['du_review_plip_contacts']), 1)
        self.assertEqual(widget.cmd.cgo_states['du_review_plip_contacts'][0], widget.cmd.cgo_loads[-1][0])
        self.assertEqual(adapter._plip_contacts[0]['end'], (3, 0, 0))

    def test_pocket_surface_smooths_locally_and_only_expands_slab(self):
        from unittest.mock import Mock
        widget = FakeWidget()
        cmd = widget.cmd
        cmd.objects = ['du_pocket_space_src', 'du_pocket_space_1']
        cmd.set, cmd.rebuild = Mock(), Mock()
        def clip(*args):
            changed = list(cmd.view)
            changed[15:17] = [10.0, 30.0]
            # Even if upstream changed another field, our final view restores it.
            changed[11] = -999
            cmd.view = tuple(changed)
        cmd.clip = Mock(side_effect=clip)
        adapter = EmbeddedPymolAdapter(widget)
        adapter._pocket_space_hash = 'grid-hash'
        camera = cmd.view
        manifest = {'grid_sha256': 'grid-hash', 'counts': {'1': 12}, 'display_radius_angstrom': 1.02}
        adapter.show_pocket_space(manifest, [1], 'red')
        self.assertEqual(cmd.view[:15], camera[:15])
        self.assertEqual(cmd.view[17], camera[17])
        self.assertEqual(cmd.view[15:17], (10.0, 30.0))
        cmd.set.assert_any_call('solvent_radius', 1.4, 'du_pocket_space_1')
        cmd.set.assert_any_call('surface_solvent', 0, 'du_pocket_space_1')
        cmd.set.assert_any_call('surface_quality', 2, 'du_pocket_space_1')
        cmd.rebuild.assert_called_once_with('du_pocket_space_1')
        adapter.show_pocket_space(manifest, [1], 'marine')
        self.assertEqual(cmd.view[15:17], (10.0, 30.0))
        cmd.rebuild.assert_called_once()
        # Removing and recreating an object must not trust its stale style cache.
        cmd.delete('du_pocket_space_1')
        cmd.create = Mock(side_effect=lambda name, *a, **kw: cmd.objects.append(name))
        cmd.alter = Mock()
        adapter.show_pocket_space(manifest, [1], 'red')
        self.assertEqual(cmd.rebuild.call_count, 2)

    def test_receptor_fit_does_not_reference_an_object_missing_from_the_scene(self):
        from unittest.mock import Mock

        widget = FakeWidget()
        widget.cmd.objects = ['du_linked_receptor', 'du_review_pose']
        widget.cmd.count_atoms = Mock(return_value=0)
        widget.cmd.zoom = Mock()
        adapter = EmbeddedPymolAdapter(widget)
        self.assertFalse(adapter.frame_receptor_overview())
        widget.cmd.count_atoms.assert_called_once_with('polymer and enabled')
        widget.cmd.zoom.assert_not_called()

    def test_initial_interaction_focus_frames_only_pose_and_contact_sticks(self):
        from unittest.mock import Mock
        widget = FakeWidget()
        widget.cmd.count_atoms = Mock(return_value=12)
        widget.cmd.zoom = Mock()
        adapter = EmbeddedPymolAdapter(widget)
        adapter.center_review_ligand = Mock()
        adapter.focus_interaction_review()
        widget.cmd.zoom.assert_called_once_with(
            'du_review_pose or (du_linked_receptor and rep sticks)',
            buffer=2, complete=0, animate=0)
        adapter.center_review_ligand.assert_called_once_with()
        widget.cmd.count_atoms.return_value = 0
        with self.assertRaises(ValueError):
            adapter.focus_interaction_review()

    def test_center_exact_contact_preserves_scale_rotation_and_visibility(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        widget = FakeWidget()
        cmd = widget.cmd
        cmd.objects.append('du_linked_receptor')
        cmd.get_model = Mock(return_value=SimpleNamespace(atom=[
            SimpleNamespace(index=i, chain=c, resi='30', resn='ASP', segi='')
            for i, c in ((1, 'A'), (2, 'B'))]))
        cmd.select_list, cmd.show, cmd.hide = Mock(), Mock(), Mock()
        adapter = EmbeddedPymolAdapter(widget)
        camera = cmd.view
        adapter.center_contact_residue({'chain': 'B', 'name': 'ASP', 'number': '30'})
        self.assertEqual(cmd.select_list.call_args.args[1:], ('du_linked_receptor', [2]))
        self.assertEqual(cmd.view[:9], camera[:9])
        self.assertEqual(cmd.view[11], camera[11])
        self.assertEqual(cmd.view[15:], camera[15:])
        self.assertNotEqual(cmd.view[9:11], camera[9:11])
        cmd.show.assert_not_called()
        cmd.hide.assert_not_called()
        self.assertFalse(adapter._contact_highlights)
        self.assertFalse(any(n.startswith('du_center_') for n in cmd.objects))
        with self.assertRaises(ValueError):
            adapter.center_contact_residue({'chain': 'C', 'name': 'ASP', 'number': '30'})

    def test_center_ligand_uses_only_matching_loaded_pose(self):
        from unittest.mock import Mock
        widget = FakeWidget()
        adapter = EmbeddedPymolAdapter(widget)
        with self.assertRaises(ValueError):
            adapter.center_review_ligand()
        widget.cmd.objects.append('du_review_pose')
        widget.cmd.count_atoms = Mock(return_value=10)
        camera = widget.cmd.view
        adapter.center_review_ligand()
        self.assertEqual(widget.cmd.centers[-1], ('du_review_pose', 0))
        self.assertEqual(widget.cmd.view[11], camera[11])
        self.assertEqual(widget.cmd.view[:9], camera[:9])
        self.assertEqual(widget.cmd.view[15:], camera[15:])

    def test_obstruction_highlight_matches_chain_and_insertion_without_camera_or_color_change(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        widget = FakeWidget()
        cmd = widget.cmd
        cmd.get_object_list = Mock(return_value=["receptor", "du_pocket_1"])
        model = SimpleNamespace(atom=[
            SimpleNamespace(index=index, chain=chain, resi=resi, resn="ASP", segi="")
            for index, chain, resi in ((1, "A", "30"), (2, "B", "30"), (3, "A", "30A"))
        ])
        cmd.get_model = Mock(side_effect=lambda selection: model if selection == "receptor" else SimpleNamespace(atom=[]))
        cmd.select_list = Mock()
        cmd.show = Mock()
        adapter = EmbeddedPymolAdapter(widget)
        view = cmd.view
        result = adapter.highlight_obstruction_residues([
            {"name": "ASP", "chain": "A", "number": "30", "insertion_code": "A"},
        ])
        self.assertEqual([call.args[0] for call in cmd.get_model.call_args_list], ["receptor", "rep sticks"])
        cmd.select_list.assert_called_once_with("du_obstruction", "receptor", [3], mode="index")
        cmd.show.assert_called_once_with("sticks", "du_obstruction")
        self.assertNotIn("du_obstruction", cmd.enabled)
        self.assertEqual(result["atom_count"], 1)
        self.assertEqual(cmd.view, view)
        self.assertEqual(cmd.colors, [])

    def test_second_click_removes_only_added_sticks_and_exact_selection(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, call
        widget = FakeWidget()
        cmd = widget.cmd
        atoms = [SimpleNamespace(index=i, model="receptor", chain="A", resn="ASP", resi="30", segi="") for i in (1, 2)]
        cmd.get_object_list = Mock(return_value=["receptor"])
        cmd.get_model = Mock(side_effect=lambda selection: SimpleNamespace(atom=atoms if selection == "receptor" else atoms[:1]))
        cmd.select_list, cmd.show, cmd.hide, cmd.delete = Mock(), Mock(), Mock(), Mock()
        adapter = EmbeddedPymolAdapter(widget)
        residue = [{"chain": "A", "name": "ASP", "number": "30"}]
        view = cmd.view
        self.assertTrue(adapter.highlight_obstruction_residues(residue)["highlighted"])
        self.assertTrue(adapter.is_obstruction_highlighted(residue))
        self.assertFalse(adapter.highlight_obstruction_residues(residue)["highlighted"])
        self.assertFalse(adapter.is_obstruction_highlighted(residue))
        cmd.select_list.assert_has_calls([
            call("du_obstruction", "receptor", [1, 2], mode="index"),
            call("du_obstruction_added", "receptor", [2], mode="index"),
        ])
        cmd.hide.assert_called_once_with("sticks", "du_obstruction_added")
        self.assertEqual([c.args[0] for c in cmd.delete.call_args_list], ["du_obstruction", "du_obstruction_added", "du_obstruction"])
        self.assertNotIn("du_obstruction", cmd.enabled)
        self.assertEqual(cmd.view, view)
        self.assertEqual(cmd.colors, [])

    def test_obstruction_highlight_rejects_missing_or_ambiguous_residues_before_selecting(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        widget = FakeWidget()
        cmd = widget.cmd
        cmd.get_object_list = Mock(return_value=["receptor"])
        cmd.get_model = Mock(return_value=SimpleNamespace(atom=[
            SimpleNamespace(index=i, chain="A", resi="30", resn="ASP", segi=segment)
            for i, segment in ((1, "copy1"), (2, "copy2"))
        ]))
        cmd.select_list = Mock()
        adapter = EmbeddedPymolAdapter(widget)
        for residue in ({"name": "ASP", "chain": "A", "number": "30"},
                        {"name": "ASP", "chain": "A", "number": "31"},
                        {"name": "ASP", "number": "30"}):
            with self.assertRaises(ValueError):
                adapter.highlight_obstruction_residues([residue])
        cmd.select_list.assert_not_called()

    def test_pocket_coordinate_loading_cannot_reset_protein_camera(self):
        with TemporaryDirectory() as directory:
            pocket = Path(directory) / "pocket.pdb"
            pocket.write_text("ATOM\n")
            widget = FakeWidget()
            adapter = EmbeddedPymolAdapter(widget)
            before = widget.cmd.get_view()
            adapter.show_pocket(pocket, "du_pocket_1", "red")
            self.assertEqual(widget.cmd.get_view(), before)
            self.assertEqual(widget.cmd.loads[0][2:], (0, 0))
            self.assertEqual(widget.cmd.auto_zoom, 1)

    def test_first_and_repeated_evidence_changes_preserve_exact_camera(self):
        with TemporaryDirectory() as directory:
            first = Path(directory) / "first.pdb"
            second = Path(directory) / "second.pdb"
            first.write_text("ATOM\n")
            second.write_text("ATOM\n")
            widget = FakeWidget()
            adapter = EmbeddedPymolAdapter(widget)
            protein_view = widget.cmd.get_view()

            adapter.show_evidence_ligand(first)
            self.assertEqual(widget.cmd.get_view(), protein_view)
            self.assertEqual(widget.cmd.loads[0][2:], (0, 0))
            self.assertEqual(widget.cmd.auto_zoom, 1)

            adapter.sync_evidence_ligands([second])
            self.assertEqual(widget.cmd.get_view(), protein_view)
            self.assertEqual(widget.cmd.loads[1][2:], (0, 0))
            self.assertEqual(widget.cmd.auto_zoom, 1)
            self.assertIn("du_evidence_old", widget.cmd.disabled)

    def test_hide_pockets_restores_only_previously_enabled_pocket_objects(self):
        from unittest.mock import patch

        widget = FakeWidget()
        adapter = EmbeddedPymolAdapter(widget)
        camera = widget.cmd.get_view()
        objects = ['receptor', 'du_evidence_old', 'du_pocket_space_2', 'P2_pocket_2',
                   'pocket_9_cavity', 'du_pocket_space_src', 'du_box']
        with patch.object(widget.cmd, 'get_names', side_effect=lambda _kind, enabled_only=0:
                          [n for n in objects if not enabled_only or n != 'pocket_9_cavity']):
            adapter.set_pockets_hidden(True)
            self.assertEqual(set(widget.cmd.disabled), {'du_pocket_space_2', 'P2_pocket_2'})
            adapter.set_pockets_hidden(False)
        self.assertEqual(set(widget.cmd.enabled), {'du_pocket_space_2', 'P2_pocket_2'})
        self.assertEqual(widget.cmd.get_view(), camera)

    def test_candidate_box_preserves_user_camera_and_rotation_pivot(self):
        from unittest.mock import patch

        widget = FakeWidget()
        adapter = EmbeddedPymolAdapter(widget)
        before = widget.cmd.get_view()
        fake_cgo = type("CGO", (), {
            "LINEWIDTH": 1, "BEGIN": 2, "LINES": 3, "COLOR": 4,
            "VERTEX": 5, "END": 6, "CYLINDER": 7,
        })
        with patch.dict("sys.modules", {"pymol": type("P", (), {"cgo": fake_cgo})}):
            result = adapter.show_box([20, 30, 40], [10, 12, 14], color="marine")

        after = widget.cmd.get_view()
        self.assertEqual(after[:15], before[:15])
        self.assertLessEqual(after[15], before[15])
        self.assertGreaterEqual(after[16], before[16])
        self.assertEqual(after[17], before[17])
        self.assertEqual(widget.cmd.cgo_loads[0][2:], (0, 0))
        box_cgo = widget.cmd.cgo_loads[0][0]
        self.assertEqual(box_cgo[0], fake_cgo.CYLINDER)
        self.assertEqual(box_cgo[7], 0.22)
        self.assertEqual(widget.cmd.centers, [])
        self.assertEqual(widget.cmd.auto_zoom, 1)
        self.assertEqual(result["camera"], "preserved")
        self.assertEqual(result["edge_representation"], "cylinders")
        self.assertEqual(result["edge_radius_angstrom"], 0.22)
        self.assertEqual(result["color"], "marine")
        from docking_universal.figure_theme import Plot
        from docking_universal.figure_drawing import rgb
        self.assertEqual(box_cgo[8:11], list(rgb(Plot.pockets[1])))

    def test_candidate_highlight_replaces_retained_and_redundant_evidence_boxes(self):
        from unittest.mock import patch

        widget = FakeWidget()
        widget.cmd.objects.extend(["candidate_box_P1", "ligand_site_box"])
        adapter = EmbeddedPymolAdapter(widget)
        fake_cgo = type("CGO", (), {
            "LINEWIDTH": 1, "BEGIN": 2, "LINES": 3, "COLOR": 4,
            "VERTEX": 5, "END": 6, "CYLINDER": 7,
        })
        with patch.dict("sys.modules", {"pymol": type("P", (), {"cgo": fake_cgo})}):
            result = adapter.show_box(
                [20, 30, 40], [10, 12, 14],
                source_object_name="candidate_box_P1",
                redundant_object_names=("ligand_site_box",),
            )

        self.assertEqual(widget.cmd.disabled, ["candidate_box_P1", "ligand_site_box"])
        self.assertEqual(result["replaces"], "candidate_box_P1")
        self.assertEqual(result["hides_redundant"], ["ligand_site_box"])

    def test_switching_ligand_sites_keeps_unselected_source_boxes_hidden(self):
        from unittest.mock import patch

        widget = FakeWidget()
        boxes = ["candidate_box_P1", "candidate_box_L1", "candidate_box_L2", "ligand_site_box"]
        widget.cmd.objects.extend(boxes)
        adapter = EmbeddedPymolAdapter(widget)
        fake_cgo = type("CGO", (), {"CYLINDER": 7})
        with patch.dict("sys.modules", {"pymol": type("P", (), {"cgo": fake_cgo})}):
            adapter.show_box([0, 0, 0], [10, 10, 10], source_object_name="candidate_box_L1")
            adapter.show_box([20, 0, 0], [10, 10, 10], source_object_name="candidate_box_L2")
        self.assertTrue(all(widget.cmd.disabled.count(name) >= 2 for name in boxes))
        self.assertFalse(any(name in widget.cmd.enabled for name in boxes))

    def test_associated_ligand_visibility_follows_candidate_selection(self):
        from unittest.mock import patch

        widget = FakeWidget()
        widget.cmd.objects.append("ligand_site_representative")
        adapter = EmbeddedPymolAdapter(widget)
        fake_cgo = type("CGO", (), {
            "LINEWIDTH": 1, "BEGIN": 2, "LINES": 3, "COLOR": 4,
            "VERTEX": 5, "END": 6, "CYLINDER": 7,
        })
        with patch.dict("sys.modules", {"pymol": type("P", (), {"cgo": fake_cgo})}):
            adapter.show_box(
                [20, 30, 40], [10, 12, 14],
                visible_associated_object_names=("ligand_site_representative",),
            )
            adapter.show_box([40, 50, 60], [10, 12, 14])

        self.assertIn("ligand_site_representative", widget.cmd.enabled)
        self.assertIn("ligand_site_representative", widget.cmd.disabled)

    def test_specific_evidence_selection_temporarily_hides_report_representative(self):
        from unittest.mock import patch

        with TemporaryDirectory() as directory:
            evidence = Path(directory) / "evidence.pdb"
            evidence.write_text("ATOM\n")
            widget = FakeWidget()
            widget.cmd.objects.append("ligand_site_representative")
            adapter = EmbeddedPymolAdapter(widget)
            fake_cgo = type("CGO", (), {
                "LINEWIDTH": 1, "BEGIN": 2, "LINES": 3, "COLOR": 4,
                "VERTEX": 5, "END": 6, "CYLINDER": 7,
            })
            with patch.dict("sys.modules", {"pymol": type("P", (), {"cgo": fake_cgo})}):
                adapter.show_box(
                    [20, 30, 40], [10, 12, 14],
                    visible_associated_object_names=("ligand_site_representative",),
                )
            adapter.sync_evidence_ligands([evidence])
            self.assertEqual(widget.cmd.disabled[-1], "ligand_site_representative")
            from docking_universal.figure_theme import Common
            self.assertTrue(any(call[0] == "0x" + Common.evidence[1:] for call in widget.cmd.colors))

            adapter.sync_evidence_ligands([])
            self.assertEqual(widget.cmd.enabled[-1], "ligand_site_representative")


if __name__ == "__main__":
    unittest.main()
