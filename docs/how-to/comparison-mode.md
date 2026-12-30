# Comparison Mode

Comparison mode (`-C [name]`) writes all outputs into a named subdirectory within each subject/session's derivatives folder. This lets you run the pipeline with different preprocessing options and compare outputs side-by-side without overwriting each other.

---

## How It Works

When `-C [name]` is passed:

- **Preprocessing:** All output files are written to `derivatives/dceprep-<name>/sub-##/ses-##/` instead of the standard `derivatives/dceprep/` directory.
- **Analysis:** Processes the sessions already in `derivatives/dceprep-<name>/`, and stops if there are none. To start from data that is already preprocessed instead, name a session with `-T`: if it is not in the comparison run yet, its preprocessed files (DCE, T1 maps, brain masks, registration transforms) are copied from the standard run first.

    ```bash
    ./DCE_all.sh -d /data/rawdata -C newFit -T sub-01/ses-01
    ```

    To copy from another run, set `COMPARISON_SOURCE` to its folder name, e.g. `COMPARISON_SOURCE=dceprep-withMC ./DCE_all.sh ...`.

### What gets copied vs. regenerated

| Copied from standard run | Regenerated in comparison run |
|---|---|
| Registration transforms (`.mat` files) | DCE preprocessing (bias correction, z-norm) |
| Brain masks | Ktrans maps |
| T1 maps (if unchanged) | QC reports |
| Segmentation masks | Population report |

---

## Example: Comparing Motion Correction

Run the pipeline twice — once with motion correction, once without:

```bash
# Run 1: with motion correction
./preprocess_all.sh -d /data/rawdata -b -Z -m -C withMC
./DCE_all.sh -d /data/rawdata -C withMC

# Run 2: without motion correction
./preprocess_all.sh -d /data/rawdata -b -Z -C noMC
./DCE_all.sh -d /data/rawdata -C noMC
```

Outputs land in:
```
derivatives/
├── dceprep-withMC/
│   └── sub-01/ses-01/
│       ├── anat/
│       └── dce/
└── dceprep-noMC/
    └── sub-01/ses-01/
        ├── anat/
        └── dce/
```

Then compare the two runs, as described below, to assess the impact of motion correction on your dataset.

---

## Comparing Two Population Reports

### In the report

Open a population report and pick another run under **Compare with** in the sidebar. Each value then shows how it differs from that run: ▲ higher here, ▼ lower here, = the same after rounding. Hover over a change to see the other run's value and the percentage. Green and red are used only where one direction is clearly better (AIFitness, motion and session counts).

- Cohort statistics compare the two groups, which may contain different sessions. The banner says how many they share.
- Rows in the session table compare the same session in both runs.

The list comes from `derivatives/reports/population_index.js`, which every run updates, so existing reports also offer runs made after them. Runs from before this feature are added from their spreadsheets the next time a population report is generated. To move or share reports, copy the whole `reports` folder.

### Paired statistics

For confidence intervals and agreement plots, use `compare_reports.py`. It takes the spreadsheets of two runs, the reference run first:

```bash
python3 scripts/compare_reports.py \
    derivatives/spreadsheets/noMC/dataset_ktrans-noMC_2026-01-31.xlsx \
    derivatives/spreadsheets/withMC/dataset_ktrans-withMC_2026-01-31.xlsx
```

This writes one self-contained page, `derivatives/reports/comparisons/compare_noMC_vs_withMC_<date>.html`. Use `-o` to write it elsewhere and `--names` to change the names shown.

| Section | Contents |
|---|---|
| **Status changes** | Sessions included, excluded or failed in one run but not the other, with the reason |
| **Same sessions** | Paired differences for tissue values, regional Ktrans and Vp, and volumes, with 95% confidence intervals, limits of agreement and correlation |
| **Largest changes** | The ten sessions whose gray matter Ktrans changed most, with links to both case reports |
| **Cohort statistics** | Each run's own included sessions side by side. This also works for two different datasets |

Differences are always the second run minus the first.

!!! note "Parahippocampal volume in older spreadsheets"
    Older versions reported the white matter volume in `phg_vol`, which is also part of `medial_temporal_cortex_vol`. It is now the cortical volume, matching the region Ktrans is measured in. Both columns will differ when an older spreadsheet is compared with a newer one.

---

## Example: Comparing Z-Normalization

Test whether z-axis normalization improves inter-scanner consistency:

```bash
# Without z-normalization
./preprocess_all.sh -d /data/rawdata -b -C noZnorm
./DCE_all.sh -d /data/rawdata -C noZnorm

# With z-normalization
./preprocess_all.sh -d /data/rawdata -b -Z -C withZnorm
./DCE_all.sh -d /data/rawdata -C withZnorm
```

Compare the population reports: the z-normalized run should show reduced variance in Ktrans across subjects scanned on different machines.

---

## Targeting Specific Subjects

Use `-T` alongside `-C` to run comparison mode on a subset of subjects:

```bash
./preprocess_all.sh -d /data/rawdata -b -Z -C withZ -T sub-01/ses-01
```

---

## Notes

- Comparison mode does **not** require a clean run (`-c`); both named runs can coexist.
- The population report will aggregate whichever run is active — pass `-C [name]` to `DCE_all.sh` to report on a specific comparison.
