"""Data files that let one population report be compared with another in the browser.

A page opened from disk cannot list folders or fetch JSON, but it can load scripts. So each run writes
reports/[name]/population_data*.js with its numbers, and reports/population_index.js lists all of them. Reports read
the index when they are opened, so existing reports can also be compared with runs made after them.
"""
import glob
import json
import os
import re

import numpy as np
import pandas as pd

from utils.constants import KTRANS_OUTLIER_THRESHOLD
from utils.population_cases import EXCLUDED, FAILED, INCLUDED, KTRANS_REGION_COLUMNS, MISSING, NO_RAWDATA

INDEX_NAME = 'population_index.js'
STAMP = re.compile(r'(?:-(?P<name>.+))?_(?P<date>\d{4}-\d\d-\d\d)')

SESSION_COLUMNS = ['Ktrans_wm_median', 'Ktrans_gm_median', 'T1_wm_median', 'T1_gm_median', 'AIFitness', 'max_disp']
STATISTIC_COLUMNS = ['Ktrans_wm_median', 'Ktrans_gm_median', 'T1_wm_median', 'T1_gm_median', 'T1_blood', 'AIFitness',
                     'aif_mmol', *KTRANS_REGION_COLUMNS]
SHEETS = {'Success': INCLUDED, 'Pre-Exclude': EXCLUDED, 'Fail': FAILED, 'Missing': NO_RAWDATA}


def usable(values):
    """Finite numbers only: placeholders for missing values and text are dropped."""
    values = pd.to_numeric(pd.Series(values, dtype=object), errors='coerce').to_numpy(float)
    return values[np.isfinite(values) & (values != MISSING)]


def describe(values):
    """Cohort statistics of one column. With no usable value there is only n."""
    values = usable(values)
    result = {'n': int(values.size)}
    if values.size:
        p5, p95 = np.percentile(values, (5, 95))
        result.update(mean=float(values.mean()), median=float(np.median(values)), sd=float(values.std()),
                      p5=float(p5), p95=float(p95), outliers=int((values > KTRANS_OUTLIER_THRESHOLD).sum()))
    return result


def _write(path, text):
    """Replace the file in one step, so a report opened meanwhile never loads half of it."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary = f'{path}.{os.getpid()}.tmp'
    with open(temporary, 'w', encoding='utf-8') as f:
        f.write(text)
    os.replace(temporary, path)


def data_path(reports_dir, name, stamp):
    return os.path.join(reports_dir, name, f'population_data{stamp}.js')


def write_run_data(reports_dir, name, stamp, sessions, counts):
    """`sessions` maps entry -> (status, values). `counts` maps status -> number of sessions."""
    path = data_path(reports_dir, name, stamp)
    groups = {status: [values for state, values in sessions.values() if state == status]
              for status in (INCLUDED, EXCLUDED)}

    def session(status, values):
        row = {'status': status}
        for column in SESSION_COLUMNS:
            number = usable([values.get(column)])
            if number.size:
                row[column] = float(number[0])
        return row

    data = {
        'counts': counts,
        'groups': {status: {column: describe([values.get(column) for values in rows]) for column in STATISTIC_COLUMNS}
                   for status, rows in groups.items()},
        'sessions': {entry: session(*item) for entry, item in sessions.items()},
    }
    key = os.path.relpath(path, reports_dir).replace(os.sep, '/')
    _write(path, f'(window.DCEPREP_DATA = window.DCEPREP_DATA || {{}})[{json.dumps(key)}] = '
                 f'{json.dumps(data, allow_nan=False)};\n')
    return key


def add_older_runs(deriv_dir, reports_dir):
    """Write data files for runs made before these files existed, from their spreadsheets."""
    root = os.path.join(deriv_dir, 'spreadsheets')
    empty = 0
    for path in sorted(glob.glob(os.path.join(root, '**', 'dataset_ktrans*.xlsx'), recursive=True)):
        stamp = os.path.basename(path)[len('dataset_ktrans'):-len('.xlsx')]
        name = os.path.relpath(os.path.dirname(path), root)
        name = '' if name == '.' else name
        if not STAMP.fullmatch(stamp) or os.path.exists(data_path(reports_dir, name, stamp)):
            continue
        if not os.path.getsize(path):       # left behind by a run that stopped while writing it
            empty += 1
            continue
        try:
            sheets = pd.read_excel(path, sheet_name=None, index_col=0)
            sessions = {entry: (status, values) for sheet, status in SHEETS.items() if sheet in sheets
                        for entry, values in sheets[sheet].to_dict('index').items()}
        except Exception as e:
            print(f'Cannot offer {path} for comparison: {e}')
            continue
        # Not every excluded or failed session has the same row in a spreadsheet, so only this count is comparable
        included = sum(status == INCLUDED for status, _ in sessions.values())
        write_run_data(reports_dir, name, stamp, sessions, {INCLUDED: included})
    if empty:
        print(f'{empty} older spreadsheets are empty files, so those runs cannot be compared')


def write_index(reports_dir):
    """List every run that has a data file, newest first. Paths are relative to the reports folder."""
    runs = []
    for path in glob.glob(os.path.join(reports_dir, '**', 'population_data*.js'), recursive=True):
        stamp = os.path.basename(path)[len('population_data'):-len('.js')]
        match = STAMP.fullmatch(stamp)
        if not match:
            continue
        folder = os.path.dirname(path)
        pages = {status: os.path.join(folder, f'population_report{suffix}{stamp}.html')
                 for status, suffix in ((INCLUDED, ''), (EXCLUDED, '_exclude'))}
        runs.append({
            'data': os.path.relpath(path, reports_dir).replace(os.sep, '/'),
            'name': match['name'] or 'standard',
            'date': match['date'],
            'pages': {status: os.path.relpath(page, reports_dir).replace(os.sep, '/')
                      for status, page in pages.items() if os.path.exists(page)},
        })
    runs.sort(key=lambda run: run['name'])
    runs.sort(key=lambda run: run['date'], reverse=True)
    _write(os.path.join(reports_dir, INDEX_NAME), f'window.DCEPREP_REPORTS = {json.dumps(runs, indent=1)};\n')
