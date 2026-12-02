"""Jobs on a cluster, for any scheduler: a job folder is copied to the cluster over SSH, its
job script submitted, its end watched for, and its results copied back.

The job script is a template the Run tab shows and the user may edit; presets fill it for
Slurm, PBS / Torque, LSF, SGE, or no scheduler (the script run in the background). The
template's placeholders:

    {name} {nodes} {ranks} {per_node} {threads} {walltime} {walltime_hm} {queue}
    {account} {env} {folder} {command} {done}

A line holding a placeholder whose value is empty is left out (a #SBATCH --partition line
without a queue, say). ``{command}`` is the job's own (MCNP's, the mesher's, the solver's);
in it ``{mpi}`` is the preset's MPI launcher (``srun``, ``mpirun -np {ranks}`` …). The
script's last line writes the command's exit code to ``{done}``: that file appearing is
how the end is noticed, whatever the scheduler (the command runs in a subshell, so even an
``exit`` in it gets there; a job the scheduler kills never writes it: Stop cancels it).

    PRESETS                          name -> {label, script, submit, cancel, jobid, mpi}
    defaults(name)                   a preset as cluster settings
    script(cfg, name, command, folder) -> text
    run(job, cfg, name, files, command, fetch, into) -> {"exit", "files", "jobid", "folder"}
"""
from __future__ import annotations

import fnmatch
import math
import os
import re
import tempfile
import time
from typing import Dict, List, Sequence

from . import runner

DONE = ".done"
OUT = "job.out"

_TAIL = """{env}
export OMP_NUM_THREADS={threads} NUMBA_NUM_THREADS={threads}
cd {folder}
{command}
echo $? > {done}
"""

PRESETS: Dict[str, dict] = {
    "slurm": dict(
        label="Slurm",
        script="#!/bin/bash\n#SBATCH --job-name={name}\n#SBATCH --nodes={nodes}\n"
               "#SBATCH --ntasks={ranks}\n#SBATCH --cpus-per-task={threads}\n"
               "#SBATCH --time={walltime}\n#SBATCH --partition={queue}\n"
               "#SBATCH --account={account}\n#SBATCH --output=" + OUT + "\n" + _TAIL,
        submit="sbatch job.sh", jobid=r"Submitted batch job (\d+)", cancel="scancel {jobid}",
        mpi="srun"),
    "pbs": dict(
        label="PBS / Torque",
        script="#!/bin/bash\n#PBS -N {name}\n#PBS -l nodes={nodes}:ppn={per_node}\n"
               "#PBS -l walltime={walltime}\n#PBS -q {queue}\n#PBS -A {account}\n"
               "#PBS -j oe\n#PBS -o " + OUT + "\n" + _TAIL,
        submit="qsub job.sh", jobid=r"^\s*(\S+)", cancel="qdel {jobid}",
        mpi="mpirun -np {ranks}"),
    "lsf": dict(
        label="LSF",
        script="#!/bin/bash\n#BSUB -J {name}\n#BSUB -n {ranks}\n#BSUB -W {walltime_hm}\n"
               "#BSUB -q {queue}\n#BSUB -P {account}\n#BSUB -o " + OUT + "\n" + _TAIL,
        submit="bsub < job.sh", jobid=r"Job <(\d+)>", cancel="bkill {jobid}",
        mpi="mpirun -np {ranks}"),
    "sge": dict(
        label="SGE",
        script="#!/bin/bash\n#$ -N {name}\n#$ -pe mpi {ranks}\n#$ -l h_rt={walltime}\n"
               "#$ -q {queue}\n#$ -A {account}\n#$ -cwd\n#$ -j y\n#$ -o " + OUT + "\n" + _TAIL,
        submit="qsub job.sh", jobid=r"Your job (\d+)", cancel="qdel {jobid}",
        mpi="mpirun -np {ranks}"),
    "none": dict(
        label="No scheduler",
        script="#!/bin/bash\n" + _TAIL,
        submit="nohup bash job.sh > " + OUT + " 2>&1 < /dev/null & echo $!",
        jobid=r"(\d+)", cancel="kill {jobid}", mpi="mpirun -np {ranks}"),
}
FIELDS = ("script", "submit", "cancel", "jobid", "mpi")
RESOURCES = dict(ranks=4, nodes=1, threads=1, walltime="01:00:00", queue="", account="",
                 env="", poll=15)


def defaults(name: str = "slurm") -> dict:
    """Cluster settings from preset ``name`` (connection fields blank)."""
    p = PRESETS[name]
    return {"scheduler": name, **{k: p[k] for k in FIELDS}, **RESOURCES,
            "user": "", "host": "", "folder": ""}


# ============================================================================ the script
def _walltime(text: str) -> tuple:
    """(hh:mm:ss, hh:mm) of a wall time given as h:mm:ss, h:mm or minutes."""
    t = (text or "").strip()
    if not t:
        return "", ""
    parts = [int(float(x)) for x in t.split(":")]
    if len(parts) == 1:
        h, m, s = divmod(parts[0], 60) + (0,)
    elif len(parts) == 2:
        h, m, s = parts[0], parts[1], 0
    else:
        h, m, s = parts[-3:]
    return f"{h:02d}:{m:02d}:{s:02d}", f"{h:02d}:{m:02d}"


def values(cfg: dict, name: str, command: str, folder: str) -> Dict[str, str]:
    """What each placeholder stands for."""
    ranks = max(1, int(cfg.get("ranks") or 1))
    nodes = max(1, int(cfg.get("nodes") or 1))
    wt, wthm = _walltime(str(cfg.get("walltime") or ""))
    v = {"name": re.sub(r"[^A-Za-z0-9_.-]", "_", name)[:60] or "job", "ranks": str(ranks),
         "nodes": str(nodes), "per_node": str(math.ceil(ranks / nodes)),
         "threads": str(max(1, int(cfg.get("threads") or 1))), "walltime": wt,
         "walltime_hm": wthm, "queue": str(cfg.get("queue") or "").strip(),
         "account": str(cfg.get("account") or "").strip(),
         "env": str(cfg.get("env") or "").strip(), "folder": _q(folder), "done": DONE}
    mpi = _fill(str(cfg.get("mpi") or ""), v)
    # in a subshell, so an ``exit`` in it still lets the script write {done}
    v["command"] = "( " + command.replace("{mpi}", mpi).strip() + " )"
    return v


def _fill(text: str, v: Dict[str, str]) -> str:
    return re.sub(r"\{(\w+)\}", lambda m: v.get(m.group(1), m.group(0)), text)


def script(cfg: dict, name: str, command: str, folder: str) -> str:
    """The job script: the template with the placeholders filled in; a line whose
    placeholder is empty is left out."""
    v = values(cfg, name, command, folder)
    out = []
    for line in (cfg.get("script") or PRESETS["none"]["script"]).split("\n"):
        keys = re.findall(r"\{(\w+)\}", line)
        if any(k in v and not v[k] for k in keys):
            continue
        out.append(_fill(line, v))
    text = "\n".join(out).rstrip("\n") + "\n"
    if DONE not in text:
        raise ValueError("the job script must write the exit code to {done} "
                         "(its last line: echo $? > {done})")
    if v["command"] not in text:
        raise ValueError("the job script has no {command}")
    return text


def _q(path: str) -> str:
    """A remote path quoted for its shell, a leading ~ left to it."""
    return runner._remote_path(path)


# ============================================================================ running
def _ssh(cfg) -> tuple:
    target, port = runner._host(cfg)
    ssh, scp = runner.tools()
    return target, [ssh, *(["-p", port] if port else []), target], \
        [scp, *(["-P", port] if port else [])]


def _call(job, argv, quiet=False) -> str:
    """Run one command, its output returned (and logged unless ``quiet``)."""
    import subprocess
    if not quiet:
        job.log("$ " + runner.show(argv))
    p = subprocess.run(argv, capture_output=True, text=True, errors="replace")
    out = (p.stdout or "") + (p.stderr or "")
    if p.returncode:
        raise RuntimeError(f"{os.path.basename(argv[0])} ended with code {p.returncode}: "
                           f"{out.strip()[-400:]}")
    return out


def folder_for(cfg: dict, name: str) -> str:
    """The job's own folder on the cluster: <folder>/<name>."""
    base = (cfg.get("folder") or "").strip().rstrip("/")
    if not base:
        raise ValueError("give the folder on the cluster the jobs go in")
    return f"{base}/{name}"


def plan(cfg: dict, name: str, files: Dict[str, str], command: str) -> List[str]:
    """What ``run`` will do, as lines to show before it runs."""
    target, ssh, scp = _ssh(cfg)
    folder = folder_for(cfg, name)
    return [runner.show(ssh + [f"mkdir -p {_q(folder)}"]),
            runner.show(scp + sorted(files.values()) + ["job.sh", f"{target}:{_q(folder)}/"]),
            runner.show(ssh + [f"cd {_q(folder)} && {cfg.get('submit')}"]),
            f"… every {cfg.get('poll') or 15} s: is {DONE} there? (the job's output: {OUT})",
            "… then the results copied back"]


def run(job, cfg: dict, name: str, files: Dict[str, str], command: str,
        fetch: Sequence[str], into: str) -> dict:
    """Copy ``files`` ({name there: path here}) and the job script to the job's folder on
    the cluster, submit it, follow its output until it ends, and copy back the files
    matching ``fetch`` (patterns) into ``into``. A cancelled job is cancelled on the
    cluster too."""
    from ..jobs import Cancelled
    target, ssh, scp = _ssh(cfg)
    folder = folder_for(cfg, name)
    text = script(cfg, name, command, folder)
    stage = tempfile.mkdtemp(prefix="mcnp-suite-job-")
    paths = []
    for there, here in files.items():
        p = os.path.join(stage, there)
        if os.path.abspath(here) != p:
            import shutil
            shutil.copyfile(here, p)
        paths.append(p)
    with open(os.path.join(stage, "job.sh"), "w") as fh:
        fh.write(text)
    paths.append(os.path.join(stage, "job.sh"))
    _call(job, ssh + [f"mkdir -p {_q(folder)} && rm -f {_q(folder)}/{DONE}"])
    _call(job, scp + paths + [f"{target}:{_q(folder)}/"])
    out = _call(job, ssh + [f"cd {_q(folder)} && {cfg.get('submit')}"])
    m = re.search(cfg.get("jobid") or r"(\S+)", out, re.M)
    jobid = m.group(1) if m else ""
    job.log(f"submitted{' as ' + jobid if jobid else ''}; waiting for it to end")
    seen = 0
    poll = max(2.0, float(cfg.get("poll") or 15))
    code = None
    while True:
        t_end = time.time() + poll
        while time.time() < t_end:
            if job._cancel.is_set():
                if jobid and cfg.get("cancel"):           # (job.log raises once cancelled)
                    argv = ssh + [f"cd {_q(folder)} && " + cfg["cancel"].replace("{jobid}", jobid)]
                    job.lines.append("$ " + runner.show(argv))
                    try:
                        _call(job, argv, quiet=True)
                    except RuntimeError as e:
                        job.lines.append(f"cancelling on the cluster: {e}")
                raise Cancelled()
            time.sleep(0.25)
        rep = _call(job, ssh + [f"cd {_q(folder)} && (test -f {DONE} && echo __DONE__ "
                                f"$(cat {DONE}) || true) && (wc -l < {OUT} 2>/dev/null; "
                                f"tail -n +{seen + 1} {OUT} 2>/dev/null | head -n 200) "
                                f"|| true"], quiet=True)
        lines = rep.split("\n")
        done = next((ln for ln in lines if ln.startswith("__DONE__")), None)
        rest = [ln for ln in lines if not ln.startswith("__DONE__")]
        if rest and rest[0].strip().isdigit():
            total = int(rest[0].strip())
            new = [ln for ln in rest[1:] if ln != ""][: max(0, total - seen)]
            for ln in new:
                job.lines.append(ln)
            del job.lines[:-runner.KEEP_LINES]
            seen = max(seen, min(total, seen + len(new)))
        if done is not None:
            parts = done.split()
            code = int(parts[1]) if len(parts) > 1 and parts[1].lstrip("-").isdigit() else -1
            break
    listing = _call(job, ssh + [f"cd {_q(folder)} && ls -1"], quiet=True).split()
    want = [f for f in listing if any(fnmatch.fnmatch(f, p) for p in fetch)
            and f not in files and f != "job.sh"]
    got = []
    if want:
        os.makedirs(into, exist_ok=True)
        _call(job, scp + [f"{target}:{_q(folder)}/{f}" for f in want] + [into + os.sep])
        got = [os.path.join(into, f) for f in want]
    if code:
        raise RuntimeError(f"the job ended with code {code} (its output: {OUT} in "
                           f"{folder})")
    return {"exit": code, "files": got, "jobid": jobid, "folder": folder}
