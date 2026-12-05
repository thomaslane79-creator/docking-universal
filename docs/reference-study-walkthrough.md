# First desktop study · 1STP streptavidin and biotin

This walkthrough uses AutoDock Vina and a public structure with an experimentally observed ligand. You can complete it in the desktop after [installing Docking Universal](installation.md).

## Download the inputs

1. Download [1STP as an mmCIF file](https://files.rcsb.org/download/1STP.cif). The [RCSB PDB entry](https://www.rcsb.org/structure/1STP) describes the deposited experiment. Keep the file named `1STP.cif`.
2. Open the [example ligand library](../examples/tutorials/01_bound_ligand/1STP-screening-example.sdf) and use GitHub’s **Download raw file** button. If you already extracted the repository ZIP, the same file is in **examples → tutorials → 01_bound_ligand**. Keep the `.sdf` extension. The two records are independently prepared biotin and caffeine.

## Run the study

1. Open **Docking Universal**, choose **New study**, and give it a name. In **Study setup**, load `1STP.cif` and choose the known-ligand control pathway. Select biotin **BTN, chain A, residue 300** as the control.
2. Use **AutoDock Vina** and **Repeatability**. For this example, leave additional pocket prediction and related public PDB evidence off. Click **Prepare receptor and detect pockets**.
3. In **Review & decide**, select the single ligand-defined region **L1** and click **Approve selected docking region(s)**. The 3D view shows the receptor and deposited biotin.
4. Run the control from **Control & protocol**. Wait for the site to be approved and the reusable protocol to appear. The reference run recovered top-ranked poses within approximately **0.57–0.75 Å** of the deposited biotin across five repeats.
5. In **Screen ligands**, load the example SDF and select both **Biotin** and **Caffeine**. Click **Preview workload**. Confirm two compounds, one site, and **30 searches**. Start screening.
6. In **Results review**, select a cluster, open its paired 2D/3D view, and use **Open screening report**. Close and reopen the study to confirm that both compounds are still listed and the paired view is available.

On the tested Apple Silicon Mac, preparation took about **11 seconds**, the control about **3 minutes 21 seconds**, and screening with the PDF about **3 minutes 39 seconds**. Timings vary by machine. [Reference validation coverage](reference-validation-coverage.md)

## If a step stops

Record the step number, full error message, your operating system, and the Docking Universal version or build link. Keep any screenshot limited to the example or other material you can share.
