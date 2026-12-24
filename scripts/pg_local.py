"""Private PostgreSQL cluster for the lab and offline tests (Linux / WSL)."""

import os
import pwd
import shlex
import shutil
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path


def bindir():
    """Ubuntu keeps server binaries outside PATH, alongside pg_config's bindir."""
    candidates = [Path(sys.executable).parent]
    if ctl := shutil.which("pg_ctl"):
        candidates.append(Path(ctl).parent)
    if config := shutil.which("pg_config"):
        candidates.append(Path(subprocess.check_output([config, "--bindir"], text=True).strip()))
    candidates.extend(sorted(Path("/usr/lib/postgresql").glob("*/bin"), reverse=True))
    for directory in candidates:
        if all((directory / tool).is_file() for tool in ("pg_ctl", "initdb")):
            return directory
    raise RuntimeError("Install PostgreSQL server tools (initdb and pg_ctl), see docs/crawler.md")


@contextmanager
def local_postgres(directory):
    """Run PostgreSQL over a private Unix socket, keeping data across invocations."""
    directory = Path(directory).resolve()
    tools = bindir()
    if not (directory / "PG_VERSION").exists():
        subprocess.run([tools / "initdb", "-D", directory, "--encoding=UTF8", "--locale=C",
                        "--auth-local=peer", "--auth-host=reject", "--no-instructions"],
                       check=True, stdout=subprocess.DEVNULL)
    ctl = [tools / "pg_ctl", "-D", directory, "-s", "-w"]
    # A previous interrupted run may have left this cluster running.
    running = subprocess.run([*ctl, "status"], stdout=subprocess.DEVNULL).returncode == 0
    if not running:
        options = f"-c listen_addresses= -k {shlex.quote(str(directory))} -p 5432"
        subprocess.run([*ctl, "-l", directory / "postgres.log", "-o", options, "start"],
                       check=True)
    try:
        yield dict(host=str(directory), port=5432, dbname="postgres",
                   user=pwd.getpwuid(os.getuid()).pw_name)
    finally:
        if not running:
            subprocess.run([*ctl, "-m", "fast", "stop"], check=True)
