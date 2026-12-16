"""Window-independent controller for resumable scientific workflows."""

from __future__ import annotations

import copy
from pathlib import Path
from uuid import uuid4

from .automation import AutomationPolicy
from .decisions import ApprovalRecord, DecisionOption, DecisionRequired, DecisionStatus
from .events import EventType, ScientificDetail, WorkflowEvent
from .models import ArtifactRecord, CompletionStatus, Job, JobStatus, PocketCandidate, ScientificAuthority, record_to_dict, utc_now
from .state import JsonStudyStore, StudyState
from .workflow import record_stage_completion


class ActiveStageError(RuntimeError):
    pass


class ExplicitApprovalRequired(RuntimeError):
    pass


def setup_restart_blocker(state: StudyState, *, require_setup: bool = True) -> str | None:
    setup = state.workflow_data.get('study_setup') or {}
    if state.workflow_data.get('removed_from_library_at'):
        return 'This study has already been removed from the library.'
    if (setup.get('pathway') == 'reuse'
            or any(a.kind in {'protocol_bundle', 'control_protocol_bundle', 'imported_protocol_bundle'}
                   for a in state.artifacts)
            or any(job.stage in {'screening', 'pose_interaction'} for job in state.jobs)):
        return 'This study already has a saved protocol or screening results.'
    if require_setup and not setup:
        return 'This study has no retained setup to restart.'
    if any(job.status in {JobStatus.QUEUED, JobStatus.RUNNING} for job in state.jobs):
        return 'Finish or cancel the current calculation first.'
    return None


class StudyController:
    """Own state transitions; CLI and GUI clients only present them."""

    def __init__(self, store: JsonStudyStore):
        self.store = store

    def create_study(
        self,
        study_id: str,
        name: str,
        workflow: str = "site_guided_protocol",
        *,
        request_id: str | None = None,
    ) -> StudyState:
        workflow_data = {"creation_request_id": request_id} if request_id else {}
        return self.store.create(StudyState(
            study_id=study_id, name=name, workflow=workflow, workflow_data=workflow_data,
        ))

    def get_study(self, study_id: str) -> StudyState:
        return self.store.load(study_id)

    def restart_study_setup(self, study_id: str, *, expected_revision: int, request_id: str | None = None) -> StudyState:
        """Open editable setup for another attempt under the same study ID."""
        state = self.get_study(study_id)
        if request_id and state.workflow_data.get('setup_restart_request_id') == request_id:
            return state

        def restart(latest):
            reason = setup_restart_blocker(latest)
            if reason:
                raise ValueError(reason)
            setup = latest.workflow_data['study_setup']
            source = next((a for a in latest.artifacts if a.kind == 'source_receptor_structure'
                           and Path(a.path).is_file() and a.sha256 == setup.get('input_structure_sha256')), None)
            input_path = source.path if source else setup.get('input_structure') or setup.get('input_pdb') or ''
            if not Path(input_path).is_file():
                raise ValueError('The original structure file is missing. Restore it before restarting setup.')
            identity = {
                'resname': setup.get('ligand_resname') or '',
                'chain_id': setup.get('ligand_chain_id') or '',
                'residue_number': setup.get('ligand_residue_number') or '',
                'insertion_code': setup.get('ligand_insertion_code') or '',
                'altloc': setup.get('ligand_altloc') or '',
            }
            draft = {
                'input_pdb': input_path,
                'site_mode': setup.get('site_mode', 'pockets'),
                'pathway': setup.get('pathway', 'exploratory'),
                'control_engine': setup.get('engine', 'vina'),
                'control_tier': setup.get('control_tier', 'quick'),
                'ligand_identity': identity,
                'reference_source_sha256': (setup.get('input_structure_sha256') or '')
                if all(identity[key] for key in ('resname', 'chain_id', 'residue_number')) else '',
                'pocket_engine_choice': setup.get('pocket_engine', 'auto'),
                'predict_with_ligand': setup.get('predict_pockets_with_ligand', False),
                'pdb_pocket_evidence': setup.get('pdb_pocket_evidence', 'off'),
                'maximum_ca_rmsd_angstrom': setup.get('maximum_ca_rmsd_angstrom', 2.5),
            }
            history = [*latest.workflow_data.get('previous_setup_revisions', []), latest.revision]
            creation_request_id = latest.workflow_data.get('creation_request_id')
            latest.workflow_data = {
                'creation_request_id': creation_request_id,
                'setup_restart_request_id': request_id,
                'previous_setup_revisions': history,
                'restart_setup_draft': draft,
            }
            latest.completion_status = CompletionStatus.DRAFT
            latest.scientific_authority = ScientificAuthority.NOT_ESTABLISHED
            latest.current_stage = None
            latest.selected_pocket_ids.clear()
            latest.decisions.clear()
            latest.approvals.clear()
            latest.jobs.clear()
            latest.artifacts.clear()
            latest.events.clear()

        try:
            state, _ = self.store.update(study_id, restart, expected_revision=expected_revision,
                                         archive_previous_setup=True)
        except OSError as exc:
            raise RuntimeError(f'Could not retain the previous setup attempt: {exc}') from exc
        return state

    def remove_study_from_library(self, study_id: str, *, override_stale_job: bool = False) -> StudyState:
        """Remove an idle or paused study without deleting its outputs."""
        state = self.get_study(study_id)
        if state.active_job and not override_stale_job:
            raise ActiveStageError(
                f"Study {study_id} has an unfinished stage recorded; confirm removal to override this record"
            )
        return self.store.remove_from_library(study_id)

    def discard_unsaved_study(self, study_id: str, *, expected_revision: int) -> StudyState:
        def discard(state):
            reason = setup_restart_blocker(state, require_setup=False)
            if reason:
                raise ValueError(reason)
            state.workflow_data.update({
                'removed_from_library_at': utc_now(),
                'removed_from_library_policy': 'external_scientific_outputs_preserved',
            })

        state, _ = self.store.update(study_id, discard, expected_revision=expected_revision)
        return state

    def event_view(self, study_id: str, detail: ScientificDetail) -> list[dict]:
        return [event.presented(detail) for event in self.get_study(study_id).events]

    def start_simulated_pocket_review(
        self,
        study_id: str,
        candidates: list[PocketCandidate],
        automation: AutomationPolicy | None = None,
    ) -> DecisionRequired:
        return self.start_pocket_review(study_id, candidates, automation=automation)

    def start_pocket_review(
        self,
        study_id: str,
        candidates: list[PocketCandidate],
        *,
        artifacts: tuple[ArtifactRecord, ...] = (),
        review_artifact_ids: tuple[str, ...] = (),
        source: dict | None = None,
        automation: AutomationPolicy | None = None,
        request_id: str | None = None,
        expected_revision: int | None = None,
    ) -> DecisionRequired:
        """Start a review from real or simulated candidate artifact records."""
        state = self.get_study(study_id)
        if request_id:
            prior = state.workflow_data.get("pocket_review_requests", {}).get(request_id)
            if prior:
                return self.get_decision(study_id, prior)
        if expected_revision is not None and state.revision != expected_revision:
            from .state import RevisionConflictError
            raise RevisionConflictError(
                f"Study {study_id} changed from revision {expected_revision} to {state.revision}"
            )
        if state.active_job:
            raise ActiveStageError(f"Study {study_id} already has an active stage: {state.active_job.stage}")
        if not candidates:
            raise ValueError("Pocket review requires at least one candidate")

        job = Job(
            id=self._id("job"),
            stage="pocket_review",
            status=JobStatus.RUNNING,
            started_at=utc_now(),
            progress=0.0,
            request_id=request_id,
        )
        state.jobs.append(job)
        state.current_stage = job.stage
        state.completion_status = CompletionStatus.RUNNING
        state.workflow_data["pocket_candidates"] = [record_to_dict(candidate) for candidate in candidates]
        if source:
            state.workflow_data["pocket_review_source"] = source
        known_artifacts = {artifact.id for artifact in state.artifacts}
        for artifact in artifacts:
            if artifact.id not in known_artifacts:
                state.artifacts.append(artifact)
                known_artifacts.add(artifact.id)
        from .pocket_sites import consolidate_site_candidates
        grouped, grouping = consolidate_site_candidates(state)
        if grouping:
            candidates = [PocketCandidate(**candidate) for candidate in grouped]
            state.workflow_data['pocket_candidates'] = grouped
            state.workflow_data['pocket_site_grouping'] = grouping
            if source:
                source['candidate_count'] = len(candidates)
        if automation and automation.enabled:
            state.workflow_data["active_automation_policy"] = record_to_dict(automation)
            self._event(
                state,
                EventType.WARNING_RAISED,
                automation.warning,
                explanation=(
                    f"The enabled {automation.scope} policy '{automation.name}' may resolve only "
                    "decisions explicitly marked as automation-eligible; every application is audited."
                ),
                technical={"policy_id": automation.id, "rules": len(automation.rules)},
                data={"policy": record_to_dict(automation)},
                mandatory=True,
            )
        self._event(
            state,
            EventType.STAGE_STARTED,
            "Pocket evidence review started",
            explanation="Candidate cavities are hypotheses that must be reviewed before they define a docking region.",
            teaching="An fpocket rank describes cavity geometry; it does not establish biological relevance.",
            technical={"job_id": job.id, "candidate_count": len(candidates)},
        )
        job.progress = 1.0
        decision = DecisionRequired(
            id=self._id("decision"),
            kind="select_pockets",
            prompt="Choose one or more docking regions",
            detected=f"{len(candidates)} candidate docking regions are available",
            why_stopped="Selecting a search region changes what molecular space the docking engine will examine.",
            consequences=(
                "Selected regions will be locked into the exploratory protocol.",
                "Pocket evidence does not by itself validate biological relevance.",
            ),
            options=tuple(
                DecisionOption(
                    value=candidate.id,
                    label=candidate.label,
                    consequence=candidate.summary,
                    recommended=candidate.rank == 1,
                    automation_eligible=candidate.evidence.get("automation_eligible", True),
                )
                for candidate in candidates
            ),
            artifact_ids=tuple(dict.fromkeys(
                [candidate.box_artifact_id for candidate in candidates] + list(review_artifact_ids)
            )),
            maximum_selections=len(candidates),
            automation_eligible=True,
            payload={
                "candidate_ids": [candidate.id for candidate in candidates],
                "source": source or {},
            },
            presentation={
                "background": (
                    "Docking searches only the approved box. Review pocket geometry, "
                    "experimental ligand correspondence, receptor conformation, and alternatives."
                ),
                "technical": (
                    "Approval records the selected candidate IDs and hashes of the retained "
                    "box and review artifacts. Pocket rank is evidence, not binding affinity."
                ),
            },
            continuation={"action": "complete_stage"},
        )
        state.decisions.append(decision)
        if request_id:
            state.workflow_data.setdefault("pocket_review_requests", {})[request_id] = decision.id
        job.status = JobStatus.WAITING_FOR_DECISION
        state.completion_status = CompletionStatus.WAITING_FOR_DECISION
        self._event(
            state,
            EventType.DECISION_REQUIRED,
            decision.prompt,
            explanation=" ".join((decision.why_stopped, *decision.consequences)),
            teaching="Compare geometry, structural context, and retained evidence rather than treating rank as an answer.",
            technical={"decision_id": decision.id, "options": [option.value for option in decision.options]},
            data={"decision": record_to_dict(decision)},
            mandatory=True,
        )
        self.store.save(state)

        if automation:
            decision = self.get_decision(study_id, decision.id)
            selections = automation.selection_for(decision)
            if selections is not None:
                self.resolve_decision(
                    study_id,
                    decision.id,
                    selections,
                    actor=automation.name,
                    rationale=f"Applied enabled {automation.scope} automation policy",
                    policy_id=automation.id,
                )
        return self.get_decision(study_id, decision.id)

    def reopen_site_review(self, study_id: str, *, expected_revision: int, request_id: str | None = None) -> DecisionRequired:
        """Create a new site decision without erasing the earlier approval."""
        from .state import RevisionConflictError
        state = self.get_study(study_id)
        previous_request = (state.workflow_data.get('reopened_site_review_requests') or {}).get(request_id) if request_id else None
        if previous_request:
            return self.get_decision(study_id, previous_request)
        if state.revision != expected_revision:
            raise RevisionConflictError('Study changed before the site review could be reopened')
        if state.active_job or state.pending_decisions:
            raise ValueError('Finish or stop the current stage or decision before changing approved sites')
        if not state.selected_pocket_ids:
            raise ValueError('There is no approved site selection to reopen')
        downstream = {'control_validation', 'final_report', 'screening', 'pose_interaction'}
        if (any(job.stage in downstream for job in state.jobs)
                or any(a.kind in {'protocol_bundle', 'control_protocol_bundle', 'control_report', 'final_report', 'screening_report'} for a in state.artifacts)
                or state.workflow_data.get('latest_control_status')):
            raise ValueError('This study already has downstream calculations or results. Start a separate study to change its sites while preserving those results.')
        from .protocol_finalization import approved_regions_from_study
        _regions, approval = approved_regions_from_study(state)
        original = next(d for d in state.decisions if d.id == approval.decision_id)
        decision = copy.deepcopy(original)
        decision.id = self._id('decision')
        decision.status = DecisionStatus.PENDING
        decision.created_at = utc_now()
        decision.resolved_at = None
        # A reopened review is a fresh explicit choice, not a replay of an
        # automation rule that might immediately approve the old selection.
        decision.automation_eligible = False
        previous = list(state.selected_pocket_ids)
        state.selected_pocket_ids = []
        state.scientific_authority = ScientificAuthority.NOT_ESTABLISHED
        state.decisions.append(decision)
        state.jobs.append(Job(id=self._id('job'), stage='pocket_review',
                              status=JobStatus.WAITING_FOR_DECISION, started_at=utc_now(), progress=1.0,
                              request_id=request_id))
        state.current_stage = 'pocket_review'
        state.completion_status = CompletionStatus.WAITING_FOR_DECISION
        if request_id:
            state.workflow_data.setdefault('reopened_site_review_requests', {})[request_id] = decision.id
        self._event(state, EventType.DECISION_REQUIRED, 'Docking-site review reopened',
                    explanation='Choose and approve sites again. The previous approval remains in the study history.',
                    technical={'decision_id': decision.id, 'previous_approval_id': approval.id},
                    data={'previous_sites': previous}, mandatory=True)
        self.store.save(state)
        return decision

    def get_decision(self, study_id: str, decision_id: str) -> DecisionRequired:
        state = self.get_study(study_id)
        from .pocket_sites import project_pending_site_review
        state = project_pending_site_review(state)
        decision = next((item for item in state.decisions if item.id == decision_id), None)
        if decision is None:
            raise KeyError(f"Unknown decision: {decision_id}")
        return decision

    def resolve_decision(
        self,
        study_id: str,
        decision_id: str,
        selections: tuple[str, ...],
        *,
        actor: str,
        rationale: str | None = None,
        policy_id: str | None = None,
        request_id: str | None = None,
        expected_revision: int | None = None,
    ) -> ApprovalRecord:
        state = self.get_study(study_id)
        if request_id:
            replay = next((item for item in state.approvals if item.request_id == request_id), None)
            if replay is not None:
                return replay
        if expected_revision is not None and state.revision != expected_revision:
            from .state import RevisionConflictError
            raise RevisionConflictError(
                f"Study {study_id} changed from revision {expected_revision} to {state.revision}"
            )
        from .pocket_sites import project_pending_site_review, verify_site_group_approval
        state = project_pending_site_review(state)
        decision = next((item for item in state.decisions if item.id == decision_id), None)
        if decision is None:
            raise KeyError(f"Unknown decision: {decision_id}")
        decision.validate_response(selections)
        decision.validate_continuation()
        if decision.kind == 'select_pockets':
            verify_site_group_approval(state, selections)
        method = "automated_policy" if policy_id else "explicit_user"
        if policy_id and decision.requires_explicit_user:
            raise ExplicitApprovalRequired(f"Decision {decision.id} cannot be resolved by automation")
        if policy_id:
            persisted = state.workflow_data.get("active_automation_policy")
            if not isinstance(persisted, dict) or not persisted.get("enabled") or persisted.get("id") != policy_id:
                raise ExplicitApprovalRequired("Automation policy is not the enabled persisted study policy")
            rules = {
                rule.get("decision_kind"): tuple(rule.get("selections", ()))
                for rule in persisted.get("rules", ()) if isinstance(rule, dict)
            }
            options = {option.value: option for option in decision.options}
            if rules.get(decision.kind) != selections or any(not options[value].automation_eligible for value in selections):
                raise ExplicitApprovalRequired("Automation policy does not authorize this exact decision response")

        artifacts_by_id = {artifact.id: artifact for artifact in state.artifacts}
        approval = ApprovalRecord(
            id=self._id("approval"),
            decision_id=decision.id,
            selections=selections,
            actor=actor,
            method=method,
            rationale=rationale,
            policy_id=policy_id,
            evidence={
                "artifact_ids": list(decision.artifact_ids),
                "artifacts": [
                    record_to_dict(artifacts_by_id[artifact_id])
                    for artifact_id in decision.artifact_ids if artifact_id in artifacts_by_id
                ],
                "decision_created_at": decision.created_at,
                "study_revision": state.revision,
                "site_groups": [copy.deepcopy((c.get('evidence') or {})['site_group'])
                    for c in state.workflow_data.get('pocket_candidates', [])
                    if c['id'] in selections and (c.get('evidence') or {}).get('site_group')],
            },
            request_id=request_id,
        )
        state.approvals.append(approval)
        decision.status = DecisionStatus.RESOLVED
        decision.resolved_at = utc_now()
        if decision.kind == "select_pockets":
            state.selected_pocket_ids = list(selections)
            state.scientific_authority = ScientificAuthority.EXPLORATORY_NO_CONTROL
            sensitivity = state.workflow_data.get("receptor_state_sensitivity")
            if isinstance(sensitivity, dict) and sensitivity.get("status") == "prepared_for_box_review":
                from .services.preparation_interventions import classify_histidine_affected_boxes

                primary = str(sensitivity.get("primary_review_state") or "HIE")
                variant = (sensitivity.get("variants") or {}).get(primary) or {}
                residues = sensitivity.get("residues") or []
                if residues:
                    classification = classify_histidine_affected_boxes(
                        Path(str(variant.get("receptor_pdb") or "")),
                        str(residues[0]), selections, state.artifacts,
                    )
                    sensitivity["box_influence"] = classification
                    sensitivity["affected_boxes"] = classification["affected_boxes"]
                    sensitivity["unaffected_boxes"] = classification["unaffected_boxes"]
                    sensitivity["comparison_stage"] = (
                        "required" if classification["affected_boxes"] else "not_required"
                    )
        job = state.active_job
        if job is None or job.status is not JobStatus.WAITING_FOR_DECISION:
            raise RuntimeError("No waiting workflow stage is available to resume")
        continuation_action = decision.continuation.get("action", "complete_stage")
        terminal_options = set(map(str, decision.continuation.get("terminal_options", ())))
        if terminal_options.intersection(selections):
            continuation_action = "none"
        if continuation_action == "complete_stage":
            job.status = JobStatus.COMPLETED
            job.finished_at = utc_now()
            state.current_stage = None
            record_stage_completion(state, job.stage)
        elif continuation_action == "continue_stage":
            queued = {
                "decision_id": decision.id,
                "job_id": job.id,
                "stage": job.stage,
                "checkpoint": decision.continuation["checkpoint"],
                "payload": dict(decision.continuation.get("payload", {})),
                "status": "queued",
                "created_at": utc_now(),
            }
            state.workflow_data.setdefault("continuation_queue", []).append(queued)
            job.status = JobStatus.QUEUED
            state.current_stage = job.stage
            state.completion_status = CompletionStatus.RUNNING
        else:
            job.status = JobStatus.CANCELLED
            job.error = "Scientist stopped the workflow for structural review"
            job.finished_at = utc_now()
            state.current_stage = None
            state.completion_status = CompletionStatus.CANCELLED
        self._event(
            state,
            EventType.DECISION_RESOLVED,
            f"Decision resolved: {', '.join(selections)}",
            explanation="The selected regions and decision provenance are retained with the study.",
            technical={"approval_id": approval.id, "method": method, "policy_id": policy_id},
            data={"approval": record_to_dict(approval)},
            mandatory=method == "automated_policy",
        )
        if continuation_action == "complete_stage":
            self._event(
                state,
                EventType.STAGE_COMPLETED,
                "Pocket evidence review completed",
                explanation="The study remains exploratory until target-specific control evidence establishes greater authority.",
                technical={"job_id": job.id},
            )
        self.store.save(state)
        return approval

    def pause_for_decision(
        self,
        study_id: str,
        decision: DecisionRequired,
        *,
        expected_revision: int | None = None,
    ) -> DecisionRequired:
        """Persist an engine-requested stop without completing its active stage."""
        decision.validate_continuation()
        if decision.status is not DecisionStatus.PENDING:
            raise ValueError("A newly paused decision must be pending")

        def pause(state: StudyState) -> DecisionRequired:
            job = state.active_job
            if job is None or job.status not in {JobStatus.RUNNING, JobStatus.QUEUED}:
                raise RuntimeError("A running or queued workflow stage is required")
            if any(item.id == decision.id for item in state.decisions):
                raise ValueError(f"Decision already exists: {decision.id}")
            state.decisions.append(decision)
            job.status = JobStatus.WAITING_FOR_DECISION
            state.current_stage = job.stage
            state.completion_status = CompletionStatus.WAITING_FOR_DECISION
            self._event(
                state,
                EventType.DECISION_REQUIRED,
                decision.prompt,
                explanation=" ".join((decision.why_stopped, *decision.consequences)),
                technical={
                    "decision_id": decision.id,
                    "continuation": decision.continuation,
                },
                data={"decision": record_to_dict(decision)},
                mandatory=True,
            )
            return decision

        _state, persisted = self.store.update(
            study_id, pause, expected_revision=expected_revision,
        )
        return persisted

    @staticmethod
    def _id(prefix: str) -> str:
        return f"{prefix}-{uuid4().hex}"

    @staticmethod
    def _event(
        state: StudyState,
        event_type: EventType,
        message: str,
        *,
        explanation: str = "",
        teaching: str = "",
        technical: dict | None = None,
        data: dict | None = None,
        mandatory: bool = False,
    ) -> None:
        state.events.append(
            WorkflowEvent(
                id=StudyController._id("event"),
                sequence=len(state.events) + 1,
                type=event_type,
                message=message,
                explanation=explanation,
                teaching=teaching,
                technical=technical or {},
                data=data or {},
                mandatory=mandatory,
            )
        )
