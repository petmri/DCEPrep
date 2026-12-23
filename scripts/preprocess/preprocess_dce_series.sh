#!/bin/bash
shopt -s extglob nullglob

source_dir=${source_dir:?source_dir not set}
PREFIX=${PREFIX:?PREFIX not set}
SCRIPT_PATH=${SCRIPT_PATH:?SCRIPT_PATH not set}
SUBJECT_TP_PATH=${SUBJECT_TP_PATH:?SUBJECT_TP_PATH not set}

source "${PREPROCESS_WORKER_DIR:-$SCRIPT_PATH/scripts/preprocess}/preprocess_worker_common.sh"
init_worker_log "dce"

REF_SPACE=space-DCEref

# The large 4D intermediates are written uncompressed to local scratch: gzip, not the
# network share, is what made each fslmaths/fslmerge pass over the DCE series slow.
# Files the pipeline keeps are gzipped into dce/ in the background (publish_async) and
# the worker waits for them (publish_wait) before finishing. Set DCEPREP_SCRATCH to
# choose the scratch location.
DCE_SCRATCH=$(mktemp -d "${DCEPREP_SCRATCH:-${TMPDIR:-/tmp}}/dceprep_${PREFIX}_XXXXXX") \
	|| mark_worker_failed "dce" "$source_dir Could not create a scratch directory. Skipping timepoint..."
PUBLISH_COUNT=0
PUBLISH_PIDS=()

cleanup_dce_scratch() {
	local pid
	for pid in "${PUBLISH_PIDS[@]}"; do
		kill "$pid" 2> /dev/null
	done
	rm -f dce/.*.partial
	rm -rf "$DCE_SCRATCH"
}
trap cleanup_dce_scratch EXIT
trap 'exit 143' TERM INT

# Run an FSL command with uncompressed NIfTI output
fsl_raw() {
	FSLOUTPUTTYPE=NIFTI "$@"
}

# Gzip scratch file $1 to $2 in the background, multithreaded (single-threaded gzip took
# 4 s for a 367 MB series, pgzip.py 0.6 s). The partial file is hidden and has no
# .nii suffix, so the VFA worker's dce/*.nii* slice cleanup never sees it. The job is
# disowned so it does not count against MAX_PARALLEL_JOBS or block a bare wait.
publish_async() {
	local src=$1 dest=$2 n=$PUBLISH_COUNT
	local partial
	partial="$(dirname "$dest")/.$(basename "$dest").partial"
	PUBLISH_COUNT=$((PUBLISH_COUNT + 1))
	(
		if python3 "$SCRIPT_PATH/scripts/pgzip.py" "$src" "$partial" && mv -f "$partial" "$dest"; then
			echo 0
		else
			rm -f "$partial"
			echo 1
		fi > "$DCE_SCRATCH/.publish_$n"
	) &
	PUBLISH_PIDS+=($!)
	disown $!
}

publish_wait() {
	local n
	for ((n = 0; n < PUBLISH_COUNT; n++)); do
		while [ ! -s "$DCE_SCRATCH/.publish_$n" ]; do
			sleep 0.2
		done
		if [ "$(cat "$DCE_SCRATCH/.publish_$n")" != 0 ]; then
			mark_worker_failed "dce" "$source_dir Failed to write a DCE output into $SUBJECT_TP_PATH/dce. Skipping timepoint..."
		fi
	done
	PUBLISH_PIDS=()
}

# If the VFA worker's empty-slice cleanup trimmed the DCE-space masks but not image $1 (the raw
# series is not in dce/, and AutoAIF may write its mask after the cleanup), print the path of a
# copy with the same slice removed, written to scratch as $2. Otherwise print $1.
match_trimmed_slices() {
	local image=$1 copy=$DCE_SCRATCH/$2.nii
	local slice_file=dce/${PREFIX}_desc-emptyslice.txt
	local have want

	have=$(fslval "$image" dim3)
	want=$(fslval "anat/${PREFIX}_${REF_SPACE}_label-brain_mask.nii.gz" dim3)
	if [ "$have" -eq "$want" ]; then
		echo "$image"
		return 0
	fi
	[ "$have" -eq $((want + 1)) ] && [ -s "$slice_file" ] || return 1

	fsl_raw fslslice "$image" "$DCE_SCRATCH/$2" >&2 &&
		rm "$DCE_SCRATCH/$2_slice_$(cat "$slice_file").nii" &&
		fsl_raw fslmerge -z "$copy" "$DCE_SCRATCH/$2"_slice_*.nii >&2 || return 1
	rm -f "$DCE_SCRATCH/$2"_slice_*.nii
	echo "$copy"
}

should_run_auto_aif() {
	if [ $USE_AUTO_AIF -eq 1 ] || [ ! -f "dce/${PREFIX}_${AIF_SUFFIX}.nii.gz" ] && [ ! -f "dce/${PREFIX}_${AIF_SUFFIX}.nii" ] && [ ! -f "dce/${PREFIX}_${AIF_TRAINING_SUFFIX}.nii.gz" ]; then
		return 0
	fi

	return 1
}

run_auto_aif_inference() {
	local auto_aif_input

	if [ $EN_MOTION_CORR -eq 1 ]; then
		auto_aif_input=$DCE_HMC
	else
		auto_aif_input=$source_dir/dce/${PREFIX}_DCE.nii.gz
	fi

	"$AUTO_AIF_PYTHON" $AUTO_AIF_PATH/main_vif.py --mode inference --input_path "$auto_aif_input" --save_output_path $PWD/dce \
		--model_weight_path $AUTOAIF_WEIGHT_PATH \
		--model_name $AUTOAIF_MODEL \
		--roi_method "$AUTOAIF_ROI_METHOD" \
		--save_image 1 &> dce/${PREFIX}_desc-autoaif.log
}

log_worker "$source_dir DCE worker started."
mkdir -p figures

HMC_NAME=${PREFIX}_desc-hmc_DCE
# The DCE reference is volume 1, the volume mcflirt registers the series to, so it is the
# same in the raw and motion-corrected series (checked after mcflirt). Taking it from the
# raw series lets the VFA worker start its registrations without waiting for mcflirt.
dce_input="$source_dir/dce/${PREFIX}_DCE.nii.gz"
if [ $EN_MOTION_CORR -eq 1 ]; then
	DCE_REF_VOL=dce/${PREFIX}_desc-hmc_DCEref.nii.gz
	# A resumed run reuses its motion-corrected series, which may have been trimmed
	[ -f "dce/${HMC_NAME}.nii.gz" ] && dce_input=dce/${HMC_NAME}.nii.gz
else
	DCE_REF_VOL=dce/${PREFIX}_DCEref.nii.gz
	[ -f "$source_dir/dce/${PREFIX}_DCE.nii" ] && dce_input="$source_dir/dce/${PREFIX}_DCE.nii"
fi
# Written under a hidden name and renamed, so the VFA worker never reads a partial file
FSLOUTPUTTYPE=NIFTI_GZ fslmerge -n 1 "dce/.${PREFIX}_DCEref_partial" "$dce_input"
mv "dce/.${PREFIX}_DCEref_partial.nii.gz" "$DCE_REF_VOL"

hmc_made=0
if [ $EN_MOTION_CORR -eq 1 ]; then
	if [ ! -f "dce/${HMC_NAME}.nii.gz" ]; then
		set_worker_step "dce" "DCE motion correction"
		fsl_raw mcflirt -in "$source_dir/dce/${PREFIX}_DCE.nii.gz" -refvol 1 -cost mutualinfo -report -plots -o "$DCE_SCRATCH/${HMC_NAME}.nii"
		if [ ! -f "$DCE_SCRATCH/${HMC_NAME}.nii" ] || [ ! -f "$DCE_SCRATCH/${HMC_NAME}.nii.par" ]; then
			mark_worker_failed "dce" "$SUBJECT_TP_PATH/dce Missing motion corrected DCE file."
		fi
		cp "$DCE_SCRATCH/${HMC_NAME}.nii.par" dce/
		DCE_HMC=$DCE_SCRATCH/${HMC_NAME}.nii
		hmc_made=1
	else
		DCE_HMC=dce/${HMC_NAME}.nii.gz
	fi
fi

# AutoAIF only needs the motion-corrected series, so it can start before that is
# written to the share
auto_aif_started=0
auto_aif_pid=
if should_run_auto_aif; then
	start_background_job run_auto_aif_inference
	auto_aif_pid=$!
	auto_aif_started=1
fi

if [ $EN_MOTION_CORR -eq 1 ]; then
	max=$(python3 "$SCRIPT_PATH/scripts/max_disp.py" "$SUBJECT_TP_PATH/dce" "${PREFIX}")
	echo -e "$max" > dce/${PREFIX}_desc-hmc_maxdisp.txt
	if [ $hmc_made -eq 1 ]; then
		fsl_raw fslmerge -n 1 "$DCE_SCRATCH/hmc_ref.nii" "$DCE_HMC"
		fsl_raw fslmaths "$DCE_SCRATCH/hmc_ref.nii" -sub "$DCE_REF_VOL" -abs "$DCE_SCRATCH/ref_diff.nii"
		if [ "$(fslstats "$DCE_SCRATCH/ref_diff.nii" -R | awk '{print ($2 == 0)}')" != 1 ]; then
			mark_worker_failed "dce" "$source_dir Motion correction changed the reference volume, so $DCE_REF_VOL does not match the motion-corrected series. Skipping timepoint..."
		fi
		publish_async "$DCE_HMC" "dce/${HMC_NAME}.nii.gz"
		publish_wait
	fi
fi
# The VFA worker's empty-slice cleanup trims every dce/*.nii*, so it waits for this
mark_worker_ready "dce.hmc"

set_worker_step "dce" "AutoAIF / waiting for brain mask"
wait_for_file "$WORKER_STATUS_DIR/vfa_t1.brain_mask.ready" "$WORKER_WAIT_TIMEOUT_SECONDS" "vfa_t1.failed"
wait_status=$?
if [ $wait_status -eq 1 ]; then
	mark_worker_failed "dce" "$source_dir Timed out waiting for a DCE-space brain mask. Skipping timepoint..."
elif [ $wait_status -eq 2 ]; then
	mark_worker_failed "dce" "$source_dir VFA/T1 worker failed before the DCE-space brain mask was ready. Skipping timepoint..."
fi

if [ $auto_aif_started -eq 1 ]; then
	set_worker_step "dce" "AutoAIF"
	wait "$auto_aif_pid"
fi

AIF_MASK_INPUT=""
if should_run_auto_aif; then
	if [ $auto_aif_started -eq 0 ]; then
		set_worker_step "dce" "AutoAIF"
		run_auto_aif_inference
	fi
	if [ $EN_MOTION_CORR -eq 1 ]; then
		if [ ! -f "dce/${PREFIX}_desc-hmc_DCE_float_mask.nii" ] || [ ! -f "dce/${PREFIX}_desc-hmc_DCE_mask.nii" ]; then
			mark_worker_failed "dce" "$source_dir AutoAIF failed. See dce/${PREFIX}_desc-autoaif.log. Skipping timepoint..."
		fi
		mv dce/${PREFIX}_desc-hmc_DCE_float_mask.nii dce/${PREFIX}_label-AIF_desc-float_mask.nii
		mv dce/${PREFIX}_desc-hmc_DCE_mask.nii dce/${PREFIX}_label-AIF_desc-topvoxels_mask.nii
		mv dce/${PREFIX}_desc-hmc_DCE_curve.svg figures/${PREFIX}_label-AIF_desc-resampled_mask.svg
		mv dce/${PREFIX}_desc-hmc_DCE_mask.svg figures/${PREFIX}_label-AIF_mask.svg
		AIF_MASK_INPUT="dce/${PREFIX}_label-AIF_desc-topvoxels_mask.nii"
	else
		if [ ! -f "dce/${PREFIX}_DCE_float_mask.nii" ] || [ ! -f "dce/${PREFIX}_DCE_mask.nii" ]; then
			mark_worker_failed "dce" "$source_dir AutoAIF failed. See dce/${PREFIX}_desc-autoaif.log. Skipping timepoint..."
		fi
		mv dce/${PREFIX}_DCE_float_mask.nii dce/${PREFIX}_label-AIF_desc-float_mask.nii
		mv dce/${PREFIX}_DCE_mask.nii dce/${PREFIX}_label-AIF_desc-topvoxels_mask.nii
		mv dce/${PREFIX}_DCE_curve.svg figures/${PREFIX}_label-AIF_desc-resampled_mask.svg
		mv dce/${PREFIX}_DCE_mask.svg figures/${PREFIX}_label-AIF_mask.svg
		AIF_MASK_INPUT="dce/${PREFIX}_label-AIF_desc-topvoxels_mask.nii"
	fi
elif [ $USE_AUTO_AIF -eq 2 ]; then
	if [ -f "dce/${PREFIX}_${AIF_SUFFIX}.nii.gz" ]; then
		AIF_MASK_INPUT="dce/${PREFIX}_${AIF_SUFFIX}.nii.gz"
	elif [ -f "dce/${PREFIX}_${AIF_TRAINING_SUFFIX}.nii.gz" ]; then
		AIF_MASK_INPUT="dce/${PREFIX}_${AIF_TRAINING_SUFFIX}.nii.gz"
	fi
else
	AIF_MASK_INPUT="dce/${PREFIX}_${AIF_SUFFIX}.nii.gz"
fi

if [ ! -f "$AIF_MASK_INPUT" ]; then
	mark_worker_failed "dce" "$source_dir Missing AIF mask for DCE masking. Skipping timepoint..."
fi

# The T1 map is ready only after the VFA worker's empty-slice cleanup, so the masks and
# the dce/ files it may trim are final from here on
set_worker_step "dce" "waiting for T1 worker"
wait_for_file "$WORKER_STATUS_DIR/vfa_t1.t1map.ready" "$WORKER_WAIT_TIMEOUT_SECONDS" "vfa_t1.failed"
wait_status=$?
if [ $wait_status -eq 1 ]; then
	mark_worker_failed "dce" "$source_dir Timed out waiting for the T1 map. Skipping timepoint..."
elif [ $wait_status -eq 2 ]; then
	mark_worker_failed "dce" "$source_dir VFA/T1 worker failed before the T1 map was ready. Skipping timepoint..."
fi
if [ ! -f "anat/${PREFIX}_${REF_SPACE}_T1map.nii.gz" ]; then
	mark_worker_failed "dce" "$source_dir VFA/T1 worker reported a ready T1 map that is missing. Skipping timepoint..."
fi

if ! AIF_MASK_INPUT=$(match_trimmed_slices "$AIF_MASK_INPUT" aif_mask); then
	mark_worker_failed "dce" "$source_dir AIF mask and brain mask have different numbers of slices. Skipping timepoint..."
fi

fslmaths anat/${PREFIX}_${REF_SPACE}_T1map.nii.gz -mas "$AIF_MASK_INPUT" dce/${PREFIX}_label-AIF_T1map.nii

fslmaths anat/${PREFIX}_${REF_SPACE}_label-brain_mask.nii.gz -add "$AIF_MASK_INPUT" -thr 1 -bin anat/${PREFIX}_${REF_SPACE}_label-brainAIF_mask.nii.gz

if [ $EN_MOTION_CORR -eq 1 ]; then
	dce_series=$DCE_HMC
	# If the VFA worker's empty-slice cleanup trimmed dce/ (it rewrites every dce/*.nii*),
	# use that copy so the series matches the trimmed masks
	if [ "$DCE_HMC" != "dce/${HMC_NAME}.nii.gz" ] && \
		[ "$(fslval "dce/${HMC_NAME}.nii.gz" dim3)" != "$(fslval "$DCE_HMC" dim3)" ]; then
		dce_series=dce/${HMC_NAME}.nii.gz
	fi
else
	dce_series=$source_dir/dce/${PREFIX}_DCE.nii.gz
fi
if ! dce_series=$(match_trimmed_slices "$dce_series" dce_series); then
	mark_worker_failed "dce" "$source_dir DCE series and brain mask have different numbers of slices. Skipping timepoint..."
fi

# ROCKETSHIP fits the brain+AIF-masked series as it is. The DCE series is no longer bias
# corrected or Z-slice normalized: both only scaled each voxel by a factor that is the same
# at every time point, which cancels in ROCKETSHIP's S(t)/S(baseline) conversion to R1, so
# Ktrans and vp came out the same (checked to float rounding). -b and -Z still apply to the
# VFAs. The file keeps the desc-bfcz name that ROCKETSHIP's script_preferences.txt, DCE_all.sh
# and the reports look for.
DCE_MASKED=$DCE_SCRATCH/${PREFIX}_desc-bfcz_DCE.nii
fsl_raw fslmaths "$dce_series" -mas anat/${PREFIX}_${REF_SPACE}_label-brainAIF_mask.nii.gz "$DCE_MASKED"
publish_async "$DCE_MASKED" "dce/${PREFIX}_desc-bfcz_DCE.nii.gz"
publish_wait

if [ ! -f "dce/${PREFIX}_desc-bfcz_DCE.nii.gz" ]; then
	mark_worker_failed "dce" "$source_dir Missing masked DCE file."
fi

log_worker "$source_dir DCE worker complete."
mark_worker_done "dce"