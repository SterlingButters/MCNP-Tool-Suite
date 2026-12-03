"""Tallies table: dropdown values, options, picks → deck edits (tallyrows, and the edits
themselves through tallies.edit)."""
from mcnp_suite import deck, library
from mcnp_suite.tallies import edit as tally_edit
from mcnp_suite.tallies import tallyrows

DECK = """test
1 1 -1.0 -1 imp:n=1
2 0 1 imp:n=0

1 so 10

mode n
sdef erg=1
m1 1001 2 8016 1
m2 92235 1
F4:n 1
E0 0.01 0.1 1 20
F14:n 1
F2:n 1
nps 100
"""


def _model(text=DECK):
    return deck.parse(text)


def _tally(model, n):
    return next(t for t in model["tallies"] if t["id"] == n)


def _apply(text, ids, action, material):
    """What a pick in the table writes (``tallies.edit.apply_action``)."""
    return tally_edit.apply_action(text, deck.parse(text), ids, action, material)[0]


def test_values_show_the_deck():
    m = _model()
    v = tallyrows.cell_values(_tally(m, 4))
    assert v["energy"] == "E0 · 4"            # inherited from E0 (0–0.01 is a bin too)
    assert v["time"] == tallyrows.NONE and v["multiplier"] == tallyrows.NONE
    assert v["star"] == tallyrows.NONE


def test_options_are_library_items_of_the_axis():
    m = _model()
    t = _tally(m, 4)
    opts = {v for v, _a, _l in tallyrows.choices(t, "energy", m)}
    energy = {n for n, b in library.binnings().items() if b["axis"] == "energy"}
    time = {n for n, b in library.binnings().items() if b["axis"] == "time"}
    assert energy <= opts and not (time & opts)
    # inherited E0 can't be removed from one tally, so no "remove"
    assert all(a != "remove:E" for _v, a, _l in tallyrows.choices(t, "energy", m))
    # material-dependent multipliers also come once per material
    fm = {v for v, _a, _l in tallyrows.choices(t, "multiplier", m)}
    name = next(n for n, it in library.multipliers().items() if it.get("reactions"))
    assert {name, f"{name} @ M1", f"{name} @ M2"} <= fm


def test_pick_round_trip_and_remove():
    m = _model()
    t = _tally(m, 14)
    name = next(n for n, b in library.binnings().items() if b["axis"] == "time")
    action, material = tallyrows.action_for(t, "time", name, m)
    assert action == f"binning:{name}" and material == "cell"
    text = _apply(DECK, [14], action, material)
    t2 = _tally(deck.parse(text), 14)
    assert tallyrows.cell_values(t2)["time"] == name
    # picking the value it already has writes nothing
    assert tallyrows.action_for(t2, "time", name, deck.parse(text))[0] is None
    action, _ = tallyrows.action_for(t2, "time", tallyrows.NONE, deck.parse(text))
    assert action == "remove:T"
    t3 = _tally(deck.parse(_apply(text, [14], action, "cell")), 14)
    assert tallyrows.cell_values(t3)["time"] == tallyrows.NONE


def test_multiplier_with_explicit_material():
    m = _model()
    name = next(n for n, it in library.multipliers().items()
                if it.get("reactions") and it["particle"] == "n")
    t = _tally(m, 2)                           # surface tally: no cell material
    action, material = tallyrows.action_for(t, "multiplier", f"{name} @ M2", m)
    assert action == f"multiplier:{name}" and material == "2"
    text = _apply(DECK, [2], action, material)
    fm = _tally(deck.parse(text), 2)["slots"]["FM"]
    assert fm["name"] == name and "2" in fm["tokens"]


def test_star_column():
    m = _model()
    action, _ = tallyrows.action_for(_tally(m, 4), "star", tallyrows.STAR, m)
    assert action == "star:on"
    text = _apply(DECK, [4, 14], action, "cell")
    m2 = deck.parse(text)
    assert all(tallyrows.cell_values(_tally(m2, n))["star"] == tallyrows.STAR for n in (4, 14))


def test_changed_cell():
    old = [{"id": 4, "energy": "a", "time": "—"}, {"id": 14, "energy": "b", "time": "—"}]
    new = [dict(old[0]), {**old[1], "time": "x"}]
    assert tallyrows.changed_cell(new, old) == (14, "time", "x")
    assert tallyrows.changed_cell(old, old) == (None, None, None)


def test_dropdowns_mark_and_include_current():
    m = _model()
    dd = tallyrows.dropdowns(m["tallies"], m)
    assert len(dd) == len(m["tallies"])
    for t, row in zip(m["tallies"], dd):
        for col, val in tallyrows.cell_values(t).items():
            assert val in {o["value"] for o in row[col]["options"]}
    # F2 (surface) has no cell material: material-needing multipliers are refused there
    f2 = dd[[t["id"] for t in m["tallies"]].index(2)]
    name = next(n for n, it in library.multipliers().items() if it.get("reactions"))
    label = next(o["label"] for o in f2["multiplier"]["options"] if o["value"] == name)
    assert label.endswith("✕")


def test_batch_choices():
    m = _model()
    opts = tallyrows.batch_choices("response", m["tallies"], m)
    assert opts[0]["value"] == "remove:DE" and len(opts) > 3
    assert all(o["value"].startswith(("response:", "remove:")) for o in opts)
    star = tallyrows.batch_choices("star", m["tallies"], m)
    assert [o["value"] for o in star] == ["star:on", "remove:star"]
    assert tallyrows.batch_choices("nope", m["tallies"], m) == []


def test_definitions_follow_the_tally_particle():
    text = DECK.replace("F2:n 1", "F2:p 1\nF8:e 1")
    model = _model(text)
    n, p, e = _tally(model, 4), _tally(model, 2), _tally(model, 8)
    mults = {k: v for k, v in library.multipliers().items()}
    for t, part in ((n, "n"), (p, "p")):
        names = [v for v, _a, _l in tallyrows.choices(t, "multiplier", model)]
        for name, item in mults.items():
            if item.get("reactions") and item.get("particle") != part:
                assert name not in names and not any(x.startswith(name + " @") for x in names)
        resp = [v for v, _a, _l in tallyrows.choices(t, "response", model)]
        for name, r in library.responses().items():
            if r.get("particle") and r["particle"] != part:
                assert name not in resp
    # attenuators: neutron and photon tallies only
    assert [v for v, a, _l in tallyrows.choices(e, "attenuator", model)] == [tallyrows.NONE]
    assert tallyrows.choices(e, "attenuator", model)[0][1] is None


def test_tally_definitions_follow_table_2_2():
    """New tally shows what each kind scores and estimates (manual Table 2.2)."""
    from mcnp_suite.tallies import definitions as D
    for k in (1, 2, 4, 5, 6, 7, 8, "mesh"):
        md = D.definition(k)
        assert md and md.count("$") % 2 == 0, k
    assert r"\dfrac{W}{|\mu| A}" in D.definition(2) and "particles/cm²" in D.definition(2)
    assert r"e^{-\lambda}" in D.definition(5) and "MeV/g" in D.definition(6)
    assert "pulses" in D.definition(8) and D.definition(99) == ""
