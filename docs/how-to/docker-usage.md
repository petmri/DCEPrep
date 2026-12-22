# Using Docker

The DCEPrep Docker image bundles all required dependencies into a single container, so no local software installation is needed beyond Docker itself and the NVIDIA Container Toolkit for GPU use:

| Component | Version |
|---|---|
| Base image | CUDA 13.0 + cuDNN, Ubuntu 22.04 |
| FSL | 6.0.7.21, plus `fast_gpu` (GPU build of FAST) |
| ANTs | 2.6.2 |
| FreeSurfer | 8.1.0 (only `mri_label2vol` and `mri_convert` are used, with `-f`) |
| MATLAB | set at build time (`MATLAB_RELEASE`, default R2023a) |
| ROCKETSHIP | `dev` branch, with its Python environment for `-p` |
| Gpufit | 1.5.1 (CUDA 13.2 build, installed by ROCKETSHIP's `install.py`) |
| HD-BET | 2.0.1, with weights |
| AutoAIF (vascular_function) | `main` branch; weights are mounted at run time |

---

## Image Tags

Images are tagged by MATLAB release and branch:

```
lsaca05/dce:<MATLAB_release>-<branch>
```

for example `lsaca05/dce:R2023a-main` or `lsaca05/dce:R2023a-dev`. See [Docker Hub](https://hub.docker.com/repository/docker/lsaca05/dce/tags) for all available tags.

---

## Quick Launch with `run_docker.sh`

```bash
./run_docker.sh /path/to/bids_data
```

This mounts the data directory at `/data` and opens a shell in `/opt/DCEPrep`. Anything after the data directory is run instead of the shell:

```bash
./run_docker.sh /path/to/bids_data ./preprocess_all.sh -d /data/sourcedata/raw -b -c -Z -A A
```

The script picks the newest MATLAB under `/usr/local/MATLAB`, uses its licence, and starts the image tagged for that release (`lsaca05/dce:<release>-dev`). Override with environment variables:

| Variable | Default |
|---|---|
| `DATA_DIR` | used when no data directory is given |
| `MATLAB_ROOT` | `/usr/local/MATLAB` |
| `IMAGE` | `lsaca05/dce:<host MATLAB release>-dev` |
| `AUTOAIF_WEIGHTS` | `docker/files/model_weight_huber1.h5` |
| `FREESURFER_LICENSE` | `$FREESURFER_HOME/license.txt` |
| `FAST_CMD` | the image's `fast_gpu --gpu --gpuraster` |

---

## What Gets Mounted

| Host path | Container path | Purpose |
|---|---|---|
| Your data directory | `/data` | BIDS rawdata and derivatives |
| `$MATLAB_PATH/licenses` | `/opt/matlab/licenses` | MATLAB licence (node-locked licences also get the host's MAC address) |
| FreeSurfer `license.txt` | `/usr/local/freesurfer/8.1.0/license.txt` | FreeSurfer licence |
| `docker/files/model_weight_huber1.h5` | `/opt/DCEPrep/docker/files/model_weight_huber1.h5` | AutoAIF weights (the `-w` default) |
| `docker/files/script_preferences.txt` | `/opt/ROCKETSHIP/ROCKETSHIP-dev/script_preferences.txt` | ROCKETSHIP preferences |
| `/etc/passwd`, `/etc/group` | same, read-only | Run as your own user |

The AutoAIF weights and the licences are never copied into the image (see `.dockerignore`).

---

## Running a Command Directly (Non-Interactive)

```bash
docker run --rm --gpus all --user $(id -u):$(id -g) \
  -v /path/to/bids_data:/data \
  -v /usr/local/MATLAB/R2023a/licenses:/opt/matlab/licenses:ro \
  -e MLM_LICENSE_FILE=/opt/matlab/licenses/<licence file> \
  -v /path/to/model_weight_huber1.h5:/opt/DCEPrep/docker/files/model_weight_huber1.h5:ro \
  lsaca05/dce:R2023a-main \
  ./preprocess_all.sh -d /data/sourcedata/raw -b -Z -A A
```

---

## GPU Support

The image needs an NVIDIA driver with CUDA 13 support (driver 580 or newer) and the [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/install-guide.html). The GPU is used by HD-BET, Gpufit (ROCKETSHIP fitting), `fast_gpu`, and iNESMA smoothing.

`FAST_CMD` defaults to `fast_gpu --gpu --gpuraster`, whose output is identical to FSL `fast`; without a usable GPU it falls back to the CPU. Use `-e FAST_CMD=fast` for stock FAST.

Large DCE intermediates go to `$DCEPREP_SCRATCH` (default `/tmp` in the container). Mount a fast local disk there for big batches, e.g. `-v /scratch:/scratch -e DCEPREP_SCRATCH=/scratch`.

---

## Building the Image Locally

```bash
docker build --build-arg MATLAB_RELEASE=R2023a -t dce:local .
```

Other build arguments: `ROCKETSHIP_REF` (default `dev`), `AUTO_AIF_REF` (`dev`), `GPUFIT_RELEASE` (`v1.5.1`), `FSL_VERSION` (`6.0.7.21`; `fast_gpu` is built against it), `FAST_GPU_VERSION` (`v0.1.0`), `HD_BET_VERSION` (`2.0.1`). A build takes roughly 30–60 minutes.

Each build takes the latest `dev` commit of ROCKETSHIP and vascular_function (AutoAIF). `ROCKETSHIP_REF` and `AUTO_AIF_REF` accept another branch, or a full commit hash to rebuild with a particular version. To see which commits an image has:

```bash
docker run --rm <image> git -C /opt/ROCKETSHIP/ROCKETSHIP-dev log -1
docker run --rm <image> git -C /opt/vascular_function log -1
```

---

## Troubleshooting

**MATLAB license not found**
:   Ensure your MATLAB license file is mounted at the correct container path. Check `run_docker.sh` to verify the mount point matches your host license location. For network licenses, the container must be able to reach the license server (use `--network=host` if needed).

**FreeSurfer license error**
:   FreeSurfer requires a `license.txt` file at `$FREESURFER_HOME/license.txt`. Mount it explicitly:
    ```bash
    -v /path/to/freesurfer/license.txt:/usr/local/freesurfer/8.1.0/license.txt
    ```
    You can obtain a free license from the [FreeSurfer registration page](https://surfer.nmr.mgh.harvard.edu/registration.html).

**GPU not detected**
:   - Verify the NVIDIA Container Toolkit is installed: `nvidia-container-cli info`
    - Confirm `docker run --rm --gpus all nvidia/cuda:13.0.0-base-ubuntu22.04 nvidia-smi` works
    - The `--gpus all` flag must be passed to `docker run`
    - A driver older than 580 (CUDA 12 or earlier) cannot start this image

**Permission denied on mounted volumes**
:   Docker may not have permission to write to host-mounted directories. Options:
    - Run with `--user $(id -u):$(id -g)` to match your host user
    - Ensure the host data directory has appropriate write permissions
    - On SELinux systems, add `:z` to volume mounts (e.g., `-v /data:/data:z`)

**Container runs out of memory**
:   DCE-MRI data can be large. Increase Docker's memory limit in Docker Desktop settings, or use `--memory=16g` (or higher) with `docker run`.
