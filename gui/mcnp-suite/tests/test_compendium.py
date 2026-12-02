"""PNNL-15870 Rev. 2 compendium (data/pnnl15870r2.json) and the material database
built on it (matdb): natural-element expansion, user materials, edits, filters."""
import pytest

from mcnp_suite import library
from mcnp_suite.materials import matdb

RAW = library.materials()


@pytest.fixture(autouse=True)
def user_library(tmp_path, monkeypatch):
    monkeypatch.setenv("MCNP_SUITE_LIBRARY", str(tmp_path))
    matdb.clear_cache()
    yield
    matdb.clear_cache()


def test_all_materials_extracted():
    assert len(RAW) == 411                                  # 372 (Rev. 1) + 39 new
    assert [m["number"] for m in RAW] == list(range(1, 412))
    assert len({m["name"] for m in RAW}) == 411
    assert all(m["density"] for m in RAW)


def test_spot_values_from_the_report():
    w = library.material("pnnl-392")
    assert (w["name"], w["formula"], w["density"], w["atom_density"]) == \
        ("Water, Liquid", "H2O", 0.997, 9.998e-02)
    assert w["elemental"][:2] == [[1000, "H", 0.111902, 0.666667], [8000, "O", 0.888098, 0.333333]]
    mox = library.material("pnnl-386")
    assert [94239, "Pu-239", 0.022532, 0.008487] in mox["isotopic"]


def test_every_material_is_isotopic_and_sums_to_one():
    for m in matdb.materials():
        assert m["rows"], m["name"]
        assert not [r for r in m["rows"] if r["zaid"] % 1000 == 0], m["name"]   # none elemental
        assert sum(r["w"] for r in m["rows"]) == pytest.approx(1, abs=1e-9), m["name"]
        assert sum(r["a"] for r in m["rows"]) == pytest.approx(1, abs=2e-3), m["name"]


def test_expansion_keeps_the_report_element_totals():
    ss = matdb.get("pnnl-331")                              # SS-304: C S Si Cr Ni Fe natural
    assert ss["expanded"] == [6, 16, 14, 24, 28, 26]
    assert matdb.fraction_of(ss, 26000, "w") == pytest.approx(0.683450)
    assert matdb.fraction_of(ss, 26000, "a") == pytest.approx(0.667971)
    fe56 = next(r for r in ss["rows"] if r["zaid"] == 26056)
    assert fe56["a"] == pytest.approx(0.667971 * 0.91754)  # IUPAC 2016 abundance
    lithium = matdb.get("pnnl-192")                         # the report's sum is 0.996
    assert lithium["reported_sum_w"] == pytest.approx(0.996, abs=1e-3)


def test_user_materials_duplicate_edit_delete():
    mid = matdb.duplicate("pnnl-331")
    mine = matdb.get(mid)
    assert mine["name"] == "Steel, Stainless 304 (copy)" and not mine["builtin"]
    assert matdb.get(matdb.duplicate("pnnl-331"))["name"] == "Steel, Stainless 304 (copy 2)"
    rows = matdb.insert(mine["rows"], "B-10", 0.01)
    assert matdb.fraction_of({"rows": rows}, 5010, "w") == pytest.approx(0.01)
    assert matdb.fraction_of({"rows": rows}, 26000, "w") == pytest.approx(0.683450 * 0.99)
    rows = matdb.set_fraction(rows, 26000, 0.6)             # element row scales its isotopes
    assert matdb.fraction_of({"rows": rows}, 26000, "w") == pytest.approx(0.6)
    rows = matdb.insert(rows, "Gd", 0.02, "a")              # an element comes in as isotopes
    assert matdb.fraction_of({"rows": rows}, 64000, "a") == pytest.approx(0.02)
    assert len([r for r in rows if r["zaid"] // 1000 == 64]) == 7
    rows = matdb.remove(rows, 64000)
    matdb.update(mid, name="SS304 borated", density=7.9, rows=rows)
    assert (matdb.get(mid)["name"], matdb.get(mid)["density"]) == ("SS304 borated", 7.9)
    with pytest.raises(ValueError, match="already a material name"):
        matdb.update(mid, name="water, liquid")             # unique, case-insensitive
    with pytest.raises(ValueError, match="built in"):
        matdb.update("pnnl-1", density=3)
    with pytest.raises(ValueError, match="built in"):
        matdb.delete("pnnl-1")
    matdb.delete(mid)
    assert matdb.get(mid) is None


def test_composition_filters():
    def names(q):
        return {m["name"] for m in matdb.materials() if matdb.matches(m, matdb.parse_filter(q))}
    assert "Steel, Stainless 304" in names("Fe >= 0.6")
    assert "Steel, Stainless 304" not in names("Fe >= 70%")
    boron = names("B-10 > 0.01 atom")
    assert "Boric Acid" in boron and "Water, Liquid" not in boron
    assert names("5010 > 0.01 a") == boron                 # ZAIDs work too
    assert names("Gd > 0, O > 0") <= names("Gd > 0")
    with pytest.raises(ValueError):
        matdb.parse_filter("iron is heavy")
