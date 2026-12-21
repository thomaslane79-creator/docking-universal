"""Set up and monitor queued screens across approved receptor studies."""

from collections import Counter
import hashlib
import json
from pathlib import Path

from .application_host_controller import ApplicationHostController
from .ligand_library_panel import LibraryReadTask, LigandLibraryPanel
from .navigation_table import enable_table_sorting, numeric_cell
from .qt import QtCore, QtGui, QtWidgets


class BatchScreeningDialog(QtWidgets.QDialog):
    resultsRequested = QtCore.pyqtSignal(str, str)
    setupRequested = QtCore.pyqtSignal(str)

    def __init__(self, client, study_id, ligand_source="", parent=None):
        super().__init__(parent)
        self.client = client
        self.study_id = study_id
        self.host = ApplicationHostController(study_id, lambda: self.client)
        self._task = None
        self._finished = None
        self._plan = None
        self._rows = []
        self._paused = False
        self._parallel_cpu = False
        self._opened = False
        self._sources = {}
        self._settings = getattr(parent, 'settings', None)
        workspace = getattr(getattr(parent, 'store', None), 'root', None)
        key = hashlib.sha256(str(workspace.resolve()).encode()).hexdigest() if workspace is not None else 'default'
        self._draft_key = 'batch-screening/draft/' + key
        try:
            draft = json.loads(self._settings.value(self._draft_key, '{}')) if self._settings else {}
        except (TypeError, ValueError):
            draft = {}
        if not isinstance(draft, dict):
            draft = {}
        self._checked = set(draft.get('checked', []))
        self._choices = draft.get('choices', {})
        self._choice_hashes = draft.get('protocol_hashes', {})
        self._restore_library = draft.get('library')
        self._related_to = None
        self._public_source_id = None
        self.setWindowTitle("Batch screening queue")
        self.setObjectName("batch_screening_queue")
        self.resize(990, 720)

        layout = QtWidgets.QVBoxLayout(self)
        self.tabs = QtWidgets.QTabWidget()
        layout.addWidget(self.tabs)
        self.setup_page = self._build_setup(draft.get('ligand_source') or ligand_source, draft.get('output', ''))
        self.queue_page = self._build_queue()
        self.tabs.addTab(self.setup_page, "New batch")
        self.tabs.addTab(self.queue_page, "Queue")
        self.notice = QtWidgets.QLabel()
        self.notice.setWordWrap(True)
        layout.addWidget(self.notice)
        close = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.close)
        layout.addWidget(close)
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(1200)
        self.timer.timeout.connect(self._poll)
        self._update_setup()
        self._update_actions()

    def _build_setup(self, ligand_source, output_path):
        page = QtWidgets.QScrollArea()
        page.setWidgetResizable(True)
        page.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        content = QtWidgets.QWidget()
        page.setWidget(content)
        layout = QtWidgets.QVBoxLayout(content)
        layout.setContentsMargins(4, 6, 4, 8)
        source_actions = QtWidgets.QHBoxLayout()
        self.receptor_filter = QtWidgets.QLineEdit()
        self.receptor_filter.setPlaceholderText('Search saved receptors by name, PDB ID or chain')
        self.receptor_filter.textChanged.connect(self._filter_sources)
        source_actions.addWidget(self.receptor_filter, 1)
        reload = QtWidgets.QPushButton("Refresh studies")
        reload.clicked.connect(self._reload_sources)
        source_actions.addWidget(reload)
        layout.addLayout(source_actions)
        self.receptors = QtWidgets.QTableWidget(0, 4)
        self.receptors.setObjectName("batch_receptor_studies")
        self.receptors.setHorizontalHeaderLabels(("Use", "Receptor study", "Structure", "Protocol to use"))
        self.receptors.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.receptors.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.receptors.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self.receptors.horizontalHeader().setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.receptors.verticalHeader().hide()
        self.receptors.setFixedHeight(132)
        self.receptors.setColumnWidth(0, 44)
        self.receptors.setColumnWidth(2, 135)
        self.receptors.setColumnWidth(3, 286)
        self.receptors.itemChanged.connect(self._check_receptor)
        self.receptors.currentItemChanged.connect(self._show_receptor_details)
        layout.addWidget(self.receptors)
        self.receptor_details = QtWidgets.QPlainTextEdit()
        self.receptor_details.setObjectName('batch_receptor_details')
        self.receptor_details.setReadOnly(True)
        self.receptor_details.setFixedHeight(94)
        layout.addWidget(self.receptor_details)
        receptor_actions = QtWidgets.QHBoxLayout()
        self.related_saved = QtWidgets.QPushButton('Related saved receptors')
        self.related_saved.setCheckable(True)
        self.related_saved.toggled.connect(self._show_related_saved)
        self.related_public = QtWidgets.QPushButton('Search public PDB…')
        self.related_public.clicked.connect(self._search_public)
        self.open_setup = QtWidgets.QPushButton('Open protocol setup')
        self.open_setup.clicked.connect(self._open_receptor_setup)
        receptor_actions.addWidget(self.related_saved)
        receptor_actions.addWidget(self.related_public)
        self.receptor_status = QtWidgets.QLabel()
        receptor_actions.addWidget(self.receptor_status, 1)
        receptor_actions.addWidget(self.open_setup)
        layout.addLayout(receptor_actions)
        self.public_results = QtWidgets.QComboBox()
        self.public_results.currentIndexChanged.connect(self._update_setup)
        self.add_public = QtWidgets.QPushButton('Set up selected structure')
        self.add_public.clicked.connect(self._add_public_structure)
        self.view_public = QtWidgets.QPushButton('View PDB entry')
        self.view_public.clicked.connect(self._view_public_entry)
        self.public_row = QtWidgets.QWidget()
        public_layout = QtWidgets.QHBoxLayout(self.public_row)
        public_layout.setContentsMargins(0, 0, 0, 0)
        public_layout.addWidget(self.public_results, 1)
        public_layout.addWidget(self.view_public)
        public_layout.addWidget(self.add_public)
        self.public_row.hide()
        layout.addWidget(self.public_row)
        inputs = QtWidgets.QFormLayout()
        inputs.setFieldGrowthPolicy(QtWidgets.QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        inputs.setFormAlignment(QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignTop)
        self.ligand_path = QtWidgets.QLineEdit(ligand_source)
        self.ligand_path.setObjectName("batch_ligand_source")
        self.ligand_path.textChanged.connect(self._change_library)
        file_button = QtWidgets.QPushButton("File…")
        file_button.clicked.connect(self._choose_ligands)
        directory_button = QtWidgets.QPushButton("Folder…")
        directory_button.clicked.connect(lambda: self._choose_folder(self.ligand_path, "Choose a ligand library folder"))
        inputs.addRow("Ligand library", self._path_row(self.ligand_path, file_button, directory_button))
        self.output = QtWidgets.QLineEdit(output_path)
        self.output.setObjectName("batch_output_directory")
        self.output.textChanged.connect(self._invalidate)
        output_button = QtWidgets.QPushButton("Browse…")
        output_button.clicked.connect(lambda: self._choose_folder(self.output, "Choose a parent folder for batch results"))
        inputs.addRow("Batch results folder", self._path_row(self.output, output_button))
        layout.addLayout(inputs)
        self.library = LigandLibraryPanel()
        self.library.summary.setText("Read the library and select compounds for every checked receptor.")
        self.library.both_button.hide()
        self.library.loadRequested.connect(self._read_library)
        self.library.columnsApprovalRequested.connect(lambda mapping: self._read_library(column_mapping=mapping))
        self.library.sheetRequested.connect(lambda sheet: self._read_library(sheet=sheet))
        self.library.selectionChanged.connect(self._invalidate)
        self.library.previewRequested.connect(self._preview_ligand)
        layout.addWidget(self.library)
        self.plan_text = QtWidgets.QPlainTextEdit()
        self.plan_text.setReadOnly(True)
        self.plan_text.setMaximumHeight(132)
        self.plan_text.hide()
        layout.addWidget(self.plan_text)
        self.exploratory = QtWidgets.QCheckBox("Approve exploratory screening for the protocols listed in this preview")
        self.exploratory.toggled.connect(self._update_setup)
        self.exploratory.hide()
        layout.addWidget(self.exploratory)
        actions = QtWidgets.QHBoxLayout()
        actions.addStretch()
        self.preview = QtWidgets.QPushButton("Preview batch")
        self.preview.clicked.connect(self._preview_batch)
        self.enqueue = QtWidgets.QPushButton("Queue batch")
        self.enqueue.clicked.connect(self._enqueue_batch)
        actions.addWidget(self.preview)
        actions.addWidget(self.enqueue)
        layout.addLayout(actions)
        layout.addStretch()
        return page

    @staticmethod
    def _path_row(field, *buttons):
        row = QtWidgets.QHBoxLayout()
        row.addWidget(field, 1)
        for button in buttons:
            row.addWidget(button)
        return row

    def _build_queue(self):
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        self.summary = QtWidgets.QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.parallel_cpu = QtWidgets.QCheckBox("Run two CPU docking jobs at a time")
        self.parallel_cpu.setToolTip(
            "Vina jobs in different receptor studies can run together on the CPU, including GNINA rescoring. "
            "Each job uses one CPU thread."
        )
        self.parallel_cpu.toggled.connect(self._set_parallel_cpu)
        layout.addWidget(self.parallel_cpu)
        self.jobs = QtWidgets.QTableWidget(0, 6)
        self.jobs.setObjectName("batch_screening_jobs")
        self.jobs.setHorizontalHeaderLabels(("Receptor study", "Compound", "Engine", "Status", "Attempt", "Progress"))
        self.jobs.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.jobs.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self.jobs.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.jobs.itemSelectionChanged.connect(self._update_actions)
        self.jobs.itemDoubleClicked.connect(self._open_results)
        self.jobs.horizontalHeader().setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self.jobs.horizontalHeader().setSectionResizeMode(4, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self.jobs.horizontalHeader().setStretchLastSection(True)
        self.jobs.setColumnWidth(0, 190)
        self.jobs.setColumnWidth(1, 170)
        self.jobs.setColumnWidth(3, 110)
        enable_table_sorting(self.jobs)
        layout.addWidget(self.jobs, 1)
        self.details = QtWidgets.QLabel()
        self.details.setWordWrap(True)
        self.details.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.details)
        actions = QtWidgets.QHBoxLayout()
        self.pause = QtWidgets.QPushButton()
        self.pause.clicked.connect(self._toggle_pause)
        self.stop = QtWidgets.QPushButton("Stop selected job")
        self.stop.clicked.connect(self._stop_job)
        self.retry = QtWidgets.QPushButton("Retry")
        self.retry.setToolTip("Queue a new attempt using the original approved settings.")
        self.retry.clicked.connect(self._retry_job)
        self.show_output = QtWidgets.QPushButton("Open job folder")
        self.show_output.clicked.connect(self._open_output)
        self.show_results = QtWidgets.QPushButton("Open results")
        self.show_results.setObjectName("open_batch_job_results")
        self.show_results.clicked.connect(self._open_results)
        actions.addWidget(self.pause)
        actions.addStretch()
        actions.addWidget(self.show_output)
        actions.addWidget(self.show_results)
        actions.addWidget(self.stop)
        actions.addWidget(self.retry)
        layout.addLayout(actions)
        return page

    def showEvent(self, event):
        super().showEvent(event)
        self.timer.start()
        self._reload_sources()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def _request(self, operation, payload=None):
        return self.client.request(self.study_id, operation, payload or {})["result"]

    def _run(self, operation, finished):
        if self._task is not None:
            return
        self._task = LibraryReadTask()
        self._finished = finished
        self._task.finished.connect(self._finish)
        self._update_setup()
        self._update_actions()
        self._task.start(operation)

    def _finish(self, result, error):
        task, self._task = self._task, None
        finished, self._finished = self._finished, None
        task.deleteLater()
        if error:
            self.notice.setText(error)
        finished(result, error)
        self._update_setup()
        self._update_actions()

    def _reload_sources(self):
        def load():
            return (self._request("batch_screening_sources")["sources"],
                    self._request("batch_screening_status")["queue"])

        def loaded(result, error):
            if error:
                return
            sources, queue = result
            self._sources = {study['id']: study for study in sources}
            self._populate_sources()
            self._invalidate()
            self._render(queue)
            if not self._opened and queue["rows"] and not self._checked:
                self.tabs.setCurrentWidget(self.queue_page)
            self._opened = True
            self.notice.setText("" if sources else "Open a saved receptor study or import an approved protocol to start a batch.")
            if self._restore_library and self.library.library is None:
                self._read_library(column_mapping=self._restore_library.get('column_mapping'))

        self._run(load, loaded)

    @staticmethod
    def _same_coordinates(first, second):
        return any(first[key] and first[key] == second[key] for key in ('coordinate_key', 'prepared_key'))

    @staticmethod
    def _same_target(first, second):
        return (bool(first['pdb_id'] and first['pdb_id'] == second['pdb_id'])
                or bool({tuple(key) for key in first['target_keys']} & {tuple(key) for key in second['target_keys']}))

    def _populate_sources(self):
        selected = self._focused_source()
        with QtCore.QSignalBlocker(self.receptors):
            self.receptors.setRowCount(0)
            for row, study in enumerate(self._sources.values()):
                key = study['id']
                self.receptors.insertRow(row)
                item = QtWidgets.QTableWidgetItem()
                item.setData(QtCore.Qt.ItemDataRole.UserRole, key)
                item.setCheckState(QtCore.Qt.CheckState.Checked if key in self._checked else QtCore.Qt.CheckState.Unchecked)
                self.receptors.setItem(row, 0, item)
                name = QtWidgets.QTableWidgetItem(study['name'])
                name.setToolTip(study['name'])
                self.receptors.setItem(row, 1, name)
                self.receptors.setItem(row, 2, QtWidgets.QTableWidgetItem(study['pdb_id'] or study['target']))
                choice = QtWidgets.QComboBox()
                choice.addItem('Choose protocol…', None)
                for candidate in (study, *(other for other in self._sources.values() if other['id'] != key
                                           and self._same_coordinates(study, other))):
                    if candidate['protocol_sha256']:
                        label = f"Use {candidate['engine']} · {candidate['date']}"
                        if candidate['regions']:
                            label += ' · ' + ', '.join(candidate['regions'][:3])
                        if candidate['id'] != key:
                            label += f" · {candidate['name']}"
                        choice.addItem(label, candidate['id'])
                        choice.setItemData(choice.count() - 1, self._protocol_text(candidate), QtCore.Qt.ItemDataRole.ToolTipRole)
                previous = self._choices.get(key)
                if previous and previous.startswith('draft:'):
                    draft = self._sources.get(previous[6:])
                    if draft:
                        choice.addItem('Use newly approved protocol' if draft['protocol_sha256'] else 'Continue new protocol setup', previous)
                chosen = self._chosen_source(key)
                if chosen and self._choice_hashes.get(key) not in (None, chosen['protocol_sha256']):
                    self._choices.pop(key, None)
                    self._choice_hashes.pop(key, None)
                    previous = None
                elif chosen and chosen['protocol_sha256']:
                    self._choice_hashes[key] = chosen['protocol_sha256']
                if not study['protocol_sha256']:
                    choice.addItem('Continue this study’s setup', key)
                if study['coordinate_basis']:
                    choice.addItem('Set up a new protocol', 'new')
                choice.setCurrentIndex(max(0, choice.findData(previous)))
                choice.currentIndexChanged.connect(
                    lambda _index, combo=choice, receptor_id=key, receptor_row=row:
                    self._choose_protocol(receptor_id, combo.currentData(), receptor_row)
                )
                self.receptors.setCellWidget(row, 3, choice)
                if selected == key:
                    self.receptors.setCurrentCell(row, 1)
        self._filter_sources()

    def _focused_source(self):
        item = self.receptors.item(self.receptors.currentRow(), 0)
        return item.data(QtCore.Qt.ItemDataRole.UserRole) if item else None

    def _filter_sources(self, *_args):
        terms = self.receptor_filter.text().casefold().split()
        related = self._sources.get(self._related_to)
        visible = []
        for row, study in enumerate(self._sources.values()):
            text = ' '.join((study['name'], study['pdb_id'], study['target'], *study['proteins'], *study['chains'])).casefold()
            show = all(term in text for term in terms) and (related is None or self._same_target(related, study)
                                                           or self._same_coordinates(related, study) or related is study)
            self.receptors.setRowHidden(row, not show)
            if show:
                visible.append(row)
        if self.receptors.currentRow() not in visible:
            self.receptors.setCurrentCell(visible[0] if visible else -1, 1)
        header = self.receptors.horizontalHeader().sizeHint().height()
        row_height = self.receptors.verticalHeader().defaultSectionSize()
        self.receptors.setFixedHeight(header + row_height * min(6, max(3, len(visible))) + 5)
        self._show_receptor_details()

    def _show_related_saved(self, active):
        self._related_to = self._focused_source() if active else None
        self._filter_sources()

    @staticmethod
    def _protocol_text(study):
        authority = 'Control-validated' if study['protocol_type'] == 'control-validated' else 'Exploratory'
        regions = ', '.join(study['regions']) or 'Locked regions'
        return f"{authority} · {study['engine']} · {study['date']} · {regions}"

    def _chosen_source(self, key):
        choice = self._choices.get(key) or ''
        chosen = self._sources.get(choice.removeprefix('draft:'))
        base = self._sources.get(key)
        if chosen and base and (choice.startswith('draft:') or choice == key or self._same_coordinates(base, chosen)):
            return chosen
        return None

    def _show_receptor_details(self, *_args):
        key = self._focused_source()
        study = self._sources.get(key)
        self.public_row.setVisible(bool(key and key == self._public_source_id and self.public_results.count() > 1))
        if not study:
            self.receptor_details.setPlainText('Select a receptor row to see its structure and protocol details.')
        else:
            model = f" · Model {study['model']}" if study['model'] else ''
            chains = ', '.join(study['chains']) or 'not recorded'
            text = [f"{study['pdb_id'] or study['target']} · {', '.join(study['proteins']) or study['structure_title'] or study['name']}",
                    f"Chains: {chains}{model} · {study['coordinate_basis'] or 'View saved protocol only'}"]
            chosen = self._chosen_source(key)
            details = chosen or study
            choice = self._choices.get(key) or ''
            if details['protocol_sha256']:
                label = 'Saved protocol · ' if choice == 'new' or chosen is None else ''
                text.append(label + self._protocol_text(details))
            if choice == 'new' or (chosen and not chosen['protocol_sha256']):
                text.append('New protocol needs review and approval.')
            if details['changes'] or details['warning']:
                text.extend(details['changes'] or [details['warning']])
            if self._choices.get(key) == 'new' and study['coordinate_basis'] == 'Prepared coordinates':
                text.append('The original deposition is unavailable. New setup starts from the saved prepared coordinates.')
            self.receptor_details.setPlainText('\n'.join(text))
        self._update_setup()

    def _check_receptor(self, item):
        if item.column() != 0:
            return
        key = item.data(QtCore.Qt.ItemDataRole.UserRole)
        if item.checkState() == QtCore.Qt.CheckState.Checked:
            self._checked.add(key)
        else:
            self._checked.discard(key)
        self._invalidate()

    def _choose_protocol(self, key, choice, row):
        self._choice_hashes.pop(key, None)
        if choice:
            self._choices[key] = choice
            chosen = self._chosen_source(key)
            if chosen and chosen['protocol_sha256']:
                self._choice_hashes[key] = chosen['protocol_sha256']
        else:
            self._choices.pop(key, None)
        self.receptors.setCurrentCell(row, 1)
        self._invalidate()
        self._show_receptor_details()

    def _open_receptor_setup(self):
        key = self._focused_source()
        choice = self._choices.get(key, '')
        if choice == 'new':
            self._create_receptor({'source_study_id': key}, key)
        elif choice == key or choice.startswith('draft:'):
            self._save_draft()
            self.setupRequested.emit(choice.removeprefix('draft:'))

    def _search_public(self):
        key = self._focused_source()
        consent = QtWidgets.QMessageBox.question(self, 'Search public PDB',
            'Send the longest protein chain sequence from this receptor to RCSB PDB to find related entries? '
            'This sends the sequence only. Review each result before using it for a new protocol.',
            QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.Cancel)
        if consent != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        self.public_row.hide()
        self.notice.setText('Searching public PDB for high sequence-identity structures…')

        def loaded(result, error):
            if error:
                return
            own = self._sources[key]['pdb_id'].upper()
            entries = [entry for entry in result['entries'] if entry != own]
            self._public_source_id = key
            self.public_results.clear()
            self.public_results.addItem('Choose a related PDB entry…', None)
            for entry in entries:
                self.public_results.addItem(entry, entry)
            self.public_row.setVisible(bool(entries) and self._focused_source() == key)
            self.notice.setText(f'{len(entries)} related PDB entries. Review the deposited model and sites in setup.'
                                if entries else 'No other high sequence-identity entries were returned.')

        self._run(lambda: self._request('batch_screening_search_receptors', {'study_id': key}), loaded)

    def _add_public_structure(self):
        entry = self.public_results.currentData()
        if entry:
            self._create_receptor({'pdb_id': entry})

    def _view_public_entry(self):
        entry = self.public_results.currentData()
        if entry:
            QtGui.QDesktopServices.openUrl(QtCore.QUrl(f'https://www.rcsb.org/structure/{entry}'))

    def _create_receptor(self, fields, source_key=None):
        def created(result, error):
            if error:
                return
            study_id = result['study_id']
            key = source_key or study_id
            self._checked.add(key)
            self._choices[key] = 'draft:' + study_id if source_key else study_id
            self._choice_hashes.pop(key, None)
            self._save_draft()
            self.setupRequested.emit(study_id)

        self._run(lambda: self._request('batch_screening_create_receptor', fields), created)

    def _choose_folder(self, field, title):
        path = QtWidgets.QFileDialog.getExistingDirectory(self, title, field.text())
        if path:
            field.setText(path)

    def _choose_ligands(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Choose a ligand library", self.ligand_path.text(),
                                                       "Ligand files (*.sdf *.mol *.csv *.tsv *.xlsx)")
        if path:
            self.ligand_path.setText(path)
            self._read_library()

    def _change_library(self):
        self._restore_library = None
        self.library.clear()
        self.library.summary.setText("Read the library and select compounds for every checked receptor.")

    def _read_library(self, column_mapping=None, sheet=None):
        source = self.ligand_path.text().strip()
        if not source or self._task is not None:
            return
        self.library.loading = True
        self.library.read_button.setEnabled(False)
        self.library.summary.setText("Reading ligand records…")
        self._invalidate()

        def loaded(library, error):
            self.library.loading = False
            self.library.read_button.setEnabled(True)
            if source != self.ligand_path.text().strip():
                return
            if error:
                self.library.read_error = error
                self.library.summary.setText("Correct the ligand input and read it again.")
                return
            self.library.read_error = None
            self.library.set_library(library, restore_selection=self._restore_library)
            self._restore_library = None
            self.library.both_button.hide()

        self._run(lambda: self.host.inspect_ligand_library(source, column_mapping, sheet), loaded)

    def _preview_ligand(self, record_id):
        library = self.library.library
        if not library:
            return
        source = self.ligand_path.text().strip()
        self._run(lambda: self.host.ligand_record_preview(
            source, library["fingerprint"], record_id, library.get("column_mapping")),
            lambda preview, error: self.library.set_preview(preview)
            if not error and self.library.current_record_id() == record_id else None)

    def _studies(self):
        return [key for key in self._sources if key in self._checked]

    def _protocols(self):
        choices = {}
        for key in self._studies():
            study = self._chosen_source(key)
            if study and study['protocol_sha256']:
                choices[study['id']] = study['protocol_sha256']
        return choices

    def _save_draft(self):
        if self._settings:
            self._settings.setValue(self._draft_key, json.dumps({
                'checked': sorted(self._checked), 'choices': self._choices,
                'protocol_hashes': self._choice_hashes,
                'ligand_source': self.ligand_path.text(), 'output': self.output.text(),
                'library': self.library.selection() or self._restore_library,
            }))

    def _invalidate(self, *_args):
        self._plan = None
        self.plan_text.hide()
        self.exploratory.setChecked(False)
        self.exploratory.hide()
        self._save_draft()
        self._update_setup()

    def _update_setup(self, *_args):
        selection = self.library.selection() or {}
        idle = self._task is None
        key = self._focused_source()
        source = self._sources.get(key)
        choice = self._choices.get(key) or ''
        chosen = self._chosen_source(key)
        self.open_setup.setEnabled(idle and bool(choice == 'new' or (chosen and not chosen['protocol_sha256'])))
        self.related_saved.setEnabled(bool(source or self._related_to))
        self.related_public.setEnabled(idle and bool(source and source['coordinate_basis']))
        self.add_public.setEnabled(idle and bool(self.public_results.currentData()))
        self.view_public.setEnabled(bool(self.public_results.currentData()))
        count = len(self._studies())
        ready = len(self._protocols())
        status = f'{count} selected · {ready} approved' if count else 'Select receptors and choose a protocol for each.'
        selected = [self._chosen_source(key) for key in self._studies()]
        if ready < sum(bool(study and study['protocol_sha256']) for study in selected):
            status = 'The same study was chosen twice. Select distinct protocols.'
        self.receptor_status.setText(status)
        self.preview.setEnabled(idle and bool(count and ready == count and selection.get("record_ids")
                                              and self.output.text().strip() and not self.library.loading
                                              and not self.library.read_error))
        self.enqueue.setEnabled(idle and self._plan is not None
                                and (self.exploratory.isHidden() or self.exploratory.isChecked()))

    def _preview_batch(self):
        choices = self._protocols()
        payload = {"study_ids": list(choices), "protocol_choices": choices,
                   "ligand_source": self.ligand_path.text().strip(),
                   "ligand_selection": self.library.selection(), "output_directory": self.output.text().strip()}
        self.setup_page.setEnabled(False)
        self._invalidate()

        def loaded(result, error):
            self.setup_page.setEnabled(True)
            if error:
                return
            plan = result["plan"]
            self._plan = payload, plan["review_sha256"]
            receptor_rows = []
            for receptor in plan["receptors"].values():
                ranking = "GNINA" if receptor["pose_ranking"] == "gnina" else "engine score"
                repeats = len(receptor["seeds"])
                receptor_rows.append(
                    f"{receptor['name']} · {receptor['engine']} · {ranking} · {receptor['protocol_type']}\n"
                    f"{receptor['regions']} regions · {receptor['starts']} starting shapes per state · "
                    f"{repeats} docking {'repeat' if repeats == 1 else 'repeats'}"
                )
            self.plan_text.setPlainText(
                f"{plan['job_count']} jobs · {len(plan['compounds'])} compounds × {len(receptor_rows)} receptor protocols"
                "\nEach job uses its approved protocol and runs in its own output folder.\n\n" + "\n".join(receptor_rows))
            self.plan_text.show()
            self.exploratory.setVisible(any(item["exploratory"] for item in plan["receptors"].values()))
            self.notice.clear()

        self._run(lambda: self._request("batch_screening_plan", payload), loaded)

    def _enqueue_batch(self):
        payload, reviewed = self._plan
        self.setup_page.setEnabled(False)

        def added(result, error):
            self.setup_page.setEnabled(True)
            self._invalidate()
            if error:
                return
            self._checked.clear()
            self._choices.clear()
            self._choice_hashes.clear()
            self._populate_sources()
            self._save_draft()
            self.notice.setText(f"Queued {result['batch']['job_count']} jobs.")
            self.tabs.setCurrentWidget(self.queue_page)
            self._poll()

        request = {**payload, "review_sha256": reviewed, "exploratory_use_approved": self.exploratory.isChecked()}
        self._run(lambda: self._request("batch_screening_enqueue", request), added)

    def _poll(self):
        if self.tabs.currentWidget() == self.queue_page:
            self._run(lambda: self._request("batch_screening_status"),
                      lambda result, error: self._render(result["queue"]) if not error else None)

    def _render(self, queue):
        self._paused = queue["paused"]
        self._parallel_cpu = queue.get("parallel_cpu", False)
        with QtCore.QSignalBlocker(self.parallel_cpu):
            self.parallel_cpu.setChecked(self._parallel_cpu)
        rows = queue["rows"]
        if queue.get("error"):
            self.notice.setText(f"The queue paused: {queue['error']}")
        labels = {"cancelled": "Stopped", "stopping": "Stopping…"}
        counts = Counter(row["status"] for row in rows)
        self.tabs.setTabText(1, f"Queue ({counts['queued']})" if counts["queued"] else "Queue")
        self.summary.setText(("Queue paused. " if self._paused else "") +
                             (" · ".join(f"{count} {labels.get(status, status).lower()}" for status, count in counts.items())
                              if counts else "No batch jobs yet."))
        if rows == self._rows:
            return
        selection = self._selected_job()
        wanted = selection["id"] if selection else None
        self._rows = rows
        with QtCore.QSignalBlocker(self.jobs):
            self.jobs.setSortingEnabled(False)
            self.jobs.setRowCount(len(rows))
            self.jobs.clearSelection()
            for index, row in enumerate(rows):
                item = QtWidgets.QTableWidgetItem(row["receptor"])
                item.setData(QtCore.Qt.ItemDataRole.UserRole, row)
                self.jobs.setItem(index, 0, item)
                for column, text in enumerate((row["compound"], row["engine"],
                                               labels.get(row["status"], row["status"].capitalize())), 1):
                    self.jobs.setItem(index, column, QtWidgets.QTableWidgetItem(text))
                attempt = row.get("attempt", 1)
                self.jobs.setItem(index, 4, numeric_cell(attempt, str(attempt)))
                completed, total = row.get("completed"), row.get("total")
                message = row.get("message") or ""
                if row["status"] == "completed":
                    progress = "100%"
                elif total and completed is not None:
                    progress = f"{completed}/{total}"
                else:
                    progress = message or "—"
                item = numeric_cell(row.get("progress"), progress)
                item.setToolTip(message or row.get("error") or "")
                self.jobs.setItem(index, 5, item)
                if row["id"] == wanted:
                    self.jobs.selectRow(index)
            self.jobs.setSortingEnabled(True)

    def _selected_job(self):
        rows = self.jobs.selectionModel().selectedRows()
        if rows:
            return self.jobs.item(rows[0].row(), 0).data(QtCore.Qt.ItemDataRole.UserRole)
        return None

    def _update_actions(self):
        row = self._selected_job()
        idle = self._task is None
        self.stop.setEnabled(idle and bool(row and row["status"] in {"queued", "starting", "running"}))
        self.retry.setEnabled(idle and bool(row and row.get("can_retry")))
        self.show_output.setEnabled(bool(row and Path(row["output"]).is_dir()))
        self.show_results.setEnabled(bool(row and row["status"] == "completed"))
        self.parallel_cpu.setEnabled(idle)
        pause_text = "Pause after running jobs" if self._parallel_cpu else "Pause after current job"
        self.pause.setText("Resume queue" if self._paused else pause_text)
        self.pause.setEnabled(idle and any(row["status"] == "queued" for row in self._rows))
        self.details.setText((row.get("error") or row.get("message") or row["output"]) if row else "")

    def _stop_job(self):
        row = self._selected_job()
        if row is not None:
            self._run(lambda: self._request("batch_screening_stop", {"job_id": row["id"]}),
                      lambda result, error: self._render(result["queue"]) if not error else None)

    def _retry_job(self):
        row = self._selected_job()
        if not row or not row.get("can_retry"):
            return

        def queued(result, error):
            if not error:
                self._render(result["queue"])
                self.notice.setText(f"Queued attempt {result['attempt']} for {row['compound']}.")

        self._run(lambda: self._request("batch_screening_retry", {"job_id": row["id"]}), queued)

    def _toggle_pause(self):
        paused = not self._paused
        self._run(lambda: self._request("batch_screening_pause", {"paused": paused}),
                  lambda result, error: self._render(result["queue"]) if not error else None)

    def _set_parallel_cpu(self, enabled):
        def updated(result, error):
            if error:
                with QtCore.QSignalBlocker(self.parallel_cpu):
                    self.parallel_cpu.setChecked(self._parallel_cpu)
            else:
                self._render(result["queue"])

        self._run(lambda: self._request("batch_screening_parallelism", {"parallel_cpu": enabled}), updated)

    def _open_output(self):
        row = self._selected_job()
        if row is not None:
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(row["output"]))

    def _open_results(self, *_args):
        row = self._selected_job()
        if row and row["status"] == "completed":
            self.resultsRequested.emit(row["study_id"], row["output"])
