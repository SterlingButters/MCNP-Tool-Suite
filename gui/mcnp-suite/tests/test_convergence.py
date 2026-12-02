"""Tally convergence: the fluctuation chart and the ten statistical checks."""
import numpy as np

from mcnp_suite.runs import convergence as cv

OUTP = """
1tally fluctuation charts

                            tally        4                                      tally       15
          nps      mean     error   vov  slope    fom      mean     error   vov  slope    fom
       128000   7.6230E-03 0.0420 0.0021  0.0  4.4E+03   1.2000E-05 0.2100 0.4100  2.1  1.8E+02
       256000   7.6090E-03 0.0297 0.0011  0.0  4.4E+03   1.1000E-05 0.1500 0.3800  2.3  1.7E+02
       384000   7.6150E-03 0.0243 0.0007  0.0  4.4E+03   1.4000E-05 0.1900 0.6100  2.4  0.9E+02
       512000   7.6110E-03 0.0210 0.0005  0.0  4.4E+03   1.3000E-05 0.1600 0.5000  2.2  0.9E+02
 ***********************************************************************************************************************

 results of 10 statistical checks for the estimated answer for the tally fluctuation chart (tfc) bin of tally        4

 tfc bin     --behavior--  -------------relative error-------------  ----variance of the variance----  --figure of merit--  -pdf-
 behavior        mean      value   decrease   decrease rate   value   decrease   decrease rate    value   behavior     slope

 desired       random      <0.10      yes      1/sqrt(nps)    <0.10      yes        1/nps        constant   random      >3.00
 observed      random       0.02      yes          yes         0.00      yes         yes         constant   random      10.00
 passed?         yes         yes      yes          yes          yes      yes         yes            yes       yes         yes
"""


def test_outp_chart_and_mcnps_verdicts(tmp_path):
    p = tmp_path / "outp"
    p.write_text(OUTP)
    got = cv.read_outp(str(p))
    chart, checks = got[4]
    assert chart.source == "OUTP"
    assert list(chart.nps) == [128000, 256000, 384000, 512000]
    assert chart.error[-1] == 0.0210 and chart.vov[0] == 0.0021 and chart.fom[0] == 4400
    assert len(checks) == 10 and all(c.passed for c in checks) and checks[0].how == "MCNP"
    assert checks[9].observed == "10.00"
    # tally 15: chart (side by side) but no verdicts printed: worked out here
    chart15, none = got[15]
    assert none is None and chart15.mean[2] == 1.4e-5
    ours = cv.checks(chart15, point=True)
    by = {c.key: c for c in ours}
    assert by["re"].passed is False and by["re"].desired == "< 0.05"
    assert by["re_dec"].passed is False                     # rose 0.15 -> 0.19
    assert by["vov"].passed is False and by["slope"].passed is False


def test_checks_from_mctal_chart():
    n = np.array([1, 2, 3, 4, 5, 6, 7, 8]) * 1e5
    err = 0.05 * np.sqrt(1e5 / n)
    mean = 1.0 + 0.002 * np.array([1, -1, 1, -1, 1, -1, 1, -1])
    fom = 1 / (err ** 2 * n) * (1 + 0.01 * np.array([1, -1, 1, -1, 1, -1, 1, -1]))
    c = cv.chart_from_mctal(np.c_[n, mean, err, fom])
    by = {k.key: k for k in cv.checks(c)}
    assert all(by[k].passed for k in ("mean", "re", "re_dec", "re_rate", "fom", "fom_trend"))
    assert all(by[k].passed is None for k in ("vov", "vov_dec", "vov_rate", "slope"))
    assert cv.verdict(list(by.values())) == "6 of 10 checks passed, 4 can't be told"
    # a mean that keeps climbing and a FOM that keeps falling: trends
    c2 = cv.chart_from_mctal(np.c_[n, np.linspace(1, 1.5, 8), err, np.linspace(10, 5, 8)])
    by2 = {k.key: k for k in cv.checks(c2)}
    assert by2["mean"].passed is False and by2["fom_trend"].passed is False
    assert by2["fom"].passed is False
