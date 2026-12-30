"""Cohort report: HTML pages for included and excluded sessions, spreadsheet, and QC PDFs.

Usage: population_report.py DERIVATIVES_DIR [COMPARISON_NAME] ROCKETSHIP_DIR
"""
import argparse
import datetime
import importlib.util
import io
import os
import re
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import jinja2
import matplotlib
matplotlib.use('Agg')
import numpy as np
import pandas as pd
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

REPO_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), '..'))
if REPO_DIR not in sys.path:
    sys.path.insert(0, REPO_DIR)

from utils import population_figures as figures
from utils.constants import AIFITNESS_THRESHOLD, KTRANS_MIN_THRESHOLD, KTRANS_OUTLIER_THRESHOLD, MOTION_THRESHOLD
from utils.freesurfer_stats import REGIONS, THICKNESS_COLUMNS, VOLUME_COLUMNS
from utils.population_cases import (EXCLUDED, FAILED, INCLUDED, KTRANS_REGION_COLUMNS, NO_RAWDATA, VP_REGION_COLUMNS,
                                    StudyPaths, load_case)
from utils.population_data import INDEX_NAME, add_older_runs, describe, usable, write_index, write_run_data

KTRANS_UNIT = '×10⁻³/min'

# Optional study files, relative to the derivatives directory
SESSION_MAP = '../sourcedata/dicom_session_map.tsv'
STUDY_WORKBOOK = '../dce_available_3524_ac.xlsx'
# Reasons in the workbook's EXCLUDED sheet that do not exclude a session from the DCE analysis
IGNORED_EXCLUSION_REASONS = ('aliasing', 'no t1w', 't1w only', 'no fas')

SPREADSHEET_COLUMNS = [
    'Scan_Date', 'APOE', 'Sex', 'Age', 'Machine', 'Institution', 'Coil', 'TR', 'Time_resolution', 'TE', 'Flip_angle',
    'n_reps', 'Approximate_SNR', 'AIFitness', 'aif_fitted_r2', 'manual_aif_status', 'max_disp', 'T1_blood',
    'T1_wm_median', 'T1_gm_median', 'Ktrans_wm_median', 'Ktrans_gm_median',
    *KTRANS_REGION_COLUMNS, *VP_REGION_COLUMNS, *VOLUME_COLUMNS, *THICKNESS_COLUMNS,
]
MISSING_SHEET_COLUMNS = [
    'Scan_Date', 'Sex', 'Age', 'Machine', 'Institution', 'Coil', 'TR', 'Time_resolution', 'TE', 'Flip_angle',
    'n_reps', 'Manufacturer', 'Field_strength', 'Missing_files',
]

# ROCKETSHIP script_preferences.txt settings shown in the report
PREFERENCES = [
    ('Repetition time', 'tr', 'ms'),
    ('Flip angle', 'fa', '°'),
    ('Hematocrit', 'hematocrit', ''),
    ('SNR threshold', 'snr_filter', ''),
    ('Relaxivity', 'relaxivity', '/mM/s'),
    ('Blood T1', 'blood_t1', 's'),
    ('Starting repetition', 'start_t', ''),
    ('Ending repetition', 'end_t', ''),
    ('Time resolution', 'time_resolution', 's'),
]
MODELS = {
    'tofts': 'Tofts',
    'ex_tofts': 'Tofts Extended',
    'patlak': 'Patlak',
    'tissue_uptake': 'Tissue Uptake',
    'two_cxm': 'Two Compartment Exchange',
}


# ---------- Finding and loading sessions ----------

def parse_args():
    parser = argparse.ArgumentParser(description='Generate the cohort report, spreadsheet and QC PDFs.')
    parser.add_argument('deriv_dir', help='BIDS derivatives directory')
    parser.add_argument('rest', nargs='+', metavar='[comparison_name] rocketship_dir',
                        help='comparison name (may be empty or left out), then the ROCKETSHIP directory')
    args = parser.parse_args()
    if len(args.rest) > 2:
        parser.error('expected at most a comparison name and the ROCKETSHIP directory')
    name = args.rest[0] if len(args.rest) == 2 else ''
    return StudyPaths(os.path.abspath(args.deriv_dir), f'-{name}' if name else ''), args.rest[-1]


def uses_manual_aif(deriv_dir):
    """Whether the latest preprocessing run was told to use manual AIFs."""
    log_dir = os.path.join(deriv_dir, 'logs')
    names = os.listdir(log_dir) if os.path.isdir(log_dir) else []
    logs = sorted(name for name in names if name.startswith('preprocessing_log'))
    if not logs:
        print(f'No preprocessing log in {log_dir}, assuming automatic AIFs')
        return False
    with open(os.path.join(log_dir, logs[-1]), 'r') as f:
        command = next((line for line in f if 'Command: ' in line), '')
    return '-A M' in command or '-A T' in command


def find_sessions(paths):
    """(subject, session) pairs with a derivatives directory, sorted."""
    def folders(path):
        return sorted(name for name in os.listdir(path) if os.path.isdir(os.path.join(path, name)))

    sessions = [(subject, session)
                for subject in folders(paths.dceprep_dir) if not subject.startswith(('figures', 'logs'))
                for session in folders(os.path.join(paths.dceprep_dir, subject)) if session.startswith('ses-')]

    # DCE_all.sh creates a folder literally named "sub-*/ses-" when it finds no sessions
    for subject, session in sessions:
        if '*' in subject or session == 'ses-':
            print(f'Ignoring {os.path.join(paths.dceprep_dir, subject, session)}: not a session')
    sessions = [(subject, session) for subject, session in sessions if '*' not in subject and session != 'ses-']

    # If the dataset has a DICOM-to-session map, only report sessions it marks "include".
    # Excluded (duplicate/mislabeled) and held sessions never reach any output, even if old files exist.
    map_path = os.path.join(paths.deriv_dir, SESSION_MAP)
    if os.path.isfile(map_path):
        session_map = pd.read_csv(map_path, sep='\t', dtype=str, keep_default_na=False)
        kept = session_map[session_map['status'] == 'include']
        included = set(zip(kept['participant_id'], kept['session_id']))
        for subject, session in sessions:
            if (subject, session) not in included:
                print(f'Skipping {subject} {session}: not included in {map_path}')
        sessions = [pair for pair in sessions if pair in included]
    return sessions


def load_cases(paths):
    use_manual_aif = uses_manual_aif(paths.deriv_dir)
    with ThreadPoolExecutor() as executor:
        return list(executor.map(lambda pair: load_case(*pair, paths, use_manual_aif), find_sessions(paths)))


def read_manual_exclusions(deriv_dir):
    """Sessions on the study workbook's EXCLUDED sheet: {entry: spreadsheet values, with the reason}."""
    workbook = os.path.join(deriv_dir, STUDY_WORKBOOK)
    exclusions = {}
    if not os.path.exists(workbook):
        return exclusions
    for _, row in pd.read_excel(workbook, sheet_name='EXCLUDED').iterrows():
        reason = str(row['REASON'])
        if any(ignored in reason.lower() for ignored in IGNORED_EXCLUSION_REASONS):
            continue
        session = 1 if pd.isnull(row['Timepoint']) else int(row['Timepoint'])
        exclusions.setdefault(f"{row['Subject_ID']}_ses-0{session}", {
            'reason': reason, 'APOE': row['APOE'], 'Sex': row['Sex'], 'Age': row['Age'], 'Scan_Date': row['Study_Date']})
    return exclusions


def apply_manual_exclusions(cases, exclusions):
    """Must run before any statistics, so that manually excluded sessions never count as included."""
    for case in cases:
        if case.status == INCLUDED and case.entry in exclusions:
            case.status = EXCLUDED
            case.reason = exclusions[case.entry]['reason']


# ---------- Statistics ----------

def column(cases, key):
    """Usable numbers in one column: placeholders and unavailable values are dropped."""
    return usable([case.values.get(key) for case in cases])


def summarize(label, cases, key, digits=3, unit='', better=''):
    """One row of a statistics table. `better` is 'up' if higher values are better, for coloring comparisons."""
    return {'label': label, 'unit': unit, 'key': key, 'digits': digits, 'better': better,
            **describe([case.values.get(key) for case in cases])}


def summarize_ktrans(label, cases, key):
    row = summarize(label, cases, key)
    row['outlier_names'] = [case.entry for case in cases if case.values.get(key, 0) > KTRANS_OUTLIER_THRESHOLD]
    return row


def count_values(cases, key):
    """'Siemens (40), GE (12)', most common first."""
    counts = Counter(str(case.values[key]) for case in cases)
    return ', '.join(f'{name} ({n})' for name, n in counts.most_common()) or None


# ---------- HTML report ----------

def git_commit(path):
    try:
        return subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=path, stderr=subprocess.DEVNULL, text=True).strip()
    except (OSError, subprocess.CalledProcessError) as e:
        print(f'Could not get the commit of {path}: {e}')
        return 'unknown'


def read_preferences(rocketship_dir):
    """Rows for the settings table. Settings that are absent or empty have no value."""
    settings = {}
    path = os.path.join(rocketship_dir, 'script_preferences.txt')
    try:
        with open(path, 'r') as f:
            for line in f:
                name, separator, value = line.partition('=')
                if separator and not name.lstrip().startswith('%'):
                    settings.setdefault(name.strip(), value.strip())
    except OSError as e:
        print(f'Could not read ROCKETSHIP preferences: {e}')
    rows = [{'label': label, 'value': settings.get(name) or None, 'unit': unit, 'note': 'not set'}
            for label, name, unit in PREFERENCES]
    models = [label for name, label in MODELS.items() if settings.get(name) == '1']
    return rows + [{'label': 'Model', 'value': ', '.join(models) or None, 'unit': '', 'note': 'not set'}]


class ReportWriter:
    """Writes the HTML page and figures for one group of sessions."""

    def __init__(self, paths, cases, preferences, commits, now):
        self.paths, self.cases, self.preferences, self.commits, self.now = paths, cases, preferences, commits, now
        self.stamp = f"{paths.suffix}_{now:%Y-%m-%d}"
        self.reports_dir = os.path.join(paths.deriv_dir, 'reports')
        self.report_dir = os.path.join(self.reports_dir, paths.suffix[1:])
        self.figure_dir = os.path.join(paths.deriv_dir, 'figures')
        os.makedirs(self.report_dir, exist_ok=True)
        os.makedirs(self.figure_dir, exist_ok=True)
        # Institution and scanner names come from DICOM headers, so escape them
        environment = jinja2.Environment(loader=jinja2.FileSystemLoader(os.path.join(REPO_DIR, 'templates')),
                                         autoescape=True, trim_blocks=True, lstrip_blocks=True)
        self.template = environment.get_template('population_template.html')
        self.data_file = self.write_data()

    def write_data(self):
        """The numbers other reports need to compare themselves with this one."""
        counts = Counter(case.status for case in self.cases)
        return write_run_data(self.reports_dir, self.paths.suffix[1:], self.stamp,
                              {case.entry: (case.status, case.values) for case in self.cases},
                              {status: counts[status] for status in (INCLUDED, EXCLUDED, FAILED, NO_RAWDATA)})

    def link(self, path):
        return os.path.relpath(path, self.report_dir).replace(os.sep, '/')

    def page_name(self, excluded):
        return f"population_report{'_exclude' if excluded else ''}{self.stamp}.html"

    def session_row(self, case):
        report = self.paths.case_report(case)
        has_report = os.path.exists(report)
        link = self.link(report if has_report else self.paths.case_dir(case))

        def number(key, digits, better=''):
            value = usable([case.values.get(key)])
            return {'key': key, 'value': float(value[0]) if value.size else None, 'digits': digits, 'better': better}

        anchors = {'motion': '#MCFLIRT', 'AIFitness': '#AIF'}
        return {
            'entry': case.entry, 'name': f'{case.subject} / {case.session}', 'link': link, 'status': case.status,
            'numbers': [number('Ktrans_wm_median', 3), number('Ktrans_gm_median', 3), number('T1_wm_median', 0),
                        number('T1_gm_median', 0), number('AIFitness', 1, 'up'), number('max_disp', 2, 'down')],
            'flags': [{'name': flag, 'link': link + (anchors[flag] if has_report else '')} for flag in case.flags],
            'reason': '' if case.flags else case.reason,
        }

    def draw_figures(self, cases, excluded):
        def path(name):
            return os.path.join(self.figure_dir, f"{name}{'_exclude' if excluded else ''}{self.stamp}.png")

        regions = [(region.label, column(cases, f'Ktrans_{region.key}_median')) for region in REGIONS]
        drawings = {
            'aifitness': (figures.save_histogram, column(cases, 'AIFitness'), 'AIFitness', 30, AIFITNESS_THRESHOLD),
            'aif_mmol': (figures.save_histogram, column(cases, 'aif_mmol'), 'AIF washout concentration (mM)'),
            'aif_curves': (figures.save_aif_curves, [c.aif_curve for c in cases if c.aif_curve is not None]),
            't1_blood': (figures.save_histogram, column(cases, 'T1_blood'), 'Blood T1 (s)'),
            'ktrans_wm': (figures.save_ktrans_histogram, column(cases, 'Ktrans_wm_median')),
            'ktrans_gm': (figures.save_ktrans_histogram, column(cases, 'Ktrans_gm_median')),
            'region_overview': (figures.save_region_overview, regions),
            'region_histograms': (figures.save_region_histograms, regions),
        }
        links = {}
        for name, (draw, *arguments) in drawings.items():
            draw(path(f'population_{name}'), *arguments)
            links[name] = self.link(path(f'population_{name}'))
        return links

    def write(self, excluded=False):
        status = EXCLUDED if excluded else INCLUDED
        group = [case for case in self.cases if case.status == status]
        counts = Counter(case.status for case in self.cases)
        total = len(self.cases)
        listed = group if excluded else self.cases

        def share(name):
            return {'n': counts[name], 'percent': f'{100 * counts[name] / total:.1f}%' if total else ''}

        ktrans_tissue = [summarize_ktrans('White matter', group, 'Ktrans_wm_median'),
                         summarize_ktrans('Gray matter', group, 'Ktrans_gm_median')]
        aifitness = summarize('AIFitness', group, 'AIFitness', 1, better='up')
        html = self.template.render(
            title=f"{'Excluded sessions' if excluded else 'Population'} report {self.stamp.strip('-_').replace('_', ' ')}",
            excluded=excluded,
            comparison=self.paths.suffix[1:],
            other_page=self.page_name(not excluded),
            group=status,
            reports_root=self.link(self.reports_dir),
            index_name=INDEX_NAME,
            data_file=self.data_file,
            date=f'{self.now:%Y-%m-%d %H:%M:%S}',
            commits=self.commits,
            total=total,
            subject_count=len({case.subject for case in listed}),
            group_size=len(group),
            shares={name: share(name) for name in (INCLUDED, EXCLUDED, FAILED, NO_RAWDATA)},
            headline=[ktrans_tissue[0], ktrans_tissue[1], aifitness],
            ktrans_unit=KTRANS_UNIT,
            scanners=[{'label': label, 'value': count_values(group, key), 'unit': '', 'note': 'no sessions'}
                      for label, key in (('Manufacturer', 'Manufacturer'), ('Model', 'Machine'),
                                         ('Field strength (T)', 'Field_strength'), ('Institution', 'Institution'))],
            preferences=self.preferences,
            sessions=[self.session_row(case) for case in listed],
            t1_rows=[summarize('White matter', group, 'T1_wm_median', 0, 'ms'),
                     summarize('Gray matter', group, 'T1_gm_median', 0, 'ms'),
                     summarize('Blood', group, 'T1_blood', 3, 's')],
            aif_rows=[aifitness, summarize('Washout concentration', group, 'aif_mmol', 3, 'mM')],
            ktrans_rows=ktrans_tissue,
            region_rows=[summarize_ktrans(region.label, group, f'Ktrans_{region.key}_median') for region in REGIONS],
            figures=self.draw_figures(group, excluded) if group else {},
            motion_threshold=MOTION_THRESHOLD,
            aifitness_threshold=AIFITNESS_THRESHOLD,
            ktrans_min_threshold=f'{KTRANS_MIN_THRESHOLD * 1000:g}',
            outlier_threshold=KTRANS_OUTLIER_THRESHOLD,
        )
        path = os.path.join(self.report_dir, self.page_name(excluded))
        with open(path, 'w', encoding='utf-8') as f:
            f.write(html)
        print(f"{'Excluded report' if excluded else 'Report'} generated in {path}")


def export_average_aif(cases, writer):
    """Mean peak-aligned AIF of every session with a full-length curve, for import into MATLAB."""
    curves = [case.matlab_aif_curve for case in cases if case.matlab_aif_curve is not None]
    if not curves:
        print('No full-length AIF curves, average_aif_curve.csv not written')
        return
    np.savetxt(os.path.join(writer.paths.deriv_dir, 'average_aif_curve.csv'), np.mean(curves, axis=0), delimiter=',')
    figures.save_aif_curves(os.path.join(writer.figure_dir, f'aif_pop_avg_AIF{writer.stamp}.png'), curves)


# ---------- Spreadsheet ----------

def add_apoe(tables, workbook):
    main = pd.read_excel(workbook, sheet_name='main').drop_duplicates('Subject_ID').set_index('Subject_ID')
    for table in tables:
        for entry, values in table.items():
            try:
                values['APOE'] = main.loc[int(entry.split('_')[0].split('-')[1]), 'APOE']
            except (KeyError, ValueError):
                print(f'{entry}: subject not found in {os.path.basename(workbook)}')
                values['APOE'] = 'N/A'


def write_sheet(workbook_writer, name, table, columns, formats):
    frame = pd.DataFrame(table).T.reindex(columns=columns)
    frame.index.name = 'Subject_ID'
    frame.to_excel(workbook_writer, sheet_name=name)
    sheet = workbook_writer.sheets[name]
    sheet.set_column(0, 0, 20, formats['index'])
    for i, title in enumerate(columns, start=1):
        width = 10 if title == 'Scan_Date' else 2 + max([len(title), *(len(str(value)) for value in frame[title])])
        sheet.set_column(i, i, width, formats['cell'])
    sheet.autofilter(0, 0, len(frame), len(columns))


def write_spreadsheet(cases, exclusions, paths, stamp):
    def table(status):
        # Sessions that stopped before any value was read have no row; the HTML report gives the reason
        return {case.entry: {**case.values, 'reason': case.reason} for case in cases
                if case.status == status and case.values}

    success, excluded, failed, no_rawdata = (table(status) for status in (INCLUDED, EXCLUDED, FAILED, NO_RAWDATA))
    columns = SPREADSHEET_COLUMNS
    workbook = os.path.join(paths.deriv_dir, STUDY_WORKBOOK)
    if os.path.exists(workbook):
        add_apoe((success, excluded, failed), workbook)
        # List manually excluded sessions even if they were never processed
        for entry, values in exclusions.items():
            if entry not in excluded and entry not in failed:
                excluded[entry] = values
    else:
        columns = [name for name in columns if name != 'APOE']

    folder = os.path.join(paths.deriv_dir, 'spreadsheets', paths.suffix[1:])
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f'dataset_ktrans{stamp}.xlsx')
    # Written in memory first, so a failed run does not leave an empty file behind
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, date_format='YYYY/MM/DD', datetime_format='YYYY/MM/DD', engine='xlsxwriter') as writer:
        layout = {'text_wrap': True, 'align': 'center', 'valign': 'vcenter'}
        formats = {'cell': writer.book.add_format(layout), 'index': writer.book.add_format({**layout, 'bold': False})}
        write_sheet(writer, 'Success', success, columns, formats)
        for name, rows, sheet_columns in (('Pre-Exclude', excluded, ['reason', *columns]),
                                          ('Fail', failed, ['reason', *columns]),
                                          ('Missing', no_rawdata, MISSING_SHEET_COLUMNS)):
            if rows:
                write_sheet(writer, name, rows, sheet_columns, formats)
    with open(path, 'wb') as f:
        f.write(buffer.getvalue())
    print(f'Spreadsheet written to {path}')


# ---------- Case reports and QC PDFs ----------

def add_population_placement(cases, paths):
    """Fill in the "Placement in population" section of every case report."""
    included = [case for case in cases if case.status == INCLUDED]
    for tissue in ('wm', 'gm'):
        key = f'Ktrans_{tissue}_median'
        cohort = column(included, key)
        name = f'placement_{tissue}_histogram.png'
        # Reports filled in by earlier versions point one directory too high
        pattern = re.compile(rf'placeholder_{tissue}|\.\./\.\./figures/{re.escape(name)}')
        for case in cases:
            report = paths.case_report(case)
            value = column([case], key)
            if not (cohort.size and value.size and os.path.exists(report)):
                continue
            try:
                figure_dir = os.path.join(paths.case_dir(case), 'figures')
                os.makedirs(figure_dir, exist_ok=True)
                figures.save_placement(os.path.join(figure_dir, name), cohort, value[0])
                with open(report, 'r', encoding='utf-8') as f:
                    html = f.read()
                updated = pattern.sub(f'../figures/{name}', html)
                if updated != html:
                    with open(report, 'w', encoding='utf-8') as f:
                        f.write(updated)
            except (OSError, ValueError) as e:
                print(f'Error adding the population placement to {case.entry}: {e}')


def write_qc_pdf(path, images):
    """One full-page case image per page, for scrolling through the cohort."""
    pdf = canvas.Canvas(path, pagesize=letter)
    width, height = letter
    for image in images:
        try:
            pdf.drawImage(image, 50, 50, width=width - 85, height=height - 50)
            pdf.showPage()
        except Exception as e:
            print(f'Error adding {image} to PDF: {e}')
    pdf.save()


def main():
    paths, rocketship_dir = parse_args()
    # pandas only looks for these when they are used, after the reports have been written
    missing = [name for name in ('openpyxl', 'xlsxwriter') if importlib.util.find_spec(name) is None]
    if missing:
        sys.exit(f"{sys.executable} is missing {' and '.join(missing)}. "
                 f"Install with: {sys.executable} -m pip install {' '.join(missing)}")
    if not os.path.isdir(paths.dceprep_dir):
        sys.exit(f'{paths.dceprep_dir} does not exist')

    cases = load_cases(paths)
    exclusions = read_manual_exclusions(paths.deriv_dir)
    apply_manual_exclusions(cases, exclusions)
    commits = {'DCEPrep': git_commit(REPO_DIR), 'ROCKETSHIP': git_commit(rocketship_dir)}
    writer = ReportWriter(paths, cases, read_preferences(rocketship_dir), commits, datetime.datetime.now())
    writer.write()
    writer.write(excluded=True)
    export_average_aif(cases, writer)

    write_spreadsheet(cases, exclusions, paths, writer.stamp)
    add_older_runs(paths.deriv_dir, writer.reports_dir)
    write_index(writer.reports_dir)

    add_population_placement(cases, paths)
    for name, status in (('EZQCreport', INCLUDED), ('EZQCreport_exclude', EXCLUDED)):
        images = [paths.case_file(case, 'reports', 'desc-report.png') for case in cases
                  if case.status == status and os.path.exists(paths.case_report(case))]
        write_qc_pdf(os.path.join(paths.deriv_dir, 'reports', f'{name}{writer.stamp}.pdf'), images)


if __name__ == '__main__':
    main()
