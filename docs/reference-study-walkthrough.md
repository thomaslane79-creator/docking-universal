# First desktop study · 1STP streptavidin and biotin

This walkthrough uses AutoDock Vina and a public structure with an experimentally observed ligand. You can complete it in the desktop after [installing Docking Universal](installation.md).

## Download the inputs

1. Download [1STP as an mmCIF file](https://files.rcsb.org/download/1STP.cif). The [RCSB PDB entry](https://www.rcsb.org/structure/1STP) describes the deposited experiment. Keep the file named `1STP.cif`.
2. Open the [example ligand library](../examples/tutorials/01_bound_ligand/1STP-screening-example.sdf) and use GitHub’s **Download raw file** button. If you already extracted the repository ZIP, the same file is in **examples → tutorials → 01_bound_ligand**. Keep the `.sdf` extension. The two records are independently prepared biotin and caffeine.

## Run the study

1. Open **Docking Universal**, choose **New study**, and give it a name. In **Study setup**, click **Browse…** next to **Receptor structure** and open `1STP.cif`. Keep the suggested **Study output directory** or browse to a new folder.
2. Select **BTN, chain A, residue 300**, click **Use as bound reference ligand**, and check **Redock experimental ligand**. Choose **AutoDock Vina** and **Repeatability (5 seeds)**. Leave **Predict additional pockets** and **Search related public PDB structures** unchecked for this example. Click **Prepare and review sites before control**.
3. In **Review & decide**, select the single ligand-defined region **L1** and click **Approve selected docking region(s)**. The 3D view shows the receptor and deposited biotin.
4. In **Control & protocol**, click **Run reviewed known-ligand control**. Wait for the site to be approved and the reusable protocol to appear. The reference run recovered top-ranked poses within approximately **0.57–0.75 Å** of the deposited biotin across five repeats.
5. In **Screen ligands**, click **File…** next to **Compound library**, choose the example SDF, and click **Read/select compounds…**. Check both **Biotin** and **Caffeine** in the **Dock** column. Choose a **Screening output** folder if the field is blank. Click **Preview workload**, confirm two compounds, one site, and **30 searches**, then start screening.
6. In **Results review**, select a cluster, open its paired 2D/3D view, and use **Open screening report**. Close and reopen the study to confirm that both compounds are still listed and the paired view is available.

On the tested Apple Silicon Mac, preparation took about **11 seconds**, the control about **3 minutes 21 seconds**, and screening with the PDF about **3 minutes 39 seconds**. Timings vary by machine. [Reference validation coverage](reference-validation-coverage.md)

## If a step stops

Record the step number, full error message, your operating system, and the Docking Universal version or build link. Keep any screenshot limited to the example or other material you can share.
