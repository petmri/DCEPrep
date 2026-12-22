# AutoAIF Integration

DCEPrep uses [AutoAIF](https://github.com/petmri/AutoAIF) (formerly `vascular_function`), a companion repository from the petmri group, to perform automated Arterial Input Function (AIF) detection via a pre-trained deep learning model.

!!! note
    This project was renamed from `vascular_function` to `AutoAIF` and moved to [github.com/petmri/AutoAIF](https://github.com/petmri/AutoAIF). Existing installs cloned from the old repository should re-clone from the new location.

---

## What AutoAIF Does in DCEPrep

The AIF describes the concentration of contrast agent in blood over time and is required for pharmacokinetic modeling. Selecting the AIF manually from DCE-MRI data is time-consuming and operator-dependent. AutoAIF provides a neural network (`main_vif.py`) that identifies arterial voxels automatically from the DCE image.

DCEPrep calls AutoAIF during **Preprocessing Step 12** when the `-A` flag is passed to `preprocess_all.sh`.

| Mode | Flag | Behavior |
|---|---|---|
| Automatic | `-A A` | Neural network selects AIF; no manual input needed |
| Manual-preferred | `-A M` | Uses manual mask if present, falls back to automatic |
| Training | `-A T` | Uses manual mask and generates training data for the model |

---

## Outputs

AutoAIF produces the following files per subject:

| File | Description |
|---|---|
| `*_desc-AIFfloat_mask.nii` | Continuous probability mask of arterial voxels |
| `*_desc-AIFtopvoxels_mask.nii` | Binary mask of the voxels picked as the AIF (see AIF ROI Selection below) |
| `*_desc-AIF_resampledcurve.svg` | Plot of the resampled AIF curve |
| `*_desc-AIF_mask.svg` | Visualization of the AIF mask overlaid on the image |

---

## How DCEPrep Locates AutoAIF

For automatic AIF selection, `preprocess_all.sh` first uses `AUTO_AIF_PATH`
when set, then the Docker location `/opt/vascular_function`, and finally
searches `$HOME` for `main_vif.py`. Set the variable explicitly for a
nonstandard installation:

```bash
export AUTO_AIF_PATH=/path/to/vascular_function
```

`main_vif.py` requires TensorFlow. `preprocess_all.sh` uses `python3` by default;
set `AUTO_AIF_PYTHON` when TensorFlow is installed in a dedicated environment:

```bash
export AUTO_AIF_PYTHON=/path/to/tensorflow-environment/bin/python
```

### AIF ROI Selection

DCEPrep passes `--roi_method` to AutoAIF, so vascular_function must be at commit
1dc5b0e or later. The default, `square_fitness`, takes the five best 3×3 squares on
a single slice, like a manual AIF ROI, and keeps the one whose curve has the highest
AIFitness. Set `AUTOAIF_ROI_METHOD` to `square` (the best square) or `top20` (the
20 highest voxels anywhere, the behavior of older AutoAIF versions) to change it:

```bash
export AUTOAIF_ROI_METHOD=top20
```

Ktrans depends strongly on this choice. On one test session `top20` gave about
twice the Ktrans of `square_fitness`, so keep it fixed within a study.

The Docker image takes the latest vascular_function `dev` commit each time it is built.
To build with a particular version, pass its full commit hash as
`--build-arg AUTO_AIF_REF=<commit>`. To see which commit an image has:

```bash
docker run --rm <image> git -C /opt/vascular_function log -1
```

In Docker, AutoAIF is installed at `/opt/vascular_function` and the pre-trained model weights are mounted at:

```
/opt/vascular_function/docker/files/model_weight_huber1.h5
```

---

## Installing AutoAIF Without Docker

```bash
git clone https://github.com/petmri/AutoAIF.git
pip install -r AutoAIF/requirements.txt
```

!!! note
    The Docker installation filters out `cupy` and `tensorrt_cu12` to avoid GPU library conflicts. If installing manually in a GPU environment, review the requirements file and adjust CUDA-dependent packages for your setup.

Ensure `main_vif.py` is discoverable from your `$HOME` directory, or set `AUTO_AIF_PATH` manually before running `preprocess_all.sh`.

---

## Related Pages

- [AIF Selection](../user-guide/aif-selection.md) — full walkthrough of AIF selection modes
- [AutoAIF on GitHub](https://github.com/petmri/AutoAIF)
