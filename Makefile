PREFIX ?= /usr/local
BINDIR ?= $(PREFIX)/bin
LIBEXECDIR ?= $(PREFIX)/libexec/docking-universal

.PHONY: test-gui test test-integration test-release setup install install-conda install-launcher uninstall

test:
	PYTHONPATH="$(CURDIR)/libexec" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_pocket_sites.py tests/test_pdb_lookup_status.py tests/test_backend_provenance.py
	PYTHONPATH="$(CURDIR)/libexec" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_darwin_processes.py
	PYTHONPATH="$(CURDIR)/libexec" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_reproducibility.py
	PYTHONPATH="$(CURDIR)/libexec" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_screening_consensus.py tests/test_pose_recovery.py tests/test_reference_dock.py tests/test_template_guidance.py
	PYTHONPATH="$(CURDIR)/libexec" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_site_first_workflow.py tests/test_receptor_model_review.py tests/test_alternate_comparison.py tests/test_failed_preparation_recovery.py tests/test_preparation_issue_projection.py tests/test_adfr_output_validation.py tests/test_sidechain_candidate.py tests/test_reviewed_connectivity.py tests/test_site_reference_review.py tests/test_reclustering.py tests/test_reviewed_exclusions.py tests/test_receptor_model_history.py
	PYTHONPATH="$(CURDIR)/libexec" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_figure_theme.py tests/test_report_synchronization.py tests/test_report_paired_interactions.py tests/test_report_snapshot_framing.py tests/test_report_pagination.py tests/test_system_validation.py tests/test_contract_worker.py tests/test_protein_coverage.py
	PYTHONPATH="$(CURDIR)/libexec" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_meeko_export.py
	PYTHONPATH="$(CURDIR)/libexec" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_native_control.py
	PYTHONPATH="$(CURDIR)/libexec" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_windows_qvinaw.py
	PYTHONPATH="$(CURDIR)/libexec" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_windows_viewer_runtime.py
	PYTHONPATH="$(CURDIR)/libexec" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_native_validation.py
	PYTHONPATH="$(CURDIR)/libexec" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_windows_desktop.py
	PYTHONPATH="$(CURDIR)/libexec" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_vina_cli.py
	PYTHONPATH="$(CURDIR)/libexec" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_windows_scientific_install.py
	PYTHONPATH="$(CURDIR)/libexec" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_native_bootstrap_manager.py
	PYTHONPATH="$(CURDIR)/libexec" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_native_interaction_command.py
	PYTHONPATH="$(CURDIR)/libexec" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_native_ligand_command.py tests/test_ligand_parent.py
	PYTHONPATH="$(CURDIR)/libexec" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_sdf_io.py
	PYTHONPATH="$(CURDIR)/libexec" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_tool_commands.py tests/test_native_preparation.py
	PYTHONPATH="$(CURDIR)/libexec" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_p2rank_runtime.py
	PYTHONPATH="$(CURDIR)/libexec" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_receptor_filter_native.py
	PYTHONPATH="$(CURDIR)/libexec" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_windows_activation.py
	PYTHONPATH="$(CURDIR)/libexec" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_native_scientific.py
	PYTHONPATH="$(CURDIR)/libexec" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_windows_job.py
	PYTHONPATH="$(CURDIR)/libexec" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_native_entrypoint.py tests/test_runtime_layout.py
	PYTHONPATH="$(CURDIR)/libexec" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_browser_runtime.py
	PYTHONPATH="$(CURDIR)/libexec" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_qt_cocoa_runtime.py
	PYTHONPATH="$(CURDIR)/libexec" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_file_lock.py
	PYTHONPATH="$(CURDIR)/libexec" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_runtime_setup.py tests/test_ad4_gpu.py
	./tests/test_install.sh
	./tests/test_bootstrap_install.sh
	./tests/test_cli.sh
	./tests/test_failure_semantics.sh
	./tests/test_receptor_input_validation.sh
	./tests/test_prepare_support.sh
	./tests/test_receptor_input_filter.sh
	./tests/test_receptor_failure_diagnosis.sh
	./tests/test_fpocket_selection.sh
	./tests/test_ligand_pocket_merge.sh
	./tests/test_fpocket_candidate_classification.sh
	./tests/test_fpocket_ranked_selection.sh
	./tests/test_docking_box_artifacts.sh
	./tests/test_adjacent_pocket_extension.sh
	./tests/test_pymol_review_scene.sh
	./tests/test_receptor_command_builders.sh
	./tests/test_receptor_structural_audits.sh
	./tests/test_receptor_attempt_runner.sh
	./tests/test_ligand_detection_helpers.sh
	./tests/test_fpocket_runner.sh
	./tests/test_receptor_preparation_routes.sh
	PYTHONPATH="$(CURDIR)/libexec$${PYTHONPATH:+:$$PYTHONPATH}" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_run_selection.py tests/test_guided_options.py tests/test_report_cavity.py tests/test_pdbfixer_preclean.py tests/test_ccd_audit.py tests/test_protonation_audit.py tests/test_protocol_types.py tests/test_protocol_region.py tests/test_protocol_finalization.py tests/test_protocol_finalization_integration.py tests/test_graphical_chooser.py tests/test_depict2d.py tests/test_molecule_inspection.py tests/test_retained_report_artifacts.py tests/test_process_runner.py tests/test_process_adapter.py tests/test_job_service.py tests/test_runtime_inventory.py tests/test_pymol_spike.py tests/test_pymol_adapter.py tests/test_viewer_contracts.py tests/test_state_transactions.py tests/test_application_host.py tests/test_host_client.py tests/test_application_host_controller.py tests/test_desktop_workspace.py tests/test_study_viewer.py tests/test_preparation_service.py tests/test_geostd_components.py tests/test_meeko_template_bridge.py tests/test_protocol_workflow.py tests/test_screening_service.py tests/test_screening_workflow.py tests/test_reuse_equivalence.py tests/test_dock_runner.py tests/test_pocket_evidence.py tests/test_pocket_review_service.py tests/test_structural_evidence.py tests/test_conformational_evidence.py tests/test_pocket_engines.py tests/test_p2rank_adapter.py tests/test_multisite_protocol.py tests/test_multisite_report_figures.py tests/test_application_contracts.py

	PYTHONPATH="$(CURDIR)/libexec$${PYTHONPATH:+:$$PYTHONPATH}" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_evidence_interactions.py
	PYTHONPATH="$(CURDIR)/libexec$${PYTHONPATH:+:$$PYTHONPATH}" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_cohort_software_repairs.py
	PYTHONPATH="$(CURDIR)/libexec$${PYTHONPATH:+:$$PYTHONPATH}" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_control_site_review.py tests/test_reduce2_native_output.py
	PYTHONPATH="$(CURDIR)/libexec$${PYTHONPATH:+:$$PYTHONPATH}" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_control_pose_landscape.py
	PYTHONPATH="$(CURDIR)/libexec$${PYTHONPATH:+:$$PYTHONPATH}" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_mmff_variants.py
	PYTHONPATH="$(CURDIR)/libexec$${PYTHONPATH:+:$$PYTHONPATH}" $${DOCKING_UNIVERSAL_PYTHON:-python} -m unittest tests/test_vina_batch.py tests/test_vina_execution_benchmark.py tests/test_vina_concurrency_benchmark.py

# Requires a real Qt binding: the scientific environment may skip GUI tests.
test-gui:
	PYTHONPATH="$(CURDIR)/libexec" QT_QPA_PLATFORM=offscreen $${DOCKING_UNIVERSAL_GUI_PYTHON:-python} validation/gui_regression.py

test-integration:
	./bin/docking-universal validate integration

test-release:
	./bin/docking-universal validate release

setup:
	./install.sh

install:
	install -d "$(DESTDIR)$(BINDIR)"
	install -d "$(DESTDIR)$(LIBEXECDIR)"
	install -d "$(DESTDIR)$(LIBEXECDIR)/docking_universal"
	install -d "$(DESTDIR)$(LIBEXECDIR)/docking_universal/services"
	install -d "$(DESTDIR)$(LIBEXECDIR)/docking_universal/gui"
	install -d "$(DESTDIR)$(LIBEXECDIR)/docking_universal/viewer"
	install -d "$(DESTDIR)$(LIBEXECDIR)/docking-universal-prepare.d"
	install -d "$(DESTDIR)$(LIBEXECDIR)/validation-assets/test_inputs"
	install -d "$(DESTDIR)$(LIBEXECDIR)/validation-assets/validation_components"
	install -d "$(DESTDIR)$(LIBEXECDIR)/validation-assets/tutorials/01_bound_ligand/inputs"
	install -d "$(DESTDIR)$(LIBEXECDIR)/validation-assets/tutorials/02_ligand_free_cavity/inputs"
	install -m 0755 bin/docking-universal "$(DESTDIR)$(BINDIR)/docking-universal"
	install -m 0755 $(filter-out libexec/docking-universal-prepare.d,$(wildcard libexec/docking-universal-*)) "$(DESTDIR)$(LIBEXECDIR)/"
	install -m 0644 libexec/docking-universal-prepare.d/*.sh "$(DESTDIR)$(LIBEXECDIR)/docking-universal-prepare.d/"
	install -m 0644 libexec/docking_universal_bundle.py "$(DESTDIR)$(LIBEXECDIR)/"
	install -m 0644 libexec/docking_universal_box_candidates.py "$(DESTDIR)$(LIBEXECDIR)/"
	install -m 0644 libexec/docking_universal_dock.py "$(DESTDIR)$(LIBEXECDIR)/"
	install -m 0644 libexec/docking_universal_ligands.py "$(DESTDIR)$(LIBEXECDIR)/"
	install -m 0644 libexec/docking_universal_pocket_review.py "$(DESTDIR)$(LIBEXECDIR)/"
	install -m 0644 libexec/docking_universal_pocket_evidence.py "$(DESTDIR)$(LIBEXECDIR)/"
	install -m 0644 libexec/docking_universal_process.py "$(DESTDIR)$(LIBEXECDIR)/"
	install -m 0644 libexec/docking_universal_region.py "$(DESTDIR)$(LIBEXECDIR)/"
	install -m 0644 libexec/docking_universal_reuse.py "$(DESTDIR)$(LIBEXECDIR)/"
	install -m 0644 libexec/docking_universal/*.py "$(DESTDIR)$(LIBEXECDIR)/docking_universal/"
	install -m 0644 libexec/docking_universal/services/*.py "$(DESTDIR)$(LIBEXECDIR)/docking_universal/services/"
	cp -R libexec/docking_universal/data "$(DESTDIR)$(LIBEXECDIR)/docking_universal/"
	install -m 0644 libexec/docking_universal/gui/*.py "$(DESTDIR)$(LIBEXECDIR)/docking_universal/gui/"
	cp -R libexec/docking_universal/gui/assets "$(DESTDIR)$(LIBEXECDIR)/docking_universal/gui/"
	@sh native/install-mac-assistant.sh "$(DESTDIR)$(LIBEXECDIR)"
	install -m 0644 libexec/docking_universal/viewer/*.py "$(DESTDIR)$(LIBEXECDIR)/docking_universal/viewer/"
	install -d "$(DESTDIR)$(LIBEXECDIR)/docking_universal/poseedit_renderer/assets"
	install -m 0644 libexec/docking_universal/poseedit_renderer/*.py libexec/docking_universal/poseedit_renderer/*.md "$(DESTDIR)$(LIBEXECDIR)/docking_universal/poseedit_renderer/"
	install -m 0644 libexec/docking_universal/poseedit_renderer/*.mjs libexec/docking_universal/poseedit_renderer/*.cjs "$(DESTDIR)$(LIBEXECDIR)/docking_universal/poseedit_renderer/"
	install -m 0644 libexec/docking_universal/poseedit_renderer/package.json libexec/docking_universal/poseedit_renderer/package-lock.json "$(DESTDIR)$(LIBEXECDIR)/docking_universal/poseedit_renderer/"
	install -m 0644 libexec/docking_universal/poseedit_renderer/assets/* "$(DESTDIR)$(LIBEXECDIR)/docking_universal/poseedit_renderer/assets/"
	install -m 0644 VERSION "$(DESTDIR)$(LIBEXECDIR)/VERSION"
	install -m 0644 examples/test_inputs/two_compounds.sdf "$(DESTDIR)$(LIBEXECDIR)/validation-assets/test_inputs/"
	install -m 0644 examples/validation_components/* "$(DESTDIR)$(LIBEXECDIR)/validation-assets/validation_components/"
	install -m 0644 examples/tutorials/01_bound_ligand/inputs/1HVR.pdb examples/tutorials/01_bound_ligand/inputs/rilpivirine_pubchem.sdf "$(DESTDIR)$(LIBEXECDIR)/validation-assets/tutorials/01_bound_ligand/inputs/"
	install -m 0644 examples/tutorials/02_ligand_free_cavity/inputs/2R8N.pdb examples/tutorials/02_ligand_free_cavity/inputs/indinavir_pubchem_5362440.sdf "$(DESTDIR)$(LIBEXECDIR)/validation-assets/tutorials/02_ligand_free_cavity/inputs/"

install-conda:
	@test -n "$(CONDA_PREFIX)" || { echo "Error: activate a Conda environment first." >&2; exit 1; }
	$(MAKE) install PREFIX="$(CONDA_PREFIX)"
	$(MAKE) install-launcher

install-launcher:
	@conda_executable="$${CONDA_EXE:-}"; \
	if [ -z "$$conda_executable" ]; then \
		conda_executable=$$(command -v conda 2>/dev/null || true); \
	fi; \
	case "$$conda_executable" in \
		*/*) ;; \
		*) echo "Error: the Conda executable path could not be determined." >&2; exit 1 ;; \
	esac; \
	launcher_path=$$(dirname -- "$$conda_executable")/docking-universal; \
	install -m 0755 bin/docking-universal-launcher "$$launcher_path"; \
	printf 'Installed environment-routing launcher: %s\n' "$$launcher_path"

uninstall:
	rm -f "$(DESTDIR)$(BINDIR)/docking-universal"
	rm -rf "$(DESTDIR)$(LIBEXECDIR)"
