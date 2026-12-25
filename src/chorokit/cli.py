from __future__ import annotations

import argparse

import geopandas as gpd
from pandas.api.types import is_bool_dtype, is_numeric_dtype

from .api import plot_choropleth, LayoutConfig, LegendConfig
from .us import plot_us_choropleth


def _parse_categories(text: str, numeric: bool):
    """Parse 'a=#111111,b=#222222' into a mapping, or 'a,b' into a list."""
    items = [x.strip() for x in text.split(",") if x.strip()]
    has_color = ["=" in x for x in items]
    if any(has_color) and not all(has_color):
        raise ValueError("give every category a color or none of them")
    pairs = [x.rsplit("=", 1) if "=" in x else (x, None) for x in items]
    keys = [float(k) if numeric else k.strip() for k, _ in pairs]
    if len(set(keys)) != len(keys):
        raise ValueError("duplicate category")
    if any(has_color):
        return {key: color.strip() for key, (_, color) in zip(keys, pairs)}
    return keys


def main() -> None:
    p = argparse.ArgumentParser(prog="chorokit", description="Make a clean choropleth from a GeoJSON and column")
    p.add_argument("geo", help="Path to GeoJSON or any file supported by GeoPandas")
    p.add_argument("value", help="Column name to visualize")
    p.add_argument("-o", "--output", help="Output image path (png, svg, pdf)")
    p.add_argument("--title", default=None)
    p.add_argument("--subtitle", default=None)
    p.add_argument("--source", default=None)
    p.add_argument("--credit", default=None)
    p.add_argument("--cmap", default="YlOrRd")
    p.add_argument("--legend-title", default=None)
    p.add_argument("--legend-kind", choices=["binned", "continuous", "categorical"], default="binned")
    p.add_argument("--legend-location", choices=["bottom", "top"], default="top")
    p.add_argument("--legend-align", choices=["center", "left"], default="center")
    p.add_argument(
        "--legend-breaks",
        help="Comma-separated breaks for binned legend (e.g., 0,10,20,30)",
        default=None,
    )
    p.add_argument(
        "--legend-labels",
        help="Comma-separated labels for a binned or categorical legend (must align with breaks or categories)",
        default=None,
    )
    p.add_argument(
        "--categories",
        help="Ordered categories for --legend-kind categorical, as value=color pairs or values only "
        "(e.g., low=#fee8c8,high=#e34a33 or low,high)",
        default=None,
    )
    p.add_argument("--scheme", help="Auto classification scheme: quantiles, equal, natural", default=None)
    p.add_argument("-k", type=int, default=5, help="Number of classes when using --scheme")
    p.add_argument("--log", action="store_true", help="Classify on log10 of positive values")
    p.add_argument("--round-breaks", action="store_true", help="Snap interior breaks to round numbers")
    p.add_argument("--label-style", choices=["interval", "boundary"], default="interval")
    p.add_argument("--compact", action="store_true", help="Format labels with k/M suffixes")
    p.add_argument("--percent", action="store_true", help="Format labels as percents")
    p.add_argument(
        "--palette",
        help="Palette name and count like Reds:5 or Spectral:7 (overrides cmap, sizes discrete colors)",
        default=None,
    )
    p.add_argument("--vmin", type=float, default=None)
    p.add_argument("--vmax", type=float, default=None)
    p.add_argument("--no-auto-project", action="store_true", help="Do not auto-project data")
    p.add_argument("--projection", help="Target CRS (EPSG code like 5070 or proj string)", default=None)
    p.add_argument(
        "--us-composite", "--us-insets", dest="us_composite", metavar="FIPS_COLUMN",
        help="Reposition Alaska/Hawaii using a state or county FIPS column (50 states and DC only)",
    )
    p.add_argument(
        "--width",
        type=float,
        default=10.0,
        help="Figure width in inches (height is derived from the map aspect)",
    )

    args = p.parse_args()
    if args.us_composite and (args.projection is not None or args.no_auto_project):
        p.error("--us-composite sets regional projections; omit --projection and --no-auto-project")

    gdf = gpd.read_file(args.geo)

    breaks = None
    labels = None
    if args.legend_breaks:
        breaks = [float(x.strip()) for x in args.legend_breaks.split(",") if x.strip()]
    if args.legend_labels:
        labels = [x.strip() for x in args.legend_labels.split(",") if x.strip()]

    categories = None
    if args.categories:
        if args.legend_kind != "categorical":
            p.error("--categories needs --legend-kind categorical")
        column = gdf[args.value]
        try:
            categories = _parse_categories(
                args.categories, numeric=is_numeric_dtype(column) and not is_bool_dtype(column)
            )
        except ValueError as exc:
            p.error(f"--categories: {exc}")

    palette = None
    if args.palette:
        if ":" in args.palette:
            name, n = args.palette.split(":", 1)
            try:
                palette = (name, int(n))
            except ValueError:
                palette = (name, None)
        else:
            palette = (args.palette, None)

    legend = LegendConfig(
        title=args.legend_title,
        kind=args.legend_kind,
        location=args.legend_location,
        align=args.legend_align,
        breaks=breaks,
        labels=labels,
        scheme=args.scheme,
        k=args.k,
        log=args.log,
        round_breaks=args.round_breaks,
        label_style=args.label_style,
        compact=args.compact,
        percent=args.percent,
        palette=palette,  # type: ignore[arg-type]
        vmin=args.vmin,
        vmax=args.vmax,
        categories=categories,
    )
    layout = LayoutConfig(
        title=args.title,
        subtitle=args.subtitle,
        source=args.source,
        credit=args.credit,
        width=args.width,
    )

    plot = plot_us_choropleth if args.us_composite else plot_choropleth
    projection_options = (
        {"fips": args.us_composite} if args.us_composite else {
            "auto_project_data": not args.no_auto_project,
            "projection": int(args.projection) if args.projection and args.projection.isdigit() else args.projection,
        }
    )
    fig, _ = plot(
        gdf,
        value=args.value,
        cmap=args.cmap,
        legend=legend,
        layout=layout,
        **projection_options,
    )

    if args.output:
        fig.savefig(args.output, dpi=300)
    else:
        import matplotlib.pyplot as plt

        plt.show()


if __name__ == "__main__":
    main()
