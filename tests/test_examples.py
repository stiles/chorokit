"""Example data must retain its vintage and use the intended population field."""

import hashlib
import importlib
import io
from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import box


@pytest.fixture
def common(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "examples"))
    return importlib.import_module("_common")


def test_snapshot_download_and_offline_reuse(common, monkeypatch, tmp_path):
    data = b'{"vintage": 2018}'
    digest = hashlib.sha256(data).hexdigest()
    monkeypatch.setattr(common.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(data))
    dest = tmp_path / "snapshot.json"
    common.fetch("https://example.test/data", dest, sha256=digest)

    def offline(*args, **kwargs):
        raise OSError("offline")

    monkeypatch.setattr(common.urllib.request, "urlopen", offline)
    assert common.fetch("https://example.test/data", dest, sha256=digest).read_bytes() == data
    dest.write_bytes(b'{"vintage": 2026}')
    with pytest.raises(ValueError, match="snapshot mismatch"):
        common.fetch("https://example.test/data", dest, sha256=digest)


def test_changed_download_is_not_cached(common, monkeypatch, tmp_path):
    monkeypatch.setattr(common.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(b"new release"))
    dest = tmp_path / "snapshot.json"
    with pytest.raises(ValueError, match="snapshot mismatch"):
        common.fetch("https://example.test/data", dest, sha256=hashlib.sha256(b"old release").hexdigest())
    assert not dest.exists()
    assert list(tmp_path.iterdir()) == []


def test_population_uses_2020_residents_not_geometry_attributes(common, monkeypatch, tmp_path):
    population = importlib.import_module("us_population_simple")
    csv = tmp_path / "population.csv"
    csv.write_text(
        'Name,Year,Resident Population\nCalifornia,2010,"37,253,956"\n'
        'California,2020,"39,538,223"\nUnited States,2020,"331,449,281"\n'
    )
    states = gpd.GeoDataFrame(
        {"fips": ["06"], "name": ["California"], "POPULATION": [1]},
        geometry=[box(-124, 32, -114, 42)], crs="EPSG:4326",
    )
    monkeypatch.setattr(population, "fetch", lambda *a, **k: csv)
    monkeypatch.setattr(population, "state_geometries", lambda: states)
    result = population.load_population()
    assert len(result) == 1
    assert result.iloc[0]["pop_millions"] == pytest.approx(39.538223)

    states.loc[0, "name"] = "Unknown state"
    with pytest.raises(ValueError, match="Missing 2020 Census counts"):
        population.load_population()
