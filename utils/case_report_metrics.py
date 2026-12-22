import json
import math
import re

METRIC_KEYS = ('T1_wm_median', 'T1_gm_median', 'T1_blood', 'Ktrans_wm_median', 'Ktrans_gm_median', 'AIFitness')

_JSON_BLOCK = re.compile(r'<script type="application/json" id="dceprep-metrics">(.*?)</script>', re.S)

# Text labels written by case reports made before the metrics block existed
_LEGACY_PATTERNS = {
    'T1_wm_median': r'T1 wm median:\s*(nan|[-+\d.eE]+)',
    'T1_gm_median': r'T1 gm median:\s*(nan|[-+\d.eE]+)',
    'T1_blood': r'Blood T1:\s*(nan|[-+\d.eE]+)',
    'Ktrans_wm_median': r'Median wm Ktrans:\s*(nan|[-+\d.eE]+)',
    'Ktrans_gm_median': r'Median gm Ktrans:\s*(nan|[-+\d.eE]+)',
    'AIFitness': r'<p>AIFitness:\s*(nan|[-+\d.eE]+)',
}


def read_case_report_metrics(path, missing=-1):
    """Summary values from a case report HTML file.

    A value the report marks as unavailable (JSON null, or nan in older reports) is NaN, so
    cohort statistics skip it. A value not found at all is `missing`.
    """
    with open(path, 'r') as f:
        html = f.read()

    values = {}
    block = _JSON_BLOCK.search(html)
    if block:
        values = {key: (math.nan if value is None else value)
                  for key, value in json.loads(block.group(1)).items()}
    else:
        for key, pattern in _LEGACY_PATTERNS.items():
            match = re.search(pattern, html)
            if match:
                try:
                    values[key] = float(match.group(1))
                except ValueError:
                    pass
        if values.get('AIFitness') is not None:
            values['AIFitness'] = round(values['AIFitness'], 4)

    return {key: values.get(key, missing) for key in METRIC_KEYS}
