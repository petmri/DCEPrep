import datetime
import sys
import json
import os
import subprocess
import re

REPO_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), '..'))
if REPO_DIR not in sys.path:
    sys.path.insert(0, REPO_DIR)

import jinja2
import nibabel as nib
import numpy as np
import matplotlib.pyplot as plt
from nilearn import plotting
from matplotlib import colors as mcolors

from utils.aif_metric import *
import glob
from utils.constants import AIFITNESS_THRESHOLD, KTRANS_MIN_THRESHOLD
from utils.nifti import *
from utils.run_metadata import *

source_dir = sys.argv[1]
# source_dir = sys.argv[2]
prefix = sys.argv[2]
freesurfer = bool(int(sys.argv[3]))
# if source_dir[-1] == '/':
#     source_dir = source_dir[:-1]

files_to_reorient = [f'anat/{prefix}_flip-01_space-DCEref_VFA.nii.gz', f'dce/{prefix}_Ktrans.nii.gz',
                     f'anat/{prefix}_space-DCEref_T1w.nii.gz', f'anat/{prefix}_space-DCEref_label-WM_mask.nii.gz',
                     f'anat/{prefix}_space-DCEref_T1map.nii', f'anat/{prefix}_space-DCEref_label-brain_mask.nii.gz',
                     f'anat/{prefix}_space-DCEref_label-GM_mask.nii.gz', f'anat/{prefix}_space-DCEref_seg-wmparc_dseg.nii.gz',
                     first_existing_nifti_path(f'dce/{prefix}_desc-hmc_DCEref.nii.gz', f'dce/{prefix}_DCEref.nii.gz')]


def space_ras_path(path):
    if path.endswith('.nii.gz'):
        extension = '.nii.gz'
        stem = path[:-7]
    elif path.endswith('.nii'):
        extension = '.nii'
        stem = path[:-4]
    else:
        raise ValueError(f'Unsupported NIfTI path: {path}')

    directory, filename = os.path.split(stem)
    if 'space-DCEref_' in filename:
        filename = filename.replace('space-DCEref_', 'space-RAS_', 1)
    else:
        filename, replacements = re.subn(r'(ses-[^_]+_)', r'\1space-RAS_', filename, count=1)
        if replacements == 0:
            raise ValueError(f'Could not derive space-RAS path from {path}')

    return os.path.join(directory, filename + extension)


# if c3d exists, reorient files to RAS
dimensions = 0
voxel_size = 0
mean_wm = 0
mean_gm = 0
expected_ktrans_vmax = 0.005
if subprocess.run(['which', 'c3d'], stdout=subprocess.PIPE).returncode == 0:
    for file in files_to_reorient:
        file = resolve_nifti_path(file)
        if not os.path.exists(file):
            print(f"File does not exist, skipping: {file}")
            continue
        reoriented_file = space_ras_path(file)
        command = ['c3d', file, '-orient', 'RAS', '-o', reoriented_file]
        try:
            subprocess.run(command, check=True)
            if nifti_stem(file) == f'dce/{prefix}_Ktrans':
                ktrans = nib.load(resolve_nifti_path(space_ras_path(f'dce/{prefix}_Ktrans.nii.gz')))
                ktrans_data = ktrans.get_fdata()
                ktrans_flipped = np.flip(ktrans_data, axis=1)
                ktrans_flipped = nib.Nifti1Image(ktrans_flipped, ktrans.affine, ktrans.header)
                dimensions = ktrans.header.get_data_shape()
                voxel_size = ktrans.header.get_zooms()

                # plot ktrans
                fig, axes = plt.subplots(nrows=2, ncols=1, figsize=(15, 5), gridspec_kw={'hspace': -.1, 'wspace': -.1}, dpi=300)
                #read ktrans coordinates
                ktrans_coords = int(ktrans.header['qoffset_z'])
                ktrans_z_slices = min(dimensions)
                midpt = int(ktrans_coords-5*ktrans_z_slices/2)
                max_coord = int(ktrans_coords-5*ktrans_z_slices)
                coords1 = list(range(ktrans_coords, midpt, -5))
                coords2 = list(range(midpt, max_coord, -5))
                plotting.plot_anat(ktrans_flipped, display_mode='z', cut_coords=coords1, axes=axes[0], vmin=0, vmax=expected_ktrans_vmax, cmap='gnuplot', annotate=False, colorbar=True)
                plotting.plot_anat(ktrans_flipped, display_mode='z', cut_coords=coords2, axes=axes[1], vmin=0, vmax=expected_ktrans_vmax, cmap='gnuplot', annotate=False)
                plt.savefig('figures/ktrans.svg', bbox_inches='tight', pad_inches = 0)
                plt.close()
        except Exception as e:
            print("Error running c3d command: " + ' '.join(command))
            print(e)
else:
    # use freesurfer's mri_convert to reorient files to RAS
    for file in files_to_reorient:
        file = resolve_nifti_path(file)
        if not os.path.exists(file):
            print(f"File does not exist, skipping: {file}")
            continue
        reoriented_file = space_ras_path(file)
        command = ['mri_convert', '--in_orientation', 'LPI', file, reoriented_file]
        try:
            subprocess.run(command, check=True)
            if nifti_stem(file) == f'dce/{prefix}_Ktrans':
                ktrans = nib.load(resolve_nifti_path(space_ras_path(f'dce/{prefix}_Ktrans.nii.gz')))
                ktrans_data = ktrans.get_fdata()
                ktrans_flipped = np.flip(ktrans_data, axis=1)
                ktrans_flipped = nib.Nifti1Image(ktrans_flipped, ktrans.affine, ktrans.header)
                dimensions = ktrans.header.get_data_shape()
                voxel_size = ktrans.header.get_zooms()
                range1 = list(range(-56, -21, 5))
                range2 = list(range(-21, 13, 5))

                # plot Ktrans, different coords
                fig, axes = plt.subplots(nrows=2, ncols=1, figsize=(15, 5), gridspec_kw={'hspace': -.1, 'wspace': -.1}, dpi=300)
                plotting.plot_anat(ktrans_flipped, display_mode='z', cut_coords=range1, axes=axes[0], vmin=0, vmax=expected_ktrans_vmax, cmap='gnuplot', annotate=False, colorbar=True)
                plotting.plot_anat(ktrans_flipped, display_mode='z', cut_coords=range2, axes=axes[1], vmin=0, vmax=expected_ktrans_vmax, cmap='gnuplot', annotate=False)
                plt.savefig('figures/ktrans.svg', bbox_inches='tight', pad_inches = 0)
                plt.close()
        except Exception as e:
            print("Error running freesurfer mri_convert (reorient)")
            dimensions = 'ktrans failed to load'
            voxel_size = 'ktrans failed to load'
            print(e)

# use jinja2 to generate html
env = jinja2.Environment(loader=jinja2.FileSystemLoader(os.path.join(REPO_DIR, 'templates')))
template = env.get_template('template.html')

# get date
date = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
# get commit hash
try:
    commit_hash = subprocess.check_output(
        ['git', 'rev-parse', 'HEAD'],
        cwd=os.path.dirname(os.path.realpath(__file__))
    ).decode('ascii').strip()
except Exception as e:
    print("Git didn't work correctly. Trying a different way of getting latest dev branch commit hash...")
    command = ['cat', '.git/refs/heads/dev']
    commit_hash = subprocess.check_output(
        command,
        cwd=os.path.dirname(os.path.realpath(__file__))
    ).decode('ascii').strip()

# Get ROCKETSHIP repo commit hash
try:
    # Assume ROCKETSHIP is in ../ROCKETSHIP relative to this script
    rocketship_dir = os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), '..', 'ROCKETSHIP'))
    rocketship_commit_hash = subprocess.check_output(
        ['git', 'rev-parse', 'HEAD'],
        cwd=rocketship_dir
    ).decode('ascii').strip()
except Exception as e:
    print("Could not get ROCKETSHIP commit hash.")
    rocketship_commit_hash = 'unknown'

# get subject id
subject_id = source_dir.split('/')[-2]
timepoint = source_dir.split('/')[-1]
if subject_id.endswith('_timepoint'):
    subject_id = source_dir.split('/')[-3]
    # get timepoint
    timepoint = source_dir.split('/')[-2]

# get institute from DCE.json
try:
    with open(os.path.join(source_dir, 'dce', f'{prefix}_DCE.json')) as f:
        dce = json.load(f)
    institute = dce['InstitutionName']
    manufacturer = dce['Manufacturer']
    MR_machine_model = dce['ManufacturersModelName']
    field_strength = dce['MagneticFieldStrength']
except Exception as e:
    dce = {}
    institute = 'no json'
    manufacturer = 'no json'
    MR_machine_model = 'no json'
    field_strength = 'no json'
    print("Error loading DCE.json")
    print(e)

try:
    t1w_native = load_nifti_float32(f'{source_dir}/anat/{prefix}_T1w.nii.gz')
    brain_mask_native = load_nifti_float32(f'anat/{prefix}_label-brain_mask.nii.gz')
    wm_mask_native = load_nifti_float32(f'anat/{prefix}_label-WM_mask.nii.gz')
    gm_mask_native = load_nifti_float32(f'anat/{prefix}_label-GM_mask.nii.gz')

    # brain mask
    plotting.plot_roi(brain_mask_native, bg_img=t1w_native, cut_coords=(-20, 0, -15), vmin=0, vmax=1, dim=-1, cmap='gray', output_file='figures/t1w_mask.svg', colorbar=False, draw_cross=False, title='mask')

    # T1w segmentation
    plotting.plot_roi(t1w_native, bg_img=t1w_native, cmap='gray', output_file='figures/t1w.svg', cut_coords=(-20, 0, -15), dim=-1, colorbar=False, draw_cross=False)
    plotting.plot_roi(wm_mask_native, bg_img=t1w_native, cut_coords=(-20, 0, -15), vmin=0, vmax=1, dim=-1, cmap='gray', output_file='figures/t1w_wm.svg', colorbar=False, draw_cross=False, title='wm')
    plotting.plot_roi(gm_mask_native, bg_img=t1w_native, cut_coords=(-20, 0, -15), vmin=0, vmax=1, dim=-1, cmap='gray', output_file='figures/t1w_gm.svg', colorbar=False, draw_cross=False, title='gm')
except Exception as e:
    print("Error plotting T1w segmentation")
    print(e)

try:
    # T1w to VFA
    # plotting.plot_anat(space_ras_path(f'anat/{prefix}_label-WM_mask.nii.gz'), cmap='gray', output_file='figures/t1w_to_dceref.svg', cut_coords=7, display_mode='z', annotate=False, colorbar=False, draw_cross=False, title='T1w to DCEref')

    # T1w to dyn
    t1w_dceref = nib.load(resolve_nifti_path(space_ras_path(f'anat/{prefix}_space-DCEref_T1w.nii.gz')))
    t1w_dceref_data = t1w_dceref.get_fdata()
    t1w_dceref_flipped = np.flip(t1w_dceref_data, axis=1)
    t1w_dceref_flipped = nib.Nifti1Image(t1w_dceref_flipped, t1w_dceref.affine, t1w_dceref.header)
    plotting.plot_anat(t1w_dceref_flipped, cmap='gray', output_file=f'figures/{prefix}_space-DCEref_T1w.svg', cut_coords=7, display_mode='z', annotate=False, colorbar=False, draw_cross=False, title='T1w to dyn')

    # flip T1w masks
    t1w_mask = nib.load(resolve_nifti_path(space_ras_path(f'anat/{prefix}_space-DCEref_label-brain_mask.nii.gz')))
    t1w_mask_data = t1w_mask.get_fdata()
    t1w_mask_flipped = np.flip(t1w_mask_data, axis=1)
    t1w_mask_flipped = nib.Nifti1Image(t1w_mask_flipped, t1w_mask.affine, t1w_mask.header)
    # nib.save(t1w_mask_flipped, space_ras_path(str(tp_dir) + '/T1_bet_mask.nii'))

    t1w_wm_mask = nib.load(resolve_nifti_path(space_ras_path(f'anat/{prefix}_space-DCEref_label-WM_mask.nii.gz')))
    t1w_wm_mask_data = t1w_wm_mask.get_fdata()
    t1w_wm_mask_flipped = np.flip(t1w_wm_mask_data, axis=1)
    t1w_wm_mask_flipped = nib.Nifti1Image(t1w_wm_mask_flipped, t1w_wm_mask.affine, t1w_wm_mask.header)
    # nib.save(t1w_wm_mask_flipped, space_ras_path(str(tp_dir) + '/T1_wm_mask.nii'))

    t1w_gm_mask = nib.load(resolve_nifti_path(space_ras_path(f'anat/{prefix}_space-DCEref_label-GM_mask.nii.gz')))
    t1w_gm_mask_data = t1w_gm_mask.get_fdata()
    t1w_gm_mask_flipped = np.flip(t1w_gm_mask_data, axis=1)
    t1w_gm_mask_flipped = nib.Nifti1Image(t1w_gm_mask_flipped, t1w_gm_mask.affine, t1w_gm_mask.header)
    # nib.save(t1w_gm_mask_flipped, space_ras_path(str(tp_dir) + '/T1_gm_mask.nii'))

    plotting.plot_roi(t1w_mask_flipped, cmap='gray', bg_img=t1w_dceref_flipped, output_file='figures/t1bet_to_dyn.svg', display_mode='z', vmin=0, vmax=1, dim=0, annotate=True, colorbar=False, draw_cross=False, title='T1w brain mask to DCEref')
    plotting.plot_roi(t1w_wm_mask_flipped, cmap='gray', bg_img=t1w_dceref_flipped, output_file='figures/t1wm_to_dyn.svg', display_mode='z', vmin=0, vmax=1, dim=0, annotate=True, colorbar=False, draw_cross=False, title='T1w wm to DCEref')
    plotting.plot_roi(t1w_gm_mask_flipped, cmap='gray', bg_img=t1w_dceref_flipped, output_file='figures/t1gm_to_dyn.svg', display_mode='z', vmin=0, vmax=1, dim=0, annotate=True, colorbar=False, draw_cross=False, title='T1w gm to DCEref')
except Exception as e:
    print("Error plotting T1w to dyn")
    print(e)

try:
    # T1 map
    t1_run_metadata = resolve_t1_report_metadata(os.getcwd(), source_dir)
    python_t1_flip_angles = t1_run_metadata.get('flip_angles_deg') or []
    python_t1_tr = t1_run_metadata.get('tr_ms')
    python_t1_backend = format_backend_usage(t1_run_metadata.get('backend_used'))

    # read txt file
    FAs = [int(round(value)) for value in python_t1_flip_angles]
    if not FAs:
        is_target_line = False
        with open(f'anat/{prefix}_space-DCEref_T1map.txt', 'r') as f:
            for line in f:
                if "User selected TE/TR/FA/TI: " in line:
                    is_target_line = True
                elif is_target_line:
                    match = re.search(r'\d+', line)
                    if match:
                        number = int(match.group())
                        FAs.append(number)
                    else:
                        is_target_line = False
        # take last set of non-repeating numbers
        FAs = FAs[-5:]

    # convert from list to string
    FA_str = [str(i) for i in FAs]
    FA_str = ', '.join(FA_str)

    # now get TR from txt file
    TR = python_t1_tr
    if TR is None:
        is_target_line = False
        with open(f'anat/{prefix}_space-DCEref_T1map.txt', 'r') as f:
            for line in f:
                if "User selected tr: " in line:
                    is_target_line = True
                elif is_target_line:
                    match = re.search(r'\d+.\d+', line)
                    if match:
                        TR = match.group()
                    else:
                        is_target_line = False

    # check if GPU was used
    GPU_T1 = python_t1_backend
    if GPU_T1 is None:
        GPU = False
        with open(f'anat/{prefix}_space-DCEref_T1map.txt', 'r') as f:
            for line in f:
                if "GPU detected" in line:
                    GPU = True
        if GPU:
            GPU_T1 = 'GPU was used'
        else:
            GPU_T1 = 'CPU was used'
except Exception as e:
    print("Error getting T1 map parameters")
    FAs = [-1, -1, -1, -1, -1]
    FA_str = 'Failed to load FAs'
    TR = -1
    GPU_T1 = 'Failed to load GPU info'
    print(e)

# A scanner-provided T1 map replaces the VFA fit, so there are no FAs or fit info to report
scanner_t1map = os.path.isfile(f'{source_dir}/anat/{prefix}_T1map.nii.gz')
if scanner_t1map:
    FAs = []
    FA_str = 'none (scanner-calculated T1 map)'
    GPU_T1 = 'T1 map provided by scanner; no VFA fit'

def t1_ms_scale(t1_data):
    """Factor that converts a T1 map to ms. Scanner maps may be in seconds; ROCKETSHIP tells
    the two apart the same way (median above 20 means ms)."""
    positive = t1_data[np.isfinite(t1_data) & (t1_data > 0)]
    return 1000.0 if positive.size and np.median(positive) <= 20 else 1.0


T1_scale = 1.0
try:
    # T1 map
    # flip T1 map
    img = nib.load(resolve_nifti_path(space_ras_path(f'anat/{prefix}_space-DCEref_T1map.nii.gz')))
    img_data = img.get_fdata()
    img_data = np.flip(img_data, axis=0)
    img_data = np.flip(img_data, axis=1)
    T1_scale = t1_ms_scale(img_data)
    t1_map_flipped = nib.Nifti1Image(img_data * T1_scale, img.affine)
    plotting.plot_anat(t1_map_flipped, cmap='gray', vmin=0, vmax=5000, output_file='figures/t1_map.svg', annotate=False, colorbar=False, draw_cross=False, title='T1 map')
except Exception as e:
    print("Error plotting T1 map")
    print(e)

# try:
# AIF
aif = nib.load(resolve_nifti_path(f'dce/{prefix}_label-AIF_T1map.nii.gz'))
aif_data = aif.get_fdata()
# img = nib.load(str(tp_dir) + '/DCE_mc.nii.gz')
try:
    img = nib.load(resolve_nifti_path(f'dce/{prefix}_desc-hmc_DCE.nii.gz'))
    img_data = img.get_fdata()
except FileNotFoundError:
    img = nib.load(resolve_nifti_path(f'{source_dir}/dce/{prefix}_DCE.nii.gz'))
    img_data = img.get_fdata()
    if img_data.shape[:3] != aif_data.shape[:3]:
        # Preprocessing removed an empty slice, so the raw series no longer matches the AIF
        img = nib.load(resolve_nifti_path(f'dce/{prefix}_desc-bfcz_DCE.nii.gz'))
        img_data = img.get_fdata()
# binarize AIF
aif_data = np.where(np.isfinite(aif_data) & (aif_data > 0), 1.0, 0.0)
# mask DCE where AIF is 1
# but first ensure that DCE and AIF have same number of dimensions
if len(aif_data.shape) < len(img_data.shape):
    aif_data = np.expand_dims(aif_data, axis=-1)
aif_data_roi = img_data * aif_data
# sum AIF data for each time point, z-slice independent
aif_voxel_count = np.count_nonzero(aif_data)
if aif_voxel_count == 0:
    raise ValueError(f'AIF mask is empty after removing NaNs for {prefix}')
aif_curve = np.sum(aif_data_roi, axis=(0, 1, 2)) / aif_voxel_count
# divide by AIF mean of timepoints before contrast agent arrival
baseline = get_baseline_from_curve(aif_curve)
aif_curve_ratio = aif_curve / baseline

aif_metric = quality_ultimate_new(aif_curve_ratio)

# plot AIF
plt.plot(aif_curve_ratio, linewidth=2)
# plt.text(0.5, 0.95, 'Voxel Baseline Avg SI: ' + str(round(baseline, 2)), transform=plt.gca().transAxes, fontsize=11, verticalalignment='top')
plt.text(0.5, 0.9, 'AIFitness: ' + str(round(aif_metric, 2)), transform=plt.gca().transAxes, fontsize=18, verticalalignment='top')
plt.title('AIF Curve', fontsize=18)
plt.xlabel('Timepoint', fontsize=18)
plt.ylabel('Normalized Signal Intensity', fontsize=18)
plt.xticks(fontsize=18)
plt.yticks(fontsize=18)
plt.savefig(f'figures/{prefix}_desc-AIF_curve.svg', bbox_inches='tight')
plt.close()

# save AIF values to file
np.savetxt('dce/AIF_values.txt', aif_curve_ratio)

# plot AIF overlay
plt.figure(figsize=(15,5), dpi=250)
plt.subplot(1,2,1)
plt.axis('off')

# rotate images
img_data = np.rot90(img_data, axes=(0,1))
aif_data = np.rot90(aif_data, axes=(0,1))

# overlay AIF mask
aif_slice = np.where(aif_data > 0)[2][0]
cmap = mcolors.LinearSegmentedColormap.from_list('custom cmap', [(0, 0, 0, 0), 'blue', 'green', 'red'])
plt.imshow(img_data[:,:,aif_slice, 5], cmap='gray')
plt.imshow(aif_data[:,:,aif_slice], cmap=cmap, alpha=1)
plt.savefig(f'figures/{prefix}_desc-AIF_overlay.svg', bbox_inches='tight')
plt.close()
# except Exception as e:
#     print("Error plotting AIF")
#     # print error
#     print(e)

if freesurfer:
    # wmparc overlay on DCE
    wmparc = nib.load(resolve_nifti_path(space_ras_path(f'anat/{prefix}_space-DCEref_seg-wmparc_dseg.nii.gz')))
    wmparc_data = wmparc.get_fdata()
    wmparc_flipped = np.flip(wmparc_data, axis=1)
    wmparc_flipped = nib.Nifti1Image(wmparc_flipped, wmparc.affine, wmparc.header)

    try:
        dce = nib.load(resolve_nifti_path(space_ras_path(f'dce/{prefix}_desc-hmc_DCEref.nii.gz')))
    except FileNotFoundError:
        dce = nib.load(resolve_nifti_path(space_ras_path(f'dce/{prefix}_DCEref.nii.gz')))
    dce_data = dce.get_fdata()
    dce_flipped = np.flip(dce_data, axis=1)
    dce_flipped = nib.Nifti1Image(dce_flipped, dce.affine, dce.header)
    # get 95% percentile of DCE
    dce_95th = np.percentile(dce_flipped.get_fdata(), 95)

    # overlay wmparc on DCE
    plt.figure(figsize=(15,5), dpi=250)
    plt.subplot(1,2,1)
    plt.axis('off')
    # rotate images
    # wmparc_data = np.rot90(wmparc_data, axes=(0,1))

    # overlay wmparc mask on DCE per region
    try:
        plotting.plot_roi(dce_flipped, bg_img=dce_flipped, output_file=f'figures/{prefix}_desc-hmc_DCEref.svg', display_mode='z', cut_coords=range(-140, -110, 10), vmin=0, vmax=dce_95th, dim=-1.55, annotate=False, colorbar=False, draw_cross=False, title='DCE', alpha=0)
        plotting.plot_roi(wmparc_flipped, bg_img=dce_flipped, output_file='figures/wmparc_overlay.svg', display_mode='z', cut_coords=range(-140, -110, 10), cmap='tab20', dim=-1.55, annotate=False, colorbar=False, draw_cross=False, title='wmparc overlay', alpha=0.7)
    except Exception as e:
        # plot with default coords
        plotting.plot_roi(dce_flipped, bg_img=dce_flipped, output_file=f'figures/{prefix}_desc-hmc_DCEref.svg', display_mode='z', vmin=0, vmax=dce_95th, dim=-1, annotate=False, colorbar=False, draw_cross=False, title='DCE', alpha=0)
        plotting.plot_roi(wmparc_flipped, bg_img=dce_flipped, output_file='figures/wmparc_overlay.svg', display_mode='z', cmap='tab20', dim=-1, annotate=False, colorbar=False, draw_cross=False, title='wmparc overlay', alpha=0.7)
    # T1 dynamic space

# get DCE parameters
def extract_value(pattern, text):
    match = re.search(pattern, text)
    if match:
        return match.group(1)
    return None

dce_run_metadata = resolve_dce_report_metadata(os.getcwd(), source_dir)
pipeline_run_path = dce_run_metadata.get('path')
python_dce_tr = dce_run_metadata.get('tr_ms')
python_dce_fa = dce_run_metadata.get('fa_deg')
python_hematocrit = dce_run_metadata.get('hematocrit')
python_snr_threshold = dce_run_metadata.get('snr_threshold')
python_relaxivity = dce_run_metadata.get('relaxivity')
python_steady_state = dce_run_metadata.get('steady_state_image')
python_blood_t1 = dce_run_metadata.get('blood_t1_sec')
python_time_resolution = dce_run_metadata.get('time_resolution_sec')
python_r2_fit = dce_run_metadata.get('r2_fit')
python_r2_raw = dce_run_metadata.get('r2_raw')
python_backend_used = dce_run_metadata.get('backend_used')
python_dce_model = dce_run_metadata.get('model')
python_dce_elapsed_time = dce_run_metadata.get('elapsed_time_sec')

log_text = ''
RUNA_log_path = 'dce/A_dceR1info.log'
RUNA_log = os.path.isfile(RUNA_log_path)
if RUNA_log:
    with open(RUNA_log_path, 'r') as file:
        log_text = file.read()
elif pipeline_run_path is None:
    log_text = ''
    print("Error getting DCE parameters from A_dceR1info.log")

tr_pattern = r"User selected TR \(ms\):\s+(\d+(\.\d+)?)"
fa_pattern = r"User selected FA \(degrees\):\s+(\d+)"
hematocrit_pattern = r"User selected hematocrit \(0 to 1.0\):\s+(\d+\.\d+)"
snr_threshold_pattern = r"User selected SNR threshold for AIF:\s+(\d+)"
relaxivity_pattern = r"User selected contrast agent R1 relaxivity \(/mM/sec\):\s+(\d+\.\d+)"
steady_state_pattern = r"User selected end of steady state time \(image number\):\s+(-?\d+)"

DCE_tr = python_dce_tr if python_dce_tr is not None else extract_value(tr_pattern, log_text)
DCE_fa = python_dce_fa if python_dce_fa is not None else extract_value(fa_pattern, log_text)
hematocrit = python_hematocrit if python_hematocrit is not None else extract_value(hematocrit_pattern, log_text)
snr_threshold = python_snr_threshold if python_snr_threshold is not None else extract_value(snr_threshold_pattern, log_text)
relaxivity = python_relaxivity if python_relaxivity is not None else extract_value(relaxivity_pattern, log_text)
steady_state = python_steady_state if python_steady_state is not None else extract_value(steady_state_pattern, log_text)
blood_t1_pattern = "Average Filtered AIF T1: "
blood_t1 = python_blood_t1

if RUNA_log:
    # get last line of log file
    with open(RUNA_log_path, 'r') as file:
        match = False
        for line in file:
            if line[:-1] == blood_t1_pattern:
                match = True
            elif match and blood_t1 is None:
                blood_t1 = line[:-1]
                match = False
        A_last_line = line
elif pipeline_run_path is not None and blood_t1 is not None:
    A_last_line = f'Loaded blood T1 from {pipeline_run_path}'
else:
    blood_t1 = 'Failed to load RUNA log'
    A_last_line = 'Failed to load RUNA log'

try:
    # now get Time Resolution from log file
    time_resolution = python_time_resolution
    r2_aif_fit = python_r2_fit
    r2_raw_values = python_r2_raw
    is_target_line = False
    B_log = 'dce/B_dcefitted_R1info.log'
    B_imported_log = 'dce/B_dceimported_R1info.log'
    if os.path.isfile(B_log):
        with open(B_log, 'r') as f:
            for line in f:
                if "User selected time resolution (sec)" in line:
                    is_target_line = True
                elif is_target_line and time_resolution is None:
                    match = re.search(r'(\d+)(.*)\d*', line)
                    if match:
                        time_resolution = match.group()
                    else:
                        is_target_line = False
    elif os.path.isfile(B_imported_log):
        with open(B_imported_log, 'r') as f:
            for line in f:
                if "User selected time resolution (sec)" in line:
                    is_target_line = True
                elif is_target_line and time_resolution is None:
                    match = re.search(r'(\d+)(.*)\d*', line)
                    if match:
                        time_resolution = match.group()
                    else:
                        is_target_line = False
    RUNB_log = os.path.isfile(B_log) or os.path.isfile(B_imported_log)
except Exception as e:
    print("Error getting DCE RUNB parameters from B_dcefitted_R1info.log")
    print(e)
    RUNB_log = False

if RUNB_log:
    def extract_r2_values(log_text):
        r2_pattern = r"Adjusted R\^2 of AIF fit = (-*\d+\.\d+)"
        r2_values = re.findall(r2_pattern, log_text)
        return r2_values

    if os.path.isfile(B_log):
        with open('dce/B_dcefitted_R1info.log', 'r') as file:
            log_text = file.read()
    elif os.path.isfile(B_imported_log):
        with open('dce/B_dceimported_R1info.log', 'r') as file:
            log_text = file.read()

    r2_values = extract_r2_values(log_text)

    if len(r2_values) >= 2:
        if r2_aif_fit is None:
            r2_aif_fit = r2_values[-2]
        if r2_raw_values is None:
            r2_raw_values = r2_values[-1]

    if os.path.isfile(B_imported_log):
        if r2_aif_fit is None:
            r2_aif_fit = 'Imported AIF'
        if r2_raw_values is None:
            r2_raw_values = 'Imported AIF'

    if r2_aif_fit is None:
        r2_aif_fit = 'Failed to load RUNB log'
    if r2_raw_values is None:
        r2_raw_values = 'Failed to load RUNB log'
else:
    r2_aif_fit = 'Failed to load RUNB log'
    r2_raw_values = 'Failed to load RUNB log'

try:
    # get GPU info
    GPU_DCE = format_backend_usage(python_backend_used)
    GPU = GPU_DCE == 'GPU was used'
    dce_model = python_dce_model
    latest_log_file = None
    rund_logs = glob.glob('dce/dce_*_fit.log')

    if (GPU_DCE is None or dce_model is None or python_dce_elapsed_time is None) and rund_logs:
        latest_log_file = max(rund_logs, key=os.path.getctime)
        latest_log_file_name = os.path.basename(latest_log_file)
        if dce_model is None:
            dce_model = latest_log_file_name.replace('dce_', '').replace('_fit.log', '')

        with open(latest_log_file, 'r') as f:
            for line in f:
                if "Gpufit detected" in line and GPU_DCE is None:
                    GPU = True

    if GPU_DCE is None:
        if GPU:
            GPU_DCE = 'GPU was used'
        else:
            GPU_DCE = 'CPU was used'
    RUND_log = latest_log_file is not None
except Exception as e:
    if pipeline_run_path is None:
        print("Error getting DCE GPU info from latest dce_*_fit.log")
        print(e)
    RUND_log = False
    if GPU_DCE is None:
        GPU_DCE = 'Failed to load GPU info'
    dce_model = 'Failed to load DCE model'

if RUND_log:
    # get RUN D time elapsed
    def extract_elapsed_time(log_text):
        elapsed_time_pattern = r"Elapsed time is (\d+\.\d+) seconds."
        match = re.search(elapsed_time_pattern, log_text)
        if match:
            return match.group(1)
        return None

    dce_elapsed_time = python_dce_elapsed_time
    if dce_elapsed_time is None:
        with open(latest_log_file, 'r') as file:
            log_text = file.read()

        dce_elapsed_time = extract_elapsed_time(log_text)
else:
    dce_elapsed_time = python_dce_elapsed_time
    if dce_elapsed_time is None:
        dce_elapsed_time = 'Failed to load RUND log'

# Ktrans

# get Ktrans mean wm and gm
ktrans_wm = nib.load(resolve_nifti_path(f'dce/{prefix}_label-WM_Ktrans.nii.gz'))
ktrans_wm_data = ktrans_wm.get_fdata()
ktrans_wm_mask = nib.load(resolve_nifti_path(f'anat/{prefix}_space-DCEref_label-WM_mask.nii.gz'))
ktrans_wm_mask_data = ktrans_wm_mask.get_fdata()
# mean_wm = np.nanmean(ktrans_wm_data[ktrans_wm_data > 0])*1000
ktrans_median_wm = np.nanmedian(ktrans_wm_data[np.logical_and(ktrans_wm_mask_data > 0, ktrans_wm_data > KTRANS_MIN_THRESHOLD)])*1000
ktrans_std_wm = np.nanstd(ktrans_wm_data[np.logical_and(ktrans_wm_mask_data > 0, ktrans_wm_data > KTRANS_MIN_THRESHOLD)])*1000

ktrans_gm = nib.load(resolve_nifti_path(f'dce/{prefix}_label-GM_Ktrans.nii.gz'))
ktrans_gm_data = ktrans_gm.get_fdata()
ktrans_gm_mask = nib.load(resolve_nifti_path(f'anat/{prefix}_space-DCEref_label-GM_mask.nii.gz'))
ktrans_gm_mask_data = ktrans_gm_mask.get_fdata()
# mean_gm = np.nanmean(ktrans_gm_data[ktrans_gm_data > 0])*1000
ktrans_median_gm = np.nanmedian(ktrans_gm_data[np.logical_and(ktrans_gm_mask_data > 0, ktrans_gm_data > KTRANS_MIN_THRESHOLD)])*1000
ktrans_std_gm = np.nanstd(ktrans_gm_data[np.logical_and(ktrans_gm_mask_data > 0, ktrans_gm_data > KTRANS_MIN_THRESHOLD)])*1000

# get T1 map median wm and gm
T1_wm = nib.load(resolve_nifti_path(f'anat/{prefix}_space-DCEref_label-WM_T1map.nii.gz'))
T1_wm_data = T1_wm.get_fdata() * T1_scale
T1_wm_median = np.median(T1_wm_data[T1_wm_data > 0])
T1_wm_std = np.std(T1_wm_data[T1_wm_data > 0])

T1_gm = nib.load(resolve_nifti_path(f'anat/{prefix}_space-DCEref_label-GM_T1map.nii.gz'))
T1_gm_data = T1_gm.get_fdata() * T1_scale
T1_gm_median = np.median(T1_gm_data[T1_gm_data > 0])
T1_gm_std = np.std(T1_gm_data[T1_gm_data > 0])

# MNI space registration
# fsl_dir = os.environ['FSLDIR']
# print(fsl_dir)
# try:
#     plotting.plot_anat(os.path.dirname(os.path.realpath(__file__)) + '/MNI152_T1_1mm_brain.nii.gz', title='MNI152_T1_1mm_brain', output_file=tp_dir + '/figures/MNI152_T1_1mm_brain.svg', colorbar=False, draw_cross=False)
#     plotting.plot_anat(tp_dir + '/t1w_MNIWarped.nii.gz', title='t1w_MNI', cut_coords=(2, -1, 20), output_file=tp_dir + '/figures/t1w_MNI.svg', colorbar=False, draw_cross=False)
#     plotting.plot_anat(source_dir + '/Ktrans_MNI.nii.gz', title='ktrans_MNI', cut_coords=(2, -1, 20), vmin=0, vmax=0.001, output_file=source_dir + '/figures/Ktrans_MNI.svg', colorbar=False, draw_cross=False)
# except Exception as e:
#     print("Error plotting MNI space registration")
#     print(e)

# if tp_dir != source_dir:
#     tp_figdir = "../"
# else:
#     tp_figdir = ""

def to_number(value):
    """Return value as a float, or None if it is missing, non-numeric or not finite."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if np.isfinite(number) else None


def fmt_number(value, digits):
    number = to_number(value)
    if number is None:
        return None
    return f'{number:.{digits}f}'


def row(label, value, unit='', digits=None, mono=False):
    """One key/value table row. Numeric values are rounded; failures show their message in place."""
    note = None
    if digits is not None:
        shown = fmt_number(value, digits)
        if shown is None and value is not None:
            note = str(value)
    elif value is None or (isinstance(value, str) and value.lower().startswith('failed')):
        shown, note = None, (None if value is None else str(value))
    else:
        shown = str(value)
    return {'label': label, 'value': shown, 'unit': unit if shown is not None else '', 'note': note, 'mono': mono}


def metric(label, value, unit='', digits=2, sub='', flag=False):
    return {'label': label, 'value': fmt_number(value, digits), 'unit': unit, 'sub': sub, 'flag': flag}


def fmt_shape(shape):
    if isinstance(shape, (tuple, list)) and shape:
        return ' × '.join(str(int(v)) for v in shape)
    return None


def fmt_zooms(zooms):
    if isinstance(zooms, (tuple, list)) and zooms:
        return ' × '.join(f'{float(v):.2f}' for v in zooms[:3])
    return None


aif_metric_value = to_number(aif_metric)
aif_flag = aif_metric_value is not None and aif_metric_value < AIFITNESS_THRESHOLD
aif_sub = f'flagged: below {AIFITNESS_THRESHOLD}' if aif_flag else f'QC threshold {AIFITNESS_THRESHOLD}'

summary_metrics = [
    metric('WM Ktrans (median)', ktrans_median_wm, '×10⁻³/min', 3),
    metric('GM Ktrans (median)', ktrans_median_gm, '×10⁻³/min', 3),
    metric('WM T1 (median)', T1_wm_median, 'ms', 0),
    metric('GM T1 (median)', T1_gm_median, 'ms', 0),
    metric('Blood T1', blood_t1, 's', 3),
    metric('AIFitness', aif_metric, '', 1, sub=aif_sub, flag=aif_flag),
]

# Values population_report.py reads back from this report (rounded as the old text report was)
def json_number(value):
    number = to_number(value)
    return None if number is None else round(number, 4)

metrics_json = json.dumps({
    'T1_wm_median': json_number(T1_wm_median),
    'T1_gm_median': json_number(T1_gm_median),
    'T1_blood': to_number(blood_t1),
    'Ktrans_wm_median': json_number(ktrans_median_wm),
    'Ktrans_gm_median': json_number(ktrans_median_gm),
    'AIFitness': json_number(aif_metric),
})

machine = ' '.join(str(v) for v in (manufacturer, MR_machine_model) if v) + (f' {field_strength}T' if to_number(field_strength) else '')

data = {
    'title': f'{subject_id} {timepoint} Report',
    'subject': subject_id,
    'session': timepoint,
    'date': date,
    'commit': commit_hash,
    'commit_short': commit_hash[:7],
    'rocketship_commit': rocketship_commit_hash,
    'rocketship_commit_short': rocketship_commit_hash[:7],
    'institute': institute,
    'machine': machine,
    'freesurfer': freesurfer,
    'summary_metrics': summary_metrics,
    'aif_metric_card': metric('AIFitness', aif_metric, '', 1, sub=aif_sub, flag=aif_flag),
    'metrics_json': metrics_json,
    'ktrans_vmax': expected_ktrans_vmax,
    'ktrans_min_threshold': f'{KTRANS_MIN_THRESHOLD:g}',
    'anatomy_rows': [
        row('Matrix', fmt_shape(dimensions)),
        row('Voxel size', fmt_zooms(voxel_size), 'mm'),
    ],
    't1_rows': [
        row('Source', 'Scanner-calculated' if scanner_t1map else 'VFA fit'),
    ] + ([] if scanner_t1map else [
        row('TR', TR, 'ms', 3),
        row('Flip angles', ', '.join(f'{fa}°' for fa in FAs) if FAs and min(FAs) > 0 else FA_str),
        row('Backend', GPU_T1),
    ]) + [
        row('WM median', T1_wm_median, 'ms', 1),
        row('WM SD', T1_wm_std, 'ms', 1),
        row('GM median', T1_gm_median, 'ms', 1),
        row('GM SD', T1_gm_std, 'ms', 1),
    ],
    'runa_rows': [
        row('Repetition time', DCE_tr, 'ms', 3),
        row('Flip angle', DCE_fa, '°', 1),
        row('Hematocrit', hematocrit, '', 2),
        row('SNR threshold', snr_threshold, '', 1),
        row('Relaxivity', relaxivity, '/mM/s', 2),
        row('Blood T1', blood_t1, 's', 3),
        row('Source', A_last_line.strip(), mono=True),
    ],
    'runb_rows': [
        row('Time resolution', time_resolution, 's', 3),
        row('AIF fit R² (fitted)', r2_aif_fit, '', 4),
        row('AIF fit R² (raw)', r2_raw_values, '', 4),
    ],
    'rund_rows': [
        row('Model', dce_model),
        row('Backend', GPU_DCE),
        row('Elapsed time', dce_elapsed_time, 's', 2),
    ],
    'ktrans_rows': [
        row('WM median', ktrans_median_wm, '×10⁻³/min', 3),
        row('WM SD', ktrans_std_wm, '×10⁻³/min', 3),
        row('GM median', ktrans_median_gm, '×10⁻³/min', 3),
        row('GM SD', ktrans_std_gm, '×10⁻³/min', 3),
    ],
    'ktrans': '../figures/ktrans.svg',
    'T1w': '../figures/t1w.svg',
    'mask_figures': [
        {'src': '../figures/t1w_mask.svg', 'caption': 'Brain mask'},
        {'src': '../figures/t1w_wm.svg', 'caption': 'White matter segmentation'},
        {'src': '../figures/t1w_gm.svg', 'caption': 'Gray matter segmentation'},
    ],
    'T1w_to_DCEref': f'../figures/{prefix}_space-DCEref_T1w.svg',
    'T1_map': '../figures/t1_map.svg',
    'displacements': '../figures/displacements.svg',
    'AIF_mask': f'../figures/{prefix}_label-AIF_mask.svg',
    'AIF_curve': f'../figures/{prefix}_label-AIF_desc-resampled_mask.svg',
    'AIF_overlay': f'../figures/{prefix}_desc-AIF_overlay.svg',
    'AIF_graph': f'../figures/{prefix}_desc-AIF_curve.svg',
    'DCEref': f'../figures/{prefix}_desc-hmc_DCEref.svg',
    'wmparc_overlay': '../figures/wmparc_overlay.svg',
    't1w_bet_dyn': '../figures/t1bet_to_dyn.svg',
    't1w_wm_dyn': '../figures/t1wm_to_dyn.svg',
    't1w_gm_dyn': '../figures/t1gm_to_dyn.svg',
    'DCE_AIF_fit': '../figures/dceAIF_fitting.png',
    'DCE_AIF_timecurve': '../figures/dce_timecurves.png',
    'ktrans_zeros': f'../figures/{prefix}_desc-zeros.png',
    'ktrans_analysis': f'../figures/{prefix}_desc-analysis.png',
}

# VFA normalization figures, one per flip angle
data['vfa_figures'] = [
    {'label': f'Flip angle {fa}°', 'src': f'../figures/{prefix}_flip-{i + 1:02d}_space-DCEref_desc-bfcz_VFA.svg'}
    for i, fa in enumerate(FAs)
]

output = template.render(data)

# write html to file
with open(f'reports/{prefix}_desc-casereport.html', 'w') as f:
    f.write(output)

print(f'Report generated in reports/{prefix}_desc-casereport.html')
