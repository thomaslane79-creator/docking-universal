# Reference study walkthrough

This draft defines what to demonstrate and record during the first complete
Docking Universal GUI acceptance run. Fill in the example inputs, settings,
screenshots, and timings from the tested build before publishing the chapter.

## Example inputs

Use the deposited [1STP streptavidin–biotin structure](https://www.rcsb.org/structure/1STP).
Download the [1STP mmCIF](https://files.rcsb.org/download/1STP.cif) from RCSB PDB.
Select deposited biotin (`BTN`, author chain A, residue 300) as the control.
Use AutoDock Vina and the Repeatability tier. For the first run, use the
deposited-ligand site alone. Leave additional pocket prediction and the related
public PDB evidence search off.

The companion `1STP-screening-example.sdf` contains biotin and caffeine. The
screening library contains independently prepared inputs and illustrates
compound selection and result review. Include the SDF with the published chapter
and identify the app, operating system, and docking engine versions from the
reviewed run.

## Walk through the study

Start in the installed application with a new study and an empty output folder.
Use the ordinary GUI and capture each checkpoint after its acceptance check.

| Step | What the reader should see | What to verify |
|---|---|---|
| Load the structure | The source file, receptor preview, and deposited ligand choices | The receptor and chosen control ligand match the recorded chain and residue. |
| Prepare and detect sites | Preparation progress and the resulting pocket review | The job completes, candidate pockets appear, and their evidence is available. |
| Review and approve a region | The full receptor overview, the selected pocket, and its evidence | The same pocket is identified in the table and viewer, and the approval records that region. |
| Run the control | The reference and recovered pose with the control result | The result belongs to the selected ligand and region. Record the measured RMSD and the app’s decision. |
| Finalize the protocol | The reviewed settings and saved protocol | The retained protocol records the approved region, engine, and displayed settings. |
| Screen the SDF | The selected compounds, workload preview, and completed screen | Exactly the selected compounds reach Results Review and the run has a recorded terminal state. |
| Review results and export | A cluster and its paired 2D/3D views, followed by the screening report | Both views and the report identify the same pose. The report uses the figure style shipped in the tested build. |
| Reopen the study | The saved results and the same pose selected again | The approved region, settings, and retained results are available after reopening. |

## Record and review

- Keep a short screen recording of the GUI session and save still images at
  each checkpoint for the wiki. The recording can skip long waits. Record
  approximate elapsed time for preparation and pocket detection, the control,
  screening, and report generation.
- Keep the version, fixture identities, settings, checkpoint results, and
  timing with the screenshots and sample report. For a failure, retain the
  first failed checkpoint, the visible error or last screen, and relevant logs
  so a reviewer can reproduce it.
- Review the successful run before using it as the example. Check that the
  screenshots are legible, the captions match the actual controls, and the
  chapter can be followed from the downloadable inputs. Recapture affected
  steps on the release build if the workflow or figures change.

Use a follow-up chapter for the ordinary no-control workflow. Add the two-site
and alternate-engine runs once they have their own reviewed captures and
recorded outcomes.
