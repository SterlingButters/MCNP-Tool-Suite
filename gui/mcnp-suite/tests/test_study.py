import io
import zipfile

import pytest

from mcnp_suite import deck
from mcnp_suite.deck import study as S

TEMPLATE = """Fuel pin {label_note}
c radius {r} cm
1  {fuel_mat} {fuel_rho}  -1   imp:n=1
2  0                  1   imp:n=0

1  so {r}

mode n
m1  92235 0.04 92238 0.96 8016 2
m2  94239 0.05 92238 0.95 8016 2
F4:n 1
FM4 {vol:.5e}
nps 1000
"""


def with_study(text=TEMPLATE):
    t, _ = S.define(text, "fuel_mat", "new")
    t, _ = S.define(t, "fuel_rho", "group 1")
    t = S.set_rows(t, "group 1", [{"case": "UO2", "fuel_mat": "1", "fuel_rho": "-10.4"},
                                  {"case": "MOX", "fuel_mat": "2", "fuel_rho": "-10.9"}])
    t, _ = S.define(t, "r", "new")
    t = S.fill(t, "group 2", "r", "linear", 0.5, 1.5, 3)
    t, _ = S.define(t, "vol", "derived", "4/3*pi*{r}**3")
    t, _ = S.define(t, "label_note", "derived", "{r}*10")
    return t


def test_placeholders_found_outside_block_only():
    p = S.placeholders(with_study())
    assert set(p) == {"label_note", "r", "fuel_mat", "fuel_rho", "vol"}
    assert p["r"] == [2, 6]


def test_block_roundtrip_and_mcnp_sees_no_block():
    t = with_study()
    st = S.parse(t)
    assert [g.name for g in st.groups] == ["group 1", "group 2"]
    assert st.groups[0].params == ["fuel_mat", "fuel_rho"]
    assert [r["r"] for r in st.groups[1].rows] == ["0.5", "1", "1.5"]
    assert S.write(t, st) == t                                # stable
    assert deck.parse(t)["ok"]                                # block sits after the data block
    assert S.BEGIN in t and t.index(S.BEGIN) > t.index("nps 1000")
    assert S.write(t, S.Study()) == S.template_body(t)        # empty study removes the block


def test_groups_zip_inside_and_multiply_across():
    cs = S.cases(S.parse(with_study()))
    assert len(cs) == 2 * 3
    assert [(c.values["fuel_mat"], c.values["fuel_rho"]) for c in cs[:3]] == [("1", "-10.4")] * 3
    assert {c.values["fuel_mat"] for c in cs} == {"1", "2"}   # rows stay paired
    assert cs[0].label == "UO2_1"
    assert float(cs[0].values["vol"]) == pytest.approx(4 / 3 * 3.141592653589793 * 0.125)


def test_render_and_generate():
    t = with_study()
    gen = S.generate(t)
    assert len(gen.files) == 6 and not gen.issues
    name, body = gen.files[4]
    assert name == "case-005.i"
    assert "1  2 -10.9  -1   imp:n=1" in body
    assert "1  so 1" in body and "FM4 4.18879e+00" in body
    assert S.BEGIN not in body and "{" not in body
    assert body.split("\n")[1].startswith("c case 5: fuel_mat=2 fuel_rho=-10.9 r=1")
    with zipfile.ZipFile(io.BytesIO(S.zip_bytes(gen))) as z:
        assert sorted(z.namelist())[-1] == "manifest.csv" and len(z.namelist()) == 7
        rows = z.read("manifest.csv").decode().splitlines()
        assert rows[0] == "n,file,group 1,group 2,fuel_mat,fuel_rho,r,vol,label_note"
        assert rows[5].startswith("5,case-005.i,MOX,2,2,-10.9,1,")


def test_pattern_with_params_and_format():
    t = S.set_pattern(with_study(), "pin-{fuel_mat}-r{r:.2f}.i")
    names = [n for n, _ in S.generate(t).files]
    assert names[0] == "pin-1-r0.50.i" and names[-1] == "pin-2-r1.50.i"


def test_problems_are_reported_per_case():
    t = with_study().replace("FM4 {vol:.5e}", "FM4 {vol:.5e} {missing}")
    gen = S.generate(t)
    assert all(any("{missing} has no value" in m for _, m in v) for v in gen.issues.values())
    t2 = S.set_rows(with_study(), "group 1", [{"case": "bad", "fuel_mat": "7", "fuel_rho": "-1"}])
    issues = S.generate(t2).issues
    assert any("uses M7" in m for _, m in issues[1])


def test_safe_expressions_only():
    assert S.evaluate("sqrt({a})*2", {"a": "4"}) == 4.0
    for bad in ("__import__('os')", "{a}.real", "open('x')", "[1,2]"):
        with pytest.raises(ValueError):
            S.evaluate(bad, {"a": "1"})
    with pytest.raises(ValueError, match="not a number"):
        S.evaluate("{a}*2", {"a": "UO2"})


def test_escaped_braces_and_values_validation():
    out, problems = S.render("t\nc literal {{x}} and {y}\n", {"y": "1"})
    assert "c literal {x} and 1" in out and not problems
    with pytest.raises(ValueError, match=r"\|"):
        S.set_rows(with_study(), "group 1", [{"case": "a|b", "fuel_mat": "1", "fuel_rho": "1"}])


def test_undefine_and_fill_resizes_group():
    t = S.undefine(with_study(), "fuel_rho")
    assert S.parse(t).groups[0].params == ["fuel_mat"]
    t = S.fill(t, "group 2", "r", "log", 1, 100, 3)
    assert [r["r"] for r in S.parse(t).groups[1].rows] == ["1", "10", "100"]
    t = S.undefine(S.undefine(t, "fuel_mat"), "r")
    assert [g.name for g in S.parse(t).groups] == []


def test_material_edits_refuse_parameterized_cards():
    text = TEMPLATE.replace("m1  92235 0.04", "m1  92235.{lib} 0.04")
    with pytest.raises(ValueError, match="study parameters"):
        deck.set_zaid_suffix(text, 1, 1, "80c")
    assert "92238.80c" in deck.set_zaid_suffix(text, 2, 1, "80c")    # other cards still fine


def test_other_deck_edits_keep_the_study_block():
    t = with_study()
    t2, n = deck.add_tally(t, 4, "n", "1")
    t2 = deck.set_tally_card(t2, [n], "E", ["0.1", "1"], "bins=x")
    assert S.parse(t2).to_json() == S.parse(t).to_json()
    assert t2.index(f"F{n}:n 1") < t2.index(S.BEGIN)
    assert len(S.generate(t2).files) == 6
