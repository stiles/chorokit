"""National maps keep one scale while preserving noncontiguous geometry."""

import geopandas as gpd
import matplotlib.pyplot as plt
from matplotlib.colors import to_rgba
from matplotlib.path import Path
import numpy as np
import pytest
from shapely.geometry import MultiPolygon, box

from chorokit import Inset, LayoutConfig, LegendConfig, Overlay, plot_choropleth, plot_us_choropleth
from chorokit.us import _compose_us, _split_us


@pytest.fixture
def national():
    return gpd.GeoDataFrame(
        {"fips": ["06", "48", "23", "02", "15"], "value": [10., 20., 30., 1000., 10.]},
        geometry=[
            box(-124, 33, -115, 42), box(-105, 26, -94, 36), box(-71, 43, -67, 47),
            MultiPolygon([box(-158, 58, -145, 70), box(178, 51, 179, 52)]),
            box(-156, 19, -155, 20),
        ], crs="EPSG:4326",
    )


def _ring_count(collection):
    """Count drawn rings; GeoPandas 1.2 draws a multipolygon as one path."""
    return sum(int((path.codes == Path.MOVETO).sum()) for path in collection.get_paths())


@pytest.fixture(autouse=True)
def close_figures():
    yield
    plt.close("all")


@pytest.mark.parametrize("legend", [
    LegendConfig(scheme="equal", k=4),
    LegendConfig(palette=("Blues", 4)),
    LegendConfig(kind="continuous", vmin=0, vmax=1000),
    LegendConfig(),
])
def test_shared_scale_includes_noncontiguous_values(national, legend):
    fig, main = plot_us_choropleth(national, "value", legend=legend)
    fig.canvas.draw()
    layer = main.collections[0]
    assert layer.norm.vmax == 1000
    assert _ring_count(layer) == 6
    # Hawaii and California both have value 10 in the single composite layer.
    np.testing.assert_allclose(layer.get_facecolors()[0], layer.get_facecolors()[-1])
    assert not {"Alaska", "Hawaii"} & {axis.get_label() for axis in fig.axes}


def test_composite_preserves_geometry_and_applies_expected_scale(national):
    composed = _compose_us(national, "fips")
    assert composed.crs.to_epsg() == 5070
    assert len(composed) == len(national)
    alaska = composed.loc[composed.fips == "02"].geometry.iloc[0]
    hawaii = composed.loc[composed.fips == "15"].geometry.iloc[0]
    assert len(alaska.geoms) == 2

    alaska_projected = national.loc[national.fips == "02"].to_crs(3338).geometry.iloc[0]
    hawaii_projected = national.loc[national.fips == "15"].to_crs(
        "+proj=laea +lat_0=20 +lon_0=-157 +datum=WGS84 +units=m +no_defs"
    ).geometry.iloc[0]
    assert (alaska.bounds[2] - alaska.bounds[0]) == pytest.approx(
        (alaska_projected.bounds[2] - alaska_projected.bounds[0]) * 0.27
    )
    assert (hawaii.bounds[2] - hawaii.bounds[0]) == pytest.approx(
        (hawaii_projected.bounds[2] - hawaii_projected.bounds[0]) * 0.65
    )
    # Both states sit beneath the continental layer, in the same drawing plane.
    conus = composed.loc[~composed.fips.isin(["02", "15"])]
    assert alaska.centroid.y < conus.geometry.union_all().centroid.y
    assert hawaii.centroid.y < conus.geometry.union_all().centroid.y


def test_missing_value_in_hawaii_gets_shared_swatch(national):
    national.loc[national.fips == "15", "value"] = np.nan
    fig, main = plot_us_choropleth(
        national, "value", legend=LegendConfig(breaks=[0, 50, 1100])
    )
    fig.canvas.draw()
    assert "No data" in [text.get_text() for text in fig.texts]
    missing = next(
        collection for collection in main.collections
        if np.allclose(collection.get_facecolors()[0], to_rgba("#E6E6E6"))
    )
    assert _ring_count(missing) == 1


def test_all_missing_features_render(national):
    national["value"] = np.nan
    fig, main = plot_us_choropleth(national, "value")
    fig.canvas.draw()
    assert _ring_count(main.collections[0]) == 6


@pytest.mark.parametrize("codes", [
    [6, 48, 23, 2, 15],
    ["06001", "48001", "23001", "02013", "15001"],
    [6001, 48001, 23001, 2013, 15001],
])
def test_state_and_county_fips(national, codes):
    national["fips"] = codes
    groups = _split_us(national, "fips")
    assert [len(groups[key]) for key in ("conus", "alaska", "hawaii")] == [3, 1, 1]
    assert groups["alaska"].iloc[0]["value"] == 1000


@pytest.mark.parametrize("invalid", [None, "CA", "72", "72001", "99999", "2.0"])
def test_invalid_fips_and_territories_fail_explicitly(national, invalid):
    national.loc[0, "fips"] = invalid
    with pytest.raises(ValueError, match="Expected state or county FIPS"):
        plot_us_choropleth(national, "value")


def test_absent_region_is_not_fabricated(national):
    composed = _compose_us(national[national.fips != "02"], "fips")
    assert "02" not in composed.fips.tolist()
    assert "15" in composed.fips.tolist()
    with pytest.raises(ValueError, match="lower-48"):
        plot_us_choropleth(national[national.fips == "02"], "value")


def test_overlays_transform_and_inputs_are_unchanged(national):
    original = national.copy(deep=True)
    outline = national.to_crs(3857)
    layout = LayoutConfig(title="Original title")
    _, main = plot_us_choropleth(
        national, "value", overlays=[Overlay(outline)], layout=layout, title="New title",
    )
    assert len(main.collections) == 2
    assert national.equals(original)
    assert outline.crs.to_epsg() == 3857
    assert layout.title == "Original title"
    assert layout.projection is None


def test_overlay_may_cover_only_a_noncontiguous_state(national):
    alaska_outline = national.loc[national.fips == "02"].drop(columns="value")
    _, main = plot_us_choropleth(
        national, "value", overlays=[Overlay(alaska_outline)]
    )
    assert len(main.collections) == 2


def test_missing_crs_and_conflicting_projection_fail(national):
    no_crs = gpd.GeoDataFrame({"fips": ["06"], "value": [1]}, geometry=[box(0, 0, 1, 1)])
    with pytest.raises(ValueError, match="explicit CRS"):
        plot_us_choropleth(no_crs, "value")
    with pytest.raises(ValueError, match="projection"):
        plot_us_choropleth(national, "value", projection=3857)
    with pytest.raises(ValueError, match="projection"):
        plot_us_choropleth(national, "value", layout=LayoutConfig(projection=3857))


def test_custom_inset_rectangle_validation(national):
    with pytest.raises(ValueError, match="rectangles"):
        plot_choropleth(
            national.iloc[:3], "value",
            insets=[Inset(national.iloc[3:], rect=(0.9, 0, 0.2, 0.2), projection=3338)],
        )


def test_cli_national_map(national, monkeypatch, tmp_path):
    from chorokit.cli import main

    source = tmp_path / "states.geojson"
    output = tmp_path / "national.png"
    national.to_file(source, driver="GeoJSON")
    monkeypatch.setattr("sys.argv", [
        "chorokit", str(source), "value", "--us-composite", "fips",
        "--scheme", "equal", "--width", "6", "-o", str(output),
    ])
    main()
    assert output.stat().st_size > 1000
    assert _ring_count(plt.gcf().axes[0].collections[0]) == 6


@pytest.mark.parametrize("extra", [["--projection", "3857"], ["--no-auto-project"]])
def test_cli_rejects_conflicting_projection(monkeypatch, extra):
    from chorokit.cli import main

    monkeypatch.setattr("sys.argv", ["chorokit", "unused.geojson", "value", "--us-composite", "fips", *extra])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2
