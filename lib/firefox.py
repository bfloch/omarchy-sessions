"""Firefox tabs: read them from the profile's session store, put them back.

Saving reads the session store of the profile the running Firefox uses
(sessionstore.jsonlz4 or sessionstore-backups/recovery.jsonlz4, whichever is
newer; Firefox rewrites it about every 15 seconds) and keeps the windows that
belong to the Hyprland windows being saved, with their full tab state: back
and forward history, pinned tabs, tab groups, containers and scroll position.

Restoring has two ways:

* Firefox is not running: the saved windows become the profile's session
  store, the old one is kept as a backup, and Firefox is told to restore it
  once (browser.sessionstore.resume_session_once). This is exact.
* Firefox is running: there is no way to hand it a session from outside, so
  each window is opened with its tabs' current addresses (no history, no
  pinning).
"""
import configparser
import contextlib
import glob
import json
import os
import shutil
import time

import mozlz4

ROOTS = [
    os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "mozilla", "firefox"),
    os.path.expanduser("~/.mozilla/firefox"),
]
TITLE_SUFFIXES = (" — Mozilla Firefox", " - Mozilla Firefox", "Mozilla Firefox")
KEEP_BACKUPS = 3


def is_firefox(cls):
    return (cls or "").lower() in ("firefox", "org.mozilla.firefox", "firefox-esr")


# ---------------------------------------------------------------- profiles

def _profile_dirs():
    out = []
    for root in ROOTS:
        ini = os.path.join(root, "profiles.ini")
        cp = configparser.ConfigParser(interpolation=None)
        with contextlib.suppress(OSError, configparser.Error):
            cp.read(ini)
        for sec in cp.sections():
            path = cp.get(sec, "Path", fallback=None)
            if not path:
                continue
            rel = cp.get(sec, "IsRelative", fallback="1") == "1"
            full = os.path.join(root, path) if rel else path
            if os.path.isdir(full) and full not in out:
                out.append(full)
    return out


def _lock_pid(profile):
    try:
        target = os.readlink(os.path.join(profile, "lock"))   # "host:+PID"
        return int(target.rsplit("+", 1)[1])
    except (OSError, ValueError, IndexError):
        return None


def running_profile(pids):
    """The profile locked by one of these Firefox pids, else None."""
    pids = set(pids)
    for p in _profile_dirs():
        if _lock_pid(p) in pids:
            return p
    return None


def default_profile():
    """The profile Firefox opens by default: installs.ini, then profiles.ini."""
    for root in ROOTS:
        cp = configparser.ConfigParser(interpolation=None)
        with contextlib.suppress(OSError, configparser.Error):
            cp.read(os.path.join(root, "installs.ini"))
        for sec in cp.sections():
            d = cp.get(sec, "Default", fallback=None)
            if d and os.path.isdir(os.path.join(root, d)):
                return os.path.join(root, d)
    for root in ROOTS:
        cp = configparser.ConfigParser(interpolation=None)
        with contextlib.suppress(OSError, configparser.Error):
            cp.read(os.path.join(root, "profiles.ini"))
        for sec in cp.sections():
            if cp.get(sec, "Default", fallback="0") == "1":
                path = cp.get(sec, "Path", fallback="")
                rel = cp.get(sec, "IsRelative", fallback="1") == "1"
                full = os.path.join(root, path) if rel else path
                if os.path.isdir(full):
                    return full
    dirs = _profile_dirs()
    return dirs[0] if dirs else None


def profile_in_use(profile):
    pid = _lock_pid(profile)
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


# ---------------------------------------------------------------- reading

def read_state(profile):
    files = [os.path.join(profile, "sessionstore-backups", "recovery.jsonlz4"),
             os.path.join(profile, "sessionstore.jsonlz4")]
    files = [f for f in files if os.path.exists(f)]
    if not files:
        raise FileNotFoundError(f"no session store in {profile}")
    newest = max(files, key=os.path.getmtime)
    with open(newest, "rb") as f:
        return json.loads(mozlz4.loads(f.read())), newest


def window_title(win):
    """Title Firefox shows for a session window: its selected tab's page."""
    tabs = win.get("tabs") or []
    if not tabs:
        return ""
    sel = min(max(int(win.get("selected", 1)), 1), len(tabs))
    tab = tabs[sel - 1]
    entries = tab.get("entries") or []
    if not entries:
        return ""
    idx = min(max(int(tab.get("index", len(entries))), 1), len(entries))
    return (entries[idx - 1].get("title") or entries[idx - 1].get("url") or "").strip()


def strip_title(title):
    t = (title or "").strip()
    for s in TITLE_SUFFIXES:
        if t.endswith(s):
            return t[: -len(s)].strip()
    return t


def match_windows(clients, windows):
    """Pair Hyprland Firefox windows with session windows by title.
    Returns {client address: session window index}."""
    out, free = {}, list(range(len(windows)))
    titles = [window_title(w) for w in windows]
    rest = []
    for c in clients:
        t = strip_title(c.get("title"))
        hit = next((i for i in free if titles[i] and titles[i] == t), None)
        if hit is None:
            hit = next((i for i in free if titles[i] and t and (titles[i].startswith(t) or t.startswith(titles[i]))), None)
        if hit is None:
            rest.append(c)
            continue
        out[c["address"]] = hit
        free.remove(hit)
    if len(rest) == len(free):   # titles changed, but nothing is missing: keep the order
        for c, i in zip(rest, free):
            out[c["address"]] = i
    return out


def read_matching(profile, clients, limit=20.0, log=print):
    """Read the session store until it knows every window in `clients`.
    Firefox writes it a few seconds after a change (and at most every
    browser.sessionstore.interval, 15 s), so a fresh tab can be missing."""
    import time as _time
    start = _time.time()
    while True:
        state, source = read_state(profile)
        titles = {window_title(w) for w in state.get("windows") or []}
        unknown = [strip_title(c.get("title")) for c in clients
                   if strip_title(c.get("title")) not in titles]
        if not unknown or _time.time() - start >= limit:
            if unknown:
                log(f"  firefox: the session store never showed {len(unknown)} window(s)")
            return state, source
        mtime = os.path.getmtime(source)
        while _time.time() - start < limit:
            _time.sleep(0.5)
            with contextlib.suppress(OSError):
                newest = max((f for f in (os.path.join(profile, "sessionstore-backups", "recovery.jsonlz4"),
                                          os.path.join(profile, "sessionstore.jsonlz4")) if os.path.exists(f)),
                             key=os.path.getmtime)
                if os.path.getmtime(newest) != mtime:
                    break


def current_urls(win):
    urls = []
    for tab in win.get("tabs") or []:
        entries = tab.get("entries") or []
        if not entries:
            continue
        idx = min(max(int(tab.get("index", len(entries))), 1), len(entries))
        url = entries[idx - 1].get("url") or ""
        if url and not url.startswith(("about:blank",)):
            urls.append(url)
    return urls or ["about:home"]


# ---------------------------------------------------------------- restoring

def _keep_backups(profile):
    for kind in ("sessionstore", "previous"):
        pattern = os.path.join(profile, f"{kind}.jsonlz4.omarchy-sessions-*.bak")
        for old in sorted(glob.glob(pattern), reverse=True)[KEEP_BACKUPS:]:
            with contextlib.suppress(OSError):
                os.remove(old)


def _set_pref(profile, name, value):
    line = f'user_pref("{name}", {json.dumps(value)});\n'
    path = os.path.join(profile, "prefs.js")
    try:
        with open(path, encoding="utf-8") as f:
            lines = [l for l in f if not l.startswith(f'user_pref("{name}",')]
    except FileNotFoundError:
        lines = []
    lines.append(line)
    tmp = path + ".omarchy-sessions.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.writelines(lines)
    os.replace(tmp, path)


def write_restore(profile, windows, log=print):
    """Make `windows` the session Firefox restores on its next start.
    Firefox must not be running on this profile."""
    now = int(time.time() * 1000)
    state = {
        "version": ["sessionrestore", 1],
        "windows": windows,
        "selectedWindow": 1,
        "_closedWindows": [],
        "session": {"lastUpdate": now, "startTime": now, "recentCrashes": 0},
        "global": {},
    }
    target = os.path.join(profile, "sessionstore.jsonlz4")
    # Firefox's last session (sessionstore.jsonlz4) and the one before it
    # (previous.jsonlz4, which this start of Firefox overwrites) are both kept.
    stamp = time.strftime('%Y%m%d-%H%M%S')
    for src in (target, os.path.join(profile, "sessionstore-backups", "previous.jsonlz4")):
        if os.path.exists(src):
            bak = os.path.join(profile, f"{os.path.basename(src).split('.')[0]}.jsonlz4"
                                        f".omarchy-sessions-{stamp}.bak")
            shutil.copy2(src, bak)
            log(f"  firefox: kept {os.path.basename(src)} as {os.path.basename(bak)}")
    _keep_backups(profile)
    tmp = target + ".omarchy-sessions.tmp"
    with open(tmp, "wb") as f:
        f.write(mozlz4.dumps(json.dumps(state, ensure_ascii=False).encode("utf-8")))
    os.replace(tmp, target)
    _set_pref(profile, "browser.sessionstore.resume_session_once", True)
