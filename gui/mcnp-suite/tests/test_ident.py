"""Identifiers and library selection, checked against the MCNP 6.3.2 manual."""
import pytest

from mcnp_suite import deck
from mcnp_suite.nucdata import elements, ident, resolve, xsdir, xsview


@pytest.mark.parametrize("name, zaid, szaid", [      # manual Table 1.1
    ("H-1", 1001, 1001), ("C-0", 6000, 6000), ("Tc-99", 43099, 43099),
    ("Tc-99m1", 43499, 1043099), ("Hf-177m2", 72677, 2072177), ("U-238", 92238, 92238),
    ("Am-242", 95642, 1095242), ("Am-242m1", 95242, 95242),
])
def test_table_1_1_round_trips(name, zaid, szaid):
    assert ident.target_key(name) == zaid
    assert ident.target_key(str(zaid)) == zaid
    assert ident.target_key(str(szaid)) == zaid
    Z, A, S = ident.decode_zaid(zaid)
    assert ident.zaid_from(Z, A, S) == zaid
    assert elements.nuclide_label(zaid) == name.replace("C-0", "C (nat)")


def test_name_forms_and_tables():
    assert ident.target_key("U238") == ident.target_key("u-238") == 92238   # hyphen optional
    assert ident.target_key("Tc-99m") == 43499                              # m means m1
    assert ident.split_table("U-238.Lib80x-293.6K.c") == ("U-238", "Lib80x-293.6K.c")
    assert ident.physics_id("lib80x-293.6k.c") == "c" and ident.physics_id("80c") == "c"
    assert ident.physics_id("80") == ""
    # §5.6.1: xLIB values may omit the period and the physics identifier
    assert ident.normalize_lib(".80c", "c") == ident.normalize_lib("80", "c") == "80c"
    assert ident.normalize_lib("Lib80x-293.6K", "c") == "lib80x-293.6k.c"


@pytest.fixture
def xs(datadir):
    return xsdir.load(str(datadir / "xsdir"))


DECK = """t
1 1 -1.0 -1 imp:n=1
2 0 1 imp:n=0

1 so 1

mode n
{cards}
nps 10
"""


def _res(xs, cards):
    m = deck.parse(DECK.format(cards=cards))
    mat = m["materials"][0]
    return m, mat, resolve.resolve_material(mat, m["m0"], m["mode"], xsview.effective(xs, m))["neutron"]


def test_symbolic_and_szaid_targets_on_m_cards(xs):
    _, _, rows = _res(xs, "m1 H-1.80c 2 O-16 1")
    assert [r["table"] for r in rows] == ["1001.80c", "8016.80c"]
    assert rows[0]["rule"] == "table identifier on the M card"


def test_xlib_without_physics_letter(xs):
    _, _, rows = _res(xs, "m1 1001 2 8016 1 nlib=00")
    assert rows[0]["table"] == "1001.00c" and rows[0]["rule"] == "nlib=00 on M1"


def test_mx_substitution_and_model(xs):
    _, _, rows = _res(xs, "m1 1001 2 8016 1\nmx1:n j 8017")          # O-16 transported with O-17
    assert rows[0]["table"] == "1001.80c" and rows[1]["table"] == "8017.80c"
    assert rows[1]["rule"].startswith("MX1:n 8017 substitutes the target")
    _, _, rows = _res(xs, "m1 1001.80c 2 8016 1\nmx1:n 1001.00c j")    # MX beats the M card
    assert rows[0]["table"] == "1001.00c"
    _, _, rows = _res(xs, "m1 1001 2 8016 1\nmx1:n model j")
    assert rows[0]["status"] == "model"


def test_missing_element_is_an_error_not_an_expansion(xs):
    _, _, rows = _res(xs, "m1 26000 1")
    assert rows[0]["status"] == "missing" and "MCNP stops with an error" in rows[0]["rule"]


def test_xs_card_adds_a_table(xs, datadir):
    n = len((datadir / "o17.80c").read_text().splitlines())
    _, _, rows = _res(xs, f"m1 8017.81c 1\nxs1 8017.81c 16.8531 o17.80c 0 1 1 {n} 0 0 2.53e-8")
    assert rows[0]["table"] == "8017.81c" and rows[0]["status"] == "ok"


def test_awtab_and_mcnp_constants(xs):
    m, mat, _ = _res(xs, "m1 1001 2 8016 1")
    leaves, _ = xsview.constituents(mat, m, xs)
    N = xsview.number_densities(leaves, -1.0)
    awr = 2 / 3 * 0.999167 + 1 / 3 * 15.857510
    assert N.sum() == pytest.approx(0.59703109 / awr)                     # §4.1 constant
    m2, mat2, _ = _res(xs, "m1 1001 2 8016 1\nawtab 8016 16.0")
    leaves2, _ = xsview.constituents(mat2, m2, xs)
    assert leaves2[1].awr == 16.0                                         # AWTAB overrides
