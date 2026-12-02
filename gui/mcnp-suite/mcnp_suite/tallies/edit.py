"""Library items (binnings, multipliers, per-bin multipliers, attenuators, responses,
special treatments, ×E) and
their removal applied to tallies: deck text in, deck text out. Each change is checked
first (``tallycheck``): nothing the checker rejects is written."""
from __future__ import annotations

from .. import deck, library
from . import attenuators, special, tallycheck, tallyrows


REMOVE = {"E": "energy bins", "T": "time bins", "C": "cosine bins", "FM": "multiplier",
          "ATT": "attenuator", "FT": "special treatments", "EM": "energy multipliers",
          "TM": "time multipliers", "CM": "cosine multipliers",
          "DE": "response", "star": "energy weighting (*F)"}


def apply_action(text: str, model: dict, keys: list[int], action: str, material) -> tuple[str, str]:
    """One library item (or a removal) onto tallies (row keys: n in the deck, −n kept out).
    Kept-out tallies are put back, changed and taken out again. Pure text -> text."""
    rows = {t["key"]: t for t in model["tallies"]}
    keys = [k for k in keys if k in rows]
    if not keys:
        raise ValueError("no tally to change")
    for k in keys:                                   # never write what the checker rejects
        hyp, err = tallycheck.with_action(rows[k], action, model, material)
        if err:
            raise ValueError(f"{rows[k]['tally']}: {err}")
        res = tallycheck.evaluate(hyp, model)
        first = next((m for lvl, m in res["issues"] if lvl == "error"), None)
        if first:
            raise ValueError(f"{rows[k]['tally']}: {first}")
    out = [abs(k) for k in keys if k < 0]
    if out:
        text = deck.unstash_tallies(text, out)
    new, msg = _apply(text, model, [rows[k] for k in keys], action, material)
    if out:
        new = deck.stash_tallies(new, out)
    return new, msg


def _apply(text, model, tallies, action, material):
    kind, _, name = action.partition(":")
    ids = [t["id"] for t in tallies]
    mesh = [t["id"] for t in tallies if t.get("mesh")]
    plain = [t["id"] for t in tallies if not t.get("mesh")]
    label = ", ".join(t["tally"] for t in tallies)
    if kind == "binning":
        b = library.binnings()[name]
        letter = library.AXES[b["axis"]][0]
        if plain:
            text = deck.set_tally_card(text, plain, letter, library.bin_tokens(b), f"bins={name}")
        if mesh:
            if letter == "C":
                raise ValueError("FMESH has no cosine bins")
            text = deck.set_fmesh_bins(text, mesh, letter, b["bounds"], name)
        return text, f"{name} → {label}"
    if kind in ("multiplier", "attenuator") or (kind == "remove" and name in ("FM", "ATT")):
        return _write_fm(text, model, tallies, kind, name, material, label)
    if kind == "response":
        return deck.set_response(text, ids, library.responses()[name]), f"{name} → {label}"
    if kind == "special" or (kind == "remove" and name == "FT"):
        item = library.specials()[name] if kind == "special" else None
        new = special.write(text, plain, mesh, item)
        return new, (f"{name} → {label}" if item else f"removed special treatments from "
                     f"{label}")
    if kind == "binmult":
        item = library.bin_multipliers()[name]
        new = deck.set_tally_card(text, plain, item["card"], [f"{v:g}" for v in item["values"]],
                                  f"{item['card'].lower()}={name}")
        return new, f"{name} ({item['card']}) → {label}"
    if kind == "star":
        return deck.set_prefix(text, ids, "*"), f"energy-weighted {label}"
    if kind == "remove":
        if name == "star":
            new = deck.set_prefix(text, ids, "")
        elif name == "DE":
            new = deck.clear_response(text, ids)
        elif name in ("E", "T", "C"):
            new = deck.set_tally_card(text, plain, name, None) if plain else text
            if mesh and name != "C":
                new = deck.set_fmesh_bins(new, mesh, name, None)
        else:
            new = deck.set_tally_card(text, ids, name, None)
        return new, f"removed {REMOVE[name]} from {label}"
    raise ValueError(f"unknown action {action}")


def _write_fm(text, model, tallies, kind, name, material, label):
    """The FM card holds a multiplier part and an attenuator part (attenuators.py):
    setting or removing one keeps the other."""
    parts = {}
    for t in tallies:
        fm = t["slots"].get("FM", {})
        parts[t["id"]] = [list(fm.get("mult", fm.get("tokens", []) if not fm.get("att") else [])),
                          fm.get("name"), list(fm.get("att", [])), fm.get("att_name")]
    msg = f"{name} → {label}"
    if kind == "multiplier":
        item = library.multipliers()[name]
        for t in tallies:
            m, err = tallycheck.resolve_material(t, model, material, item)
            if err:
                raise ValueError(f"{t['tally']}: {err}")
            parts[t["id"]][:2] = [tallycheck.fm_tokens(item, m), name]
    elif kind == "attenuator":
        item = library.attenuators()[name]
        text, numbers, added = attenuators.with_materials(text, model, item)
        for t in tallies:
            parts[t["id"]][2:] = [attenuators.tokens(item, numbers), name]
        if added:
            msg += f" (added {', '.join(f'M{n}' for n in added)} from the material library)"
    else:
        for t in tallies:
            parts[t["id"]][slice(0, 2) if name == "FM" else slice(2, 4)] = [[], None]
        msg = f"removed {REMOVE[name]} from {label}"
    for t in tallies:
        mult, mname, att, aname = parts[t["id"]]
        text = deck.set_tally_card(text, [t["id"]], "FM", attenuators.compose_fm(mult, att),
                                   attenuators.tag(mname if mult else None, aname if att else None))
    return text, msg


def apply_batch(text: str, model: dict, keys: list[int], action: str) -> tuple[str, str]:
    """``action`` on every tally in ``keys`` the checker accepts; the rest are listed."""
    act, material = tallyrows.split_action(action)
    rows = {t["key"]: t for t in model["tallies"]}
    done, skipped = [], []
    for k in keys:
        if k not in rows:
            continue
        try:
            text, _ = apply_action(text, model, [k], act, material)
            done.append(rows[k]["tally"])
        except ValueError as err:
            skipped.append(f"{rows[k]['tally']} ({str(err).split(': ', 1)[-1]})")
    if not done and not skipped:
        raise ValueError("no tally shown")
    what = act.split(":", 1)[1] if ":" in act else act
    msg = f"{what} → {len(done)} tall{'y' if len(done) == 1 else 'ies'}" if done else "nothing changed"
    if skipped:
        msg += f" · skipped {len(skipped)}: " + "; ".join(skipped[:4]) + (" …" if len(skipped) > 4 else "")
    return text, msg
