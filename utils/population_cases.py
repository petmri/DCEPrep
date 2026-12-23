"""Reads everything the population report needs to know about one session."""
import datetime
import json
import os
from dataclasses import dataclass, field

import nibabel as nib
import numpy as np

from utils.case_report_metrics import read_case_report_metrics
from utils.constants import AIFITNESS_THRESHOLD, KTRANS_MIN_THRESHOLD, MOTION_THRESHOLD
from utils.freesurfer_stats import REGIONS, THICKNESS_COLUMNS, VOLUME_COLUMNS, read_freesurfer_stats
from utils.nifti import first_existing_nifti_path
from utils.run_metadata import resolve_dce_report_metadata

# Written to the spreadsheet where a number could not be read. Cohort statistics skip it.
MISSING = -1

INCLUDED, EXCLUDED, FAILED, NO_RAWDATA = 'included', 'excluded', 'failed', 'missing'

AIF_T1_THRESHOLD = 400   # AIF T1 map voxels above this (ms) are in the AIF mask
AIF_CURVE_FRAMES = 40    # frames kept for the AIF figure
MATLAB_AIF_FRAMES = 64   # only curves this long go into the average exported for MATLAB
MATLAB_AIF_PEAK = 5      # frame the peak is moved to in that average

KTRANS_REGION_COLUMNS = [f'Ktrans_{region.key}_median' for region in REGIONS]
VP_REGION_COLUMNS = [f'Vp_{region.key}_median' for region in REGIONS]

# JSON sidecar field behind each scanner/demographics column
SIDECAR_FIELDS = {
    'Manufacturer': 'Manufacturer',
    'Field_strength': 'MagneticFieldStrength',
    'Machine': 'ManufacturersModelName',
    'Institution': 'InstitutionName',
    'Sex': 'PatientSex',
    'Age': 'PatientAge',
    'TE': 'EchoTime',
}


class CaseError(Exception):
    """This session cannot be included. The message is the reason shown in the report."""


@dataclass
class Case:
    subject: str
    session: str
    status: str = FAILED
    reason: str = ''
    flags: list = field(default_factory=list)   # 'motion' and/or 'AIFitness' for excluded sessions
    values: dict = field(default_factory=dict)  # spreadsheet columns; empty if processing stopped early
    aif_curve: np.ndarray = None
    matlab_aif_curve: np.ndarray = None

    @property
    def entry(self):
        return f'{self.subject}_{self.session}'


@dataclass(frozen=True)
class StudyPaths:
    deriv_dir: str
    suffix: str  # '' or '-<comparison name>'

    @property
    def dceprep_dir(self):
        return os.path.join(self.deriv_dir, f'dceprep{self.suffix}')

    def case_dir(self, case):
        return os.path.join(self.dceprep_dir, case.subject, case.session)

    def case_file(self, case, folder, ending):
        return os.path.join(self.case_dir(case), folder, f'{case.entry}_{ending}')

    def case_report(self, case):
        return self.case_file(case, 'reports', 'desc-casereport.html')

    def raw_dir(self, case):
        return os.path.join(self.deriv_dir, '../sourcedata/raw', case.subject, case.session)

    def freesurfer_stats_dir(self, case):
        return os.path.join(self.deriv_dir, 'freesurfer', case.subject, case.session, 'stats')


def missing_rawdata(raw_dir, entry):
    """Names of the required raw files this session does not have."""
    def exists(name):
        return os.path.exists(os.path.join(raw_dir, name))

    missing = []
    # A scanner T1 map replaces both the VFAs and (if absent) the T1w
    if not exists(f'anat/{entry}_T1map.nii.gz'):
        if not exists(f'anat/{entry}_T1w.nii.gz'):
            missing.append(f'anat/{entry}_T1w.nii.gz')
        anat_dir = os.path.join(raw_dir, 'anat')
        names = os.listdir(anat_dir) if os.path.isdir(anat_dir) else []
        if not any(n.startswith(entry) and '_VFA' in n and n.endswith('.nii.gz') for n in names):
            missing.append('anat/*_VFA.nii.gz')
    if not exists(f'dce/{entry}_DCE.nii.gz'):
        missing.append(f'dce/{entry}_DCE.nii.gz')
    return missing


def read_sidecar(paths):
    """Scanner and demographics columns from the first JSON sidecar in `paths` that exists."""
    columns = [*SIDECAR_FIELDS, 'Scan_Date', 'Coil']
    path = next((p for p in paths if os.path.exists(p)), None)
    try:
        if path is None:
            raise FileNotFoundError(paths[0])
        with open(path, 'r') as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        print(f'Error reading JSON sidecar: {e}')
        return dict.fromkeys(columns, 'json read error')

    values = {column: data.get(name, 'json field error') for column, name in SIDECAR_FIELDS.items()}
    values['Coil'] = data.get('ReceiveCoilName', data.get('CoilString', 'json field error'))
    values['Scan_Date'] = 'json field error'
    if 'AcquisitionDateTime' in data:
        try:
            values['Scan_Date'] = datetime.datetime.strptime(data['AcquisitionDateTime'].split('T')[0], '%Y-%m-%d')
        except (AttributeError, ValueError):
            values['Scan_Date'] = 'json read error'
    return values


def read_aif_curves(dce, aif_t1map):
    """AIF signal relative to the first frame, plus the peak-aligned version exported for MATLAB."""
    mask = aif_t1map > AIF_T1_THRESHOLD
    if not mask.any():
        raise CaseError('AIF mask is empty')
    curve = dce[mask].mean(axis=0)
    if not np.isfinite(curve).all() or curve[0] == 0:
        raise CaseError('AIF curve is not valid')
    curve = curve / curve[0]

    # Short acquisitions are extended with the mean of their last frames
    padding = max(0, AIF_CURVE_FRAMES - curve.size)
    padded = np.pad(curve, (0, padding), constant_values=curve[-7:].mean())

    matlab_curve = None
    if curve.size == MATLAB_AIF_FRAMES:
        matlab_curve = np.roll(curve, -np.argmax(curve))
        matlab_curve[-MATLAB_AIF_PEAK:] = 1
        matlab_curve = np.roll(matlab_curve, MATLAB_AIF_PEAK)
    return padded[:AIF_CURVE_FRAMES], matlab_curve


def read_lines(path):
    with open(path, 'r') as f:
        return f.readlines()


def read_run_a_log(path):
    """TR (ms), flip angle (degrees) and number of frames from the MATLAB stage A log."""
    values = {}
    lines = read_lines(path)
    for i, line in enumerate(lines):
        if 'User selected TR (ms):' in line:
            values['TR'] = float(lines[i + 1])
        elif 'User selected FA (degrees):' in line:
            values['Flip_angle'] = float(lines[i + 1])
        elif 'time points = ' in line:
            values['n_reps'] = int(line.split(' ')[-1])
    return values


def read_run_b_log(path):
    """Time resolution, AIF fit R^2 and mean AIF concentration from the MATLAB stage B log."""
    values = {}
    lines = read_lines(path)
    for i, line in enumerate(lines):
        if 'User selected time resolution (sec)' in line:
            values['Time_resolution'] = float(lines[i + 1])
        elif 'Adjusted R^2 of AIF fit = ' in line:
            values.setdefault('aif_fitted_r2', float(line.split()[-1]))
        elif 'AIF mmol:' in line:
            block = lines[i + 1:]
            end = next(block.index(marker) for marker in ('MAT results saved to: \n', 'Finished B\n') if marker in block)
            numbers = [float(v) for row in block[:end - 1] for v in row[2:-2].split()]
            # The washout: the last third of the curve
            values['aif_mmol'] = np.mean(numbers[int(len(numbers) * 0.66):])
            break
    return values


def read_acquisition(paths, case):
    """Acquisition and AIF fit values: the pipeline JSON first, the MATLAB logs where it has none."""
    metadata = resolve_dce_report_metadata(paths.case_dir(case))
    values = {
        'TR': metadata['tr_ms'],
        'Flip_angle': metadata['fa_deg'],
        'n_reps': metadata['n_timepoints_output'],
        'Time_resolution': metadata['time_resolution_sec'],
        'aif_fitted_r2': metadata['r2_fit'],
        'aif_mmol': None,
    }

    dce_dir = os.path.join(paths.case_dir(case), 'dce')
    run_b_logs = [os.path.join(dce_dir, name) for name in ('B_dcefitted_R1info.log', 'B_dceimported_R1info.log')]
    logs = [(os.path.join(dce_dir, 'A_dceR1info.log'), read_run_a_log),
            (next((p for p in run_b_logs if os.path.isfile(p)), None), read_run_b_log)]
    for path, reader in logs:
        if path is None or not os.path.isfile(path):
            continue
        try:
            for key, value in reader(path).items():
                if values[key] is None:
                    values[key] = value
        except (OSError, ValueError, IndexError, StopIteration) as e:
            print(f'Error reading {path}: {e!r}')

    for key in ('TR', 'Flip_angle', 'n_reps', 'aif_mmol'):
        if values[key] is None:
            values[key] = MISSING
    return values, metadata['blood_t1_sec']


def read_max_displacement(path):
    try:
        for line in read_lines(path):
            if 'Max displacement' in line:
                return float(line.split(':')[-1].split('mm')[0])
        print(f'No displacement in {path}')
    except (OSError, ValueError) as e:
        print(f'Error reading {path}: {e}')
    return MISSING


def read_tissue_metrics(path):
    """Tissue medians and AIFitness, as written in the case report."""
    try:
        return read_case_report_metrics(path)
    except (OSError, ValueError) as e:
        print(f'Error reading {path}: {e}')
        return dict.fromkeys(('T1_wm_median', 'T1_gm_median', 'T1_blood', 'Ktrans_wm_median', 'Ktrans_gm_median',
                              'AIFitness'), MISSING)


def region_medians(ktrans, vp, wmparc):
    """Median Ktrans (10^-3/min) and Vp per region, over voxels with a meaningful Ktrans."""
    valid = ktrans > KTRANS_MIN_THRESHOLD
    values = {}
    for region in REGIONS:
        voxels = np.isin(wmparc, region.labels) & valid
        empty = not voxels.any()
        values[f'Ktrans_{region.key}_median'] = np.nan if empty else np.nanmedian(ktrans[voxels] * 1000)
        values[f'Vp_{region.key}_median'] = np.nan if empty else np.nanmedian(vp[voxels])
    return values


def approximate_snr(dce, ktrans, wmparc):
    """Mean thalamus signal over the SD of the difference between the last two frames."""
    labels = next(region.labels for region in REGIONS if region.key == 'Thalamus')
    signal = dce[np.isin(wmparc, labels) & (ktrans > KTRANS_MIN_THRESHOLD)]
    if signal.size == 0 or signal.shape[1] < 2:
        return MISSING
    noise = np.std(signal[:, -1] - signal[:, -2])
    return signal.mean() / noise if noise > 0 else MISSING


def load_map(path, name):
    try:
        return nib.load(path).get_fdata()
    except Exception as e:
        print(f'Error reading {path}: {e}')
        raise CaseError(f'{name} is missing or unreadable') from e


def manual_aif_status(path, use_manual_aif):
    if not os.path.isfile(path):
        return 'AUTO'
    return 'MANUAL' if use_manual_aif else 'OMITTED'


def quality_flags(values):
    flags = []
    if values['max_disp'] > MOTION_THRESHOLD:
        flags.append('motion')
    # Written so that an unavailable (NaN) AIFitness is flagged too
    if not values['AIFitness'] >= AIFITNESS_THRESHOLD:
        flags.append('AIFitness')
    return flags


def _fill_case(case, paths, use_manual_aif):
    raw_dir = paths.raw_dir(case)
    dce_sidecar = os.path.join(raw_dir, f'dce/{case.entry}_DCE.json')

    missing_files = missing_rawdata(raw_dir, case.entry)
    if missing_files:
        case.status = NO_RAWDATA
        case.reason = f"no raw {', '.join(missing_files)}"
        case.values = read_sidecar([dce_sidecar, os.path.join(raw_dir, f'anat/{case.entry}_T1w.json')])
        case.values.update(dict.fromkeys(('TR', 'Time_resolution', 'Flip_angle', 'n_reps'), 'not available'))
        case.values['Missing_files'] = missing_files
        return

    dce_path = paths.case_file(case, 'dce', 'desc-bfcz_DCE.nii.gz')
    aif_path = paths.case_file(case, 'dce', 'label-AIF_T1map.nii.gz')
    dce = load_map(dce_path, 'preprocessed DCE')
    case.aif_curve, case.matlab_aif_curve = read_aif_curves(dce, load_map(aif_path, 'AIF T1 map'))
    ktrans = load_map(paths.case_file(case, 'dce', 'Ktrans.nii.gz'), 'Ktrans map')
    vp = load_map(first_existing_nifti_path(paths.case_file(case, 'dce', 'Vp.nii'),
                                            paths.case_file(case, 'dce', 'vp.nii')), 'Vp map')

    values = dict.fromkeys(['Approximate_SNR', *KTRANS_REGION_COLUMNS, *VP_REGION_COLUMNS,
                            *VOLUME_COLUMNS, *THICKNESS_COLUMNS], MISSING)
    values.update(read_sidecar([dce_sidecar]))
    values.update(read_tissue_metrics(paths.case_report(case)))
    acquisition, blood_t1 = read_acquisition(paths, case)
    values.update(acquisition)
    if blood_t1 is not None:
        values['T1_blood'] = blood_t1
    values['max_disp'] = read_max_displacement(paths.case_file(case, 'dce', 'desc-hmc_maxdisp.txt'))
    values['manual_aif_status'] = manual_aif_status(paths.case_file(case, 'dce', 'label-AIF_mask.nii.gz'), use_manual_aif)
    case.values = values

    wmparc_path = paths.case_file(case, 'anat', 'space-DCEref_seg-wmparc_dseg.nii.gz')
    if not os.path.isfile(wmparc_path):
        raise CaseError('anat/wmparc does not exist')
    wmparc = load_map(wmparc_path, 'anat/wmparc')
    try:
        values.update(read_freesurfer_stats(paths.freesurfer_stats_dir(case), MISSING))
    except FileNotFoundError as e:
        raise CaseError('stats files are missing') from e
    except Exception as e:
        print(f'Error reading FreeSurfer stats for {case.entry}: {e!r}')
        raise CaseError('stats error') from e

    values.update(region_medians(ktrans, vp, wmparc))
    values['Approximate_SNR'] = approximate_snr(dce, ktrans, wmparc)

    case.flags = quality_flags(values)
    case.status = EXCLUDED if case.flags else INCLUDED
    if case.flags:
        case.reason = 'AUTO: ' + ', '.join(case.flags)


def load_case(subject, session, paths, use_manual_aif):
    """Never raises: a session that cannot be read comes back as failed, with the reason."""
    case = Case(subject, session)
    try:
        _fill_case(case, paths, use_manual_aif)
    except CaseError as e:
        case.reason = str(e)
    except Exception as e:
        case.reason = f'unexpected error: {e!r}'
    if case.status in (FAILED, NO_RAWDATA):
        print(f'{case.entry}: {case.reason}')
    return case
