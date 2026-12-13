"""The built-in documentation covers the interface: every control of the layout has a
tooltip (its own title, a parent's, or a TIPS entry), every TIPS key names a real control,
every table column has a header tooltip, every fold-out has a text, and every catalog
field and card has an explanation."""
import json

import pytest

from mcnp_suite import app as A
from mcnp_suite.deck import cardspec
from mcnp_suite.tabs import cards
from mcnp_suite.ui import help as H
from mcnp_suite.ui import _help_texts as T

INTERACTIVE = {"Button", "Input", "Dropdown", "RadioItems", "Checklist", "Slider",
               "Textarea", "Upload", "Summary"}


@pytest.fixture(scope="module")
def layout():
    return A.layout()


def _walk(node, inherited=False):
    if isinstance(node, (list, tuple)):
        for x in node:
            yield from _walk(x, inherited)
        return
    if not hasattr(node, "_type"):
        return
    i = getattr(node, "id", None)
    has = bool(getattr(node, "title", None)) or (i is not None and H.tip(i) is not None)
    yield node, has or inherited
    ch = getattr(node, "children", None)
    if ch is not None and not isinstance(ch, str):
        yield from _walk(ch, inherited or has)


def test_every_control_has_a_tooltip(layout):
    bare = [f"{n._type} {getattr(n, 'id', None)} {getattr(n, 'children', '')!s:.40}"
            for n, ok in _walk(layout) if n._type in INTERACTIVE and not ok]
    assert not bare, "\n".join(bare)


def test_every_table_column_is_explained(layout):
    for n, _ in _walk(layout):
        if n._type != "DataTable":
            continue
        tips = getattr(n, "tooltip_header", None) or {}
        cols = [c["id"] for c in (getattr(n, "columns", None) or [])]
        assert all(c in tips for c in cols), (n.id, [c for c in cols if c not in tips])


def test_tip_keys_name_real_controls(layout):
    ids = set()
    for n, _ in _walk(layout):
        i = getattr(n, "id", None)
        if isinstance(i, dict):
            ids.add(str(i.get("type")))
        elif i:
            ids.add(i)
    # Callback-drawn controls and pattern families are named by their type before ":".
    unknown = [k for k in T.TIPS if k not in ids and k.split(":")[0] not in ids
               and not k.split(":")[0] in DRAWN]
    assert not unknown, unknown


# Controls drawn by callbacks (not in the static layout); their ids still get tooltips.
# (ssv: the arbitrary source's cards, drawn when the Source tab first opens.)
DRAWN = {"rail", "ssv", "ssv-del", "ssv-rows", "ssv-addrow", "ssv-chip", "ssv-ax", "ds-opt", "card-on", "card-f", "unc", "rg", "theme",
         "lib-pick", "out-pick", "ov", "vw",
         # drawn in the KCODE card's block (source_ksrc.in_kcode)
         "ks-entries", "ks-mats", "ks-per", "ks-spacing", "ks-go", "ks-write",
         # drawn in the history's card (tabs.history.card)
         "hist-comment", "hist-comment-save",
         # drawn per open document (ui.documents) and per phantom (tabs.geometry_phantoms)
         "doc-tab", "doc-read", "geo-ph-open"}


def test_sections_have_info(layout):
    bare = []
    for n, _ in _walk(layout):
        if n._type == "Details" and "section" in (getattr(n, "className", "") or ""):
            summ = n.children[0]
            if not any(getattr(c, "className", "") == "info-dot" for c in summ.children):
                bare.append(summ.children[0].children)
    assert not bare, bare


EXPERT = {"DBCN", "LCA", "LCC", "LEA", "LEB"}


def test_catalog_fields_and_cards_are_explained():
    missing_cards, missing_fields = [], []
    seen = set()
    for spec in (c for cs in cardspec.TABS.values() for c in cs):
        if id(spec) in seen:
            continue
        seen.add(id(spec))
        if spec.key not in H.CARDS:
            missing_cards.append(spec.key)
        for f in spec.fields:
            if f.name == "J":
                continue
            # DBCN and the model-physics tuning cards are expert knobs: label + default.
            if spec.key in EXPERT:
                continue
            if not f.help and not H.field_help(spec.key, f.name):
                missing_fields.append(f"{spec.key}.{f.name}")
    assert not missing_cards, missing_cards
    assert not missing_fields, missing_fields


def test_field_help_keys_are_real_fields():
    names = {(spec.key, f.name) for cs in cardspec.TABS.values() for spec in cs
             for f in spec.fields}
    bare = {n for _k, n in names}
    bad = [k for k in T.FIELDS
           if ("." in k and tuple(k.split(".", 1)) not in names) or ("." not in k and k not in bare)]
    assert not bad, bad


def test_field_tip_mentions_default():
    spec = next(c for cs in cardspec.TABS.values() for c in cs if c.key == "CUT")
    f = next(f for f in spec.fields if f.name == "e")
    t = cards.field_tip(spec, f)
    assert "Energy cutoff" in t and "default" in t and "killed" in t


def test_payload_is_json():
    d = json.loads(H.payload())
    assert d["geo-load"] if "geo-load" in d else d
