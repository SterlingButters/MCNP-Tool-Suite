"""Open documents (ui/documents.py): open, switch, replace on checkout, close."""
from mcnp_suite.ui import documents as D
from mcnp_suite.ui.project_browser import text_hash as h


def start(text="A deck\n"):
    return D.initial("untitled.i", h(text)), text, {"path": None, "saved": h(text)}, "untitled.i"


def test_an_untouched_untitled_deck_is_replaced_by_the_first_opened():
    docs, text, ef, name = start("")
    out = D.opened(docs, "", ef, name, text="X\n", name="a.i", path="/p/a.i", saved=h("X\n"))
    assert [it["name"] for it in out["docs"]["items"]] == ["a.i"]
    # an edited one stays, as a document of its own
    docs, text, ef, name = start("T\n")
    out = D.opened(docs, "T edited\n", ef, name, text="X\n", name="a.i", path="/p/a.i",
                   saved=h("X\n"))
    assert [it["name"] for it in out["docs"]["items"]] == ["untitled.i", "a.i"]
    docs, text, ef, name = start("")
    out = D.opened(docs, "", ef, name, text="X\n", name="a.i", path="/p/a.i", saved=h("X\n"))
    assert [it["name"] for it in out["docs"]["items"]] == ["a.i"]
    assert out["text"] == "X\n" and out["file"] == {"path": "/p/a.i", "saved": h("X\n")}


def test_open_two_switch_back_keeps_unsaved_edits():
    docs, text, ef, name = start()
    a = D.opened(docs, text, ef, name, text="A\n", name="a.i", path="/p/a.i", saved=h("A\n"))
    # edit a, then open b
    b = D.opened(a["docs"], "A edited\n", a["file"], "a.i", text="B\n", name="b.i",
                 path="/p/b.i", saved=h("B\n"))
    # (the untouched untitled deck gave way to a.i)
    assert len(b["docs"]["items"]) == 2 and b["text"] == "B\n"
    key_a = next(it["key"] for it in b["docs"]["items"] if it["name"] == "a.i")
    back = D.picked(b["docs"], "B\n", b["file"], "b.i", key_a)
    assert back["text"] == "A edited\n" and back["file"]["saved"] == h("A\n")
    # the browser clicked on a.i (switch): the edits stay
    again = D.opened(b["docs"], "B\n", b["file"], "b.i", text="A\n", name="a.i",
                     path="/p/a.i", saved=h("A\n"), switch=True)
    assert again["text"] == "A edited\n"


def test_a_checkout_replaces_the_text_of_the_open_document():
    docs, text, ef, name = start()
    a = D.opened(docs, text, ef, name, text="A\n", name="a.i", path="/p/a.i", saved=h("A\n"))
    r1 = D.opened(a["docs"], "A\n", a["file"], "a.i", text="A r1\n", name="a.i",
                  path="/p/a.i", saved=h("A r1\n"))
    assert r1["text"] == "A r1\n" and len(r1["docs"]["items"]) == 1


def test_closing_the_active_document_shows_its_neighbour():
    docs, text, ef, name = start()
    a = D.opened(docs, text, ef, name, text="A\n", name="a.i", path="/p/a.i", saved=h("A\n"))
    b = D.opened(a["docs"], "A\n", a["file"], "a.i", text="B\n", name="b.i", path="/p/b.i",
                 saved=h("B\n"))
    out = D.closed(b["docs"], "B\n", b["file"], "b.i", b["docs"]["active"], "STARTER\n")
    assert out["text"] == "A\n" and [it["name"] for it in out["docs"]["items"]] == ["a.i"]
    # the last one closed: a fresh untitled deck
    one = D.initial("x.i", h("T\n"))
    last = D.closed(one, "T\n", {"path": None, "saved": h("T\n")}, "x.i", "d0", "STARTER\n")
    assert last["text"] == "STARTER\n" and last["filename"] == "untitled.i"


def test_reads_and_phantoms():
    assert D.reads("t\nREAD FILE=mats.inc\n    read file=geo.i noecho\nc read file=x\n") == \
        ["mats.inc", "geo.i"]
    assert D.is_phantom("/proj/phantoms/vehicle.i") and not D.is_phantom("/proj/core.i")
