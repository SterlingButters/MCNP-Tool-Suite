#!/usr/bin/env python3
"""A stand-in for ssh and scp (named by the link it's run as) that works on this machine:
``ssh [opts] host command`` runs the command with bash here; ``scp [opts] src… dst`` copies,
``host:`` prefixes dropped and remote paths unquoted as the remote shell would. $FAKE_HOME
stands in for the remote ~, $FAKE_PATH is put first on the remote PATH (a fake sbatch …)."""
import os
import shlex
import shutil
import subprocess
import sys

home = os.environ.get("FAKE_HOME", os.path.expanduser("~"))


def remote(path):
    host, _, p = path.partition(":") if ":" in path and not path.startswith("/") else ("", "", path)
    if not _:
        return path
    p = " ".join(shlex.split(p.replace("~/", home + "/", 1) if p.startswith("~/") else p))
    return p


name = os.path.basename(sys.argv[0])
args = sys.argv[1:]
while args and args[0] in ("-p", "-P"):
    args = args[2:]
if name == "ssh":
    host, cmd = args[0], " ".join(args[1:])
    env = dict(os.environ, HOME=home, PATH=os.environ.get("FAKE_PATH", "") + os.pathsep
               + os.environ["PATH"])
    sys.exit(subprocess.run(["bash", "-c", cmd.replace("~/", home + "/")], env=env).returncode)
else:
    *srcs, dst = args
    dst = remote(dst)
    for s in srcs:
        s = remote(s)
        if dst.endswith("/") or os.path.isdir(dst):
            os.makedirs(dst, exist_ok=True)
            shutil.copy(s, os.path.join(dst, os.path.basename(s)))
        else:
            shutil.copy(s, dst)
