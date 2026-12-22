"""Check what dropping the DCE bias correction and Z-slice normalization can change.

Both steps scaled each voxel by a factor that is constant over time. That cancels in a voxel's
own S(t)/S(baseline), but not in quantities averaged over raw signal. For sessions preprocessed
by an older DCEPrep, which kept both the scaled (desc-bfcz_DCE) and unscaled (desc-hmc_DCE)
series, this compares the baseline end ROCKETSHIP detects, the baseline-normalized AIF curve,
and the thalamus SNR of population_report.py.

Reads only. Prints totals, never per-session values.

    $ROCKETSHIP_PATH/.venv/bin/python scripts/validation/dce_scaling_check.py -n 30 DERIV_DIR...

DERIV_DIR is a pipeline output folder holding sub-*/ses-*.
"""
import argparse
import glob
import os
import random
import sys
from collections import Counter
from multiprocessing import Pool

import nibabel as nib
import numpy as np

sys.path.insert(0, os.path.join(os.environ['ROCKETSHIP_PATH'], 'python'))
from dce_pipeline import _tv_baseline_end  # noqa: E402

THALAMUS_LABELS = (10, 49)


def load(path):
    return np.asanyarray(nib.load(path).dataobj)


def snr(series):
    return series.mean() / np.std(series[:, -1] - series[:, -2])


def check(session):
    """Return a dict of measurements, or the reason the session was skipped."""
    prefix = '_'.join(session.rstrip('/').split('/')[-2:])
    dce = f'{session}/dce/{prefix}'
    paths = [f'{dce}_desc-bfcz_DCE.nii.gz', f'{dce}_desc-hmc_DCE.nii.gz', f'{dce}_desc-AIF_T1map.nii.gz']
    if not all(os.path.exists(p) for p in paths):
        return 'missing files'
    try:
        scaled, raw, aif_t1 = (load(p) for p in paths)
    except Exception as e:
        return type(e).__name__
    if scaled.shape != raw.shape or aif_t1.shape != raw.shape[:3]:
        return 'shape mismatch'

    aif = aif_t1 > 400  # as in population_report.py
    s, r = scaled[aif].T.astype(float), raw[aif].T.astype(float)
    ok = (s > 0).all(0) & (r > 0).all(0)
    s, r = s[:, ok], r[:, ok]
    if s.shape[1] < 2:
        return 'fewer than 2 AIF voxels'
    factor = s / r
    voxel_factor = factor.mean(0)
    s_curve, r_curve = s.mean(1), r.mean(1)
    s_curve, r_curve = s_curve / s_curve[0], r_curve / r_curve[0]
    out = {
        'time_cv': np.median(factor.std(0) / voxel_factor),
        'voxel_cv': voxel_factor.std() / voxel_factor.mean(),
        'slices': len(np.unique(np.where(aif)[2])),
        'baseline_shift': _tv_baseline_end(r)['end_ss_1b'] - _tv_baseline_end(s)['end_ss_1b'],
        'curve_diff': np.abs(s_curve - r_curve).max() / s_curve.max(),
        'snr_ratio': np.nan,
    }
    wmparc = f'{session}/anat/{prefix}_space-DCEref_desc-wmparc.nii.gz'
    if os.path.exists(wmparc):
        labels = load(wmparc)
        thalamus = np.isin(labels, THALAMUS_LABELS)
        if labels.shape == aif.shape and thalamus.sum() > 50:
            out['snr_ratio'] = snr(raw[thalamus].astype(float)) / snr(scaled[thalamus].astype(float))
    return out


def report(name, results):
    good = [x for x in results if isinstance(x, dict)]
    print(f'== {name}: {len(good)} sessions, skipped {dict(Counter(x for x in results if isinstance(x, str)))}')
    if not good:
        return
    col = {k: np.array([x[k] for x in good], float) for k in good[0]}
    print(f"factor varies over time by (max CV)          {col['time_cv'].max():.1e}")
    print(f"factor varies across AIF voxels by (CV)      median {np.median(col['voxel_cv']):.4f}, max {col['voxel_cv'].max():.4f}")
    print(f"AIFs spanning more than one slice            {int((col['slices'] > 1).sum())}")
    print(f"baseline end changed (frames: sessions)      {dict(Counter(int(v) for v in col['baseline_shift']))}")
    print(f"largest AIF curve difference (of peak)       median {np.median(col['curve_diff']):.4f}, max {col['curve_diff'].max():.4f}")
    ratio = col['snr_ratio'][np.isfinite(col['snr_ratio'])]
    if ratio.size:
        print(f"thalamus SNR, unscaled/scaled (n={ratio.size})        median {np.median(ratio):.3f}, range {ratio.min():.3f}-{ratio.max():.3f}")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('deriv_dirs', nargs='+')
    parser.add_argument('-n', type=int, default=30, help='sessions per folder (default 30)')
    parser.add_argument('--seed', type=int, default=1)
    parser.add_argument('--jobs', type=int, default=12)
    args = parser.parse_args()

    everything = []
    with Pool(args.jobs) as pool:
        for folder in args.deriv_dirs:
            sessions = sorted(glob.glob(os.path.join(folder, 'sub-*/ses-*')))
            random.Random(args.seed).shuffle(sessions)
            results = pool.map(check, sessions[:args.n], chunksize=1)
            report(folder, results)
            everything += results
    if len(args.deriv_dirs) > 1:
        report('all', everything)
