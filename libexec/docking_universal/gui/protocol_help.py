"""Plain-language guidance for existing protocol settings; no scientific authority."""
from html import escape


POSE_RANKING_HINTS = {
    'gnina': 'Start here for most Vina screens. Rerank the poses already found.',
    'consensus': 'Try for selected ligands when another pocket conformation could matter.',
    'engine': 'Use for engine-only comparisons or when GNINA is unavailable.',
}

DOCKING_METHOD_HELP = {
    "Vina docking limitations": (
        "Vina uses a finite, stochastic search inside the chosen box and an approximate scoring function. "
        "It can miss a plausible pose during sampling or find it and rank it poorly. Docking Universal’s "
        "standard Vina workflow holds the prepared receptor fixed and omits explicit waters. A misplaced "
        "box, a different receptor conformation, or an incorrect ligand protonation or tautomer can be "
        "more consequential than extra search effort. The Vina score is a model-based estimate, "
        "not a measured binding free energy or an experimental affinity."
    ),
    "GNINA rescoring": (
        "Docking Universal gives GNINA the saved Vina poses and prepared receptor in score-only mode. "
        "GNINA’s learned CNNscore judges pose plausibility and can change the cluster order and which "
        "saved pose represents each cluster. This step keeps the pose coordinates and cluster membership. "
        "It does not search for missing poses, refine coordinates, or use CNNaffinity to rank poses. "
        "Performance depends on the receptor model and how well the learned score generalizes to the system."
    ),
    "Redocking and cross-docking": (
        "Redocking tests pose recovery using the receptor structure that contained the experimental ligand. "
        "Cross-docking places that ligand into a different structure of the receptor, often from a complex "
        "with a different ligand. Differences in pocket geometry can make cross-docking harder. Redocking "
        "checks pose recovery in the original structure, while cross-docking checks transfer to a different one."
    ),
    "Vina and Boltz-2 consensus": (
        "The Vina + Boltz-2 + GNINA option adds a source of poses. Boltz-2 predicts the ligand and receptor "
        "together for the leading Vina ligand state. GNINA scores each pose on its corresponding receptor "
        "for the combined ranking. A different receptor conformation can yield a different plausible pose."
    ),
}

POSE_RANKING_GUIDE = (
    "Vina + GNINA is the starting option for most Vina screens. Choose docking engine scores to repeat "
    "an engine-only comparison or when GNINA is unavailable.\n\n"
    + DOCKING_METHOD_HELP["GNINA rescoring"] + "\n\n"
    + DOCKING_METHOD_HELP["Vina and Boltz-2 consensus"] + "\n\n"
    "When a deposited ligand is available, first check whether redocking recovers its pose. "
    "Then inspect the first few distinct cluster representatives. Compare contacts, clashes and "
    "receptor changes when rankings disagree. Experimental measurements establish binding affinity."
)


SETTINGS_HELP = {
    'output_directory': ('Final output folder',
        'Where the final report and reusable protocol bundle will be saved.',
        'Choose a folder for this study. The .duprotocol bundle packages the approved receptor, '
        'docking regions, settings and retained evidence for later screening. Finalizing reuses '
        'the completed preparation; it does not dock new ligands now. The report documents the '
        'recipe and its limitations, not a completed ligand screen.'),
    'engine': ('Docking program',
        'The program that will search for ligand positions during later screening.',
        'AutoDock Vina and QuickVina-W are different search implementations; neither choice '
        'guarantees a correct pose or measured affinity. The selected program must be installed. '
        'Changing it can change sampling, runtime and results, so record it consistently. '
        'In this pipeline Vina uses Meeko flexible-macrocycle preparation when supported; '
        'QuickVina-W uses a rigid-conformer ensemble for large rings. This does not make the '
        'receptor flexible. The optional experimental AutoDock-GPU uses AD4 scoring and a '
        'different genetic/local search, not GPU Vina. Its energies are not interchangeable '
        'with Vina, and it rejects unsupported atom types and macrocycles instead of substituting '
        'another engine. No experimental validation is implied by selecting a program.'),
    'ph': ('Ligand preparation pH',
        'The pH used to consider ligand protonation states before docking.',
        'A chemical state is a particular protonation or tautomer form: it can differ in charge '
        'or hydrogen placement, not just 3D shape. Use the relevant experimental pH when known. '
        'More states can increase later work. This setting affects later ligand preparation; '
        'it does not change the already-prepared receptor or simulate water, acidity, or a '
        'complete solution environment during docking.'),
    'conformers': ('Starting shapes per chemical state',
        'How many independently generated ligand shapes to retain for each chemical state.',
        'A conformer is a starting 3D shape, not a docking pose or a cluster. Different shapes '
        'can help explore ring arrangements and flexible ligands. More retained shapes mean '
        'more docking runs; they do not guarantee more useful results. This is a retention '
        'limit, not the total number attempted, and fewer may be produced. The current saved '
        'recipe uses ETKDG generation and MMFF94 minimization (UFF fallback): that minimization '
        'uses a vacuum energy model, not a solvent-aware model. Its internal ligand energy is '
        'not the estimated docking binding energy.'),
    'seeds': ('Independent repeat runs (seeds)',
        'How many docking searches to repeat from each prepared starting shape.',
        'Each repeat uses a different random-number seed, so it may find a different pose. '
        'Review and rerank the existing poses first when the search already found plausible alternatives. '
        'More repeats cost more time and help assess search repeatability, not experimental '
        'correctness. Runs multiply across starting shapes, chemical states, compounds and '
        'approved sites. Repeats are not extra chemical states or extra conformers.'),
    'base_seed': ('Starting random seed',
        'The numeric starting point used to generate repeatable random searches.',
        'The protocol stores consecutive docking seeds beginning with this number; it also '
        'uses this number for ligand ensemble generation. A seed is an identifier, not a '
        'biological parameter or quality setting. Keep it when comparing settings. Repeatable '
        'results also require the same structures, parameters and compatible software; the '
        'number alone is not enough. A larger number does not mean a better search.'),
    'exhaustiveness': ('Search effort (exhaustiveness)',
        'How hard the docking program searches within each approved region for one run.',
        'Higher effort explores more extensively and usually takes longer. It is separate '
        'from the number of repeat runs and the number of output poses. Extra effort can '
        'help difficult searches, but cannot repair an inappropriate receptor, wrong chemistry '
        'or a poorly chosen region, and does not guarantee the experimental pose.'),
    'modes': ('Maximum saved poses per run',
        'The upper limit on ligand placements returned by each individual docking run.',
        'A pose is one proposed position and shape of the ligand in the receptor. The engine '
        'may return fewer than this limit; the energy window also limits saved poses. Increasing '
        'this limit retains more alternatives but is not the same as increasing search effort. '
        'These are individual poses, not clusters, compounds or starting conformers. Clustering '
        'groups similar poses later; its cutoff is set in the screening step.'),
    'energy_range': ('Saved-pose energy window (kcal/mol)',
        'How far above one run’s lowest estimated binding energy other saved poses may be.',
        'This window applies within each docking run, not across the compound library. '
        'For example, a best energy of −9 kcal/mol with a 2 kcal/mol window admits poses up to '
        '−7 kcal/mol, subject to the maximum-pose limit. A wider window can retain more '
        'alternatives, including higher-energy poses; a smaller window discards them. It is '
        'not an experimental affinity cutoff. Lower estimated binding energy does not '
        'necessarily mean a pose is closer to an experimental structure.'),
    'ad4_runs': ('AD4 genetic-search runs per repeat',
        'How many independent genetic/local searches contribute one winner each in a GPU repeat.',
        'Each retained starting shape and seed launches this many AD4 Lamarckian genetic '
        'searches with ADADELTA local search. Every run winner is retained; these are not '
        'Vina modes or distinct pose clusters. Similar winners are clustered later. More '
        'runs increase work and do not guarantee better poses.'),
    'ad4_heuristic_cap': ('AD4 heuristic evaluation cap',
        'The maximum budget used by AD4’s rotatable-bond search heuristic.',
        'The heuristic derives its search budget from ligand flexibility, bounded by this '
        'cap; convergence autostop can finish sooner. It is not Vina exhaustiveness, a '
        'wall-clock limit or a guaranteed exact evaluation count for every genetic run. '
        'The experimental profile fixes population 150, 42,000 maximum generations and '
        '300 ADADELTA local iterations. A higher cap may take longer.'),
    'approval': ('Approve exploratory use',
        'Acknowledge that the selected protocol is exploratory.',
        'A bound-ligand control tests whether the pipeline can recover a ligand’s known '
        'experimental pose in the tested region with the reviewed receptor and settings. '
        'Additional regions, receptor states, or changed settings remain exploratory. '
        'Approving allows creation of this exploratory protocol; it does not validate the '
        'binding site, approve hits or establish affinity. Region approval is a separate '
        'earlier decision. Screening will require its own explicit authorization.'),
}

# Complete offline teaching material lives in the separate settings guide.
AD4_ENGINE_GUIDE_HTML = '''
<h3>Learning guide: AD4, Vina and the GPU</h3>
<p><b>Two separate choices:</b> the scoring function estimates how favorable a
proposed protein–ligand pose is; the search algorithm tries to find favorable
poses. A GPU is the hardware running that search. AutoDock-GPU is not simply
AutoDock Vina moved to a faster processor.</p>
<p><b>What AD4 estimates:</b> AutoDock4 combines terms for atom attraction and
repulsion, hydrogen bonds, charge interactions, approximate desolvation (the
cost of moving groups away from water), and a penalty for lost ligand rotational
freedom. These approximations do not simulate an explicit water environment and
do not guarantee a more accurate result than Vina. Ligand starting-shape
minimization in this application still uses the separate vacuum MMFF94 model.</p>
<p><b>Reading the energy:</b> both methods report estimated binding energies in
kcal/mol, with more negative values generally favored by that method. However,
AD4 and Vina use different formulas: −9 from AD4 is not evidence of stronger
binding than −8 from Vina. Do not pool their energies into one hit ranking or
convert their difference into an affinity improvement. Even within one method,
the lowest-energy pose need not be the pose closest to an experimental structure.</p>
<p><b>How this search works:</b> a genetic search maintains a population of proposed
placements, combines and changes them, and refines them with local optimization
(ADADELTA). One GPU repeat launches the selected number of genetic runs; one
winner from every run is retained, including similar winners. The application
then uses the same pose clustering, PLIP interaction analysis, 2D/3D review and
report layout as the other engines. There is no Vina saved-pose window here.</p>
<p><b>Work and repeatability:</b> shapes × chemical states × seeds × sites × compounds
multiply the number of GPU repeats. Genetic-run count and the flexibility-based
evaluation cap control different parts of AD4 work; they cannot be translated
into Vina exhaustiveness. Autostop may end a search early. Speed depends on the
ligand, hardware and settings. A matching seed is repeatable only within the
tested build/device/method scope, not across engines or all computers.</p>
<p><b>Grid and supported scope:</b> AutoGrid creates atom-type energy maps before
searching. The 0.375 Å map cells can expand a requested box slightly to fit whole
even intervals; both requested and actual extents are saved in the protocol.
This option uses a dry, rigid receptor and rejects unsupported atom types and
macrocycles rather than changing their chemistry or falling back to Vina.
Receptor metals with parameters in the verified AutoGrid table are retained;
the standard AD4 model does not explicitly model metal coordination. A bound-ligand
control tests pose recovery using this exact AD4 engine, receptor and settings.</p>
<p><b>Platforms and experimental status:</b> the common workflow is intended for
macOS, Windows and Linux. Only the pinned, locally tested Apple-Silicon OpenCL
128-work-item build is accepted in this release. Windows/Linux GPU builds need
their own hardware and driver acceptance checks. A work item is a GPU execution
lane, not a compound or a user CPU-thread setting. The defective one-work-item
configuration is blocked. Numerical and recovery controls on a small test panel
are not a general accuracy or speed guarantee.</p>
<p>Learn more (optional internet links):
<a href="https://pmc.ncbi.nlm.nih.gov/articles/PMC8063785/">AutoDock-GPU methods paper</a>;
<a href="https://autodock-vina.readthedocs.io/en/latest/docking_flexible.html">Official AD4/Vina energy-comparison warning</a>;
<a href="https://github.com/ccsb-scripps/AutoDock-GPU#supported-arguments">Upstream search settings</a>.
This explanation is available offline; opening links is optional.</p>
'''


INLINE_HELP = {
    'output_directory': 'Save the report and reusable .duprotocol file here.',
    'engine': 'Changing programs may change results. No program proves that a ligand binds.',
    'ph': 'Sets ligand chemical states; the prepared receptor is unchanged.',
    'conformers': 'More starting shapes mean more docking runs.',
    'seeds': 'Repeat to check whether the search reliably finds similar poses.',
    'base_seed': 'Keep it when comparing settings. A larger number is not better.',
    'exhaustiveness': 'Higher effort usually takes longer; it does not guarantee accuracy.',
    'modes': 'Maximum individual poses per run, not clusters. Fewer may be returned.',
    'energy_range': 'Retain poses this far above each run’s best energy.',
    'ad4_runs': 'Keep one winner per genetic run; group similar winners later.',
    'ad4_heuristic_cap': 'Maximum search budget; autostop may finish sooner.',
    'approval': 'Approval does not validate hits or affinity.',
}


def settings_guide_html(values):
    parts = ['<h2>Finalize protocol: what each option means</h2>',
             '<p>A protocol is a reusable recipe for later docking. Finalizing packages your '
             'approved receptor and regions with these settings; it does not screen ligands now. '
             'Defaults are starting values, not settings proven for this receptor.</p>',
             '<p><b>Shape → repeated search → poses:</b> a chemical state can have several starting '
             'shapes; each shape gets repeated docking searches; each search can return several poses. '
             'Similar poses are grouped into clusters later.</p>']
    for key, (title, short, detail) in SETTINGS_HELP.items():
        is_ad4=values.get('engine_key')=='adgpu'
        if (key.startswith('ad4_') and not is_ad4) or (is_ad4 and key in ('exhaustiveness','modes','energy_range')):
            continue
        parts.append(f'<h3 id="{key}">{escape(title)}</h3><p><b>Current setting: '
                     f'{escape(str(values.get(key, "")))}</b></p><p>{escape(short)}</p><p>{escape(detail)}</p>')
        if key == 'engine':
            parts.append(AD4_ENGINE_GUIDE_HTML)
    parts.extend([
        '<h3>Other settings recorded in the current recipe</h3><p>These are not extra controls '
        'on this panel: MMFF94 vacuum ligand minimization, 0.75 Å conformer-generation pruning, '
        'tautomer enumeration and Gasteiger charges. Conformer pruning is different from the '
        'later docking-pose clustering cutoff. The receptor remains rigid.</p>',
        '<h3>After finalization</h3><p>Create reusable protocol and report saves the recipe and its documentation. '
        'Open control report shows the completed control; after creation, Open protocol report shows the saved recipe. Open bundle location shows the saved portable '
        'protocol. Choose ligands and review the workload in the next screening step. '
        'Existing saved protocols keep their recorded settings; reading this guide changes nothing.</p>',
        '<p>Parameter references: <a href="https://autodock-vina.readthedocs.io/en/stable/faq.html">'
        'AutoDock Vina FAQ</a> and <a href="https://autodock-vina.readthedocs.io/en/stable/vina.html">'
        'Vina output/search parameter documentation</a>. Guidance is bundled locally; no internet '
        'connection is needed to read it. Opening a reference link is optional.</p>'])
    return ''.join(parts)
