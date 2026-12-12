"""Data tab › Nuclear data libraries: LANL's repositories listed, libraries downloaded and
installed into a data path, the xsdir files written in a chosen order — and the xsdir the
suite reads. The work is ``nucdata.libraries`` (nd_manager's, sharing its profiles); the
slow parts (update, download, install) run as jobs the page polls for progress."""
from __future__ import annotations

from pathlib import Path

from dash import Input, Output, State, callback, ctx, dcc, html, no_update
from dash.exceptions import PreventUpdate

from .. import jobs
from ..nucdata import libraries as L
from ..nucdata import xsdir
from ..ui import widgets
from ..ui.widgets import HIDE, SHOW, field, num, table, text_input

TAB = "Data"
VIEW = f"view-{TAB}"
BUTTONS = ("nd-update", "nd-download", "nd-install", "nd-uninstall", "nd-write")

LIB_COLUMNS = [{"name": "Library", "id": "name"}, {"name": "Released", "id": "date"},
               {"name": "Status", "id": "status"}, {"name": "Production", "id": "prod"},
               {"name": "XSDIR", "id": "order", "type": "numeric"},
               {"name": "Description", "id": "desc"}]
REPO_COLUMNS = [{"name": "Name", "id": "name", "editable": True},
                {"name": "Description", "id": "description", "editable": True},
                {"name": "libraries.json (URL or file)", "id": "path", "editable": True}]
CODE_COLUMNS = [{"name": "Code", "id": "name", "editable": True},
                {"name": "Support file (URL or file)", "id": "path", "editable": True}]
PREFERRED = ("xsdir_mcnp6.3", "xsdir", "xsdir_mcnp6.2", "xsdir_mcnp6.1")   # read first


def section():
    """The section (the Data tab's last)."""
    return widgets.section(
        "Nuclear data libraries",
        html.Div([
            field("Profile", dcc.Dropdown(id="nd-profile", clearable=False, options=[]),
                  style={"flex": "0 1 220px"}),
            html.Button("Delete", id="nd-del-profile"),
            dcc.ConfirmDialog(id="nd-del-confirm", message=""),
            html.Div(className="spacer"),
            dcc.Input(id="nd-new-name", placeholder="new profile", debounce=False,
                      className="mono", style={"width": "150px"}),
            html.Button("Add", id="nd-add-profile"),
        ], className="row wrap bottom"),
        html.Details([
            html.Summary("Profile settings", title="Where the data go, which repositories "
                                                   "and codes' rules it uses"),
            html.Div([
                field("Data path", text_input("nd-data"), style={"flex": "1 1 260px"}),
                field("Downloads", text_input("nd-dl"), style={"flex": "1 1 260px"}),
            ], className="row wrap"),
            dcc.Checklist(id="nd-flags", value=[], className="chips left", options=[
                {"label": "offline", "value": "offline"},
                {"label": "keep archives after installing", "value": "keep"}]),
            html.Div("Repositories", className="field-label top-gap"),
            table("nd-repos", REPO_COLUMNS, fit=True, compact=True, editable=True,
                  row_deletable=True, page_action="none",
                  style_cell_conditional=[{"if": {"column_id": c}, "width": w} for c, w in (
                      ("name", "18%"), ("description", "32%"), ("path", "50%"))]),
            html.Div("Code support (each xsdir written and what it leaves out)",
                     className="field-label top-gap"),
            table("nd-codes", CODE_COLUMNS, fit=True, compact=True, editable=True,
                  row_deletable=True, page_action="none",
                  style_cell_conditional=[{"if": {"column_id": c}, "width": w} for c, w in (
                      ("name", "18%"), ("path", "82%"))]),
            html.Div("Type a new one in the empty last row.", className="hint"),
            html.Div(id="nd-where", className="hint"),
        ], className="fill"),
        html.Div([html.Button("Update", id="nd-update", className="primary"),
                  html.Span(id="nd-summary", className="muted")], className="row top-gap"),
        html.Div(id="nd-pending", style=HIDE),
        table("nd-libs", LIB_COLUMNS, fit=True, compact=True, page_action="none",
              row_selectable="multi", selected_rows=[], selected_row_ids=[],
              filter_action="native", sort_action="native",
              style_cell_conditional=[{"if": {"column_id": c}, "width": w} for c, w in (
                  ("name", "16%"), ("date", "15%"), ("status", "14%"), ("prod", "16%"),
                  ("order", "8%"), ("desc", "31%"))],
              style_data_conditional=[{"if": {"filter_query": "{erratum} = 1"},
                                       "fontStyle": "italic"}]),
        html.Div([
            html.Button("All shown", id="nd-all"),
            html.Div(className="spacer"),
            html.Button("Download", id="nd-download", disabled=True),
            num("nd-jobs", 4, "", "60px", min=1, max=16, step=1),
            html.Span("at a time", className="muted"),
            html.Button("Install", id="nd-install", disabled=True),
            html.Button("Uninstall", id="nd-uninstall", disabled=True),
        ], className="row wrap"),
        html.Div([html.Div(id="nd-progress", className="grow"),
                  html.Button("Cancel", id="nd-cancel", style=HIDE)],
                 className="row top-gap"),
        html.Div(id="nd-msg", className="status-line"),
        html.Div("XSDIR order", id="nd-order-label", className="field-label top-gap"),
        html.Div(id="nd-order-list", className="sort-list", **{"data-store": "nd-order"}),
        html.Div([
            html.Div("Tick the installed libraries to write, drag them into order (⠿). A "
                     "library's errata go just before it; a nuclide MCNP picks a table for "
                     "itself comes from the first library that has it.", className="hint grow"),
            html.Button("Write XSDIR", id="nd-write", className="primary", disabled=True),
        ], className="row"),
        dcc.Store(id="nd-order"),                     # the order: [key, ...] (None: as kept)
        html.Div([
            field("xsdir the suite reads", html.Div([
                dcc.Input(id="xsdir-path", value=xsdir.default_path(),
                          placeholder="path to xsdir", className="grow mono",
                          debounce=True),
                html.Button("Load", id="xsdir-load")], className="row"),
                  style={"flex": "1 1 auto", "minWidth": 0}),
        ], className="row top-gap"),
        html.Div(id="xsdir-status", className="muted status-line"),
        dcc.Store(id="xsdir-key"),                    # the loaded xsdir: {path, n}
        dcc.Store(id="nd-rev", data=0), dcc.Store(id="nd-job"),
        dcc.Store(id="nd-busy", data=False),
        dcc.Interval(id="nd-poll", interval=400, disabled=True),
        id="nd-section")


# ============================================================================ helpers
def _profile() -> tuple[dict, str, dict]:
    cfg = L.load_config()
    name, prof = L.active(cfg)
    return cfg, name, prof


def _rows(prof: dict) -> tuple[list[dict], dict, dict]:
    cat, reg = L.catalog(prof), L.registry(prof)
    have = L.downloaded(prof, cat)
    order = [k for k, r in reg.items() if r.get("activated")]
    rows = []
    for key, lib in cat.items():
        parent = lib.get("errata_for")
        if key in reg:
            status = "Installed"
        elif parent and parent in reg:
            status = "Erratum due"
        elif key in have:
            status = "Downloaded"
        else:
            status = "Available"
        rows.append({"id": key, "name": f"↳ {lib['name']}" if parent else lib["name"],
                     "date": lib.get("date", ""), "status": status,
                     "prod": "✓" if lib.get("production") not in (None, False) else "",
                     "order": order.index(key) + 1 if key in order else None,
                     "desc": lib.get("description") or "", "erratum": 1 if parent else 0})
    return rows, cat, reg


def _blank(rows: list[dict], cols) -> list[dict]:
    return [*rows, {c["id"]: "" for c in cols}]


def _filled(rows) -> list[dict]:
    return [{k: (v or "").strip() for k, v in r.items()} for r in rows or []
            if (r.get("name") or "").strip() or (r.get("path") or "").strip()]


def _mib(n: int) -> str:
    return f"{n / 1048576:.1f} MiB"


def _bar(name: str, done: int, total: int):
    pct = 100 * done / total if total else 0
    text = f"{_mib(done)} / {_mib(total)}" if total else _mib(done)
    return html.Div([html.Span(name, className="nd-bar-name"),
                     html.Div(html.Div(className="nd-fill", style={"width": f"{pct:.1f}%"}),
                              className="nd-bar"),
                     html.Span(text, className="muted nd-bar-n")], className="nd-row")


# ========================================================================== callbacks
@callback(Output("nd-profile", "options"), Output("nd-profile", "value"),
          Output("nd-data", "value"), Output("nd-dl", "value"), Output("nd-flags", "value"),
          Output("nd-repos", "data"), Output("nd-codes", "data"),
          Output("nd-where", "children"), Output("nd-libs", "data"),
          Output("nd-libs", "selected_rows"), Output("nd-order", "data"),
          Output("nd-pending", "children"),
          Output("nd-pending", "style"), Output("nd-summary", "children"),
          Input(VIEW, "data"), Input("nd-rev", "data"),
          State("nd-libs", "selected_row_ids"), State("nd-order", "data"),
          prevent_initial_call=True)
def draw(_view, _rev, ticked, order):
    """The profile in use, its libraries and what is waiting for review."""
    cfg, name, prof = _profile()
    try:
        rows, cat, reg = _rows(prof)
    except (OSError, ValueError) as err:
        rows, cat, reg = [], {}, {}
        summary = html.Span(f"✕ {err}", className="err")
    else:
        n_inst = sum(r["status"] == "Installed" for r in rows)
        summary = (f"{len(rows)} libraries · {n_inst} installed" if rows
                   else "Update to list the repositories' libraries.")
    keep = set(ticked or [])
    sel = [i for i, r in enumerate(rows) if r["id"] in keep]
    libs = [k for k in reg if not cat.get(k, {}).get("errata_for")]
    active = [k for k, r in reg.items() if r.get("activated") and k in libs]
    picked = [k for k in order if k in libs] if order is not None else active
    pend = L.pending_supports(prof)
    notice = []
    if pend:
        for p in pend:
            notice += [html.Div(f"{p.code}: new xsdir rules ({p.date})", className="field-label"),
                       html.Ul([html.Li(t) for t in p.added + p.removed] or
                               [html.Li("(the same exclusions, reorganised)")],
                               className="nd-changes")]
        notice.append(html.Div([
            html.Button("Use the new rules", id="nd-accept", className="primary",
                        title="Keep the new rules (write the XSDIR again to apply them)"),
            html.Button("Keep the current", id="nd-keep",
                        title="Drop the new rules (the next Update brings them again)")],
            className="row"))
    where = (f"Profiles are kept in {L.config_path()} (LANL's nd_manager reads the same)"
             + ("" if cfg["saved"] else " — not saved yet: at the first change or action")
             + ".")
    flags = (["offline"] if prof.get("offline") else []) + \
        (["keep"] if prof.get("keep downloads", True) else [])
    return ([{"label": n, "value": n} for n in cfg["profiles"]], name, prof["data path"],
            prof["download path"], flags,
            _blank([{k: r.get(k, "") for k in ("name", "description", "path")}
                    for r in prof["repositories"]], REPO_COLUMNS),
            _blank([{k: r.get(k, "") for k in ("name", "path")} for r in prof["code support"]],
                   CODE_COLUMNS),
            where, rows, sel, picked, notice, SHOW if pend else HIDE, summary)


@callback(Output("nd-del-confirm", "displayed"), Output("nd-del-confirm", "message"),
          Input("nd-del-profile", "n_clicks"), prevent_initial_call=True)
def ask_delete(_n):
    """Delete asks first."""
    cfg, name, prof = _profile()
    return True, (f"Delete the profile {name}?\n\nIts settings go from {L.config_path()}; "
                  f"the libraries in {prof['data path']} stay on disk.")


@callback(Output("nd-rev", "data", allow_duplicate=True),
          Output("nd-msg", "children", allow_duplicate=True),
          Output("nd-new-name", "value"), Output("nd-order", "data", allow_duplicate=True),
          Input("nd-profile", "value"), Input("nd-add-profile", "n_clicks"),
          Input("nd-del-confirm", "submit_n_clicks"), State("nd-new-name", "value"),
          State("nd-rev", "data"), prevent_initial_call=True)
def profiles(pick, _add, _del, new, rev):
    """Switch, add (made the one in use) or delete a profile (once confirmed); the XSDIR
    order is then the profile's own."""
    cfg, name, _ = _profile()
    trig = ctx.triggered_id
    try:
        if trig == "nd-profile":
            if not pick or pick == name:
                raise PreventUpdate
            cfg["profile"] = pick
            msg = f"Profile {pick}."
        elif trig == "nd-add-profile":
            L.add_profile(cfg, new)
            msg = f"Profile {new.strip()} added: its paths are under Profile settings."
        else:
            L.delete_profile(cfg, name)
            msg = f"Profile {name} deleted."
    except L.LibraryError as err:
        return no_update, html.Span(f"✕ {err}", className="err"), no_update, no_update
    L.save_config(cfg)
    return (rev or 0) + 1, msg, "" if trig == "nd-add-profile" else no_update, None


@callback(Output("nd-order-list", "children"), Input("nd-order", "data"),
          Input("nd-rev", "data"), prevent_initial_call=True)
def order_list(order, _rev):
    """The installed libraries: the ones to write, in order (dragged by ⠿, assets/
    sortable.js), then the others; ticking one adds it at the end."""
    _, _, prof = _profile()
    try:
        cat, reg = L.catalog(prof), L.registry(prof)
    except (OSError, ValueError):
        cat, reg = {}, {}
    libs = [k for k in reg if not cat.get(k, {}).get("errata_for")]
    if not libs:
        return html.Div("Installed libraries are ordered here.", className="muted sort-empty")
    keys = [k for k in (order or []) if k in libs]
    errata = {}
    for k, lib in cat.items():
        if lib.get("errata_for") and k in reg:
            errata.setdefault(lib["errata_for"], []).append(lib["name"])

    def item(k, pos):
        lib = cat.get(k) or {"name": reg[k].get("name", k)}
        note = lib.get("description") or ""
        if errata.get(k):
            note += f" · with {', '.join(errata[k])}"
        return html.Div([
            html.Span("⠿" if pos else "", className="sort-grip", title="drag into order"),
            html.Span(className="sort-inc", role="checkbox", tabIndex="0",
                      **{"aria-checked": "true" if pos else "false"},
                      title="written into the xsdir" if pos else "not written: tick to add"),
            html.Span(str(pos) if pos else "", className="sort-pos"),
            html.Span(lib["name"], className="sort-name"),
            html.Span(note, className="muted sort-note"),
        ], className="sort-item" + (" on" if pos else ""), **{"data-key": k})
    return ([item(k, i + 1) for i, k in enumerate(keys)]
            + [item(k, 0) for k in libs if k not in keys])


@callback(Output("nd-rev", "data", allow_duplicate=True),
          Output("nd-msg", "children", allow_duplicate=True),
          Input("nd-data", "value"), Input("nd-dl", "value"), Input("nd-flags", "value"),
          Input("nd-repos", "data_timestamp"), Input("nd-codes", "data_timestamp"),
          State("nd-repos", "data"), State("nd-codes", "data"), State("nd-rev", "data"),
          prevent_initial_call=True)
def settings(data, dl, flags, _r, _c, repos, codes, rev):
    """The profile's settings as edited (a row of a table: kept once it has a name and a
    path)."""
    cfg, name, prof = _profile()
    new = dict(prof)
    trig = ctx.triggered_id
    if trig in ("nd-data", "nd-dl"):
        v = ((data if trig == "nd-data" else dl) or "").strip()
        if not v:
            raise PreventUpdate
        new["data path" if trig == "nd-data" else "download path"] = \
            str(Path(v).expanduser())
    elif trig == "nd-flags":
        new["offline"] = "offline" in (flags or [])
        new["keep downloads"] = "keep" in (flags or [])
    elif trig == "nd-repos":
        new["repositories"] = [{"name": r["name"], "description": r.get("description", ""),
                                "path": r["path"]} for r in _filled(repos)
                               if r["name"] and r["path"]]
    else:
        new["code support"] = [{"name": r["name"], "path": r["path"]} for r in _filled(codes)
                               if r["name"] and r["path"]]
    if new == prof:
        raise PreventUpdate                   # (the controls drawn as they are kept)
    cfg["profiles"][name] = new
    L.save_config(cfg)
    return (rev or 0) + 1, f"Profile {name} saved."


@callback(Output("nd-libs", "selected_rows", allow_duplicate=True),
          Output("nd-libs", "selected_row_ids", allow_duplicate=True),
          Input("nd-all", "n_clicks"), State("nd-libs", "derived_virtual_indices"),
          State("nd-libs", "data"), prevent_initial_call=True)
def all_shown(_n, shown, rows):
    """Tick every library the filter shows (a column's filter, then this: --all); the
    ids too (Dash doesn't derive them from ticks a callback sets, and the buttons read
    them)."""
    shown = [i for i in (shown or []) if i < len(rows or [])]
    return shown, [rows[i]["id"] for i in shown]


@callback(*[Output(b, "disabled") for b in BUTTONS], Output("nd-cancel", "style"),
          Input("nd-libs", "selected_row_ids"), Input("nd-order", "data"),
          Input("nd-busy", "data"), prevent_initial_call=True)
def buttons(ticked, order, busy):
    """Actions on the ticked libraries; one job at a time."""
    none = not ticked
    return (bool(busy), bool(busy) or none, bool(busy) or none, bool(busy) or none,
            bool(busy) or not order, SHOW if busy else HIDE)


@callback(Output("nd-job", "data"), Output("nd-poll", "disabled"),
          Output("nd-busy", "data"), Output("nd-msg", "children", allow_duplicate=True),
          Output("nd-progress", "children", allow_duplicate=True),
          *[Input(b, "n_clicks") for b in BUTTONS],
          State("nd-libs", "selected_row_ids"), State("nd-order", "data"),
          State("nd-jobs", "value"), prevent_initial_call=True)
def start(*args):
    """Update, Download, Install, Uninstall or Write XSDIR, as a job."""
    ticked, order, n = args[-3:]
    action = {"nd-update": "update", "nd-download": "download", "nd-install": "install",
              "nd-uninstall": "uninstall", "nd-write": "xsdir"}[ctx.triggered_id]
    cfg, _, _ = _profile()
    if not cfg["saved"]:
        L.save_config(cfg)                    # (what nd_manager would make on first use)
    jid = jobs.start("nuclear-data", _job, action, list(ticked or []), list(order or []),
                     int(n or 4))
    return jid, False, True, {"update": "Updating…", "download": "Downloading…",
                              "install": "Installing…", "uninstall": "Uninstalling…",
                              "xsdir": "Writing…"}[action], []


@callback(Output("nd-cancel", "n_clicks"), Input("nd-cancel", "n_clicks"),
          State("nd-job", "data"), prevent_initial_call=True)
def cancel(_n, jid):
    """Stop the job (downloads stop at their next chunk; an install between libraries)."""
    jobs.cancel(jid)
    raise PreventUpdate


@callback(Output("nd-progress", "children"), Output("nd-msg", "children"),
          Output("nd-poll", "disabled", allow_duplicate=True), Output("nd-busy", "data",
                                                                      allow_duplicate=True),
          Output("nd-rev", "data", allow_duplicate=True),
          Output("xsdir-path", "value", allow_duplicate=True),
          Input("nd-poll", "n_intervals"), State("nd-job", "data"), State("nd-rev", "data"),
          prevent_initial_call=True)
def poll(_n, jid, rev):
    """The job's progress; when it ends, what it did."""
    j = jobs.get(jid)
    if j is None:
        return [], no_update, True, False, no_update, no_update
    names = getattr(j, "names", {})
    bars = [_bar(names.get(k, k), d, t) for k, (d, t) in list(getattr(j, "progress", {}).items())]
    if j.status == "running":
        last = j.lines[-1] if j.lines else "…"
        return bars, f"{last} · {j.elapsed:.0f} s", False, True, no_update, no_update
    nxt = (rev or 0) + 1
    if j.status == "cancelled":
        return [], "Stopped (a part-done download is removed).", True, False, nxt, no_update
    if j.status == "error":
        return [], html.Span(f"✕ {j.error}", className="err"), True, False, nxt, no_update
    msg, read = _done(j.result)
    return [], msg, True, False, nxt, read or no_update


@callback(Output("nd-rev", "data", allow_duplicate=True),
          Output("nd-msg", "children", allow_duplicate=True),
          Input("nd-accept", "n_clicks"), Input("nd-keep", "n_clicks"),
          State("nd-rev", "data"), prevent_initial_call=True)
def review(acc, keep, rev):
    """A code's new xsdir rules kept or dropped (until the next Update brings them)."""
    if not (acc or keep):
        raise PreventUpdate
    _, _, prof = _profile()
    take = ctx.triggered_id == "nd-accept"
    for p in L.pending_supports(prof):
        L.accept_support(prof, p.code, take)
    return (rev or 0) + 1, ("New rules kept: Write XSDIR to apply them." if take
                            else "The current rules kept.")


@callback(Output("xsdir-key", "data"), Output("xsdir-status", "children"),
          Input("xsdir-load", "n_clicks"), Input("xsdir-path", "value"))
def load_xsdir(_n, path):
    """Read the xsdir (its tables decide which nuclides and libraries MCNP can load)."""
    if not path:
        return None, "No xsdir. Set $DATAPATH, enter a path, or write one above."
    try:
        xs = xsdir.load(path)
    except OSError as err:
        return None, f"Can't read xsdir: {err.strerror or err}"
    from ..materials import temperature
    temperature.use_xsdir(path)           # (axial zones at a temperature look tables up here)
    n_lib = len({t.lib for t in xs.tables})
    status = f"{len(xs.tables):,} tables · {n_lib} libraries · data in {xs.datapath or 'xsdir folder'}"
    if xs.warnings:
        status += f" · {len(xs.warnings)} lines skipped"
    return {"path": path, "n": len(xs.tables)}, status


# ================================================================================ jobs
def _job(job, action: str, ticked: list[str], order: list[str], n: int) -> dict:
    """The work of a button, in a thread. Progress goes to ``job.progress``: {key: (bytes
    done, bytes in all)} (``job.names``: {key: the library's name})."""
    _, _, prof = _profile()
    job.progress, job.names = {}, {}

    def progress(key, done, total):
        job.log("")                           # (a Cancel stops it here)
        job.progress[key] = (done, total)

    if action == "update":
        job.log("Fetching the repositories and code support…")
        s = L.sync(prof)
        cat = L.catalog(prof)
        return {"action": action, "repos": s.repositories, "failed": s.failed,
                "pending": [p.code for p in s.pending], "n": len(cat),
                "due": [cat[k]["name"] for k in L.errata_due(cat, L.registry(prof))]}
    cat, reg = L.catalog(prof), L.registry(prof)
    job.names = {k: lib["name"] for k, lib in cat.items()}
    if action == "xsdir":
        job.log("Writing the xsdir files…")
        w = L.write_xsdir(prof, cat, order)
        return {"action": action, "files": [str(p) for p in w.files], "data": prof["data path"],
                "order": [cat[k]["name"] for k in w.order],
                "removed": {k: len(v) for k, v in w.removed.items()},
                "no_xsdir": [cat[k]["name"] for k in w.no_xsdir]}
    keys = L.expand(prof, cat, reg, ticked, action)
    if action == "uninstall":
        gone = L.uninstall(prof, keys)
        return {"action": action, "done": [cat[k]["name"] for k in gone],
                "stale": any(reg[k].get("activated") for k in gone), "failed": {}}
    if action == "download":
        job.log(f"Downloading {len(keys)}…")
        failed = L.download(prof, cat, keys, n, progress)
    else:
        failed = L.install(prof, cat, keys, progress, log=job.log)
    return {"action": action, "done": [cat[k]["name"] for k in keys if k not in failed],
            "failed": {cat[k]["name"]: why for k, why in failed.items()}}


def _done(r: dict):
    """What a finished job did, for the status line; and the xsdir for the suite to read
    after Write XSDIR."""
    a = r["action"]
    err = [html.Div(f"✕ {k}: {why}", className="err") for k, why in r.get("failed", {}).items()]
    if a == "update":
        lines = [html.Div(f"Updated from {', '.join(r['repos']) or 'no repository'}: "
                          f"{r['n']} libraries.")]
        if r["pending"]:
            lines.append(html.Div(f"{', '.join(r['pending'])}: new xsdir rules, below."))
        if r["due"]:
            lines.append(html.Div("New errata for installed libraries: "
                                  f"{', '.join(r['due'])} (tick them, Install)."))
        return html.Div(lines + err), None
    if a == "xsdir":
        names = [Path(p).name for p in r["files"]]
        read = next((p for n in PREFERRED for p in r["files"] if Path(p).name == n),
                    next((p for p in r["files"] if Path(p).name != L.ALL_XSDIR),
                         r["files"][0] if r["files"] else None))
        cut = "; ".join(f"{k}: {v} excluded" for k, v in r["removed"].items())
        lines = [html.Div(f"Wrote {', '.join(names)} from "
                          f"{' › '.join(r['order']) or 'no library'}"
                          + (f" ({cut})" if cut else "") + "."),
                 html.Div(f"The suite and runs here read {Path(read).name} now (runs: "
                          f"xsdir={Path(read).name}, DATAPATH = the data path).",
                          className="muted")]
        if r["no_xsdir"]:
            lines.append(html.Div(f"No xsdir of their own: {', '.join(r['no_xsdir'])}.",
                                  className="muted"))
        return html.Div(lines), read
    verb = {"download": "Downloaded", "install": "Installed", "uninstall": "Uninstalled"}[a]
    lines = [html.Div(f"{verb} {', '.join(r['done'])}.")] if r["done"] else []
    if a == "install" and r["done"]:
        lines.append(html.Div("Add them to the XSDIR order and write it to use them.",
                              className="muted"))
    if a == "uninstall" and r.get("stale"):
        lines.append(html.Div("They were in the xsdir: write it again.", className="muted"))
    return html.Div(lines + err), None
