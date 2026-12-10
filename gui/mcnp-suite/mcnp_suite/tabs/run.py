"""Run tab: the one place things run — MCNP, the mesher (Geometry tab's settings) and the
Deterministic Solve (its tab's settings) — on this computer or on a cluster.

MCNP: the executable and environment variables (also used when the plotter asks MCNP for
its source points); its cross sections are the xsdir the suite reads (Data tab), named on
the execution line with its folder as DATAPATH (``runner.data``). On a cluster (``runs.cluster``): the job's files copied to a
folder there over SSH, a job script from a template (presets for Slurm, PBS / Torque, LSF,
SGE, or none) submitted, its end watched for, its results copied back: MCNP's output files
next to the deck, the mesh into the plotter, the solve's results into its tab. The mesher
and the solver run under MPI there (``{mpi}``: tetforge's domain decomposition, ordinates'
directions), in the environment the job script's first lines set up.

The Geometry tab's *Mesh in the Run tab* and the Deterministic Solve's *Solve in the Run
tab* lead here; Run hands the request back to the tab that owns the work (``run-request``),
which starts it and receives its result; this tab shows its progress and stops it.
Settings outlive the page (settings.json).
"""
from __future__ import annotations

import os
import shlex
import time

from dash import Input, Output, State, callback, ctx, dcc, html, no_update
from dash.exceptions import PreventUpdate

from .. import jobs, settings
from ..runs import cluster, runner
from ..source import mcnp_sample
from ..ui import project_browser
from ..ui.widgets import HIDE, card_preview, num, row, section, segmented, table, text_input

TAB = "Run"
VIEW = f"view-{TAB}"                # (app.py: set while the tab is open)

FILE_COLUMNS = [{"name": "What", "id": "what"}, {"name": "File", "id": "file"},
                {"name": "Here", "id": "here"}]
ENV_COLUMNS = [{"name": "Variable", "id": "name", "editable": True},
               {"name": "Value", "id": "value", "editable": True}]
WHAT = [("MCNP", "mcnp"), ("Mesh", "mesh"), ("Deterministic Solve", "dx"),
        ("Depletion steps", "plan")]
# the cluster fields: id suffix -> settings key
CFIELDS = {"user": "user", "host": "host", "rfolder": "folder", "envline": "env",
           "python": "python", "ranks": "ranks", "nodes": "nodes", "threads": "threads",
           "wall": "walltime", "queue": "queue", "account": "account", "script": "script",
           "submit": "submit", "cancel": "cancel", "jobid": "jobid", "mpi": "mpi",
           "pollsec": "poll"}
SHOW = {}


def cluster_settings() -> dict:
    """The cluster settings kept (a Slurm preset to start with; an older "remote" setting
    gives the connection)."""
    c = settings.get("cluster")
    if not c:
        old = settings.get("remote") or {}
        c = {**cluster.defaults("slurm"), "user": old.get("user", ""),
             "host": old.get("host", ""), "folder": old.get("folder", "")}
    c.setdefault("python", "python")
    return c


def _area(id, value, rows, placeholder=""):
    return dcc.Textarea(id=id, value=value, placeholder=placeholder, spellCheck=False,
                        className="mono run-area", style={"height": f"{1.5 * rows + 0.8}em"})


def panel():
    """The Run tab."""
    c = cluster_settings()
    where = settings.get("run_where") or "local"
    where = "cluster" if where in ("remote", "cluster") else "local"
    env = settings.get("env") or {}
    cmd = settings.get("run_command") or runner.LOCAL_DEFAULT
    return html.Div([
        section(
            "Run",
            html.Div([
                row("What", segmented("run-what", "mcnp", WHAT)),
                row("Where", segmented("run-where", where, [("This computer", "local"),
                                                            ("A cluster (SSH)", "cluster")])),
            ], className="wwg-options"),
            html.Div([html.Div(id="run-what-info"),
                      html.Div([                       # (under the hint, not beside it)
                          html.Button("Back to the Geometry tab", id="run-to-geo",
                                      className="link", style=HIDE),
                          html.Button("Back to the Deterministic Solve tab", id="run-to-ds",
                                      className="link", style=HIDE),
                          html.Button("Back to the Bateman tab", id="run-to-bt",
                                      className="link", style=HIDE)], className="row")],
                     className="muted top-gap run-what"),
            html.Div([
                html.Div("MCNP's command", className="subhead"),
                row("Command", text_input("run-cmd", cmd, runner.LOCAL_DEFAULT)),
                html.Div("{mcnp} the executable ({mcnp} is mcnp6 on a cluster), {input} the "
                         "deck's file, {stem} its name without the extension, {files} the "
                         "execution-line names of the files below (wwinp=…, rssa=…, "
                         "xsdir=…); on a "
                         "cluster {mpi} is the MPI launcher (e.g. {mpi} mcnp6.mpi i={input}).",
                         className="hint"),
                html.Div("Files the run needs", className="subhead"),
                table("run-files", FILE_COLUMNS, fit=True, compact=True, page_action="none",
                      style_cell_conditional=[{"if": {"column_id": "what"}, "width": "30%"},
                                              {"if": {"column_id": "here"}, "width": "12%"}],
                      style_data_conditional=[{"if": {"filter_query": '{here} = "✕"',
                                                      "column_id": "here"},
                                               "color": "var(--error)"}]),
            ], id="run-mcnp-block"),
            html.Div([
                html.Div("Cluster", className="subhead"),
                html.Div([
                    row("Scheduler", dcc.Dropdown(
                        id="run-sched", value=c.get("scheduler", "slurm"), clearable=False,
                        searchable=False, style={"width": "220px"},
                        options=[{"label": p["label"], "value": k}
                                 for k, p in cluster.PRESETS.items()])),
                    row("User", text_input("run-user", c.get("user", ""), "your login there")),
                    row("Host", text_input("run-host", c.get("host", ""),
                                           "host name, or host:port")),
                    row("Folder there", text_input("run-rfolder", c.get("folder", ""),
                                                   "e.g. ~/runs (each job gets a folder in it)")),
                    row("Environment", _area("run-envline", c.get("env", ""), 2,
                                             "module load openmpi\nconda activate suite")),
                    row("Python there", text_input("run-python", c.get("python", "python"),
                                                   "python")),
                ], className="wwg-options"),
                html.Div([
                    html.Label(["MPI ranks", num("run-ranks", c.get("ranks", 4), "", "80px",
                                                 min=1, step=1)], className="field"),
                    html.Label(["Nodes", num("run-nodes", c.get("nodes", 1), "", "70px", min=1,
                                             step=1)], className="field"),
                    html.Label(["Threads per rank", num("run-threads", c.get("threads", 1), "",
                                                        "70px", min=1, step=1)],
                               className="field"),
                    html.Label(["Wall time", text_input("run-wall", c.get("walltime", ""),
                                                        "hh:mm:ss",
                                                        className="mono",
                                                        pattern=r"\s*(\d+-)?\d+(:\d\d){0,2}\s*",
                                                        style={"width": "100px"})],
                               className="field"),
                    html.Label(["Queue", text_input("run-queue", c.get("queue", ""), "default",
                                                    className="mono",
                                                    style={"width": "110px"})],
                               className="field"),
                    html.Label(["Account", text_input("run-account", c.get("account", ""), "",
                                                      className="mono",
                                                      style={"width": "110px"})],
                               className="field"),
                ], className="row wrap top-gap"),
                html.Details([
                    html.Summary("Job script and scheduler commands"),
                    html.Div("The job script is a template: {name} {ranks} {nodes} {per_node} "
                             "{threads} {walltime} {walltime_hm} {queue} {account} {env} "
                             "{folder} {command} {done}; a line whose placeholder is empty "
                             "is left out. It must end by writing the exit code to {done}: "
                             "that is how the suite sees the job end, whatever the "
                             "scheduler. Picking a scheduler above refills these.",
                             className="hint"),
                    _area("run-script", c.get("script", ""), 16),
                    html.Div([
                        row("Submit", text_input("run-submit", c.get("submit", ""))),
                        row("Job id", text_input("run-jobid", c.get("jobid", ""),
                                                 "regular expression on the submit output")),
                        row("Cancel", text_input("run-cancel", c.get("cancel", ""),
                                                 "{jobid} is the job's id")),
                        row("MPI launcher", text_input("run-mpi", c.get("mpi", ""),
                                                       "{mpi} in commands")),
                        row("Check every", num("run-pollsec", c.get("poll", 15), "s", "80px",
                                               min=2)),
                    ], className="wwg-options top-gap"),
                ], className="top-gap"),
                html.Div(id="run-cluster-msg", className="muted status-line"),
            ], id="run-cluster-block", style=HIDE),
            html.Div(id="run-preview"),
            html.Div([html.Button("Run", id="run-go", className="primary"),
                      html.Button("Stop", id="run-stop", disabled=True),
                      html.Span(id="run-status", className="muted")], className="row top-gap"),
            html.Div([
                html.Span(id="run-hist-text"),
                dcc.Input(id="run-hist-name", type="text", className="grow hist-msg",
                          placeholder="Name"),
                html.Button("New revision", id="run-hist-rev",
                            title="a fundamental change: a new revision under the "
                                  "checked-out one"),
                html.Button("Configuration", id="run-hist-cfg",
                            title="the same revision set up another way: beside it in the "
                                  "history; it needs a name"),
                html.Button("Cancel", id="run-hist-cancel"),
            ], id="run-hist", className="row hist-dirty warn", style=HIDE),
            html.Pre(id="run-log", className="log", style=HIDE),
            dcc.Store(id="run-job"), dcc.Store(id="run-request"), dcc.Store(id="run-active"),
            dcc.Store(id="run-again"),
            dcc.Interval(id="run-poll", interval=700, disabled=True),
        ),
        section(
            "MCNP",
            html.Div("Where MCNP is and what it needs, for runs here and for the plotter's "
                     "source points (MCNP draws its own: the deck run with only its source "
                     "sampled).", className="muted"),
            html.Div([
                row("Executable", text_input("run-mcnp", settings.get("mcnp") or "",
                                             "mcnp6 on the PATH, or $MCNP_SUITE_MCNP")),
            ], className="wwg-options"),
            html.Div(id="run-mcnp-status", className="muted status-line"),
            html.Div("Environment variables", className="subhead"),
            html.Div("Set for MCNP when it runs here (a $VAR in a value is expanded), and "
                     "exported before MCNP's command on a cluster.", className="hint"),
            table("run-env", ENV_COLUMNS, fit=True, compact=True, editable=True,
                  row_deletable=True, page_action="none",
                  style_cell_conditional=[{"if": {"column_id": "name"}, "width": "35%"}]),
            html.Div([html.Button("Add variable", id="run-env-add"),
                      html.Span(id="run-env-msg", className="muted")], className="row top-gap"),
            dcc.Store(id="run-env-init", data=[{"name": k, "value": v} for k, v in env.items()]),
        ),
    ], id=f"panel-{TAB}", className="panel")


# ============================================================================ the plan
def _deck_state(efile, text):
    """(deck path or None, why it can't run as is)."""
    path = (efile or {}).get("path")
    if not path:
        return None, "Save the deck to a file first (the run reads it from its folder)."
    if project_browser.text_hash(text or "") != (efile or {}).get("saved"):
        return path, "The editor has unsaved changes: save them first."
    return path, None


def _cfg(vals) -> dict:
    """The cluster settings from the fields' values ({suffix: value})."""
    c = cluster_settings()
    for k, key in CFIELDS.items():
        if k in vals and vals[k] is not None:
            c[key] = vals[k].strip() if isinstance(vals[k], str) and k not in (
                "script", "envline") else vals[k]
    return c


def job_name(efile, kind: str) -> str:
    """<deck stem>-<kind>-<date-time>: the job's folder on the cluster."""
    stem = os.path.splitext(os.path.basename((efile or {}).get("path") or "untitled"))[0]
    return f"{stem}-{kind}-{time.strftime('%Y%m%d-%H%M%S')}"


def mcnp_job(text, efile, ww_path, cmd, cfg):
    """(files, the command, problem) of MCNP on a cluster."""
    path, why = _deck_state(efile, text)
    files = runner.needed(text or "", path, ww_path)
    if why:
        return files, None, why
    missing = [f for f in files if not f.exists]
    if missing:
        return files, None, "Not found here: " + ", ".join(f.name or f.role for f in missing)
    env = settings.get("env") or {}
    exports = "".join(f"export {k}={runner.shlex.quote(v)} && " for k, v in env.items() if k)
    command = exports + runner.command(cmd or runner.LOCAL_DEFAULT, "mcnp6", files)
    return files, command, None


def _plan(what, where, text, efile, ww_path, exe_set, cmd, cfg, xs=None):
    """(files, what Run does as text, problem). ``xs``: the xsdir the suite reads (a run
    here names it, with its folder as DATAPATH)."""
    if what == "plan":
        if where == "cluster":
            return [], None, ("the depletion steps are planned here: many short S_N solves, "
                              "each depending on the last")
        return [], ("Runs here, in the background: progress below and in the Bateman tab "
                    "(Irradiate the deck)."), None
    if what != "mcnp":
        if where != "cluster":
            return [], ("Runs here, in the background: progress below and in the "
                        f"{'Geometry' if what == 'mesh' else 'Deterministic Solve'} tab."), None
        script_ = (cluster.script(cfg, "NAME", _COMMANDS[what].format(py=cfg.get("python")
                                                                       or "python"),
                                  cluster.folder_for(cfg, "NAME")))
        lines = cluster.plan(cfg, "NAME", {f: f for f in _FILES[what]}, "")
        return [], "\n".join(lines) + "\n\njob.sh:\n" + script_, None
    path, why = _deck_state(efile, text)
    files = runner.needed(text or "", path, ww_path)
    if why:
        return files, None, why
    if where == "cluster":
        files, command, why = mcnp_job(text, efile, ww_path, cmd, cfg)
        if why:
            return files, None, why
        script_ = cluster.script(cfg, "NAME", command, cluster.folder_for(cfg, "NAME"))
        lines = cluster.plan(cfg, "NAME", {f.name: f.path for f in files}, command)
        return files, "\n".join(lines) + "\n\njob.sh:\n" + script_, None
    datapath, xsdir_file = runner.data((xs or {}).get("path"), settings.get("env"))
    if xsdir_file:
        files.append(xsdir_file)
    exe, how = mcnp_sample.find_mcnp((exe_set or "").strip())
    missing = [f for f in files if not f.exists]
    if missing:
        return files, None, "Not found: " + ", ".join(f.name for f in missing)
    if not exe and "{mcnp}" in (cmd or runner.LOCAL_DEFAULT):
        return files, None, f"No MCNP executable ({how})."
    command = runner.command(cmd or runner.LOCAL_DEFAULT, exe or "", files,
                             os.path.dirname(path))
    env = f"export DATAPATH={shlex.quote(datapath)}\n" if datapath else ""
    return files, f"cd {os.path.dirname(path)}\n{env}{command}", None


# what a mesh / solve job runs on the cluster, and the files it is given
_COMMANDS = {"mesh": "{{mpi}} {py} meshjob.py mesh_job.pkl",
             "dx": "{{mpi}} {py} dxsolve.py dx_job.pkl"}
_FILES = {"mesh": ("meshjob.py", "mesh_job.pkl"), "dx": ("dxsolve.py", "dx_job.pkl")}


def cluster_command(what: str, cfg: dict) -> str:
    """The command a mesh / solve job runs ({mpi} left for the job script)."""
    return _COMMANDS[what].format(py=cfg.get("python") or "python")


# ============================================================================ callbacks
@callback(Output("run-mcnp-status", "children"),
          Input("run-mcnp", "value"), Input("xsdir-key", "data"))
def mcnp_settings(exe, xs):
    """Keep the MCNP executable; say whether it's found and where its cross sections are."""
    settings.put("mcnp", (exe or "").strip())
    path, how = mcnp_sample.find_mcnp((exe or "").strip())
    datapath, f = runner.data((xs or {}).get("path"), settings.get("env"))
    data = (f"Cross sections: {f.name} in {datapath} (the xsdir the suite reads, Data tab)."
            if f else "Cross sections: DATAPATH as the environment variables set it."
            if "DATAPATH" in (settings.get("env") or {}) else
            "Cross sections: no xsdir read (Data tab); MCNP goes by $DATAPATH.")
    if path:
        return [html.Div(f"MCNP: {path} ({how})."), html.Div(data)]
    return [html.Div(f"No MCNP executable ({how}): the plotter shows the suite's own source "
                     "sample, and runs here need the path to mcnp6."), html.Div(data)]


@callback(Output("run-env", "data"), Output("run-env-msg", "children"),
          Input("run-env-init", "data"), Input("run-env-add", "n_clicks"),
          Input("run-env", "data_timestamp"), State("run-env", "data"))
def env_table(init, _add, _ts, rows):
    """The environment variables: kept as they are edited."""
    trig = ctx.triggered_id
    if trig in (None, "run-env-init"):
        return init or [], ""
    rows = list(rows or [])
    if trig == "run-env-add":
        return rows + [{"name": "", "value": ""}], no_update
    try:
        env = runner.check_env(rows)
    except ValueError as e:
        return no_update, html.Span(f"✕ {e}", className="err")
    settings.put("env", env or None)
    n = len(env)
    return no_update, f"{n} variable{'s' if n != 1 else ''} set" if n else ""


@callback(Output("run-mcnp-block", "style"), Output("run-cluster-block", "style"),
          Output("run-what-info", "children"), Output("run-to-geo", "style"),
          Output("run-to-ds", "style"), Output("run-to-bt", "style"),
          Input("run-what", "value"), Input("run-where", "value"),
          State("geo-mesh-src", "value"), State("geo-cad-name", "children"),
          State("ds-mode", "value"), prevent_initial_call=True)
def what_where(what, where, msrc, cadname, dmode):
    """MCNP's command and files for MCNP; the cluster's settings for a cluster; what a mesh
    or a solve will do (set in their tabs)."""
    settings.put("run_where", where)
    info = ""
    if what == "mesh":
        src = (f"the CAD parts ({cadname})" if cadname else "the CAD parts") \
            if msrc == "cad" else "the deck's cells"
        info = (f"Meshes {src} with the Geometry tab's mesh settings (Unstructured mesh); "
                "the mesh opens in the plotter. ")
    elif what == "dx":
        info = (f"Solves the deck as the Deterministic Solve tab sets it "
                f"({(dmode or 'forward').upper().replace('_', '-')}: mesh, groups, tallies); "
                "the result opens in that tab. ")
    elif what == "plan":
        info = ("Plans when to rerun MCNP while the deck's materials deplete: S_N solves with "
                "the Deterministic Solve tab's mesh and groups, the source strength (or power) "
                "and history set in the Bateman tab (Irradiate the deck); the steps open there. ")
    return (SHOW if what == "mcnp" else HIDE), (SHOW if where == "cluster" else HIDE), info, \
        ({} if what == "mesh" else HIDE), ({} if what == "dx" else HIDE), \
        ({} if what == "plan" else HIDE)


@callback(Output("panel-tabs", "data", allow_duplicate=True),
          Input("run-to-geo", "n_clicks"), Input("run-to-ds", "n_clicks"),
          Input("run-to-bt", "n_clicks"), prevent_initial_call=True)
def back(a, b, c):
    """Back to the tab whose settings the run uses."""
    if not (a or b or c):
        raise PreventUpdate
    return {"run-to-geo": "Geometry", "run-to-ds": "Deterministic",
            "run-to-bt": "Bateman"}[ctx.triggered_id]


@callback(Output("run-script", "value"), Output("run-submit", "value"),
          Output("run-cancel", "value"), Output("run-jobid", "value"),
          Output("run-mpi", "value"), Input("run-sched", "value"), prevent_initial_call=True)
def preset(name):
    """A scheduler picked: its job script and commands."""
    p = cluster.PRESETS[name]
    return p["script"], p["submit"], p["cancel"], p["jobid"], p["mpi"]


@callback(Output("run-cluster-msg", "children"),
          Input("run-sched", "value"),
          *[Input(f"run-{k}", "value") for k in CFIELDS], prevent_initial_call=True)
def keep_cluster(sched, *vals):
    """Kept as they are typed."""
    c = _cfg(dict(zip(CFIELDS, vals)))
    c["scheduler"] = sched
    settings.put("cluster", c)
    return ""


@callback(Output("run-cmd", "value"), Input("run-cmd", "value"), prevent_initial_call=True)
def keep_cmd(cmd):
    settings.put("run_command", (cmd or "").strip())
    raise PreventUpdate


@callback(Output("run-files", "data"), Output("run-preview", "children"),
          Output("run-go", "disabled"), Output("run-go", "title"),
          State("editor", "value"), Input("editor-file", "data"),
          Input("ww-path", "value"), Input("run-mcnp", "value"),
          Input("run-what", "value"), Input("run-where", "value"),
          Input("run-cmd", "value"), Input("run-env", "data"),
          Input("run-cluster-msg", "children"), Input("run-sched", "value"),
          *[State(f"run-{k}", "value") for k in CFIELDS],
          State("panel-tabs", "data"), State("run-active", "data"), Input(VIEW, "data"),
          Input("xsdir-key", "data"), prevent_initial_call=True)
def plan_view(text, efile, ww_path, exe, what, where, cmd, _env, _kept, _sched, *rest):
    """The files a run needs and what Run will do (or why it can't)."""
    vals, (tab, active, _, xs) = rest[:len(CFIELDS)], rest[len(CFIELDS):]
    if tab != "Run":
        raise PreventUpdate
    cfg = _cfg(dict(zip(CFIELDS, vals)))
    try:
        files, text_, why = _plan(what, where, text, efile, ww_path, exe, cmd, cfg, xs)
    except ValueError as e:
        files, text_, why = [], None, str(e)
    rows = [{"what": runner.ROLE_LABELS.get(f.role, f.role),
             "file": f.path or "(not saved yet)", "here": "✓" if f.exists else "✕"}
            for f in files]
    j = jobs.get((active or {}).get("jid"))
    running = bool(j and j.status == "running")
    if text_ is None:
        return rows, html.Div(why, className="warn"), True, why
    if what != "mcnp" and where != "cluster":
        return rows, html.Div(text_, className="muted"), running, None
    return rows, card_preview(text_, title="What Run does"), running, None


@callback(Output("run-again", "data"), Output("run-hist", "style"),
          Output("run-hist-text", "children"), Output("run-hist-name", "placeholder"),
          Output("run-hist-rev", "className"), Output("run-hist-cfg", "className"),
          Output("run-hist-cfg", "children"),
          Input("run-go", "n_clicks"), State("run-what", "value"), State("editor", "value"),
          State("editor-file", "data"), prevent_initial_call=True)
def ask(_n, what, text, efile):
    """Run: an MCNP run of a deck whose history it isn't in yet asks first whether its
    changes are a new revision or a configuration of the checked-out revision (the last
    answer is the default); otherwise it goes ahead (run-again)."""
    from . import history
    saved = _deck_state(efile, text)[1] is None          # (else go says why it can't run)
    q = history.run_question((efile or {}).get("path"), text) \
        if what == "mcnp" and saved else None
    if q is None:
        return time.time(), HIDE, no_update, no_update, no_update, no_update, no_update
    head, rev, what_ = q
    last = settings.get("hist_choice") or "revision"
    name = os.path.basename((efile or {}).get("path"))
    return (no_update, {}, f"{name} has changes since {head} not committed: commit them as",
            f"Name (blank for a revision: “{what_[:60]}”)" if what_ else "Name",
            "primary" if last == "revision" else "", "primary" if last == "config" else "",
            f"Configuration of {rev}")


@callback(Output("run-again", "data", allow_duplicate=True),
          Output("run-hist", "style", allow_duplicate=True),
          Output("run-hist-text", "children", allow_duplicate=True),
          Output("run-hist-name", "value"),
          Input("run-hist-rev", "n_clicks"), Input("run-hist-cfg", "n_clicks"),
          Input("run-hist-cancel", "n_clicks"), State("run-hist-name", "value"),
          State("editor", "value"), State("editor-file", "data"), prevent_initial_call=True)
def answer(_r, _c, _x, name, text, efile):
    """The changes committed as chosen (remembered as the next default), then the run."""
    from . import history
    trig = ctx.triggered_id
    if trig == "run-hist-cancel":
        return no_update, HIDE, no_update, no_update
    config = trig == "run-hist-cfg"
    try:
        history.commit_for_run((efile or {}).get("path"), text, name, config)
    except ValueError as e:
        return no_update, no_update, html.Span(f"✕ {e}", className="err"), no_update
    settings.put("hist_choice", "config" if config else "revision")
    return time.time(), HIDE, no_update, ""


@callback(Output("run-job", "data"), Output("run-request", "data"),
          Output("run-poll", "disabled"), Output("run-status", "children"),
          Output("run-stop", "disabled"), Output("run-active", "data"),
          Input("run-again", "data"), Input("run-stop", "n_clicks"),
          State("run-what", "value"), State("run-where", "value"), State("editor", "value"),
          State("editor-file", "data"), State("ww-path", "value"),
          State("run-mcnp", "value"), State("xsdir-key", "data"), State("run-cmd", "value"),
          *[State(f"run-{k}", "value") for k in CFIELDS],
          State("run-active", "data"), prevent_initial_call=True)
def go(_go, _stop, what, where, text, efile, ww_path, exe, xs, cmd, *rest):
    """Run (or stop): MCNP here; a mesh or a solve is handed to its tab (run-request),
    which starts it; on a cluster each goes through runs.cluster."""
    vals, active = rest[:len(CFIELDS)], rest[len(CFIELDS)]
    if ctx.triggered_id == "run-stop":
        jobs.cancel((active or {}).get("jid"))
        return no_update, no_update, no_update, "Stopping…", True, no_update
    cfg = _cfg(dict(zip(CFIELDS, vals))) if where == "cluster" else None
    if what in ("mesh", "dx", "plan"):
        req = {"kind": what, "where": where, "cluster": cfg, "t": time.time(),
               "name": job_name(efile, what)}
        return (no_update, req, False, "Starting…", False,
                {"kind": what, "jid": None, "t": req["t"]})
    if where == "cluster":
        files, command, why = mcnp_job(text, efile, ww_path, cmd, cfg)
        if why:
            return no_update, no_update, True, html.Span(f"✕ {why}", className="err"), True, \
                no_update
        folder = os.path.dirname((efile or {}).get("path"))
        new = jobs.start("mcnp-run", run_mcnp_cluster, cfg, job_name(efile, "mcnp"),
                         {f.name: f.path for f in files}, command, folder,
                         (efile or {}).get("path"), text)
    else:
        try:
            files, text_, why = _plan("mcnp", "local", text, efile, ww_path, exe, cmd, None,
                                      xs)
        except ValueError as e:
            why = str(e)
        if why:
            return no_update, no_update, True, html.Span(f"✕ {why}", className="err"), True, \
                no_update
        lines = text_.split("\n")
        folder, command = lines[0][3:], lines[-1]
        datapath, _ = runner.data((xs or {}).get("path"), settings.get("env"))
        new = jobs.start("mcnp-run", run_mcnp_local, command, folder,
                         settings.get("env") or {}, datapath, (efile or {}).get("path"), text)
    return new, no_update, False, "Running…", False, {"kind": "mcnp", "jid": new}


def run_mcnp_local(job, command, folder, env, datapath, deck_path=None, text=None):
    """MCNP here; for a deck with a history, the run is of the record its text is (Run
    asked about changes not committed), and its outputs are filed under it
    (tabs.history)."""
    from . import history
    _h, rid = history.before_run(deck_path, text)
    if rid:
        job.log(f"history: this run is of {_h.label(rid)}")
    started = time.time()
    r = runner.run_local(job, command, folder, env, datapath)
    if rid:
        history.after_run(deck_path, rid, started, job)
    return r


def run_mcnp_cluster(job, cfg, name, files, command, folder, deck_path=None, text=None):
    """MCNP on the cluster: its new files come back next to the deck (and, for a deck with
    a history, are filed under the record it ran)."""
    from . import history
    _h, rid = history.before_run(deck_path, text)
    started = time.time()
    r = cluster.run(job, cfg, name, files, command, ["*"], folder)
    job.log(f"copied back: {', '.join(os.path.basename(p) for p in r['files']) or 'nothing'}")
    if rid:
        history.after_run(deck_path, rid, started, job)
    return {"where": "cluster", **r}


@callback(Output("run-active", "data", allow_duplicate=True),
          Input("geo-jobs", "data"), Input("ds-job", "data"), Input("bt-job", "data"),
          State("run-active", "data"), prevent_initial_call=True)
def follow(geo, ds, bt, active):
    """The mesh, solve or plan a Run started, once its tab has started it."""
    a = dict(active or {})
    if a.get("kind") == "mesh" and (geo or {}).get("mesh") and not a.get("jid"):
        a["jid"] = geo["mesh"]
    elif a.get("kind") == "dx" and ds and not a.get("jid"):
        a["jid"] = ds
    elif a.get("kind") == "plan" and bt and not a.get("jid"):
        a["jid"] = bt
    else:
        raise PreventUpdate
    return a


@callback(Output("run-log", "children"), Output("run-log", "style"),
          Output("run-status", "children", allow_duplicate=True),
          Output("run-poll", "disabled", allow_duplicate=True),
          Output("run-stop", "disabled", allow_duplicate=True),
          Input("run-poll", "n_intervals"), State("run-active", "data"),
          prevent_initial_call=True)
def poll(_n, active):
    """The run's log and status (MCNP's, or the mesh's / solve's its tab started)."""
    a = active or {}
    j = jobs.get(a.get("jid"))
    if j is None:
        if a.get("jid") is None and time.time() - float(a.get("t") or 0) < 30:
            return no_update, no_update, "Starting…", False, False
        return no_update, no_update, "", True, True
    log = "\n".join(j.lines[-60:])
    shown = {"display": "block"} if log else HIDE
    if j.status == "running":
        return log, shown, f"Running · {j.elapsed:.0f} s", False, False
    if j.status == "done":
        r = j.result if isinstance(j.result, dict) else {}
        where = "on the cluster" if r.get("where") == "cluster" or a.get("cluster") \
            else "here"
        to = {"mesh": " · the mesh is in the plotter", "dx": " · the result is in the "
              "Deterministic Solve tab", "plan": " · the steps are in the Bateman tab"}.get(
            a.get("kind"), "")
        return log, shown, f"✓ Done {where} in {j.elapsed:.1f} s{to}", True, True
    if j.status == "cancelled":
        return log, shown, "Stopped", True, True
    return log, shown, html.Span(f"✕ {j.error}", className="err"), True, True
