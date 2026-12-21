# Pose recovery estimates, version 1

These estimates describe recovery of a known binder's experimental pose in
cross-docking. A hit requires a valid pose in the saved physical audit and
heavy-atom RMSD of at most 2 Å. A pair counts once if any pose through the
specified rank qualifies. This cannot establish whether a compound binds.

## Reference observations

The two cohorts are the 242-pair P2Rank comparison using only pocket 1 and
the 371 unique PoseX-CD pairs using a supplied site. The latter provides a
proxy for the app's input-ligand site. Only cases with scored poses qualify.
Combined estimates require both sources. The groups overlap and differ in
eligibility, so these counts cannot compare engines head to head.

| Site | Ranking | Eligible pairs | Protein families | First hits | Hits through rank 3 |
| --- | --- | ---: | ---: | ---: | ---: |
| P2Rank 1 | Vina + GNINA | 220 | 69 | 68 | 82 |
| P2Rank 1 | Vina + Boltz-2 + GNINA | 103 | 36 | 51 | 57 |
| Supplied | Vina + GNINA | 290 | 71 | 150 | 187 |
| Supplied | Vina + Boltz-2 + GNINA | 172 | 45 | 132 | 146 |

We used saved GNINA-scored shortlists and linked audits. The combined
rule promotes the leading scored Boltz-2 pose only if its CNNscore exceeds
the leading Vina CNNscore. On promotion it drops Vina duplicates within
1.5 Å of the promoted pose in the receptor frame. Each list is limited to
three available representatives. An invalid included pose counts as a miss.
Saved shortlists may omit lower-ranked replacements available in a full search.

## Rebuilding and checking the curves

Run `python validation/pose_recovery/build.py` with NumPy and SciPy installed.
The script reads anonymized `observations.csv` and writes the packaged JSON.
Each row contains the site condition, ranking, family, held-out fold, leading
pose source, leading CNNscore and one binary hit indicator per available rank
in order. Preserve leading zeros in the last column.

For each site and method, ridge logistic regression estimates first-pose
success using CNNscore and lead source. Among first-pose misses, we pooled
the fraction rescued by the next one or two poses across scores because
these events are sparse. That fraction is applied to the remaining chance
of a miss. Resampling whole protein families and refitting both steps 2,000
times gives pointwise 2.5th and 97.5th percentiles. The app interpolates on
a 0.01 score grid within the observed range for the lead source. It checks
for one seed, one starting conformer per state, one retained chemical state
and 1.5 Å clustering. The estimates never change the ranking.

The build prints five-fold family-held-out Brier scores alongside the
training-fold mean baseline. These are internal retrospective checks.
The shipped curves use all eligible observations. Training overlap with the
underlying scoring networks, selection of successful runs, new target
families and search settings can affect calibration beyond the displayed
intervals. The four-source research preview used a different ranking and
its rates are excluded here.
