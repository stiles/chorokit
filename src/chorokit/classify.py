from __future__ import annotations

import math
from typing import Any, List, Literal, Mapping, Optional, Sequence, Tuple, Union

import numpy as np
import pandas as pd
from matplotlib.colors import Colormap, ListedColormap
import mapclassify as mc
import matplotlib

from .palettes import create_colorbrewer_cmap, get_available_counts, get_palette_colors

DEFAULT_CATEGORICAL_PALETTE = "Set2"

# Snap Jenks/quantile edges to mantissa * 10^n so legends read cleanly
# (37,412 → 40,000; 13,542 → 15,000).
NICE_MANTISSAS = [1, 1.25, 1.5, 2, 2.5, 3, 4, 5, 6, 7.5]


def nice_round(value: float) -> float:
    """Snap a positive value to the nearest round number, compared in log space."""
    if value <= 0:
        return 0.0
    exp = math.floor(math.log10(value))
    # keep a coarse lattice for standalone snapping (head counts, income, etc.)
    coarse = [1, 1.5, 2, 2.5, 3, 4, 5, 6, 7.5]
    candidates = [m * 10**e for e in (exp, exp + 1) for m in coarse]
    return min(candidates, key=lambda c: abs(math.log10(c / value)))


def _nice_candidates(value: float) -> List[float]:
    """Candidate round numbers near ``value`` (for neighbor-aware snapping)."""
    if value <= 0:
        return [0.0]
    exp = math.floor(math.log10(abs(value)))
    out: List[float] = []
    for e in (exp - 1, exp, exp + 1):
        for m in NICE_MANTISSAS:
            out.append(m * 10**e)
    return out


def _snap_between(value: float, lo: float, hi: float) -> Optional[float]:
    """Snap ``value`` to a nice number strictly inside ``(lo, hi)``.

    Falls back to integer / half-unit steps when the window is narrow so
    percentage-like series (e.g. 18–27%) do not collapse to two bins.
    """
    if not (lo < hi):
        return None
    cands = [c for c in _nice_candidates(value) if lo < c < hi]
    gap = hi - lo
    if gap <= 100:
        step = 1.0 if gap > 5 else 0.5
        x = math.floor(lo / step) * step + step
        while x < hi - 1e-12:
            cands.append(x)
            x += step
    if not cands:
        return None

    def _dist(c: float) -> float:
        if value > 0 and c > 0:
            return abs(math.log10(c / value))
        return abs(c - value)

    return min(cands, key=_dist)


def _round_interior_breaks(bounds: List[float]) -> List[float]:
    """Snap interior edges without dropping classes when the span is tight."""
    if len(bounds) <= 2:
        return list(bounds)
    rounded: List[float] = [bounds[0]]
    for i in range(1, len(bounds) - 1):
        lo = rounded[-1]
        hi = bounds[i + 1]
        snapped = _snap_between(bounds[i], lo, hi)
        if snapped is None:
            continue
        rounded.append(snapped)
    if bounds[-1] > rounded[-1]:
        rounded.append(bounds[-1])
    elif len(rounded) == 1:
        rounded.append(bounds[-1])
    return rounded


def compute_breaks(
    values: pd.Series,
    scheme: str = "quantiles",
    k: int = 5,
    *,
    log: bool = False,
    round_breaks: bool = False,
) -> List[float]:
    """Compute class breaks using mapclassify.

    Returns a list of boundaries of length up to k+1. ``k`` is clamped when
    there are fewer unique values than classes. Duplicate edges (common with
    quantiles on skewed data) are removed so every returned interval is nonempty.

    When ``log`` is True, classification runs on log10 of positive values and
    edges are transformed back — useful for head counts that span orders of
    magnitude. When ``round_breaks`` is True, interior edges are snapped to
    round numbers via :func:`nice_round` (min/max are preserved). Snapping is
    neighbor-aware so a tight percentage range does not collapse five classes
    into two or three.
    """
    s = values.dropna().astype(float)
    if s.empty:
        return []

    if log:
        s = s[s > 0]
        if s.empty:
            return []
        s_work = np.log10(s)
    else:
        s_work = s

    n_unique = int(pd.Series(s_work).nunique())
    if n_unique < 2:
        v = float(s.min()) if not log else float(s.iloc[0])
        return [v, v]

    k = max(1, min(int(k), n_unique))

    scheme = scheme.lower()
    if scheme in {"quantile", "quantiles", "q"}:
        classifier = mc.Quantiles(s_work, k=k)
    elif scheme in {"equal", "equalinterval", "e"}:
        classifier = mc.EqualInterval(s_work, k=k)
    elif scheme in {"natural", "fisherjenks", "jenks", "fj"}:
        classifier = mc.FisherJenks(s_work, k=k)
    else:
        raise ValueError(f"Unsupported scheme: {scheme}")

    lower = float(s.min())
    upper = float(s.max())
    raw_bins = [float(b) for b in classifier.bins]
    if log:
        raw_bins = [10**b for b in raw_bins]

    bounds = [lower] + raw_bins
    if bounds[-1] < upper:
        bounds[-1] = upper
    elif bounds[-1] > upper:
        bounds[-1] = upper

    deduped: List[float] = [bounds[0]]
    for b in bounds[1:]:
        if b > deduped[-1]:
            deduped.append(b)
    if len(deduped) < 2:
        return [lower, upper]

    if round_breaks and len(deduped) > 2:
        deduped = _round_interior_breaks(deduped)

    return deduped


def format_value(x: float, *, compact: bool = False, percent: bool = False) -> str:
    """Format a single break value for legend ticks."""
    if percent:
        # keep integer percents clean; otherwise drop trailing zeros
        if abs(x - round(x)) < 1e-9:
            return f"{int(round(x))}%"
        return f"{x:g}%"
    if compact:
        ax = abs(x)
        if ax >= 1e6:
            return f"{x / 1e6:g}M"
        if ax >= 1e3:
            return f"{x / 1e3:g}k"
        if abs(x - round(x)) < 1e-9:
            return f"{int(round(x))}"
        return f"{x:g}"
    precision = 0 if abs(x - round(x)) < 1e-9 else _decimal_places(x)
    return _fmt(x, precision)


def round_computed_breaks(
    breaks: Sequence[float], *, compact: bool = False, keep_interior: bool = False
) -> List[float]:
    """Round computed breaks so the map and its legend use the same numbers.

    Interior edges move by at most a tenth of the distance to their nearest
    neighbor, so classes never merge. The first edge rounds down and the last
    rounds up to keep every value in range. Whole numbers keep every digit
    unless ``compact`` is True, where at least two significant digits remain.
    ``keep_interior`` leaves interior edges alone, for breaks already snapped to
    round numbers.
    """
    last = len(breaks) - 1
    out: List[float] = []
    for i, edge in enumerate(breaks):
        gaps = [abs(edge - breaks[j]) for j in (i - 1, i + 1) if 0 <= j <= last]
        gap = min(gaps, default=0.0)
        if gap == 0 or (keep_interior and 0 < i < last):
            out.append(edge)
            continue
        # smallest d where half a unit in the last place is within gap / 10
        decimals = math.ceil(-math.log10(gap / 5.0))
        if compact:
            if edge:
                decimals = max(decimals, 1 - math.floor(math.log10(abs(edge))))
        else:
            decimals = max(decimals, 0)
        rounded = round(float(edge), decimals)
        if i == 0 and rounded > edge:
            rounded = round(rounded - 10.0**-decimals, decimals)
        elif i == last and rounded < edge:
            rounded = round(rounded + 10.0**-decimals, decimals)
        # adding zero turns -0.0 into 0.0
        out.append(rounded + 0.0)
    return out


def generate_interval_labels(
    breaks: Sequence[float],
    *,
    compact: bool = False,
    percent: bool = False,
) -> List[str]:
    """Generate interval labels like '1.5k–20k' or '20%–40%'."""
    if len(breaks) < 2:
        return []
    if compact or percent:
        return [
            f"{format_value(breaks[i], compact=compact, percent=percent)}"
            f"–{format_value(breaks[i + 1], compact=compact, percent=percent)}"
            for i in range(len(breaks) - 1)
        ]
    precision = _shared_precision(breaks)
    return [f"{_fmt(breaks[i], precision)}–{_fmt(breaks[i + 1], precision)}" for i in range(len(breaks) - 1)]


def generate_boundary_labels(
    breaks: Sequence[float],
    *,
    compact: bool = False,
    percent: bool = False,
    interior_only: bool = True,
) -> List[str]:
    """Generate labels placed on class boundaries (ag-census style).

    With ``interior_only=True`` (default), only the edges between classes are
    labeled — not the data min/max — matching a ramp that shows break ticks
    between color blocks.
    """
    if len(breaks) < 2:
        return []
    targets: Sequence[float] = breaks[1:-1] if interior_only and len(breaks) > 2 else breaks
    return [format_value(b, compact=compact, percent=percent) for b in targets]


def _decimal_places(x: float) -> int:
    if abs(x - round(x)) < 1e-9:
        return 0
    s = f"{x:.10f}".rstrip("0")
    if "." not in s:
        return 0
    return len(s.split(".", 1)[1])


def _shared_precision(breaks: Sequence[float]) -> int:
    """Pick a decimal precision that distinguishes consecutive breaks."""
    if all(abs(x - round(x)) < 1e-9 for x in breaks):
        return 0
    precision = max((_decimal_places(x) for x in breaks), default=0)
    precision = min(precision, 6)
    for decimals in range(precision, 7):
        rounded = [round(x, decimals) for x in breaks]
        if all(a < b for a, b in zip(rounded, rounded[1:])):
            return decimals
    return 6


def _fmt(x: float, precision: int) -> str:
    if precision == 0:
        return f"{int(round(x)):,}"
    return f"{x:,.{precision}f}"


def discrete_cmap(base: Union[str, Colormap], n: int) -> ListedColormap:
    """Return a discretized colormap with n distinct colors.

    Args:
        base: Base colormap name or Colormap object. If string, will first
              try ColorBrewer palettes, then fall back to matplotlib colormaps.
        n: Number of discrete colors

    Returns:
        ListedColormap with n colors
    """
    if isinstance(base, str):
        cb_cmap = create_colorbrewer_cmap(base, n, as_continuous=False)
        if cb_cmap is not None:
            return cb_cmap
        base_cmap = matplotlib.colormaps[base]
    else:
        base_cmap = base

    # Keep an already-discrete palette when class count matches.
    if isinstance(base_cmap, ListedColormap) and base_cmap.N == n:
        return base_cmap

    colors = base_cmap(np.linspace(0.1, 0.9, n))
    return ListedColormap(colors)


def resolve_categories(
    values: pd.Series,
    categories: Union[Mapping[Any, str], Sequence[Any], None] = None,
    labels: Union[Mapping[Any, str], Sequence[str], None] = None,
    palette: Optional[Tuple[str, Optional[int]]] = None,
) -> Tuple[List[Any], List[str], List[str]]:
    """Return category values, colors and labels in legend order.

    ``categories`` is a mapping of value to color or a sequence of values
    colored from ``palette``. When omitted, the order comes from a pandas
    categorical column or from sorting the unique values.
    """
    present = list(pd.unique(values.dropna()))
    if categories is None:
        if isinstance(values.dtype, pd.CategoricalDtype):
            seen = set(present)
            keys = [c for c in values.cat.categories if c in seen]
        else:
            try:
                keys = sorted(present)
            except TypeError:
                keys = sorted(present, key=str)
    else:
        keys = list(categories)
        if len(set(keys)) != len(keys):
            raise ValueError("categories contains duplicate values")
        unlisted = [v for v in present if v not in set(keys)]
        if unlisted:
            raise ValueError(f"Values missing from legend categories: {unlisted}")

    if isinstance(categories, Mapping):
        if palette is not None:
            raise ValueError("Set colors in categories or use palette, not both")
        colors = [categories[k] for k in keys]
    else:
        colors = _category_colors(len(keys), palette)

    if labels is None:
        names = [f"{k:g}" if isinstance(k, float) else str(k) for k in keys]
    elif isinstance(labels, Mapping):
        unknown = [k for k in labels if k not in set(keys)]
        if unknown:
            raise ValueError(f"Labels given for unknown categories: {unknown}")
        names = [str(labels.get(k, k)) for k in keys]
    else:
        names = [str(label) for label in labels]
        if len(names) != len(keys):
            raise ValueError(f"labels must have {len(keys)} entries, one per category, got {len(names)}")
    return keys, colors, names


def _category_colors(n: int, palette: Optional[Tuple[str, Optional[int]]]) -> List[str]:
    """Take the first ``n`` colors of a ColorBrewer palette."""
    if n == 0:
        return []
    name, size = palette or (DEFAULT_CATEGORICAL_PALETTE, None)
    counts = get_available_counts(name)
    if size is None:
        # ColorBrewer palettes start at three colors
        size = max(n, 3)
    colors = get_palette_colors(name, size)
    if colors is None or len(colors) < n:
        raise ValueError(
            f"Palette {name!r} with {size} colors cannot fill {n} categories "
            f"(available counts: {counts or 'none'}). "
            "Pass categories as a mapping of value to color instead."
        )
    return colors[:n]
