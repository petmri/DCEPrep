"""Compare two population report runs, e.g. two DCE_all.sh -C variants of the same dataset.

Usage: compare_reports.py A.xlsx B.xlsx [--names NAME_A NAME_B] [-o OUTPUT.html]

Reads the dataset_ktrans*.xlsx spreadsheets that population_report.py writes, and writes one self-contained HTML
page. Differences are always B minus A.
"""
import argparse
import base64
import datetime
import io
import os
import re
import sys
from dataclasses import dataclass

import jinja2
import matplotlib
matplotlib.use('Agg')
import numpy as np
import pandas as pd
from scipy import stats

REPO_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), '..'))
if REPO_DIR not in sys.path:
    sys.path.insert(0, REPO_DIR)

from utils import population_figures as figures
from utils.freesurfer_stats import REGIONS
from utils.population_cases import MISSING, Case, StudyPaths

# Spreadsheet sheet -> status shown in the report
SHEETS = {'Success': 'included', 'Pre-Exclude': 'excluded', 'Fail': 'failed', 'Missing': 'no raw data'}
ABSENT = 'not in this run'
LARGEST_CHANGES = 10

# (label, spreadsheet column, unit, decimals)
KTRANS_UNIT = '×10⁻³/min'
TISSUE_METRICS = [
    ('White matter Ktrans', 'Ktrans_wm_median', KTRANS_UNIT, 3),
    ('Gray matter Ktrans', 'Ktrans_gm_median', KTRANS_UNIT, 3),
    ('White matter T1', 'T1_wm_median', 'ms', 0),
    ('Gray matter T1', 'T1_gm_median', 'ms', 0),
    ('Blood T1', 'T1_blood', 's', 3),
    ('AIFitness', 'AIFitness', '', 1),
    ('AIF fit R²', 'aif_fitted_r2', '', 4),
    ('Approximate SNR', 'Approximate_SNR', '', 1),
    ('Maximum displacement', 'max_disp', 'mm', 2),
]
METRIC_GROUPS = [
    ('Tissue', 'Tissue and quality', TISSUE_METRICS),
    ('RegionalKtrans', f'Regional Ktrans ({KTRANS_UNIT})',
     [(region.label, f'Ktrans_{region.key}_median', '', 3) for region in REGIONS]),
    ('RegionalVp', 'Regional Vp', [(region.label, f'Vp_{region.key}_median', '', 4) for region in REGIONS]),
    ('Volumes', 'Regional volume (mm³)', [(region.label, region.volume_key, '', 0) for region in REGIONS]),
]
SETTINGS = [('Scanner', 'Machine'), ('TR', 'TR'), ('Flip angle', 'Flip_angle'), ('Time resolution', 'Time_resolution'),
            ('TE', 'TE'), ('Frames', 'n_reps'), ('AIF selection', 'manual_aif_status')]


@dataclass
class Run:
    path: str
    name: str
    values: pd.DataFrame  # included sessions only
    status: dict          # entry -> status, for every session in the spreadsheet
    reason: dict          # entry -> why it is not included

    def numbers(self, column):
        """One column as numbers. Placeholders for missing values become NaN."""
        if column not in self.values:
            return pd.Series(np.nan, index=self.values.index)
        values = pd.to_numeric(self.values[column], errors='coerce')
        return values.where(np.isfinite(values) & (values != MISSING))


def run_name(path):
    """'noMC' from dataset_ktrans-noMC_2026-01-31.xlsx, 'standard' if it is not a comparison run; and the date."""
    match = re.fullmatch(r'dataset_ktrans(?:-(.+))?_(\d{4}-\d\d-\d\d)\.xlsx', os.path.basename(path))
    if not match:
        return os.path.splitext(os.path.basename(path))[0], ''
    return match[1] or 'standard', match[2]


def default_names(paths):
    names, dates = zip(*map(run_name, paths))
    if names[0] != names[1]:
        return list(names)
    if dates[0] != dates[1]:
        return [f'{name} {date}' for name, date in zip(names, dates)]
    return [f'{names[0]} (A)', f'{names[1]} (B)']


def load_run(path, name):
    try:
        sheets = pd.read_excel(path, sheet_name=None, index_col=0)
    except (OSError, ValueError) as e:
        sys.exit(f'Could not read {path}: {e}')
    if 'Success' not in sheets:
        sys.exit(f'{path} has no "Success" sheet. Is it a dataset_ktrans spreadsheet?')
    status, reason = {}, {}
    for sheet, label in SHEETS.items():
        if sheet not in sheets:
            continue
        frame = sheets[sheet]
        status.update(dict.fromkeys(frame.index, label))
        column = 'Missing_files' if sheet == 'Missing' else 'reason'
        if sheet != 'Success' and column in frame:
            reason.update(frame[column].fillna('').astype(str))
    return Run(path, name, sheets['Success'], status, reason)


# ---------- Comparisons ----------

def number(value, digits, signed=False):
    if value is None or not np.isfinite(value):
        return None
    text = f'{value:+.{digits}f}' if signed else f'{value:.{digits}f}'
    # Do not print a rounded zero as -0.00
    return text.lstrip('+-') if float(text) == 0 else text


def paired_values(a, b, column):
    pairs = pd.concat([a.numbers(column), b.numbers(column)], axis=1, keys=['a', 'b'], join='inner').dropna()
    return pairs['a'].to_numpy(float), pairs['b'].to_numpy(float)


def mean_interval(values):
    """Mean and half-width of its 95% confidence interval (NaN for fewer than two values)."""
    if values.size < 2:
        return (values.mean() if values.size else np.nan), np.nan
    return values.mean(), stats.t.ppf(0.975, values.size - 1) * values.std(ddof=1) / np.sqrt(values.size)


def paired_row(a, b, metric):
    label, column, unit, digits = metric
    x, y = paired_values(a, b, column)
    row = {'label': label, 'unit': unit, 'n': x.size}
    if not x.size:
        return row
    difference = y - x
    mean, half_width = mean_interval(difference)
    row.update(a=number(np.median(x), digits), b=number(np.median(y), digits), difference=number(mean, digits, True),
               percent=number(100 * mean / x.mean(), 1, True) if x.mean() else None)
    if x.size > 1:
        spread = 1.96 * difference.std(ddof=1)
        row['interval'] = f'{number(mean - half_width, digits, True)} to {number(mean + half_width, digits, True)}'
        row['agreement'] = f'{number(mean - spread, digits, True)} to {number(mean + spread, digits, True)}'
        # Rounding noise in a constant column would otherwise give a meaningless correlation
        if min(np.ptp(x), np.ptp(y)) > 1e-9:
            row['r'] = number(np.corrcoef(x, y)[0, 1], 3)
    return row


def cohort_row(a, b, metric):
    label, column, unit, digits = metric
    row = {'label': label, 'unit': unit, 'runs': []}
    for run in (a, b):
        values = run.numbers(column).dropna()
        row['runs'].append({'n': values.size,
                            'median': number(values.median(), digits), 'mean': number(values.mean(), digits),
                            'sd': number(values.std(ddof=0), digits)})
    return row


def percent_differences(a, b):
    """(region, mean % difference, half-width of the 95% CI) for regional Ktrans, relative to the mean of A."""
    rows = []
    for region in REGIONS:
        x, y = paired_values(a, b, f'Ktrans_{region.key}_median')
        if x.size:
            mean, half_width = mean_interval(y - x)
            rows.append((region.label, 100 * mean / x.mean(), 100 * half_width / x.mean()))
    return rows


def changed_settings(a, b, shared):
    """How many shared sessions have a different acquisition value in the two runs."""
    rows = []
    for label, column in SETTINGS:
        if column not in a.values or column not in b.values:
            continue
        x, y = a.values.loc[shared, column], b.values.loc[shared, column]
        both_numeric = pd.api.types.is_numeric_dtype(x) and pd.api.types.is_numeric_dtype(y)
        same = pd.Series(np.isclose(x, y, equal_nan=True), index=x.index) if both_numeric else (
            x.astype(str) == y.astype(str))
        if not same.all():
            first = same.idxmin()
            rows.append({'label': label, 'n': int((~same).sum()), 'example': f'{x[first]} → {y[first]}'})
    return rows


def report_linker(run, output_dir):
    """Returns entry -> link to its case report, if the spreadsheet is still inside its derivatives folder."""
    folder = os.path.dirname(os.path.abspath(run.path))
    deriv_dir, separator, name = folder.rpartition(f'{os.sep}spreadsheets')
    paths = StudyPaths(deriv_dir, f'-{name.strip(os.sep)}' if name.strip(os.sep) else '') if separator else None

    def link(entry):
        if paths is None or '_' not in entry:
            return None
        report = paths.case_report(Case(*entry.split('_', 1)))
        return os.path.relpath(report, output_dir).replace(os.sep, '/') if os.path.exists(report) else None
    return link


def largest_changes(a, b, links):
    """Sessions whose gray matter Ktrans changed most."""
    gm, wm = ((b.numbers(column) - a.numbers(column)).dropna() for column in ('Ktrans_gm_median', 'Ktrans_wm_median'))
    rows = []
    for entry in gm.abs().sort_values(ascending=False, kind='stable').index[:LARGEST_CHANGES]:
        if gm[entry] == 0:
            break
        rows.append({'entry': entry, 'links': [link(entry) for link in links],
                     'a': number(a.numbers('Ktrans_gm_median')[entry], 3),
                     'b': number(b.numbers('Ktrans_gm_median')[entry], 3),
                     'gm': number(gm[entry], 3, True), 'wm': number(wm.get(entry, np.nan), 3, True)})
    return rows


def status_changes(a, b, links):
    rows = []
    for entry in sorted(set(a.status) | set(b.status)):
        statuses = [run.status.get(entry, ABSENT) for run in (a, b)]
        if statuses[0] != statuses[1]:
            rows.append({'entry': entry, 'runs': [
                {'status': status, 'reason': run.reason.get(entry, ''), 'link': link(entry)}
                for run, status, link in zip((a, b), statuses, links)]})
    return rows


# ---------- Page ----------

def embed(draw, *arguments):
    """Draw a figure into a data URI, so the page can be moved or sent as one file."""
    buffer = io.BytesIO()
    draw(buffer, *arguments)
    return 'data:image/png;base64,' + base64.b64encode(buffer.getvalue()).decode('ascii')


def default_output(a, b):
    folder = os.path.dirname(os.path.abspath(a.path))
    deriv_dir, separator, _ = folder.rpartition(f'{os.sep}spreadsheets')
    folder = os.path.join(deriv_dir, 'reports', 'comparisons') if separator else os.getcwd()
    names = [re.sub(r'[^\w.-]+', '-', run.name).strip('-') for run in (a, b)]
    return os.path.join(folder, f'compare_{names[0]}_vs_{names[1]}_{datetime.date.today()}.html')


def render(a, b, output):
    output_dir = os.path.dirname(os.path.abspath(output))
    links = [report_linker(run, output_dir) for run in (a, b)]
    shared = a.values.index.intersection(b.values.index)
    names = (a.name, b.name)

    pictures = {}
    regions = [(region.label, *(run.numbers(f'Ktrans_{region.key}_median').dropna().to_numpy() for run in (a, b)))
               for region in REGIONS]
    if any(x.size or y.size for _, x, y in regions):
        pictures['regions'] = embed(figures.save_region_comparison, regions, names)
    for tissue in ('wm', 'gm'):
        x, y = paired_values(a, b, f'Ktrans_{tissue}_median')
        if x.size > 1:
            pictures[f'agreement_{tissue}'] = embed(figures.save_agreement, x, y, names)
    percent = percent_differences(a, b)
    if percent and len(shared) > 1:
        pictures['percent'] = embed(figures.save_percent_differences, percent, names)

    environment = jinja2.Environment(loader=jinja2.FileSystemLoader(os.path.join(REPO_DIR, 'templates')),
                                     autoescape=True, trim_blocks=True, lstrip_blocks=True)
    labels = [*SHEETS.values()]
    return environment.get_template('compare_template.html').render(
        title=f'{a.name} vs {b.name}',
        names=names,
        files=[os.path.basename(run.path) for run in (a, b)],
        date=f'{datetime.datetime.now():%Y-%m-%d %H:%M:%S}',
        shared=len(shared),
        counts=[{'label': label, 'runs': [list(run.status.values()).count(label) for run in (a, b)]} for label in labels],
        headline=[paired_row(a, b, metric) for metric in TISSUE_METRICS[:2]],
        paired=[(key, title, [paired_row(a, b, metric) for metric in metrics]) for key, title, metrics in METRIC_GROUPS],
        cohort=[(title, [cohort_row(a, b, metric) for metric in metrics]) for _, title, metrics in METRIC_GROUPS],
        settings=changed_settings(a, b, shared),
        largest=largest_changes(a, b, links),
        status_changes=status_changes(a, b, links),
        figures=pictures,
        ktrans_unit=KTRANS_UNIT,
    )


def main():
    parser = argparse.ArgumentParser(description='Compare two population report runs. Differences are B minus A.')
    parser.add_argument('a', help='dataset_ktrans*.xlsx of the reference run')
    parser.add_argument('b', help='dataset_ktrans*.xlsx of the run to compare with it')
    parser.add_argument('--names', nargs=2, metavar=('NAME_A', 'NAME_B'), help='names to show (default: from the file names)')
    parser.add_argument('-o', '--output', help='HTML file (default: reports/comparisons/ in the derivatives folder of A)')
    args = parser.parse_args()

    paths = [args.a, args.b]
    for path in paths:
        if not os.path.isfile(path):
            parser.error(f'{path} does not exist')
    if os.path.samefile(*paths):
        parser.error('both files are the same')

    a, b = (load_run(path, name) for path, name in zip(paths, args.names or default_names(paths)))
    output = args.output or default_output(a, b)
    html = render(a, b, output)
    os.makedirs(os.path.dirname(os.path.abspath(output)), exist_ok=True)
    with open(output, 'w', encoding='utf-8') as f:
        f.write(html)
    print(f'Comparison written to {output}')


if __name__ == '__main__':
    main()
