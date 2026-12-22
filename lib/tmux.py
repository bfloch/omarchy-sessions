"""tmux sessions through tmux-resurrect, plus the nvim sessions inside them.

Saving runs tmux-resurrect's save script with its folder (@resurrect-dir,
set for the length of the run and then put back) pointed at the session's own
folder, so the plugin's saves never mix with tmux-resurrect's own. Before that, every nvim running in a pane writes its
session (:mksession) into the same folder over its RPC socket, and the saved
pane command becomes `nvim -S <that file>`: windows, splits, tabs and buffers
come back, not just an empty nvim.

Restoring recreates only the tmux sessions that don't exist yet; a session
that is already running is left as it is (it is the live one). Which pane
programs are started again is tmux-resurrect's choice: its default list
(vim, nvim, less, htop, ...) plus @resurrect-processes.
"""
import contextlib
import glob
import os
import shutil
import subprocess
import tempfile

import procs

CANDIDATES = [
    os.environ.get("OMARCHY_SESSIONS_RESURRECT") or "",
    os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"),
                 "tmux", "plugins", "tmux-resurrect"),
    os.path.expanduser("~/.config/tmux/plugins/tmux-resurrect"),
    os.path.expanduser("~/.tmux/plugins/tmux-resurrect"),
]
PLACEHOLDER = "omarchy-sessions-restoring"


def resurrect_dir():
    """A tmux-resurrect that knows RESURRECT_NO_CLIENT. Upstream's restore,
    run from outside tmux, moves whichever tmux client was used last (yours,
    in some other terminal) between sessions; the fork in contrib/ doesn't."""
    for c in CANDIDATES:
        helpers = os.path.join(c, "scripts", "helpers.sh") if c else ""
        try:
            with open(helpers, encoding="utf-8") as f:
                if "RESURRECT_NO_CLIENT" in f.read():
                    return c
        except OSError:
            continue
    return None


def _env():
    """tmux-resurrect finds the server through $TMUX (it creates sessions with
    `tmux -S <socket>`), which a run from the bar does not have: point it at
    the default server, the one plain `tmux` commands here talk to."""
    env = dict(os.environ, RESURRECT_NO_CLIENT="1")
    env.pop("TMUX_PANE", None)
    r = _tmux("display-message", "-p", "#{socket_path},#{pid},0")
    if r.returncode == 0 and r.stdout.strip():
        env["TMUX"] = r.stdout.strip()
    return env


def _tmux(*args, timeout=5):
    return subprocess.run(["tmux", *args], capture_output=True, text=True, timeout=timeout)


def server_running():
    return shutil.which("tmux") is not None and _tmux("list-sessions").returncode == 0


def session_names():
    r = _tmux("list-sessions", "-F", "#{session_name}")
    return r.stdout.splitlines() if r.returncode == 0 else []


def client_sessions():
    """tmux client pid -> session name, for every attached client."""
    r = _tmux("list-clients", "-F", "#{client_pid}\t#{session_name}")
    out = {}
    for line in r.stdout.splitlines() if r.returncode == 0 else []:
        pid, _, name = line.partition("\t")
        if pid.isdigit():
            out[int(pid)] = name
    return out


def panes():
    fmt = "#{session_name}\t#{window_index}\t#{pane_index}\t#{pane_pid}\t#{pane_current_command}"
    r = _tmux("list-panes", "-a", "-F", fmt)
    out = []
    for line in r.stdout.splitlines() if r.returncode == 0 else []:
        s, w, p, pid, cmd = line.split("\t", 4)
        out.append({"session": s, "window": w, "pane": p, "pid": int(pid), "command": cmd})
    return out


@contextlib.contextmanager
def resurrect_folder(folder):
    """Point tmux-resurrect at `folder` while the block runs."""
    old = _tmux("show-option", "-gqv", "@resurrect-dir").stdout.rstrip("\n")
    _tmux("set-option", "-g", "@resurrect-dir", folder)
    try:
        yield
    finally:
        if old:
            _tmux("set-option", "-g", "@resurrect-dir", old)
        else:
            _tmux("set-option", "-gu", "@resurrect-dir")


def _nvim_socket(pane_pid):
    """The RPC socket of the nvim running in a pane (nvim's TUI talks to an
    embedded server process; the socket is the server's)."""
    run = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    for pid in procs.descendants(pane_pid):
        if procs.comm(pid) == "nvim":
            for sock in glob.glob(os.path.join(run, f"nvim.{pid}.*")):
                return sock
    return None


def _mksession(sock, path, log):
    expr = f"execute('mksession! ' . fnameescape('{path}'))"
    try:
        r = subprocess.run(["nvim", "--server", sock, "--remote-expr", expr],
                           capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired) as exc:
        log(f"  nvim {sock}: {exc}")
        return False
    ok = os.path.exists(path)
    log(f"  nvim {os.path.basename(sock)} -> {'saved' if ok else 'failed ' + (r.stderr.strip()[:200])}")
    return ok


def _rewrite(path, keep_sessions, nvim_files):
    """Keep the lines of the wanted sessions; replace nvim pane commands."""
    out = []
    with open(path, encoding="utf-8", errors="surrogateescape") as f:
        for line in f:
            fields = line.rstrip("\n").split("\t")
            kind = fields[0]
            if kind in ("pane", "window") and keep_sessions is not None and fields[1] not in keep_sessions:
                continue
            if kind == "grouped_session" and keep_sessions is not None and fields[1] not in keep_sessions:
                continue
            if kind == "pane" and len(fields) >= 11:
                key = (fields[1], fields[2], fields[5])
                if key in nvim_files:
                    fields[10] = ":nvim -S " + nvim_files[key].replace(" ", "\\ ")
            out.append("\t".join(fields) + "\n")
    with open(path, "w", encoding="utf-8", errors="surrogateescape") as f:
        f.writelines(out)


def save(folder, keep_sessions, log, final=None, skip_sessions=()):
    """Save tmux (only `keep_sessions` when given, never `skip_sessions`)
    into folder, which will be moved to `final` (the nvim session paths in
    the save point there). Returns the saved session names."""
    if keep_sessions is None and skip_sessions:
        keep_sessions = set(session_names()) - set(skip_sessions)
    res = resurrect_dir()
    if not res:
        raise RuntimeError("tmux-resurrect not found")
    if not server_running():
        log("  tmux: no server running, nothing to save")
        return []
    if os.path.isdir(folder):
        shutil.rmtree(folder)
    os.makedirs(os.path.join(folder, "nvim"), mode=0o700)

    nvim_files = {}
    for p in panes():
        if keep_sessions is not None and p["session"] not in keep_sessions:
            continue
        sock = _nvim_socket(p["pid"])
        if not sock:
            continue
        name = f"{len(nvim_files)}.vim"
        if _mksession(sock, os.path.join(folder, "nvim", name), log):
            nvim_files[(p["session"], p["window"], p["pane"])] = os.path.join(final or folder, "nvim", name)

    with resurrect_folder(folder):
        r = subprocess.run(["bash", os.path.join(res, "scripts", "save.sh"), "quiet"],
                           capture_output=True, text=True, timeout=60, env=_env())
    last = os.path.join(folder, "last")
    if r.returncode != 0 or not os.path.exists(last):
        log(f"  tmux-resurrect save failed: {r.stderr.strip()[:300]}")
        raise RuntimeError("tmux-resurrect could not save")
    target = os.path.realpath(last)
    _rewrite(target, keep_sessions, nvim_files)
    # One plain file instead of resurrect's timestamped file plus symlink.
    os.remove(last)
    os.replace(target, last)
    for old in glob.glob(os.path.join(folder, "tmux_resurrect_*.txt")):
        os.remove(old)
    saved = sorted({l.split("\t")[1] for l in open(last, encoding="utf-8", errors="replace")
                    if l.startswith("pane\t")})
    log(f"  tmux: saved sessions {saved}, {len(nvim_files)} nvim session(s)")
    return saved


def restore(folder, log):
    """Recreate the saved tmux sessions that are not running.
    Returns (restored, already_running)."""
    res = resurrect_dir()
    last = os.path.join(folder, "last")
    if not res or not os.path.exists(last):
        log("  tmux: nothing to restore (no tmux-resurrect or no save)")
        return [], []
    started_server = False
    if not server_running():
        _tmux("new-session", "-d", "-s", PLACEHOLDER)
        started_server = True
    running = set(session_names())
    with open(last, encoding="utf-8", errors="surrogateescape") as f:
        lines = f.readlines()
    saved = sorted({l.split("\t")[1] for l in lines if l.startswith("pane\t")})
    todo = [s for s in saved if s not in running]
    already = [s for s in saved if s in running]
    if todo:
        with tempfile.TemporaryDirectory(prefix="omarchy-sessions-tmux.") as tmp:
            keep = [l for l in lines
                    if not l.startswith(("pane\t", "window\t", "grouped_session\t"))
                    or l.split("\t")[1] in todo]
            with open(os.path.join(tmp, "last"), "w", encoding="utf-8", errors="surrogateescape") as f:
                f.writelines(keep)
            archive = os.path.join(folder, "pane_contents.tar.gz")
            if os.path.exists(archive):
                shutil.copy2(archive, tmp)
            with resurrect_folder(tmp):
                r = subprocess.run(["bash", os.path.join(res, "scripts", "restore.sh")],
                                   capture_output=True, text=True, timeout=120, env=_env())
            log(f"  tmux-resurrect restore exit {r.returncode} {r.stderr.strip()[:300]}")
    if started_server and PLACEHOLDER in session_names():
        _tmux("kill-session", "-t", PLACEHOLDER)
    log(f"  tmux: restored {todo}, already running {already}")
    return todo, already
