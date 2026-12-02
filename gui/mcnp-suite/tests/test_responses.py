"""Built-in dose responses (MCNP manual Appendix F + OpenMC ICRP tables) and the E722 import."""
import pytest

from mcnp_suite import deck, library
from mcnp_suite.tallies import tallycheck, tallyrows


def test_builtin_dose_responses():
    r = library.responses()
    dose = {n: x for n, x in r.items() if x.get("family") == "dose"}
    assert len(dose) >= 72
    for name, x in dose.items():
        assert name.isascii(), name                       # written into the deck
        assert x["energy"] == sorted(x["energy"]) and len(x["energy"]) == len(x["values"])
        assert x["particle"] in "npefha|!*/"
    # published values (pSv·cm²)
    def at(name, e):
        x = r[name]
        return dict(zip(x["energy"], x["values"]))[e]
    assert at("ICRP-74 H*(10) neutrons", 1.0) == 416.0
    assert at("ICRP-116 E AP photons", 1.0) == 4.49
    assert at("ICRP-116 E AP neutrons", 1.0) == 301.0
    assert r["ICRP-21 neutrons"]["units"] == "mrem·cm²·s/h"


def test_response_dropdown_follows_tally_particle():
    text = "t\n1 0 -1\n2 0 1\n\n1 so 1\n\nmode n p\nF4:n 1\nF14:p 1\nnps 1\n"
    m = deck.parse(text)
    for t in m["tallies"]:
        ps = {library.responses()[v].get("particle") or "" for v, a, _ in tallyrows.choices(t, "response", m)
              if a and a.startswith("response:")}
        assert ps <= {t["particles"][0], ""}, (t["tally"], ps)


def test_units_of_a_dose_tally():
    text = "t\n1 0 -1\n2 0 1\n\n1 so 1\n\nmode n\nF4:n 1\nnps 1\n"
    m = deck.parse(text)
    t = m["tallies"][0]
    hyp, err = tallycheck.with_action(t, "response:ICRP-116 E AP neutrons", m, "cell")
    assert err is None and tallycheck.evaluate(hyp, m)["units"] == "pSv"


def test_astm_e722_import():
    # a made-up stand-in table (ASTM's isn't shipped): header, footnote and extra column
    table = "Energy (MeV)  Kerma (MeV mb)  note\n" + "\n".join(
        f"{e:.4e}  {k:.4g}  x" for e, k in [(1e-10, 0.0), (1e-6, 0.0), (1e-3, 0.5), (0.01, 2.0),
                                            (0.1, 20.0), (0.5, 60.0), (1.0, 95.0), (2.0, 120.0),
                                            (5.0, 160.0), (10.0, 190.0), (14.0, 200.0),
                                            (20.0, 210.0)]) + "\n* footnote 1.0 MeV"
    kerma, eq = library.astm_e722(table, "E722-19")
    assert kerma["units"] == "MeV·mb" and eq["units"] == "1"
    assert dict(zip(eq["energy"], eq["values"]))[1.0] == pytest.approx(1.0)
    assert kerma["interp"] == ["lin", "lin"]                 # zeros below threshold
    with pytest.raises(ValueError):
        library.astm_e722("1 2\n3 4")
