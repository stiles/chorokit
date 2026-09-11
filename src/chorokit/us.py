"""Composite U.S. maps with repositioned Alaska and Hawaii geometry."""

from __future__ import annotations

from dataclasses import replace

import geopandas as gpd
import pandas as pd
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from shapely import affinity

from .api import LayoutConfig, plot_choropleth

# State and D.C. FIPS codes. Territories must be selected explicitly by the
# caller rather than silently drawn with the 50 states.
_STATE_FIPS = frozenset(
    "01 02 04 05 06 08 09 10 11 12 13 15 16 17 18 19 20 21 22 23 24 25 "
    "26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 41 42 44 45 46 47 48 "
    "49 50 51 53 54 55 56".split()
)

# Project each region in a suitable equal-area CRS, then scale and place the
# noncontiguous states in the main EPSG:5070 drawing plane. These constants give
# Alaska and Hawaii the familiar proportions used by printed U.S. maps.
_REGIONS = {
    "conus": (5070, 1.0, 0.0, 0.0),
    "alaska": (3338, 0.27, -1_600_000.0, 185_000.0),
    "hawaii": (
        "+proj=laea +lat_0=20 +lon_0=-157 +datum=WGS84 +units=m +no_defs",
        0.65,
        -832_000.0,
        427_000.0,
    ),
}


def _split_us(gdf: gpd.GeoDataFrame, fips: str) -> dict[str, gpd.GeoDataFrame]:
    if gdf.crs is None:
        raise ValueError("U.S. maps require an explicit CRS on every layer")
    if fips not in gdf:
        raise ValueError(f"Missing FIPS column {fips!r}")
    codes = gdf[fips].astype("string").str.strip()
    # Accept numeric state codes and county codes that lost a leading zero,
    # while rejecting floats, missing values, abbreviations and invalid states.
    valid = codes.str.fullmatch(r"(?:\d{1,2}|\d{4,5})").fillna(False)
    state = codes.str.zfill(2).where(codes.str.len() <= 2, codes.str.zfill(5).str[:2])
    valid &= state.isin(_STATE_FIPS)
    if not valid.all():
        invalid = codes[~valid].drop_duplicates().tolist()
        raise ValueError(
            f"Expected state or county FIPS for the 50 states and D.C.; got {invalid}. "
            "Filter territories before calling plot_us_choropleth."
        )
    return {
        "conus": gdf.loc[~state.isin(["02", "15"])],
        "alaska": gdf.loc[state == "02"],
        "hawaii": gdf.loc[state == "15"],
    }


def _transform_region(gdf: gpd.GeoDataFrame, region: str) -> gpd.GeoDataFrame:
    projection, scale, xoff, yoff = _REGIONS[region]
    transformed = gdf.to_crs(projection).copy()
    if region != "conus":
        transformed.geometry = transformed.geometry.map(
            lambda geometry: affinity.affine_transform(
                geometry, [scale, 0.0, 0.0, scale, xoff, yoff]
            )
        )
        transformed = transformed.set_crs(5070, allow_override=True)
    return transformed


def _compose_us(
    gdf: gpd.GeoDataFrame,
    fips: str,
    *,
    require_conus: bool = True,
) -> gpd.GeoDataFrame:
    groups = _split_us(gdf, fips)
    if require_conus and groups["conus"].empty:
        raise ValueError("U.S. maps need at least one lower-48 or D.C. feature")
    pieces = [
        _transform_region(group, region)
        for region, group in groups.items()
        if not group.empty
    ]
    return gpd.GeoDataFrame(pd.concat(pieces, ignore_index=True), crs=5070)


def plot_us_choropleth(
    gdf: gpd.GeoDataFrame,
    value: str,
    *,
    fips: str = "fips",
    **kwargs,
) -> tuple[Figure, Axes]:
    """Plot all 50 states and D.C. in one conventional composite map.

    ``fips`` names a column of state (2-digit) or county (5-digit) FIPS codes
    on the input and any overlays. Regions absent from the input are omitted;
    at least one lower-48/DC feature is required. Territories are rejected.

    The lower 48 and D.C. use EPSG:5070. Alaska and Hawaii are projected in
    local equal-area coordinate systems, scaled to familiar atlas proportions,
    and repositioned beneath the Southwest in the same axes. Classification and
    legend calculation therefore operate on one combined national layer.

    Other keyword arguments are passed to :func:`plot_choropleth`, including
    ``legend``, ``layout``, ``overlays`` and text/style options. Projection and
    custom inset overrides belong to ``plot_choropleth`` instead.
    """
    for reserved in ("projection", "auto_project_data", "insets"):
        if reserved in kwargs:
            raise ValueError(
                f"{reserved} is fixed by plot_us_choropleth; "
                "use plot_choropleth for custom maps"
            )
    layout = kwargs.pop("layout", None) or LayoutConfig()
    if layout.projection is not None or layout.auto_project is not None:
        raise ValueError(
            "U.S. map projections are fixed; leave layout projection/auto_project unset"
        )

    overlays = [
        replace(overlay, gdf=_compose_us(overlay.gdf, fips, require_conus=False))
        for overlay in kwargs.pop("overlays", None) or ()
    ]
    return plot_choropleth(
        _compose_us(gdf, fips),
        value=value,
        projection=5070,
        layout=replace(layout),
        overlays=overlays,
        **kwargs,
    )
