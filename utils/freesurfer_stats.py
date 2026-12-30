"""Regions used by the population report, and the FreeSurfer stats files that describe them."""
import os
from dataclasses import dataclass

import numpy as np
import pandas as pd

STATS_FILES = ('wmparc.stats', 'aseg.stats', 'lh.aparc.stats', 'rh.aparc.stats')


@dataclass(frozen=True)
class Region:
    key: str           # spreadsheet columns are Ktrans_<key>_median and Vp_<key>_median
    label: str
    labels: tuple      # label numbers in FreeSurfer wmparc.mgz
    volume_key: str
    volume_table: str  # 'aseg', 'wmparc', 'aparc', or 'sum' of the regions named in volume_names
    volume_names: tuple


def _aseg(key, label, labels, volume_key, name):
    return Region(key, label, labels, volume_key, 'aseg', (f'Left-{name}', f'Right-{name}'))


def _wm(key, label, labels, volume_key, name):
    return Region(key, label, labels, volume_key, 'wmparc', (f'wm-lh-{name}', f'wm-rh-{name}'))


def _cortex(key, label, labels, volume_key, name):
    return Region(key, label, labels, volume_key, 'aparc', (name,))


REGIONS = (
    _aseg('Hippo', 'Hippocampus', (17, 53), 'hippo_vol', 'Hippocampus'),
    _cortex('PhG', 'Parahippocampal gyrus', (1016, 2016), 'phg_vol', 'parahippocampal'),
    _aseg('Putamen', 'Putamen', (12, 51), 'putamen_vol', 'Putamen'),
    _aseg('Pallidum', 'Pallidum', (13, 52), 'pallidum_vol', 'Pallidum'),
    _aseg('Thalamus', 'Thalamus', (10, 49), 'thalamus_vol', 'Thalamus'),
    _aseg('Caudate', 'Caudate', (11, 50), 'caudate_vol', 'Caudate'),
    _aseg('Amygdala', 'Amygdala', (18, 54), 'amygdala_vol', 'Amygdala'),
    _cortex('Entorhinal_cortex', 'Entorhinal cortex', (1006, 2006), 'entorhinal_cortex_vol', 'entorhinal'),
    _cortex('Fusiform_gyrus_cortex', 'Fusiform gyrus cortex', (1007, 2007), 'fusiform_gyrus_cortex_vol', 'fusiform'),
    _wm('Fusiform_gyrus_WM', 'Fusiform gyrus white matter', (3007, 4007), 'fusiform_gyrus_wm_vol', 'fusiform'),
    _wm('Insula_WM', 'Insula white matter', (3035, 4035), 'insula_wm_vol', 'insula'),
    _cortex('Superior_temporal_cortex', 'Superior temporal cortex', (1030, 2030),
            'superior_temporal_cortex_vol', 'superiortemporal'),
    _cortex('Inferior_temporal_cortex', 'Inferior temporal cortex', (1009, 2009),
            'inferior_temporal_cortex_vol', 'inferiortemporal'),
    _cortex('Posterior_cingulate_cortex', 'Posterior cingulate cortex', (1023, 2023),
            'posterior_cingulate_cortex_vol', 'posteriorcingulate'),
    # Hippocampus + parahippocampal gyrus + entorhinal cortex
    Region('Medial_temporal_cortex', 'Medial temporal cortex', (17, 53, 1016, 2016, 1006, 2006),
           'medial_temporal_cortex_vol', 'sum', ('hippo_vol', 'phg_vol', 'entorhinal_cortex_vol')),
)

# aparc regions reported as cortical thickness, in spreadsheet order
THICKNESS_REGIONS = (
    'bankssts', 'caudalanteriorcingulate', 'caudalmiddlefrontal', 'cuneus', 'entorhinal', 'fusiform',
    'inferiorparietal', 'inferiortemporal', 'isthmuscingulate', 'lateraloccipital', 'lateralorbitofrontal',
    'lingual', 'medialorbitofrontal', 'middletemporal', 'parahippocampal', 'paracentral', 'parsopercularis',
    'parsorbitalis', 'parstriangularis', 'pericalcarine', 'postcentral', 'posteriorcingulate', 'precentral',
    'precuneus', 'rostralanteriorcingulate', 'rostralmiddlefrontal', 'superiorfrontal', 'superiorparietal',
    'superiortemporal', 'supramarginal', 'frontalpole', 'temporalpole', 'transversetemporal', 'insula',
)

VOLUME_COLUMNS = [region.volume_key for region in REGIONS]
THICKNESS_COLUMNS = [f'{name}_thickness_{stat}' for name in THICKNESS_REGIONS for stat in ('avg', 'std')]


def read_stats_table(path):
    """A FreeSurfer .stats table as a DataFrame indexed by structure name."""
    header, rows = None, []
    with open(path, 'r') as f:
        for line in f:
            if line.startswith('# ColHeaders'):
                header = line.split()[2:]
            elif header and line.strip() and not line.startswith('#'):
                rows.append(line.split())
    if header is None:
        raise ValueError(f'{path} has no "# ColHeaders" line')
    table = pd.DataFrame(rows, columns=header).set_index('StructName')
    return table.apply(pd.to_numeric)


def read_region_volumes(tables):
    """Volume (mm^3, both hemispheres) of each region, keyed by volume_key."""
    volumes = {}
    for region in REGIONS:
        names = region.volume_names
        if region.volume_table == 'sum':
            volumes[region.volume_key] = sum(volumes[name] for name in names)
        elif region.volume_table == 'aparc':
            volumes[region.volume_key] = sum(float(tables[f'{hemi}.aparc'].loc[names[0], 'GrayVol'])
                                             for hemi in ('lh', 'rh'))
        else:
            table = tables[region.volume_table]
            if region.key == 'Thalamus':
                # Named Left-Thalamus or Left-Thalamus-Proper depending on the FreeSurfer version
                names = [next(s for s in table.index if s.startswith(name)) for name in names]
            volumes[region.volume_key] = sum(float(table.loc[name, 'Volume_mm3']) for name in names)
    return volumes


def read_cortical_thickness(lh, rh, missing):
    """Mean thickness and SD over both hemispheres, weighted by the number of vertices."""
    values = dict.fromkeys(THICKNESS_COLUMNS, missing)
    for name in THICKNESS_REGIONS:
        if name not in lh.index or name not in rh.index:
            continue
        sides = [side.loc[name] for side in (lh, rh)]
        vertices = [side['NumVert'] for side in sides]
        values[f'{name}_thickness_avg'] = np.average([s['ThickAvg'] for s in sides], weights=vertices)
        values[f'{name}_thickness_std'] = np.sqrt(np.average([s['ThickStd'] ** 2 for s in sides], weights=vertices))
    return values


def read_freesurfer_stats(stats_dir, missing):
    """Region volumes and cortical thickness. Raises FileNotFoundError if a stats file is absent."""
    paths = {name[:-len('.stats')]: os.path.join(stats_dir, name) for name in STATS_FILES}
    for path in paths.values():
        if not os.path.isfile(path):
            raise FileNotFoundError(path)
    tables = {name: read_stats_table(path) for name, path in paths.items()}
    return {**read_region_volumes(tables),
            **read_cortical_thickness(tables['lh.aparc'], tables['rh.aparc'], missing)}
