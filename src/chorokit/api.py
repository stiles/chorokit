from __future__ import annotations

import warnings
from dataclasses import dataclass, field, replace
from typing import Any, List, Mapping, Optional, Sequence, Tuple, Literal, Union

import geopandas as gpd
import matplotlib
import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from matplotlib.colors import BoundaryNorm, ListedColormap, Normalize

from pyproj import CRS
from .projection import ensure_projected
from .legend import (
    Swatch,
    add_binned_colorbar,
    add_continuous_colorbar,
    add_missing_swatch,
    add_swatches,
)
from .layout import (
    LegendSpec,
    compute_layout,
    content_width,
    flow_swatches,
    wrap_footer,
    wrap_text,
)
from .style import Theme
from .classify import (
    compute_breaks,
    discrete_cmap,
    generate_boundary_labels,
    generate_interval_labels,
    resolve_categories,
    round_computed_breaks,
)

# temporary column holding category positions
_CODE_COLUMN = "__chorokit_code"


@dataclass
class Overlay:
    """A boundary, outline or hatched layer drawn on top of the choropleth.

    ``hatch`` takes a matplotlib pattern such as ``"///"``, drawn in
    ``edgecolor``. ``label`` adds a swatch for the layer to the legend.
    """

    gdf: gpd.GeoDataFrame
    edgecolor: str = "#666666"
    linewidth: float = 0.4
    facecolor: str = "none"
    zorder: int = 3
    hatch: Optional[str] = None
    label: Optional[str] = None


@dataclass
class Inset:
    """A separately projected panel sharing the main map's colors and legend.

    ``rect`` is (left, bottom, width, height) relative to the main map rectangle.
    Leave space below it for an optional label. Insets use independent scales.
    """

    gdf: gpd.GeoDataFrame
    rect: Tuple[float, float, float, float]
    projection: Union[int, str, CRS]
    label: Optional[str] = None
    overlays: Sequence[Overlay] = ()


@dataclass
class LegendConfig:
    kind: Literal["binned", "continuous", "categorical"] = "binned"
    title: Optional[str] = None
    location: Literal["bottom", "top"] = "top"
    # "center" (default) or "left" under the title block
    align: Literal["center", "left"] = "center"
    # deprecated and ignored: top/bottom legends are always horizontal
    orientation: Optional[str] = None
    breaks: Optional[List[float]] = None  # for binned
    # one per bin or break; for categorical, one per category or a mapping of
    # value to label
    labels: Union[List[str], Mapping[Any, str], None] = None
    vmin: Optional[float] = None  # for continuous
    vmax: Optional[float] = None  # for continuous
    # auto-classification (optional)
    scheme: Optional[str] = None  # e.g., "quantiles", "equal", "natural"
    k: int = 5
    # classify on log10 of positive values (good for skewed counts)
    log: bool = False
    # snap interior break edges to round numbers
    round_breaks: bool = False
    # "interval" → 'a–b' at bin midpoints; "boundary" → ticks on class edges
    label_style: Literal["interval", "boundary"] = "interval"
    # compact k/M formatting; percent appends '%'
    compact: bool = False
    percent: bool = False
    # show a 'No data' swatch when the value column has missing values
    show_missing: Union[bool, Literal["auto"]] = "auto"
    missing_label: str = "No data"
    # color palette preference for binned legends
    # (name, count). A count of None fits the number of classes or categories.
    # If breaks are not provided, they are computed using `scheme` (default equal
    # intervals) with `count` classes, or `k` when the count is None.
    # Continuous legends use `cmap` instead.
    palette: Optional[Tuple[str, Optional[int]]] = None
    # for categorical: ordered mapping of value to color, or a sequence of values
    # colored from `palette` (default Set2). Omit to use every value in the data.
    categories: Union[Mapping[Any, str], Sequence[Any], None] = None


@dataclass
class LayoutConfig:
    title: Optional[str] = None
    subtitle: Optional[str] = None
    source: Optional[str] = None
    credit: Optional[str] = None
    # figure width in inches; height is derived from the map's aspect ratio
    # plus the text and legend bands, so spacing is identical for any geography
    width: float = 10.0
    # optional cap on figure height in inches (default: 1.4 x width)
    max_height: Optional[float] = None
    # left, right, bottom, top margins in inches
    margins: Tuple[float, float, float, float] = (0.5, 0.5, 0.4, 0.4)
    # map projection controls (optional overrides)
    projection: Optional[Union[int, str, CRS]] = None
    auto_project: Optional[bool] = None
    # theme applied to matplotlib rcParams
    theme: Theme = field(default_factory=Theme)


# theme settings apply while drawing and are then restored
@matplotlib.rc_context()
def plot_choropleth(
    gdf: gpd.GeoDataFrame,
    value: str,
    cmap: str = "YlOrRd",
    missing_color: str = "#E6E6E6",
    edgecolor: str = "#FFFFFF",
    linewidth: float = 0.5,
    legend: Optional[LegendConfig] = None,
    layout: Optional[LayoutConfig] = None,
    overlays: Optional[Sequence[Overlay]] = None,
    auto_project_data: bool = True,
    projection: Optional[Union[int, str, CRS]] = None,
    # convenience passthroughs so callers can avoid constructing LayoutConfig
    title: Optional[str] = None,
    subtitle: Optional[str] = None,
    source: Optional[str] = None,
    credit: Optional[str] = None,
    insets: Optional[Sequence[Inset]] = None,
) -> Tuple[Figure, Axes]:
    """End-to-end choropleth with clean defaults for projection, legend and layout.

    Figure height is derived from the projected data's aspect ratio plus the
    text and legend bands, so spacing is identical for any geography.

    Pass ``overlays`` (e.g. state boundaries) to draw outline layers on top
    of the filled polygons. ``insets`` share classification, normalization and
    missing-data styling with the main map, while using their own projections.

    Use ``LegendConfig(kind="categorical")`` for named categories. ``cmap`` does
    not apply to them; colors come from ``categories`` or ``palette``.
    """
    legend = legend or LegendConfig()
    # copy so text passed here does not carry over when a layout is reused
    text = dict(title=title, subtitle=subtitle, source=source, credit=credit)
    layout = replace(
        layout or LayoutConfig(), **{k: v for k, v in text.items() if v is not None}
    )

    # projection (layout overrides if set)
    effective_auto = auto_project_data if layout.auto_project is None else bool(layout.auto_project)
    proj_to_use: Optional[Union[int, str, CRS]] = projection if projection is not None else layout.projection
    if proj_to_use is not None:
        gdf_plot = gdf.to_crs(proj_to_use)
    else:
        gdf_plot = ensure_projected(gdf) if effective_auto else gdf

    target_crs = gdf_plot.crs

    inset_data = []
    for inset in insets or ():
        x, y, w, h = inset.rect
        if not (0 <= x < 1 and 0 <= y < 1 and w > 0 and h > 0 and x + w <= 1 and y + h <= 1):
            raise ValueError("Inset rectangles must fit within the main map rectangle")
        if inset.gdf.empty:
            continue
        inset_data.append((inset, inset.gdf.to_crs(inset.projection)))
    # Concatenate values only: geometries remain in each panel's native CRS.
    values = (
        pd.concat([gdf_plot[value]] + [data[value] for _, data in inset_data], ignore_index=True)
        if inset_data else gdf_plot[value]
    )

    colormap = matplotlib.colormaps[cmap]
    if legend.kind == "continuous" and legend.palette is not None:
        _warn("palette is ignored for continuous legends; use cmap instead")

    norm: Union[BoundaryNorm, Normalize, None] = None
    breaks_to_use: Optional[List[float]] = legend.breaks
    labels_to_use = legend.labels
    fill_column = value
    category_swatches: List[Swatch] = []

    if legend.kind == "categorical":
        keys, colors, names = resolve_categories(
            values, legend.categories, legend.labels, legend.palette
        )
        category_swatches = [Swatch(name, color) for name, color in zip(names, colors)]
        fill_column = _CODE_COLUMN
        codes = {key: i for i, key in enumerate(keys)}
        gdf_plot = _with_codes(gdf_plot, value, codes)
        inset_data = [(inset, _with_codes(data, value, codes)) for inset, data in inset_data]
        if keys:
            colormap = ListedColormap(colors)
            norm = BoundaryNorm([i - 0.5 for i in range(len(keys) + 1)], ncolors=len(keys))

    if legend.kind == "binned":
        palette_name: Optional[str] = None
        palette_n: Optional[int] = None
        if legend.palette is not None:
            palette_name, palette_n = legend.palette

        if breaks_to_use is None:
            if legend.scheme or legend.palette is not None:
                _require_numeric(values, value)
                breaks_to_use = compute_breaks(
                    values,
                    scheme=legend.scheme or "equal",
                    k=palette_n or legend.k,
                    log=legend.log,
                    round_breaks=legend.round_breaks,
                )
        if breaks_to_use is not None and labels_to_use is None:
            if legend.breaks is None:
                # the map and the legend text share these edges
                breaks_to_use = round_computed_breaks(
                    breaks_to_use, compact=legend.compact, keep_interior=legend.round_breaks
                )
            if legend.label_style == "boundary":
                labels_to_use = generate_boundary_labels(
                    breaks_to_use, compact=legend.compact, percent=legend.percent
                )
            else:
                labels_to_use = generate_interval_labels(
                    breaks_to_use, compact=legend.compact, percent=legend.percent
                )

        if palette_n is not None:
            colormap = discrete_cmap(palette_name or cmap, palette_n)
        elif breaks_to_use:
            colormap = discrete_cmap(palette_name or colormap, len(breaks_to_use) - 1)
        if breaks_to_use:
            outside = _outside_breaks_message(
                values, breaks_to_use, value, log=legend.log and legend.breaks is None
            )
            if outside:
                _warn(outside)

    if legend.kind == "binned" and breaks_to_use:
        norm = BoundaryNorm(breaks_to_use, ncolors=colormap.N, clip=False)
    elif legend.kind == "continuous" and legend.vmin is not None and legend.vmax is not None:
        norm = Normalize(vmin=legend.vmin, vmax=legend.vmax)

    if inset_data and norm is None:
        # GeoPandas would otherwise normalize each panel independently when
        # no explicit breaks or continuous limits were supplied.
        finite_values = values.dropna()
        norm = Normalize(
            vmin=legend.vmin if legend.kind == "continuous" and legend.vmin is not None else (
                finite_values.min() if not finite_values.empty else 0
            ),
            vmax=legend.vmax if legend.kind == "continuous" and legend.vmax is not None else (
                finite_values.max() if not finite_values.empty else 1
            ),
        )

    has_bar = (
        (legend.kind == "binned" and bool(breaks_to_use))
        or (legend.kind == "continuous" and legend.vmin is not None and legend.vmax is not None)
    )
    has_legend = has_bar or bool(category_swatches)
    has_missing = bool(values.isna().any())
    if legend.show_missing == "auto":
        draw_missing = has_missing and has_legend
    else:
        draw_missing = bool(legend.show_missing) and has_legend

    swatches = list(category_swatches)
    if category_swatches and draw_missing:
        swatches.append(Swatch(legend.missing_label, missing_color))
    swatches += _overlay_swatches(overlays, insets)

    if layout.theme:
        layout.theme.apply()
    # measured after the theme sets the font
    text_w = content_width(layout.width, layout.margins)
    layout = _wrap_layout_text(layout, text_w)
    minx, miny, maxx, maxy = gdf_plot.total_bounds
    span_x = float(maxx - minx)
    span_y = float(maxy - miny)
    map_aspect = span_x / span_y if span_x > 0 and span_y > 0 else 1.0

    legend_spec = None
    if has_bar or swatches:
        legend_spec = LegendSpec(
            location=legend.location, has_title=bool(legend.title), align=legend.align, has_bar=has_bar
        )
        rows = flow_swatches([s.label for s in swatches], text_w, legend_spec.tick_fontsize)
        legend_spec = replace(legend_spec, swatch_rows=len(rows))
    computed = compute_layout(
        map_aspect,
        width=layout.width,
        margins=layout.margins,
        theme=layout.theme,
        has_title=bool(layout.title),
        has_subtitle=bool(layout.subtitle),
        has_source=bool(layout.source),
        has_credit=bool(layout.credit),
        legend=legend_spec,
        max_height=layout.max_height,
        title_lines=_line_count(layout.title),
        subtitle_lines=_line_count(layout.subtitle),
        footer_lines=max(_line_count(layout.source), _line_count(layout.credit)),
    )

    fig = plt.figure(figsize=(computed.fig_width, computed.fig_height))
    ax = fig.add_axes(computed.map_rect)
    ax.set_axis_off()
    ax.margins(0)

    plot_kwargs = dict(
        column=fill_column,
        cmap=colormap,
        edgecolor=edgecolor,
        linewidth=linewidth,
        missing_kwds={"color": missing_color, "label": legend.missing_label},
        legend=False,
    )
    if norm is not None:
        plot_kwargs["norm"] = norm

    gdf_plot.plot(ax=ax, **plot_kwargs)
    try:
        ax.set_aspect("equal")
    except Exception:
        pass

    if overlays:
        # the layout was sized to the main layer, so overlays must not widen the view
        xlim, ylim = ax.get_xlim(), ax.get_ylim()
        for overlay in overlays:
            ogdf = overlay.gdf
            if target_crs is not None and ogdf.crs is not None and ogdf.crs != target_crs:
                ogdf = ogdf.to_crs(target_crs)
            elif target_crs is not None and ogdf.crs is None:
                ogdf = ogdf.set_crs(target_crs)
            _draw_overlay(ax, ogdf, overlay)
        ax.set_xlim(xlim)
        ax.set_ylim(ylim)

    for inset, data in inset_data:
        mx, my, mw, mh = computed.map_rect
        x, y, w, h = inset.rect
        iax = fig.add_axes((mx + x * mw, my + y * mh, w * mw, h * mh), label=inset.label)
        iax.set_facecolor("none")
        iax.set_axis_off()
        iax.margins(0.02)
        data.plot(ax=iax, **plot_kwargs)
        iax.set_aspect("equal")
        # Outlines should not change the inset viewport.
        xlim, ylim = iax.get_xlim(), iax.get_ylim()
        for overlay in inset.overlays:
            ogdf = overlay.gdf.to_crs(data.crs)
            if not ogdf.empty:
                _draw_overlay(iax, ogdf, overlay)
        iax.set_xlim(xlim)
        iax.set_ylim(ylim)
        if inset.label:
            iax.text(
                0.5, -0.04, inset.label, transform=iax.transAxes, ha="center", va="top",
                fontsize=layout.theme.source_fontsize, color=layout.theme.quiet_color,
            )

    if computed.legend_rect is not None:
        if legend.kind == "binned" and breaks_to_use:
            add_binned_colorbar(
                fig=fig,
                cmap=colormap,
                breaks=breaks_to_use,
                labels=labels_to_use,
                rect=computed.legend_rect,
                label=legend.title,
            )
        elif legend.kind == "continuous" and legend.vmin is not None and legend.vmax is not None:
            add_continuous_colorbar(
                fig=fig,
                cmap=colormap,
                vmin=legend.vmin,
                vmax=legend.vmax,
                rect=computed.legend_rect,
                label=legend.title,
            )
        if draw_missing:
            add_missing_swatch(
                fig,
                computed.legend_rect,
                color=missing_color,
                label=legend.missing_label,
                text_color=layout.theme.quiet_color,
            )

    if computed.swatch_rect is not None:
        add_swatches(
            fig,
            swatches,
            computed.swatch_rect,
            # a colorbar already carries the title
            label=None if has_bar else legend.title,
            align=legend.align,
        )

    _add_layout_text(fig, layout, computed)

    return fig, ax


def _warn(message: str) -> None:
    # point at the caller: _warn, plot_choropleth and its rc_context wrapper
    warnings.warn(message, UserWarning, stacklevel=4)


def _outside_breaks_message(
    values: pd.Series, breaks: Sequence[float], name: str, *, log: bool
) -> Optional[str]:
    """Describe values that the legend's classes do not cover, if any."""
    numbers = pd.to_numeric(values, errors="coerce").dropna()
    outside = numbers[(numbers < breaks[0]) | (numbers > breaks[-1])]
    if outside.empty:
        return None
    reason = " Log classification skips zero and negative values." if log else ""
    return (
        f"{len(outside)} value(s) in column {name!r} fall outside the legend range "
        f"{breaks[0]:g} to {breaks[-1]:g} (found {outside.min():g} to {outside.max():g}) "
        f"and are drawn in the nearest end color.{reason}"
    )


def _with_codes(gdf: gpd.GeoDataFrame, value: str, codes: Mapping[Any, int]) -> gpd.GeoDataFrame:
    """Add a column of category positions; missing values stay missing."""
    return gdf.assign(**{_CODE_COLUMN: gdf[value].astype(object).map(codes).astype(float)})


def _require_numeric(values: pd.Series, name: str) -> None:
    try:
        values.dropna().astype(float)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"Column {name!r} is not numeric and cannot be binned. "
            'Use LegendConfig(kind="categorical") for named categories.'
        ) from exc


def _draw_overlay(ax: Axes, gdf: gpd.GeoDataFrame, overlay: Overlay) -> None:
    kwargs = {"hatch": overlay.hatch} if overlay.hatch else {}
    gdf.plot(
        ax=ax,
        facecolor=overlay.facecolor,
        edgecolor=overlay.edgecolor,
        linewidth=overlay.linewidth,
        zorder=overlay.zorder,
        **kwargs,
    )


def _overlay_swatches(
    overlays: Optional[Sequence[Overlay]], insets: Optional[Sequence[Inset]]
) -> List[Swatch]:
    """One swatch per labeled overlay; insets repeating a label share it."""
    layers = list(overlays or ())
    for inset in insets or ():
        layers.extend(inset.overlays)
    found = {}
    for layer in layers:
        if layer.label and layer.label not in found:
            found[layer.label] = Swatch(
                layer.label, layer.facecolor, layer.edgecolor, layer.linewidth, layer.hatch
            )
    return list(found.values())


def _line_count(text: Optional[str]) -> int:
    return text.count("\n") + 1 if text else 1


def _wrap_layout_text(layout: LayoutConfig, max_width: float) -> LayoutConfig:
    """Return a copy of ``layout`` with text wrapped to ``max_width`` inches."""
    theme = layout.theme
    source, credit = wrap_footer(layout.source, layout.credit, max_width, theme.source_fontsize)
    title, subtitle = layout.title, layout.subtitle
    if title:
        title = wrap_text(title, max_width, theme.title_fontsize, theme.title_weight)
    if subtitle:
        subtitle = wrap_text(subtitle, max_width, theme.subtitle_fontsize)
    return replace(layout, title=title, subtitle=subtitle, source=source, credit=credit)


def _add_layout_text(fig: Figure, layout: LayoutConfig, computed) -> None:
    """Add title, subtitle, source and credit at layout-computed anchors."""
    theme = layout.theme

    if layout.title and computed.title_pos:
        x, y = computed.title_pos
        fig.text(x, y, layout.title, ha="left", va="top",
                 fontsize=theme.title_fontsize, weight=theme.title_weight, color="#000")

    if layout.subtitle and computed.subtitle_pos:
        x, y = computed.subtitle_pos
        fig.text(x, y, layout.subtitle, ha="left", va="top",
                 fontsize=theme.subtitle_fontsize, color=theme.text_color)

    if layout.source and computed.source_pos:
        x, y = computed.source_pos
        fig.text(x, y, layout.source, ha="left", va="bottom",
                 fontsize=theme.source_fontsize, color=theme.quiet_color)

    if layout.credit and computed.credit_pos:
        x, y = computed.credit_pos
        fig.text(x, y, layout.credit, ha="right", va="bottom",
                 fontsize=theme.source_fontsize, color=theme.quiet_color)
