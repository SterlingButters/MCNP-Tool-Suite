"""ui.tablequery: what the Data views' tables do with their filter row, sorting and pages
(the same rules the browser's own filtering would, but on numbers behind shown text)."""
from mcnp_suite.ui import tablequery as Q

ROWS = [
    {"nuclide": "Pu-241", "hl": "14.3 y", "_hl": 14.3 * 3.15576e7, "mode": "β-", "br": "100 %"},
    {"nuclide": "Pu-239", "hl": "24.1 ky", "_hl": 24110 * 3.15576e7, "mode": "α", "br": "100 %"},
    {"nuclide": "Tc-99m", "hl": "6.0 h", "_hl": 6.0 * 3600, "mode": "IT", "br": "99.996 %"},
    {"nuclide": "U-1000", "hl": "", "_hl": None, "mode": "", "br": ""},
    {"nuclide": "Am-242m", "hl": "141 y", "_hl": 141 * 3.15576e7, "mode": "IT, SF",
     "br": "0.45"},
]


def names(rows):
    return [r["nuclide"] for r in rows]


def test_the_filter_row_as_dash_writes_it():
    f = Q.filters('{nuclide} scontains Pu && {hl} s< "1 d" && {mode} i= "β-"')
    assert f == {"nuclide": ("contains", "Pu"), "hl": ("<", "1 d"), "mode": ("=", "β-")}
    assert Q.filters('{a} contains "say \\"hi\\""') == {"a": ("contains", 'say "hi"')}
    assert Q.filters("") == {} and Q.filters(None) == {}


def test_numbers_and_times_compared_as_numbers():
    # (Dash quotes a value that holds a space)
    shown, pages = Q.query(ROWS, '{hl} s< "1 d"', times=("hl",))
    assert names(shown) == ["Tc-99m"] and pages == 1
    shown, _ = Q.query(ROWS, '{hl} s> "100 y"', times=("hl",))
    assert names(shown) == ["Pu-239", "Am-242m"]
    # a unit where none is allowed: looked for in the text instead
    shown, _ = Q.query(ROWS, '{br} s> "1 d"', numbers=("br",))
    assert shown == []
    # "=" is within 0.1 %; a number column takes "%" in its text
    shown, _ = Q.query(ROWS, "{br} s= 100", numbers=("br",))
    assert names(shown) == ["Pu-241", "Pu-239", "Tc-99m"]
    shown, _ = Q.query(ROWS, "{br} s= 0.45", numbers=("br",))
    assert names(shown) == ["Am-242m"]
    shown, _ = Q.query(ROWS, "{br} contains 99.996", numbers=("br",))   # typed alone: =
    assert names(shown) == ["Pu-241", "Pu-239", "Tc-99m"]
    shown, _ = Q.query(ROWS, "{br} contains %", numbers=("br",))        # not a number: text
    assert names(shown) == ["Pu-241", "Pu-239", "Tc-99m"]


def test_words_any_of_them_and_menus_exact():
    shown, _ = Q.query(ROWS, '{nuclide} contains "pu, tc"')
    assert names(shown) == ["Pu-241", "Pu-239", "Tc-99m"]
    shown, _ = Q.query(ROWS, '{mode} contains "IT"', menus=("mode",))
    assert names(shown) == ["Tc-99m"]                      # "IT, SF" is another value
    shown, _ = Q.query(ROWS, '{mode} contains "IT, α"', menus=("mode",))
    assert names(shown) == ["Pu-239", "Tc-99m"]
    m = Q.menu(ROWS, "mode")
    assert m["multi"] and [o["value"] for o in m["options"]] == ["β-", "α", "IT", "IT, SF"]


def test_sorting_numbers_and_natural_text_and_pages():
    shown, _ = Q.query(ROWS, sort_by=[{"column_id": "hl", "direction": "asc"}], times=("hl",))
    assert names(shown) == ["Tc-99m", "Pu-241", "Am-242m", "Pu-239", "U-1000"]  # blanks last
    shown, _ = Q.query(ROWS, sort_by=[{"column_id": "hl", "direction": "desc"}], times=("hl",))
    assert names(shown)[0] == "Pu-239" and names(shown)[-1] == "U-1000"
    shown, _ = Q.query(ROWS, sort_by=[{"column_id": "nuclide", "direction": "asc"}])
    assert names(shown) == ["Am-242m", "Pu-239", "Pu-241", "Tc-99m", "U-1000"]
    page, pages = Q.query(ROWS, sort_by=[{"column_id": "nuclide", "direction": "asc"}],
                          page=1, size=2)
    assert pages == 3 and names(page) == ["Pu-241", "Tc-99m"]
    page, _ = Q.query(ROWS, page=99, size=2)                # past the end: the last page
    assert names(page) == ["Am-242m"]
