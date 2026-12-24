"""Figures for the population report. One style, matching the report page."""
import matplotlib
import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from utils.constants import KTRANS_OUTLIER_THRESHOLD

INK, MUTED, RULE = '#1d232b', '#5f6b7a', '#e1e5ea'
ACCENT, WARN = '#1f4e79', '#a15c00'
KTRANS_LABEL = 'Median K$^{trans}$ (×10$^{-3}$/min)'
KTRANS_RANGE = (0, KTRANS_OUTLIER_THRESHOLD)
KTRANS_BINS = np.linspace(*KTRANS_RANGE, 26)

STYLE = {
    'font.size': 10,
    'text.color': INK,
    'axes.edgecolor': RULE,
    'axes.labelcolor': MUTED,
    'axes.spines.top': False,
    'axes.spines.right': False,
    'axes.axisbelow': True,
    'axes.titlesize': 11,
    'axes.titlelocation': 'left',
    'xtick.color': MUTED,
    'ytick.color': MUTED,
    'xtick.major.size': 0,
    'ytick.major.size': 0,
    'grid.color': RULE,
    'grid.linewidth': 0.8,
}


def finite(values):
    values = np.asarray(values, dtype=float)
    return values[np.isfinite(values)]


def _new_figure(size, rows=1, cols=1, **kwargs):
    figure = Figure(figsize=size, layout='constrained')
    FigureCanvasAgg(figure)
    return figure, figure.subplots(rows, cols, squeeze=False, **kwargs)


def _draw_histogram(ax, values, bins):
    ax.hist(values, bins=bins, color=ACCENT, edgecolor='white', linewidth=1)
    ax.grid(axis='y')
    ax.yaxis.set_major_locator(matplotlib.ticker.MaxNLocator(4, integer=True))


def _reference_line(ax, x, text):
    ax.axvline(x, color=MUTED, linewidth=1.5, linestyle=(0, (4, 3)))
    ax.annotate(text, (x, 1), xycoords=('data', 'axes fraction'), xytext=(4, -2), textcoords='offset points',
                va='top', color=MUTED, fontsize=9)


def _beyond_range(values):
    return int(np.sum(values > KTRANS_OUTLIER_THRESHOLD))


def _draw_ktrans_histogram(ax, values):
    values = finite(values)
    _draw_histogram(ax, values, KTRANS_BINS)
    ax.set_xlim(KTRANS_RANGE)
    beyond = _beyond_range(values)
    if beyond:
        ax.annotate(f'{beyond} above {KTRANS_OUTLIER_THRESHOLD} →', (1, 1), xycoords='axes fraction',
                    ha='right', va='top', color=WARN, fontsize=9)


@matplotlib.rc_context(STYLE)
def save_histogram(path, values, xlabel, bins=30, threshold=None):
    figure, axes = _new_figure((5.6, 3.1))
    ax = axes[0, 0]
    _draw_histogram(ax, finite(values), bins)
    if threshold is not None:
        _reference_line(ax, threshold, f'threshold {threshold}')
    ax.set(xlabel=xlabel, ylabel='Sessions')
    figure.savefig(path, dpi=160)


@matplotlib.rc_context(STYLE)
def save_ktrans_histogram(path, values):
    figure, axes = _new_figure((5.6, 3.1))
    ax = axes[0, 0]
    _draw_ktrans_histogram(ax, values)
    ax.set(xlabel=KTRANS_LABEL, ylabel='Sessions')
    figure.savefig(path, dpi=160)


@matplotlib.rc_context(STYLE)
def save_region_overview(path, regions):
    """One row per region, one dot per session. `regions` is a list of (label, values)."""
    figure, axes = _new_figure((9.5, 0.36 * len(regions) + 0.9))
    ax = axes[0, 0]
    jitter = np.random.default_rng(0)
    for y, (_, values) in enumerate(regions):
        values = finite(values)
        if values.size == 0:
            continue
        inside = values[values <= KTRANS_OUTLIER_THRESHOLD]
        ax.scatter(inside, y + jitter.uniform(-0.2, 0.2, inside.size), s=16, color=ACCENT, alpha=0.35, linewidth=0)
        beyond = _beyond_range(values)
        if beyond:
            ax.annotate(f'→ {beyond}', (1.01, y), xycoords=('axes fraction', 'data'), va='center',
                        color=WARN, fontsize=9)
        median = min(np.median(values), KTRANS_OUTLIER_THRESHOLD)
        ax.plot([median, median], [y - 0.34, y + 0.34], color=INK, linewidth=2, solid_capstyle='round')
    ax.set_yticks(range(len(regions)), [label for label, _ in regions], color=INK)
    ax.set(xlabel=KTRANS_LABEL, xlim=KTRANS_RANGE, ylim=(len(regions) - 0.4, -0.6))
    ax.grid(axis='x')
    ax.spines['left'].set_visible(False)
    figure.savefig(path, dpi=160)


@matplotlib.rc_context(STYLE)
def save_region_histograms(path, regions, cols=3):
    rows = -(-len(regions) // cols)
    figure, axes = _new_figure((9.5, 1.75 * rows), rows, cols, sharex=True, sharey=True)
    for ax, (label, values) in zip(axes.flat, regions):
        _draw_ktrans_histogram(ax, values)
        ax.set_title(label)
    for ax in axes.flat[len(regions):]:
        ax.set_visible(False)
    figure.supxlabel(KTRANS_LABEL, color=MUTED, fontsize=10)
    figure.supylabel('Sessions', color=MUTED, fontsize=10)
    figure.savefig(path, dpi=160)


@matplotlib.rc_context(STYLE)
def save_aif_curves(path, curves, size=(9.5, 3.8)):
    """Every session's curve, the mean, and one standard deviation either side."""
    figure, axes = _new_figure(size)
    ax = axes[0, 0]
    if len(curves):
        curves = np.asarray(curves)
        mean, sd = curves.mean(axis=0), curves.std(axis=0)
        frames = np.arange(mean.size)
        ax.plot(frames, curves.T, color=MUTED, linewidth=0.6, alpha=0.3)
        ax.fill_between(frames, mean - sd, mean + sd, color=ACCENT, alpha=0.15, linewidth=0, label='± 1 SD')
        ax.plot(frames, mean, color=ACCENT, linewidth=2, label='Mean')
        ax.legend(frameon=False, loc='upper right')
        ax.margins(x=0)
    ax.grid(axis='y')
    ax.set(xlabel='Frame', ylabel='Signal relative to first frame')
    figure.savefig(path, dpi=160)


@matplotlib.rc_context(STYLE)
def save_placement(path, cohort_values, value):
    """Where one session falls in the included cohort."""
    cohort_values = finite(cohort_values)
    percentile = 100 * np.mean(cohort_values < value)
    figure, axes = _new_figure((5.6, 3.1))
    ax = axes[0, 0]
    _draw_histogram(ax, cohort_values, 30)
    ax.axvline(value, color=WARN, linewidth=2)
    ax.set_title(f'This session: {value:.2f}, above {percentile:.0f}% of the cohort')
    ax.set(xlabel=KTRANS_LABEL, ylabel='Sessions')
    figure.savefig(path, dpi=130)


# ---------- Comparing two runs ----------

RUN_COLORS = ('#2f6ea8', '#c96a1f')  # checked for color blindness; also told apart by marker shape
RUN_MARKERS = ('o', 'D')


@matplotlib.rc_context(STYLE)
def save_region_comparison(path, regions, names):
    """Median and interquartile range per region for both runs. `regions` is a list of (label, a, b)."""
    figure, axes = _new_figure((9.5, 0.42 * len(regions) + 1.1))
    ax = axes[0, 0]
    for run, (name, color, marker) in enumerate(zip(names, RUN_COLORS, RUN_MARKERS)):
        rows = [(y + (-0.16, 0.16)[run], finite(region[1 + run])) for y, region in enumerate(regions)]
        rows = [(y, *np.percentile(values, (25, 50, 75))) for y, values in rows if values.size]
        if not rows:
            continue
        y, low, median, high = np.array(rows).T
        ax.hlines(y, low, high, color=color, linewidth=2, alpha=0.55)
        ax.plot(median, y, marker, color=color, markersize=7, markeredgecolor='white', label=name)
    ax.set_yticks(range(len(regions)), [region[0] for region in regions], color=INK)
    ax.set(xlabel=KTRANS_LABEL, ylim=(len(regions) - 0.4, -0.6))
    ax.grid(axis='x')
    ax.spines['left'].set_visible(False)
    figure.legend(*ax.get_legend_handles_labels(), loc='outside upper left', ncols=2, frameon=False)
    figure.savefig(path, dpi=160)


@matplotlib.rc_context(STYLE)
def save_agreement(path, a, b, names):
    """Session values of B against A, and a Bland-Altman plot of the same sessions."""
    figure, axes = _new_figure((9.5, 4), 1, 2)
    scatter, bland_altman = axes[0]
    dots = {'s': 26, 'color': ACCENT, 'alpha': 0.5, 'linewidth': 0}

    limits = (0, 1.05 * max(a.max(), b.max()))
    scatter.plot(limits, limits, color=MUTED, linewidth=1.5, linestyle=(0, (4, 3)))
    scatter.scatter(a, b, **dots)
    scatter.set(xlabel=names[0], ylabel=names[1], xlim=limits, ylim=limits, aspect='equal',
                title='Each session (dashed: no change)')
    scatter.grid()

    difference = b - a
    mean, spread = difference.mean(), 1.96 * difference.std(ddof=1)
    bland_altman.axhline(0, color=RULE, linewidth=1)
    bland_altman.scatter((a + b) / 2, difference, **dots)
    bland_altman.axhline(mean, color=ACCENT, linewidth=2)
    for limit in (mean - spread, mean + spread):
        bland_altman.axhline(limit, color=MUTED, linewidth=1.5, linestyle=(0, (4, 3)))
    bland_altman.set(xlabel='Mean of the two runs', ylabel=f'{names[1]} − {names[0]}',
                     title='Difference (solid: mean, dashed: 95% limits)')
    bland_altman.grid(axis='x')
    figure.savefig(path, dpi=160)


@matplotlib.rc_context(STYLE)
def save_percent_differences(path, rows, names):
    """Mean % difference with its 95% confidence interval. `rows` is a list of (label, mean, half_width)."""
    figure, axes = _new_figure((9.5, 0.36 * len(rows) + 0.9))
    ax = axes[0, 0]
    labels, mean, half_width = zip(*rows)
    y = np.arange(len(rows))
    ax.axvline(0, color=MUTED, linewidth=1.5, linestyle=(0, (4, 3)))
    ax.hlines(y, np.subtract(mean, half_width), np.add(mean, half_width), color=ACCENT, linewidth=2, alpha=0.6)
    ax.plot(mean, y, 'o', color=ACCENT, markersize=7, markeredgecolor='white')
    ax.set_yticks(y, labels, color=INK)
    ax.set(xlabel=f'Mean difference, {names[1]} relative to {names[0]} (%)', ylim=(len(rows) - 0.4, -0.6))
    ax.grid(axis='x')
    ax.spines['left'].set_visible(False)
    figure.savefig(path, dpi=160)
