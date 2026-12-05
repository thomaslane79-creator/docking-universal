# Reference validation coverage

Keep the full Mac walkthroughs for scientific workflow acceptance. Use focused checks to exercise combinations of options that share a stage. The matrix below describes intended coverage and identifies which rows already have full native evidence.

## Historical accounting

| Record | Vina | QuickVina-W | Apple AD4 | Total |
|---|---:|---:|---:|---:|
| Original planner slots | 40 | 40 | 20 | 100 |
| First phase using reviewed protocols | 10 | 10 | 0 | 20 |
| Revised raw-structure allocation | 32 | 32 | 16 | 80 |
| Historical workflows that reached and completed docking | 26 | 26 | 8 | 60 |

The historical tally also includes six attempts that failed before docking and 34 held cases. The held cases share recorded upstream failures. A finished docking job does not establish that every report or native view passed its presentation checks. [Historical terminal roundup](full-docking-validation-100.md#terminal-original-cohort-roundup-2026-10-23)

The old planner requires the original local fixtures and produces the original draft allocation. Its 80 unbound slots are unsuitable as a fresh executable queue. Remove a hold only when the implicated preparation path passes a targeted retest on pinned input. The later trypsin/BEN retests have separate receipts. [Corrected trypsin retest](software-defect-repairs-20261023.md#corrected-build-retest-2026-10-23)

The five full reference runs are a separate set. They cover 1STP Vina and QuickVina-W controls, 1SWB Vina with one and two predicted sites, and 1SWE Vina with a known-ligand control on one of two reviewed sites. The later Mac smoke run and AutoDock-GPU run are separately recorded. None change the historical counts.

## CPU engine, structure route, and site decision

The 13 rows cover every pair of factor values across the two engines, three structure routes and four site cases. The five existing full workflows provide the local mmCIF rows. Four local PDB cases and the first in-app RCSB case passed with one screened compound each. The three pending rows can use the same established inputs and one screened compound per row. The five baseline walkthroughs retain their original workloads.

| Case | Structure route | Engine | Site case | Fixture | Execution |
|---|---|---|---|---|---|
| C01 | Local mmCIF | Vina | One deposited control site | 1STP | Full reference passed |
| C02 | Local mmCIF | QuickVina-W | One deposited control site | 1STP | Full reference passed |
| C03 | Local mmCIF | Vina | One predicted exploratory site | 1SWB | Full reference passed |
| C04 | Local mmCIF | Vina | Two predicted exploratory sites | 1SWB | Full reference passed |
| C05 | Local mmCIF | Vina | One control site and a second exploratory site | 1SWE | Full reference passed |
| C06 | Local PDB | Vina | One deposited control site | 1STP | Fresh Mac control and screen passed, including reopening |
| C07 | Local PDB | QuickVina-W | One predicted exploratory site | 1SWB | Fresh Mac pilot passed, including reopening |
| C08 | Local PDB | Vina | Two predicted exploratory sites | 1SWB | Fresh Mac screen passed, including a paired review at both sites after reopening |
| C09 | Local PDB | QuickVina-W | One control site and a second exploratory site | 1SWE | Fresh Mac mixed-site workflow passed, including control scope, corrected paired report, and reopening both sites |
| C10 | In-app RCSB download | QuickVina-W | One deposited control site | 1STP | Fresh Mac download, control, screen, shared figure styles, and reopening passed |
| C11 | In-app RCSB download | Vina | One predicted exploratory site | 1SWB | Fresh Mac run with GUI defaults passed, including the screening PDF and reopened 2D/3D review |
| C12 | In-app RCSB download | QuickVina-W | Two predicted exploratory sites | 1SWB | Fresh Mac run passed, including a paired review at each site and the two-site screening PDF |
| C13 | In-app RCSB download | Vina | One control site and a second exploratory site | 1SWE | Fresh Mac run passed, including default control, exploratory authorization, both reopened sites, and three PDF exports |

For each new row, verify the downloaded or local source and exact reference ligand where applicable. A PDB-to-mmCIF comparison needs the deposited identities and coordinates recorded before preparation. For each new engine, generate a protocol from that engine and keep its own settings. The mixed site case must show which site had the control and require explicit approval for the exploratory screen.

Keep AutoDock-GPU as a separate, native Apple check. Its 1SWB/Caffeine run and unsupported-atom rejection cover an accepted workflow and a negative boundary independently.

## Focused interaction checks

| Options that interact | Check | Evidence |
|---|---|---|
| Method match × report presentation × PDF quality | Exercise saved, compressed and high-resolution output with individual reports or separate sections. Combined reports require matching methods and support both export qualities. | All 16 selectable combinations checked in the Qt report selector. Separate native walkthroughs verify actual exports and rejection of mismatched merging. |
| Site authority × selected sites × report wording | Review single-site control, two exploratory sites, and two sites where the control covers one. Confirm the report describes the recorded scope. | Full 1STP, 1SWB and 1SWE references, plus control and report synchronization checks. |
| Library format × selection × column mapping | Check explicit record selection and column approval for CSV, TSV and XLSX. Use multi-record SDF for subset selection and single-record MOL for open and inspection. Keep invalid rows out of the selected workload. | Five-format native walkthrough, larger library fixture, and library tests. |
| PLIP cache × 2D visibility × automatic calculation | Browse a saved pose with 2D hidden and automatic PLIP off. Verify selection and residue identity, then open the same saved analysis. Stop and resume a separate queue. | Native Results walkthrough and focused Results tests. |
| Retry stage × retained settings × changed input | Retry failed screening at the same stage with pinned inputs. Reject a changed ligand source before a retry, and keep the old result and log. | Native partial-failure walkthrough and screening workflow tests. |

## When a check fails

Record the case, build, platform, first failed checkpoint, expected and actual result, and screenshot or log. Stop related rows if they share the failed upstream path. A passing retry gets a new receipt. If preparation or protocol generation changed, repeat the affected workflow from its input. If only report or viewer formatting changed, verify a regenerated copy or reopened study against retained outputs. A blocked case remains visible in the ledger until reviewed.
