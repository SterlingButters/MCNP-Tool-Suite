import pytest

from mcnp_suite import library


@pytest.fixture(autouse=True)
def user_lib(tmp_path, monkeypatch):
    monkeypatch.setenv("MCNP_SUITE_LIBRARY", str(tmp_path))
    library.responses.cache_clear()
    yield tmp_path
    library.responses.cache_clear()


def test_parse_two_columns_with_header_and_commas():
    r = library.parse_response("# ICRP-74 H*(10)\nE,value\n0.01, 0.061\n0.1,0.088\n1.0 0.0447\n",
                               "h10_photon.csv")
    assert r["name"] == "h10_photon" and r["energy"] == [0.01, 0.1, 1.0]
    assert r["values"] == [0.061, 0.088, 0.0447]


def test_parse_mcnp_de_df_cards_with_continuations():
    text = "c dose\nDE4  0.01 0.1\n     1.0 10   $ MeV\nDF4  1 2 &\n 3 4\nF4:p 1\n"
    r = library.parse_response(text, "dose.i")
    assert r["energy"] == [0.01, 0.1, 1.0, 10.0] and r["values"] == [1.0, 2.0, 3.0, 4.0]


@pytest.mark.parametrize("text,msg", [
    ("1 2\n", "at least two"), ("1 2\n0.5 3\n", "increasing"), ("0 1\n1 2\n", "positive")])
def test_parse_rejects_bad_tables(text, msg):
    with pytest.raises(ValueError, match=msg):
        library.parse_response(text)


def test_save_and_recall(user_lib):
    r = library.parse_response("0.01 1\n1 2\n", "mine.txt")
    name = library.save_response({**r, "name": "my response", "units": "pSv cm2"})
    assert (user_lib / "responses" / "my_response.json").exists()
    got = library.responses()[name]
    assert got["origin"] == "saved" and got["units"] == "pSv cm2" and got["energy"] == [0.01, 1.0]
    library.save_response({**r, "name": "my response", "values": [5.0, 6.0]})   # overwrite own
    assert library.responses()["my response"]["values"] == [5.0, 6.0]


def test_cannot_shadow_builtin():
    r = library.parse_response("0.01 1\n1 2\n")
    with pytest.raises(ValueError, match="built-in"):
        library.save_response({**r, "name": "demo_unit"})
