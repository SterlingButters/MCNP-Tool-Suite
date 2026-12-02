"""Synthetic xsdir + ACE files (no real nuclear data needed)."""
import math

import pytest

MEV_293K = 2.5301e-08


def _ace_body(nxs, jxs, xss):
    nxs = list(nxs) + [0] * (16 - len(nxs))
    jxs = list(jxs) + [0] * (32 - len(jxs))
    out = ["".join(f"{0:7d}{0.0:11.0f}" for _ in range(4)) for _ in range(4)]
    out += ["".join(f"{v:9d}" for v in nxs[k:k + 8]) for k in (0, 8)]
    out += ["".join(f"{v:9d}" for v in jxs[k:k + 8]) for k in (0, 8, 16, 24)]
    out += ["".join(f"{v:20.11E}" for v in xss[k:k + 4]) for k in range(0, len(xss), 4)]
    return out


def ace_legacy(name, awr, kT, nxs, jxs, xss):
    head = [f"{name:>10}{awr:12.6f}{kT:12.4E} 01/01/26",
            f"{'synthetic test table':<70}{'mat 1':>10}"]
    return head + _ace_body(nxs, jxs, xss)


def ace_v2(name, awr, kT, nxs, jxs, xss):
    head = [f"2.0.0     {name:<24}synthetic",
            f"{awr:12.6f}{kT:12.4E} 2026-01-01          1",
            "  a comment line"]
    return head + _ace_body(nxs, jxs, xss)


def neutron_table(writer, name, awr, E, total, absorption=None, elastic=None, reactions=None):
    """ESZ block, plus MTR/LSIG/SIG blocks when ``reactions`` = {MT: (IE, values)}."""
    n = len(E)
    absorption = absorption or [0.1] * n
    elastic = elastic or [t * 0.5 for t in total]
    xss = list(E) + list(total) + list(absorption) + list(elastic) + [0.0] * n
    jxs, ntr = [1], 0
    if reactions:
        ntr = len(reactions)
        mtr = len(xss) + 1
        lsig = mtr + ntr
        sig = lsig + ntr
        locs, body = [], []
        for mt, (ie, vals) in reactions.items():
            locs.append(len(body) + 1)
            body += [ie, len(vals)] + list(vals)
        xss += list(reactions) + locs + body
        jxs = [1, 0, mtr, 0, 0, lsig, sig]
    return writer(name, awr, MEV_293K, [len(xss), 1001, n, ntr], jxs, xss)


def photo_table(name, awr, E, inc, coh, pe, pair):
    n = len(E)
    ln = lambda a: [math.log(v) if v > 0 else 0.0 for v in a]
    xss = ln(E) + ln(inc) + ln(coh) + ln(pe) + ln(pair)
    return ace_legacy(name, awr, 0.0, [len(xss), 1000, n], [1], xss)


E_N = [1e-11, 1e-6, 1.0, 20.0]
E_P = [1e-3, 1e-1, 1.0, 10.0, 1e5]
PAIR = [0.0, 0.0, 0.0, 0.5, 2.0]


@pytest.fixture
def datadir(tmp_path):
    return make_datadir(tmp_path)


def make_datadir(tmp_path):
    """The synthetic tables and their xsdir in ``tmp_path`` (also used by the GUI tests)."""
    files = {
        "h1.80c": neutron_table(ace_legacy, "1001.80c", 0.999167, E_N, [30.0, 20.0, 4.0, 0.5]),
        "h1.00c": neutron_table(ace_v2, "1001.00c", 0.999167, E_N, [31.0, 21.0, 4.1, 0.6]),
        "o16.80c": neutron_table(ace_legacy, "8016.80c", 15.857510, E_N, [4.0, 3.8, 8.0, 1.5]),
        "o17.80c": neutron_table(ace_legacy, "8017.80c", 16.853100, E_N, [5.0, 4.0, 3.0, 1.6]),
        "c.80c": neutron_table(ace_legacy, "6000.80c", 11.896910, E_N, [5.0, 4.8, 4.6, 1.2]),
        "u235.80c": neutron_table(ace_legacy, "92235.80c", 233.024800, E_N, [100.0, 50.0, 7.0, 6.0],
                                  absorption=[20.0, 10.0, 0.1, 0.01], elastic=[10.0, 12.0, 4.0, 3.0],
                                  reactions={18: (1, [60.0, 25.0, 1.2, 1.5]),
                                             102: (1, [20.0, 10.0, 0.1, 0.01])}),
        "eprdata": (photo_table("1000.84p", 0.999242, E_P, [0.5, 0.6, 0.3, 0.1, 0.01],
                                [0.1, 0.01, 1e-3, 1e-4, 1e-6], [1.0, 1e-4, 1e-6, 1e-8, 1e-12], PAIR)
                    + photo_table("8000.84p", 15.861942, E_P, [3.0, 4.5, 2.4, 0.8, 0.08],
                                  [3.0, 0.3, 0.02, 1e-3, 1e-6], [5000.0, 0.1, 1e-3, 1e-5, 1e-9],
                                  [0.0, 0.0, 0.0, 4.0, 16.0])),
        "h.12p": photo_table("1000.12p", 0.999242, E_P, [0.5] * 5, [0.1] * 5, [0.1] * 5, PAIR),
    }
    eprdata_8000_line = len(files["eprdata"]) // 2 + 1
    for f, lines in files.items():
        (tmp_path / f).write_text("\n".join(lines) + "\n")
    t = f"{MEV_293K:.6E}"
    xsdir = f"""datapath={tmp_path}
atomic weight ratios
    1001   0.999167    1000   0.999242    8016  15.857510
    8000  15.861942    8017  16.853100    6000  11.896910   92235 233.024800
01/01/26
directory
 1001.80c  0.999167 h1.80c 0 1 1 {len(files['h1.80c'])} 0 0 {t}
 1001.00c  0.999167 h1.00c 0 1 4 {len(files['h1.00c'])} +
     0 0 {t} ptable
 8016.80c 15.857510 o16.80c 0 1 1 {len(files['o16.80c'])} 0 0 {t}
 8017.80c 16.853100 o17.80c 0 1 1 {len(files['o17.80c'])} 0 0 {t}
 6000.80c 11.896910 c.80c 0 1 1 {len(files['c.80c'])} 0 0 {t}
 92235.80c 233.024800 u235.80c 0 1 1 {len(files['u235.80c'])} 0 0 {t} ptable
 1000.84p  0.999242 eprdata 0 1 1 100 0 0 0.0
 8000.84p 15.861942 eprdata 0 1 {eprdata_8000_line} 100 0 0 0.0
 1000.12p  0.999242 h.12p 0 1 1 100 0 0 0.0
 lwtr.20t  0.999170 lwtr 0 1 1 100 0 0 {t}
 1001.80c  0.999167 shadowed 0 1 1 1 0 0 {t}
"""
    (tmp_path / "xsdir").write_text(xsdir)
    return tmp_path
