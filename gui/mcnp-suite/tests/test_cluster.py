"""Cluster jobs (runs.cluster): job scripts from each scheduler preset, and a whole job —
copy up, submit, follow, copy back — through stand-ins for ssh / scp that work on this
machine, with no scheduler and with a stand-in sbatch; a failing job and a cancelled one."""
import os
import stat
import time

import pytest

from mcnp_suite import jobs
from mcnp_suite.runs import cluster

HERE = os.path.dirname(os.path.abspath(__file__))


def test_scripts_from_presets():
    cfg = {**cluster.defaults("slurm"), "ranks": 8, "nodes": 2, "threads": 4,
           "walltime": "90", "env": "module load openmpi\nconda activate suite"}
    s = cluster.script(cfg, "dx solve", "{mpi} python dx_job.py job.pkl", "~/runs/a b")
    assert "#SBATCH --job-name=dx_solve" in s and "#SBATCH --ntasks=8" in s
    assert "#SBATCH --time=01:30:00" in s and "--partition" not in s and "--account" not in s
    assert "( srun python dx_job.py job.pkl )" in s and "module load openmpi" in s
    assert "export OMP_NUM_THREADS=4 NUMBA_NUM_THREADS=4" in s
    assert "cd ~/'runs/a b'" in s and s.rstrip().endswith("echo $? > .done")
    p = cluster.script({**cluster.defaults("pbs"), "ranks": 8, "nodes": 2, "queue": "short"},
                       "m", "{mpi} python x.py", "/s")
    assert "#PBS -l nodes=2:ppn=4" in p and "#PBS -q short" in p and "mpirun -np 8 python" in p
    lsf = cluster.script({**cluster.defaults("lsf"), "walltime": "2:15:00"}, "m", "x", "/s")
    assert "#BSUB -W 02:15" in lsf
    assert "#$ -pe mpi 4" in cluster.script(cluster.defaults("sge"), "m", "x", "/s")
    none = cluster.script(cluster.defaults("none"), "m", "mcnp6 i=d.i", "/s")
    assert none.startswith("#!/bin/bash\n") and "mcnp6 i=d.i" in none
    with pytest.raises(ValueError, match="exit code"):
        cluster.script({**cfg, "script": "#!/bin/bash\n{command}\n"}, "m", "x", "/s")


@pytest.fixture
def fake(tmp_path, monkeypatch):
    for n in ("ssh", "scp"):
        os.symlink(os.path.join(HERE, "data", "fake_cluster.py"), tmp_path / n)
    os.chmod(os.path.join(HERE, "data", "fake_cluster.py"),
             os.stat(os.path.join(HERE, "data", "fake_cluster.py")).st_mode | stat.S_IEXEC)
    home = tmp_path / "home"
    home.mkdir()
    fbin = tmp_path / "fbin"
    fbin.mkdir()
    (fbin / "sbatch").write_text("#!/bin/bash\nnohup bash \"$1\" > job.out 2>&1 < /dev/null &\n"
                                 "echo \"Submitted batch job 4242\"\n")
    (fbin / "sbatch").chmod(0o755)
    (fbin / "scancel").write_text("#!/bin/bash\necho cancelled $1 > cancelled.txt\n")
    (fbin / "scancel").chmod(0o755)
    monkeypatch.setenv("MCNP_SUITE_SSH", str(tmp_path / "ssh"))
    monkeypatch.setenv("MCNP_SUITE_SCP", str(tmp_path / "scp"))
    monkeypatch.setenv("FAKE_HOME", str(home))
    monkeypatch.setenv("FAKE_PATH", str(fbin))
    return tmp_path


def _wait(jid, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        j = jobs.get(jid)
        if j.status != "running":
            return j
        time.sleep(0.1)
    raise AssertionError("job still running")


def _job(fake, preset, command, name="job1"):
    src = fake / "in.txt"
    src.write_text("hello\n")
    cfg = {**cluster.defaults(preset), "host": "hpc", "folder": "~/runs", "poll": 2}
    into = fake / "back"
    jid = jobs.start("t", cluster.run, cfg, name, {"in.txt": str(src)}, command,
                     ["*.out.txt", "result*"], str(into))
    return jid, into


@pytest.mark.parametrize("preset", ["none", "slurm"])
def test_a_whole_job(fake, preset):
    jid, into = _job(fake, preset, "echo working; tr a-z A-Z < in.txt > result.txt; "
                                   "echo log > x.out.txt")
    j = _wait(jid)
    assert j.status == "done", (j.error, j.lines)
    assert sorted(os.path.basename(p) for p in j.result["files"]) == ["result.txt", "x.out.txt"]
    assert (into / "result.txt").read_text() == "HELLO\n"
    assert "working" in j.lines
    assert (fake / "home" / "runs" / "job1" / "job.sh").exists()
    if preset == "slurm":
        assert j.result["jobid"] == "4242"


def test_failing_and_cancelled_jobs(fake):
    jid, _ = _job(fake, "none", "echo bad; exit 3", name="bad")
    j = _wait(jid)
    assert j.status == "error" and "code 3" in j.error
    jid, _ = _job(fake, "slurm", "sleep 30", name="slow")
    time.sleep(3)
    jobs.cancel(jid)
    j = _wait(jid)
    assert j.status == "cancelled", j.lines
    done = fake / "home" / "runs" / "slow" / "cancelled.txt"
    assert done.exists() and done.read_text() == "cancelled 4242\n", j.lines


def test_mesh_job_on_two_ranks(tmp_path):
    """The mesher as a cluster job: meshjob.py and the job's pickle (the suite's model of
    two parts with their materials) on two MPI ranks, no suite on the path; the mesh
    comes back whole, with the regions' materials."""
    import pickle
    import shutil
    import subprocess
    import sys
    from pathlib import Path

    import numpy as np
    pytest.importorskip("mpi4py")
    exe = shutil.which("mpiexec") or os.path.join(os.path.dirname(sys.executable), "mpiexec")
    if not os.path.exists(exe):
        pytest.skip("mpiexec not found")
    from tetforge import shapes

    from mcnp_suite.geometry import cad, mesh
    from mcnp_suite.runs import meshjob
    V1, F1 = shapes.box([0, 0, 0], [20, 6, 6])
    V2, F2 = shapes.cylinder([10, 3, 3], 2.0, 6.0, n=24)
    geo = cad.Geometry("cad", "two parts", [cad.Part("block", V1, F1, 720.0, mat=1, density=-2.7),
                                     cad.Part("rod", V2, F2, 75.0, mat=2, density=-7.9)])
    model, opt, regions = mesh.mesh_inputs(geo, [{}, {}], {"h_max": 1.2})
    opt["verbose"] = False
    with open(tmp_path / "mesh_job.pkl", "wb") as fh:
        pickle.dump(meshjob.job(model, opt), fh)
    shutil.copy(meshjob.__file__, tmp_path / "meshjob.py")
    tetforge = Path(__file__).resolve().parents[3] / "tetforge"
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env.update(PYTHONPATH=str(tetforge), NUMBA_NUM_THREADS="1")
    subprocess.run([exe, "-n", "2", sys.executable, "meshjob.py", "mesh_job.pkl"],
                   cwd=tmp_path, env=env, check=True, timeout=600, capture_output=True)
    with open(tmp_path / "mesh.pkl", "rb") as fh:
        m = pickle.load(fh)
    res = mesh.mesh_result(m, geo.source, regions)
    assert res.check == {"inverted": 0, "overshared": 0, "open_edges": 0, "unused_nodes": 0}
    assert m.region_material_ids == [1, 2] and m.region_densities == [2.7, 7.9]   # g/cm³
    vol = np.bincount(m.region - 1, weights=m.volumes())
    assert abs(vol.sum() - 720.0) < 1e-6
