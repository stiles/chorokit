"""Palettes, text wrapping, layout reuse, categorical fills and hatched overlays."""

from __future__ import annotations

import json
import warnings
from pathlib import Path

import geopandas as gpd
import matplotlib
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pytest
from matplotlib.colors import to_hex, to_rgba
from shapely.geometry import box

from chorokit import Inset, LayoutConfig, LegendConfig, Overlay, plot_choropleth, plot_us_choropleth
from chorokit.classify import compute_breaks, generate_interval_labels, resolve_categories, round_computed_breaks
from chorokit.layout import text_width, wrap_text
from chorokit.palettes import ALL_PALETTES, get_palette_colors
from chorokit.style import Theme

# exported from palettable 3.x
REFERENCE = json.loads((Path(__file__).parent / "colorbrewer_reference.json").read_text())

ZONES = {"Coastal": "#a6cee3", "Inland": "#fdbf6f", "Desert": "#e31a1c"}
LONG = "Outdoor activity limits begin at a lower temperature on the coast than in the desert. " * 3


@pytest.fixture(autouse=True)
def _close_figs():
    yield
    plt.close("all")


@pytest.fixture
def zones():
    return gpd.GeoDataFrame(
        {
            "zone": ["Coastal", "Inland", "Desert", None],
            "code": [1, 2, 3, 1],
            "v": [1.0, 2.0, 3.0, 4.0],
        },
        geometry=[box(i * 1e5, 0, (i + 1) * 1e5, 2e5) for i in range(4)],
        crs="EPSG:5070",
    )


def _all_text(fig):
    texts = list(fig.texts)
    for ax in fig.axes:
        texts += ax.texts
    return [t.get_text() for t in texts]


def _facecolors(ax):
    return {tuple(np.round(c, 3)) for coll in ax.collections for c in coll.get_facecolors()}


def _rgba(*colors):
    return {tuple(np.round(to_rgba(c), 3)) for c in colors}


# palettes


def test_palettes_match_colorbrewer_reference():
    ours = {name: {str(n): " ".join(c) for n, c in counts.items()} for name, counts in ALL_PALETTES.items()}
    assert ours == REFERENCE


# binned legend


@pytest.mark.parametrize("labels", [None, ["a", "b", "c"]])
def test_binned_legend_has_no_minor_ticks(zones, labels):
    fig, _ = plot_choropleth(zones, "v", legend=LegendConfig(breaks=[0, 1.5, 2.5, 5], labels=labels))
    fig.canvas.draw()
    assert len(fig.axes[1].xaxis.get_minorticklocs()) == 0


@pytest.mark.parametrize(
    "breaks, kwargs, expected",
    [
        ([0.0, 21.829736, 37.322667, 95.8776], {}, [0, 22, 37, 96]),
        ([16.820694, 20.531388, 21.191446], {}, [16.8, 20.5, 21.2]),
        ([0.001517, 0.088812, 0.142562], {}, [0, 0.09, 0.15]),
        ([-0.2, 17.64, 40.3], {}, [-1, 18, 41]),
        ([1234.5, 13071.6, 1234567.8], {}, [1234, 13072, 1234568]),
        ([1234.5, 13071.6, 1234567.8], {"compact": True}, [1200, 13000, 1300000]),
        ([0.899122, 12.5, 40.0, 480.5527], {"keep_interior": True}, [0, 12.5, 40, 481]),
        ([7.123, 7.123], {}, [7.123, 7.123]),
    ],
)
def test_round_computed_breaks(breaks, kwargs, expected):
    assert round_computed_breaks(breaks, **kwargs) == expected


@pytest.mark.parametrize("compact", [False, True])
@pytest.mark.parametrize("scheme", ["quantiles", "equal", "natural"])
def test_rounded_breaks_stay_distinct_and_cover_the_data(scheme, compact):
    rng = np.random.default_rng(0)
    for values in (rng.lognormal(3, 1, 200), rng.beta(2, 8, 200), rng.normal(0, 20, 200), 10 ** rng.uniform(0, 7, 200)):
        breaks = compute_breaks(pd.Series(values), scheme=scheme, k=7)
        rounded = round_computed_breaks(breaks, compact=compact)
        assert all(a < b for a, b in zip(rounded, rounded[1:]))
        assert rounded[0] <= values.min() and rounded[-1] >= values.max()
        labels = generate_interval_labels(rounded, compact=compact)
        assert len(set(labels)) == len(breaks) - 1


def _tick_labels(fig):
    return [t.get_text() for t in fig.axes[1].get_xticklabels()]


def test_map_and_legend_share_rounded_breaks(zones):
    zones["v"] = [0.0, 21.829736, 58.0592, 480.5527]
    fig, ax = plot_choropleth(zones, "v", legend=LegendConfig(scheme="quantiles", k=2))
    assert _tick_labels(fig) == ["0–40", "40–481"]
    np.testing.assert_allclose(ax.collections[0].norm.boundaries, [0, 40, 481])
    fig, _ = plot_choropleth(zones, "v", legend=LegendConfig(breaks=[0, 12.125, 500]))
    assert _tick_labels(fig) == ["0.000–12.125", "12.125–500.000"]


@pytest.mark.parametrize("options", [{}, {"compact": True}, {"percent": True}, {"round_breaks": True}])
@pytest.mark.parametrize("scheme", ["quantiles", "equal", "natural"])
def test_labels_state_the_exact_map_breaks(scheme, options):
    rng = np.random.default_rng(1)
    for values in (rng.lognormal(3, 1, 120), rng.beta(2, 8, 120), 10 ** rng.uniform(1, 7, 120)):
        gdf = gpd.GeoDataFrame({"v": values}, geometry=[box(i, 0, i + 1, 50) for i in range(120)], crs="EPSG:5070")
        fig, ax = plot_choropleth(gdf, "v", legend=LegendConfig(scheme=scheme, k=5, **options))
        edges = [part for label in _tick_labels(fig) for part in label.split("–")]
        stated = [_parse(e) for e in edges[::2] + edges[-1:]]
        np.testing.assert_allclose(stated, ax.collections[0].norm.boundaries, rtol=1e-9)
        plt.close(fig)


def _parse(text):
    scale = {"k": 1e3, "M": 1e6}.get(text[-1], 1)
    return float(text.rstrip("kM%").replace(",", "")) * scale


def _hex(ax):
    return [to_hex(c) for c in ax.collections[0].get_facecolors()]


@pytest.mark.parametrize("options", [dict(scheme="quantiles", k=3), dict(k=3), dict(breaks=[1, 2, 3, 4])])
def test_palette_without_count_fits_the_classes(zones, options):
    _, ax = plot_choropleth(zones, "v", legend=LegendConfig(palette=("Blues", None), **options))
    assert set(_hex(ax)) == set(get_palette_colors("Blues", 3))


def test_palette_count_without_name_uses_cmap(zones):
    _, ax = plot_choropleth(zones, "v", cmap="Blues", legend=LegendConfig(palette=(None, 4)))
    assert _hex(ax) == get_palette_colors("Blues", 4)


def test_palette_on_continuous_legend_warns(zones):
    with pytest.warns(UserWarning, match="use cmap"):
        plot_choropleth(zones, "v", legend=LegendConfig(kind="continuous", vmin=0, vmax=5, palette=("Blues", 5)))


def test_values_outside_breaks_warn_at_the_caller(zones):
    zones["v"] = [-50.0, 5.0, 999.0, np.nan]
    with pytest.warns(UserWarning, match=r"2 value\(s\) in column 'v'.*0 to 20 \(found -50 to 999\)") as caught:
        plot_choropleth(zones, "v", legend=LegendConfig(breaks=[0, 10, 20]))
    assert caught[0].filename == __file__


def test_log_scheme_warns_about_zero_and_negative_values(zones):
    zones["v"] = [-5.0, 0.0, 10.0, 1000.0]
    with pytest.warns(UserWarning, match=r"2 value\(s\).*Log classification"):
        plot_choropleth(zones, "v", legend=LegendConfig(scheme="equal", k=2, log=True))


@pytest.mark.parametrize("breaks", [[1, 2, 4], None])
def test_covered_values_do_not_warn(zones, breaks):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        plot_choropleth(zones, "v", legend=LegendConfig(breaks=breaks, scheme="quantiles"))


def test_all_missing_values_with_scheme_render(zones):
    zones["v"] = np.nan
    fig, _ = plot_choropleth(zones, "v", legend=LegendConfig(scheme="quantiles"))
    fig.canvas.draw()


@pytest.mark.parametrize("location", ["top", "bottom"])
def test_figure_text_and_legend_content(zones, location):
    legend = LegendConfig(breaks=[0, 2, 5], title="Rate", location=location)
    fig, ax = plot_choropleth(zones, "v", legend=legend, title="T", subtitle="Sub", source="Src", credit="Cr")
    assert _all_text(fig) == ["T", "Sub", "Src", "Cr"]
    bar = fig.axes[1]
    assert bar.get_title() == "Rate"
    assert _tick_labels(fig) == ["0–2", "2–5"]
    assert (bar.get_position().y0 > ax.get_position().y1) == (location == "top")


def test_global_matplotlib_settings_are_restored(zones):
    with matplotlib.rc_context({"font.family": ["monospace"], "text.color": "red"}):
        before = matplotlib.rcParams.copy()
        fig, _ = plot_choropleth(zones, "v", title="T")
        assert matplotlib.rcParams == before
    assert fig.texts[0].get_fontfamily() == ["Barlow"]


def test_overlay_does_not_widen_the_view(zones):
    wide = gpd.GeoDataFrame(geometry=[box(-1e6, -1e6, 2e6, 2e6)], crs=zones.crs)
    _, ax = plot_choropleth(zones, "v", overlays=[Overlay(wide)])
    assert ax.get_xlim() == (0, 4e5) and ax.get_ylim() == (0, 2e5)


# layout reuse


def test_layout_is_not_changed(zones):
    layout = LayoutConfig(title="Original", width=4)
    fig, _ = plot_choropleth(zones, "v", layout=layout, title="New", subtitle=LONG, source="S", credit="C")
    assert "New" in _all_text(fig)
    assert layout == LayoutConfig(title="Original", width=4)


# text wrapping


def test_wrap_text_keeps_fitting_text_and_line_breaks():
    assert wrap_text("two  spaces\nand a break", 10, 12) == "two  spaces\nand a break"


def test_wrap_text_splits_words_and_long_urls():
    url = "https://example.org/" + "path/" * 30
    wrapped = wrap_text(f"Source: {url}", 3, 9)
    assert all(text_width(line, 9) <= 3 for line in wrapped.split("\n"))
    assert wrapped.replace("\n", "").replace(" ", "") == f"Source:{url}"


@pytest.mark.parametrize("font", ["Barlow", "DejaVu Sans"])
@pytest.mark.parametrize("width", [4, 10])
def test_long_text_stays_inside_margins_without_overlap(zones, font, width):
    layout = LayoutConfig(theme=Theme(font_family=font), width=width)
    fig, ax = plot_choropleth(
        zones, "v", layout=layout, title=LONG, subtitle=LONG, source=LONG, credit="Map by a newsroom",
    )
    renderer = fig.canvas.get_renderer()
    title, subtitle, source, credit = [t.get_window_extent(renderer) for t in fig.texts]
    left, right = 0.5 * fig.dpi, (width - 0.5) * fig.dpi
    for box_ in (title, subtitle, source, credit):
        assert box_.x0 >= left - 2 and box_.x1 <= right + 2
        assert box_.y0 >= 0 and box_.y1 <= fig.bbox.height
    map_box = ax.get_window_extent(renderer)
    assert title.y0 > subtitle.y1
    assert subtitle.y0 > map_box.y1
    assert map_box.y0 > source.y1
    assert source.x1 < credit.x0


# categorical fills


def test_categorical_colors_order_and_missing(zones):
    fig, ax = plot_choropleth(zones, "zone", legend=LegendConfig(kind="categorical", categories=ZONES, title="Zone"))
    assert _facecolors(ax) == _rgba(*ZONES.values(), "#E6E6E6")
    assert _all_text(fig) == ["Coastal", "Inland", "Desert", "No data", "Zone"]
    assert "__chorokit_code" not in zones


def test_categorical_numeric_codes_with_label_mapping(zones):
    legend = LegendConfig(
        kind="categorical", categories=[3, 1, 2], palette=("Dark2", 3), labels={1: "One", 2: "Two", 3: "Three"}
    )
    fig, ax = plot_choropleth(zones, "code", legend=legend)
    assert _all_text(fig) == ["Three", "One", "Two"]
    np.testing.assert_allclose(ax.collections[0].get_facecolors()[2], to_rgba("#1b9e77"))


def test_categories_default_to_data_order():
    ordered = pd.Series(pd.Categorical(["b", "a"], categories=["b", "a", "unused"]))
    assert resolve_categories(ordered)[0] == ["b", "a"]
    assert resolve_categories(pd.Series(["b", "a", None]))[0] == ["a", "b"]
    assert resolve_categories(pd.Series([2.0, 1.0, np.nan]))[2] == ["1", "2"]


@pytest.mark.parametrize(
    "kwargs, match",
    [
        (dict(categories={"Coastal": "red"}), "missing from legend categories"),
        (dict(categories=ZONES, palette=("Set2", 3)), "not both"),
        (dict(categories=list(ZONES), labels=["one"]), "one per category"),
        (dict(categories=ZONES, labels={"Costal": "x"}), "unknown categories"),
        (dict(categories=[*ZONES, "Desert"]), "duplicate"),
        (dict(categories=[*ZONES, "Extra"], palette=("Set2", 3)), "cannot fill 4 categories"),
    ],
)
def test_categorical_errors(zones, kwargs, match):
    with pytest.raises(ValueError, match=match):
        plot_choropleth(zones, "zone", legend=LegendConfig(kind="categorical", **kwargs))


def test_binning_text_points_to_categorical(zones):
    with pytest.raises(ValueError, match="categorical"):
        plot_choropleth(zones, "zone", legend=LegendConfig(palette=("Reds", 3)))


def test_all_missing_categories_render(zones):
    zones["zone"] = None
    fig, _ = plot_choropleth(zones, "zone", legend=LegendConfig(kind="categorical"))
    fig.canvas.draw()


def test_categorical_colors_shared_with_insets(zones):
    inset = Inset(zones.iloc[[2]], rect=(0, 0, 0.2, 0.2), projection=5070)
    fig, _ = plot_choropleth(
        zones.iloc[:2], "zone", legend=LegendConfig(kind="categorical", categories=ZONES), insets=[inset]
    )
    assert _facecolors(fig.axes[1]) == _rgba("#e31a1c")


def test_categorical_us_composite():
    states = gpd.GeoDataFrame(
        {"fips": ["06", "02"], "zone": ["a", "b"]},
        geometry=[box(-124, 33, -115, 42), box(-158, 58, -145, 70)], crs="EPSG:4326",
    )
    _, ax = plot_us_choropleth(states, "zone", legend=LegendConfig(kind="categorical", categories={"a": "red", "b": "blue"}))
    assert _facecolors(ax) == _rgba("red", "blue")


# hatched overlays


@pytest.mark.parametrize("location", ["top", "bottom"])
@pytest.mark.parametrize(
    "legend",
    [dict(kind="categorical", categories=ZONES), dict(breaks=[0, 2, 5], title="Value"), {}],
)
def test_hatch_and_swatch(zones, location, legend):
    value = "zone" if "kind" in legend else "v"
    overlay = Overlay(zones.iloc[[1]], hatch="///", label="Split district")
    fig, ax = plot_choropleth(zones, value, legend=LegendConfig(location=location, **legend), overlays=[overlay])
    fig.canvas.draw()
    assert ax.collections[-1].get_hatch() == "///"
    assert _all_text(fig).count("Split district") == 1
    swatches = fig.axes[-1]
    assert swatches.patches[-1].get_hatch() == "///"
    bounds, map_bounds = swatches.get_position(), ax.get_position()
    if location == "top":
        assert bounds.y0 > map_bounds.y1 and bounds.y1 < 1
    else:
        assert bounds.y1 < map_bounds.y0 and bounds.y0 > 0


def test_unlabeled_hatch_adds_no_legend(zones):
    fig, _ = plot_choropleth(zones, "v", overlays=[Overlay(zones.iloc[[1]], hatch="///")])
    assert len(fig.axes) == 1


# CLI


@pytest.mark.parametrize(
    "column, categories, expected",
    [
        ("zone", "Coastal=#a6cee3,Inland=#fdbf6f,Desert=#e31a1c", ["Coastal", "Inland", "Desert", "No data"]),
        ("code", "3,2,1", ["3", "2", "1"]),
    ],
)
def test_cli_categories(zones, tmp_path, monkeypatch, column, categories, expected):
    from chorokit.cli import main

    source, output = tmp_path / "zones.gpkg", tmp_path / "zones.png"
    zones.to_file(source)
    monkeypatch.setattr(
        "sys.argv",
        ["chorokit", str(source), column, "--legend-kind", "categorical", "--categories", categories, "-o", str(output)],
    )
    main()
    assert output.stat().st_size > 1000
    assert _all_text(plt.gcf()) == expected


@pytest.mark.parametrize("palette, colors", [("Blues", 3), ("Blues:4", 4)])
def test_cli_palette(zones, tmp_path, monkeypatch, palette, colors):
    from chorokit.cli import main

    source = tmp_path / "zones.gpkg"
    zones.to_file(source)
    monkeypatch.setattr("sys.argv", [
        "chorokit", str(source), "v", "--palette", palette, "--scheme", "equal", "-k", "3", "-o", str(tmp_path / "o.png"),
    ])
    main()
    assert set(_hex(plt.gcf().axes[0])) == set(get_palette_colors("Blues", colors))


@pytest.mark.parametrize("palette", ["Blues:x", "Blues:", "Blues:0", ":5"])
def test_cli_rejects_malformed_palette(zones, tmp_path, monkeypatch, capsys, palette):
    from chorokit.cli import main

    source = tmp_path / "zones.gpkg"
    zones.to_file(source)
    monkeypatch.setattr("sys.argv", ["chorokit", str(source), "v", "--palette", palette])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2
    assert "--palette must be" in capsys.readouterr().err
