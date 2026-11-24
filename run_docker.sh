#!/bin/bash
# Launch the DCEPrep container with the data, licences and preference files it needs.
#
# Usage: ./run_docker.sh [data_dir] [command ...]
#   data_dir  BIDS dataset to mount at /data (default: $DATA_DIR, else the path below)
#   command   run this instead of an interactive shell, e.g.
#             ./run_docker.sh /path/to/bids ./preprocess_all.sh -d /data/sourcedata/raw -b -Z
#
# Environment overrides: DATA_DIR, MATLAB_ROOT, IMAGE, AUTOAIF_WEIGHTS, FREESURFER_LICENSE, FAST_CMD

DATA_DIR=${1:-${DATA_DIR:-/media/network_mriphysics/USC-PPG/docker_test}}
shift $(( $# > 0 ? 1 : 0 ))

SCRIPT_DIR=$(dirname "$(realpath "$0")")

MATLAB_ROOT=${MATLAB_ROOT:-/usr/local/MATLAB}
MATLAB_VERSION=$(ls "$MATLAB_ROOT" 2> /dev/null | sort -V | tail -n 1)
MATLAB_PATH=$MATLAB_ROOT/$MATLAB_VERSION
LICENSE=$(ls "$MATLAB_PATH/licenses" 2> /dev/null | head -n 1)
if [ -z "$MATLAB_VERSION" ] || [ -z "$LICENSE" ]; then
	echo "ERROR: No MATLAB licence found under $MATLAB_ROOT/<release>/licenses. Set MATLAB_ROOT to the folder holding your MATLAB release(s)." >&2
	exit 1
fi
IMAGE=${IMAGE:-lsaca05/dce:${MATLAB_VERSION}-dev}

# Node-locked MATLAB licences are tied to the host's MAC address, so the container reuses it
license_text=$(cat /home/*/.matlab/R*_licenses/*lic* 2> /dev/null || cat /usr/local/MATLAB/*/licenses/*lic* 2> /dev/null)
license_text=$(grep -m 1 -o 'MATLAB_HOSTID=[0-9A-Fa-f]*' <<< "$license_text")
mac_args=()
if [ -n "$license_text" ]; then
	MAC=${license_text#MATLAB_HOSTID=}
	MAC=${MAC:0:2}:${MAC:2:2}:${MAC:4:2}:${MAC:6:2}:${MAC:8:2}:${MAC:10:2}
	mac_args=(--mac-address "$MAC")
fi

AUTOAIF_WEIGHTS=${AUTOAIF_WEIGHTS:-$SCRIPT_DIR/docker/files/model_weight_huber1.h5}
FREESURFER_LICENSE=${FREESURFER_LICENSE:-$FREESURFER_HOME/license.txt}

optional_mounts=()
[ -f "$AUTOAIF_WEIGHTS" ] && optional_mounts+=(-v "$AUTOAIF_WEIGHTS:/opt/DCEPrep/docker/files/model_weight_huber1.h5:ro")
[ -f "$FREESURFER_LICENSE" ] && optional_mounts+=(-v "$FREESURFER_LICENSE:/usr/local/freesurfer/8.1.0/license.txt:ro")
[ -n "$FAST_CMD" ] && optional_mounts+=(-e "FAST_CMD=$FAST_CMD")

sudo docker run --rm -it \
	-e MLM_LICENSE_FILE=/opt/matlab/licenses/$LICENSE \
	-v "$DATA_DIR":/data/ \
	-v "$MATLAB_PATH/licenses":/opt/matlab/licenses:ro \
	-v /etc/passwd:/etc/passwd:ro \
	-v /etc/group:/etc/group:ro \
	-v "$SCRIPT_DIR/docker/files/script_preferences.txt":/opt/ROCKETSHIP/ROCKETSHIP-dev/script_preferences.txt \
	"${optional_mounts[@]}" \
	--shm-size=512M "${mac_args[@]}" \
	--user "$(id -u):$(id -g)" \
	--gpus all \
	"$IMAGE" "$@"
