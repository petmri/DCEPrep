# Pipeline Steps Reference

Quick-reference summary of all steps in both pipeline phases.

---

## Preprocessing (`preprocess_all.sh`)

| Step | Name | Tool | Flag Required |
|---|---|---|---|
| 1 | Brain extraction | HD-BET | — (always runs) |
| 2 | DCE head motion correction | FSL `mcflirt` | `-m` |
| 3 | MPRAGE → DCE registration | ANTs `antsRegistration` | — (always runs) |
| 4 | VFA → DCE registration | ANTs `antsRegistration` | — (always runs) |
| 5 | MPRAGE white matter segmentation | FSL `fast` | — (always runs) |
| 6 | Apply MPRAGE → DCE transform to WM mask | ANTs `antsApplyTransforms` | — (always runs) |
| 7 | VFA bias field correction (1st round) | FSL `fast` | `-b` |
| 8 | VFA z-axis normalization | `VFA_norm.py` | `-Z` |
| 9 | VFA bias field correction (2nd round) | FSL `fast` | `-B` |
| 10 | T1 map generation | ROCKETSHIP / MATLAB | — (always runs) |
| 11 | Apply MPRAGE → DCE transform to brain mask | ANTs `antsApplyTransforms` | — (always runs) |
| 12 | AIF selection | `AutoAIF` neural network | `-A` |
| 13 | DCE bias field correction | FSL `fast` | `-b` |
| 14 | DCE z-axis normalization | `DCE_norm.py` | `-Z` |

---

## Analysis (`DCE_all.sh`)

| Step | Name | Tool | Flag Required |
|---|---|---|---|
| 0 | DCE smoothing | `iNESMA_GPU.py` (CUDA) | `-S` |
| 1 | Ktrans mapping | ROCKETSHIP / MATLAB | — (always runs) |
| 2 | GM & CSF masking | ANTs + FSL `fslmaths` | — (always runs) |
| 2a | FreeSurfer WM parcellation | FreeSurfer | `-f` |
| 3 | QC analysis | `ktrans_analysis.py`, `ktrans_report.py` | — (always runs) |
| 4 | Case report generation | `case_report.py` | — (always runs) |
| 5 | Population report generation | `population_report.py` | — (always runs, after all cases) |

---

## External Tool Versions

| Tool | Version | Used In |
|---|---|---|
| HD-BET | latest | Step 1 |
| FSL | 6.0 | Steps 2, 5, 7, 9, 13 |
| ANTs | 2.6.2 | Steps 3, 4, 6, 11 |
| MATLAB | R2023a | Steps 10, 1 |
| ROCKETSHIP | 1.2 | Steps 10, 1 |
| FreeSurfer | 6.0 | Step 2a |
| Numba/CUDA | 13 | Step 0 |

## Reproducible Runs

By default, running the pipeline twice on the same data does not give identical
output. On one test session, whole-brain Ktrans medians varied by about 6% and vp
medians by about 10% between runs. Four steps cause this; every other step (FAST,
VFA normalization, motion correction, and the ROCKETSHIP T1 and Ktrans fits) gives
identical output for identical input.

| Step | Why it varies | Effect |
|---|---|---|
| ANTs rigid registrations (T1w and VFAs to DCE) | The MI metric samples points at random, seeded from the clock, and per-thread results are added up in varying order | Most of the variation: the registered VFAs, and so the T1 map, change every run |
| HD-BET | nnU-Net lets cuDNN choose convolution algorithms at run time | A few mask voxels, which grow through the WM mask and VFA normalization into about 1% of Ktrans |
| AutoAIF | TensorFlow lets cuDNN choose convolution algorithms at run time | Round-off-level differences in the AIF probability map |
| MNI registration (`DCE_all.sh`) | Multithreaded ANTs SyN | MNI-space maps only |

Pass `-D` to both `preprocess_all.sh` and `DCE_all.sh` to make repeat runs identical.
It fixes the ANTs seed and runs ANTs on one thread, and runs HD-BET
(`scripts/hd_bet_deterministic.py`) and AutoAIF with deterministic cuDNN settings.
Preprocessing takes the same time; the MNI registration takes about 40 s longer per
session. Results are identical only between runs on the same hardware and software
versions.
