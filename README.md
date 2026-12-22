# Omarchy Sessions

> **This is a fork** of [csnasci/omarchy-sessions](https://github.com/csnasci/omarchy-sessions) by csnasci (MIT), kept as plugin `stateoff.sessions` so it never collides with the original. It adds save options for an exact copy of the desktop: all workspaces, launch arguments, apps without a launcher, Firefox tabs and tmux sessions with nvim. See [What the fork adds](#what-the-fork-adds). Everything else below is the original's documentation, updated where the fork changes it.

Get back to work, to your games or to your daily routine in one click.

Set up a workspace the way you like it (your editor here, the browser there, the chat in the corner) and save it as a session called *Work*, *Games* or *Study*. Later, one click on that session in the Omarchy bar reopens the same apps, **at the same size and in the same position, every time**. You don't have to open each app and drag windows around again.

![Sessions panel](preview.png)

- **Save Session** stores the apps open on the current workspace, with their size, position, tiling arrangement and floating windows.
- Each saved session is a card with its name and the icons of its apps. **Click a card** to restore it. The **✕** in the corner deletes it after a second click.
- A session opens on the current workspace if it is empty. Otherwise it opens on the first empty one, so it never mixes with what you already have open.
- While a session restores, a thin ring around the bar icon fills up as the apps appear. It ends in your theme's green when everything was placed, yellow when something was missing, and red when the restore failed.

## Install

```sh
git clone https://github.com/bfloch/omarchy-sessions.git
omarchy-sessions/install.sh            # --no-bar: copy only; --keep-original: leave csnasci's plugin on
```

The installer copies the plugin to `~/.config/omarchy/plugins/stateoff.sessions`, restarts the Omarchy shell when it changed (a running shell keeps the QML it has loaded), puts it on the bar where the original was (or at the right end), and disables the original `io.github.csnasci.sessions`. Both read and write the same saved sessions.

For tmux sessions, install the [tmux-resurrect fork](https://github.com/bfloch/tmux-resurrect) to `~/.local/share/tmux/plugins/tmux-resurrect` (or set `OMARCHY_SESSIONS_RESURRECT`) and load it in `tmux.conf`:

```tmux
set -g @resurrect-capture-pane-contents 'on'
run-shell ~/.local/share/tmux/plugins/tmux-resurrect/resurrect.tmux
```

## What the fork adds

**Save Session** turns into the name field with five options below it. They are off by default, and the panel remembers the last choice.

| Option | What a restore brings back |
|---|---|
| **All workspaces** | Every workspace, each window on the workspace number it was saved on. |
| **Launch arguments** | Apps started with the command line they were running with, in their folder, instead of their `.desktop` entry. A terminal opens in its shell's folder. |
| **Apps without a launcher** | Apps that have no `.desktop` entry, from their command line. Without it they are placed but not relaunched, as in the original. |
| **Firefox tabs** | Firefox's windows with all their tabs: back and forward history, pinned tabs, tab groups, containers. |
| **tmux sessions** | The tmux sessions shown in the saved terminals (all of them with *All workspaces*), with windows, panes, layout, folders, pane contents and the programs in them. nvim comes back with its windows, splits, tabs and buffers. The terminals reattach. |

**Workspaces that are not empty.** A session of all workspaces goes back onto the same numbers. When some of them have windows, the panel asks:

- **Close them** asks those windows to close (they can still ask to save) and restores in their place.
- **Use free ones** moves the busy workspaces of the session to the first free numbers.
- **Cancel** does nothing.

A session of one workspace behaves as before: the current workspace if it is empty, else the first empty one.

**How each part works**

- *Command lines* are read from `/proc/<pid>/cmdline` and the working directory from `/proc/<pid>/cwd` only when one of the two launch options was chosen for that save. Entries saved that way carry `"launch": "cmd"`; every other entry keeps the original's `.desktop`-only launching. See the security note under [How it works](#how-it-works).
- *Firefox*: the save reads the session store of the profile the running Firefox locked (`sessionstore-backups/recovery.jsonlz4`). Firefox writes it a few seconds after a change, so a save waits up to 20 seconds until it shows every saved window. On restore:
  - **Firefox is not running:** the saved windows become the profile's `sessionstore.jsonlz4`, with `browser.sessionstore.resume_session_once` set, and Firefox starts. This is an exact restore. Firefox's previous session (`sessionstore.jsonlz4` and `sessionstore-backups/previous.jsonlz4`) is kept next to it as `*.omarchy-sessions-<time>.bak`; the last three of each are kept.
  - **Firefox is running:** Firefox can't take a session from outside, so each window is opened with its tabs' current addresses. That means no history and no pinning.
  - Firefox keeps running after its last window closes, so quit it (Ctrl+Q) for an exact restore.
- *tmux*: the save runs tmux-resurrect into the session's own folder (`<name>.d/tmux`, via `@resurrect-dir` for the length of the run). Before that, each nvim in a pane writes its session (`:mksession`) over its RPC socket, and the pane's saved command becomes `nvim -S <that file>`.
  - A restore recreates only the tmux sessions that aren't running; one that is running is the live one and stays as it is. Terminals then attach with `tmux new-session -A -s <name>`.
  - The programs restarted in panes are tmux-resurrect's choice: its default list plus `@resurrect-processes`.
  - The fork of tmux-resurrect is needed because upstream's restore, run from outside tmux, switches whichever tmux client was used last (yours, in another terminal) between sessions. The fork leaves clients alone when `RESURRECT_NO_CLIENT` is set.
- `OMARCHY_SESSIONS_IGNORE_WORKSPACES=1,2` keeps workspaces out of saves and restores (a session never lands there). It is meant for trying the plugin out next to your work.

From a script, the options are flags: `bin/omarchy-sessions save Work --all-workspaces --launch-args --no-desktop-apps --firefox-tabs --tmux`. A restore of busy workspaces prints `conflict 3,5` and exits 3 unless it gets `--on-conflict close|shift|cancel`.

## Requirements

- Omarchy with **Hyprland 0.55 or newer using the Lua config** (`hyprland.lua`). Tested on Omarchy 4.5 with Hyprland 0.56.2.
- `python3`, `uwsm` (`uwsm-app`) and `gtk3` (`gtk-launch`). All of them ship with Omarchy.

## How it works

Saving records each window of the workspace: its class, position, size, whether it floats, and the `.desktop` entry that launches it (matched by `StartupWMClass`, then by file name).

Restoring takes three steps:

1. **Launch.** Every app opens through its `.desktop` entry with `uwsm-app -- gtk-launch <id>`, the same way Omarchy's launcher opens it. This covers web apps, Flatpaks and Electron apps without special cases.
2. **Wait.** The plugin waits for the real windows. Splash screens come and go, and some apps rename their window after it opens. Windows that land on another workspace are brought over.
3. **Arrange.** [hypr-layout](https://github.com/leftydevkit/hypr-layout) rebuilds the tiling tree, split ratios and floating geometry.

Apps are only ever started through an installed `.desktop` entry. An app with no `.desktop` entry is saved with its place in the layout but is not relaunched: the command line of its process is under the app's control, so the plugin never records or replays it. The fork records and replays it only for a save where you chose **Launch arguments** or **Apps without a launcher**: replaying a process's own argv runs whatever it says, outside any confinement the app had, so it is your explicit opt-in per session.

Windows on other workspaces are never moved or closed. During the launch the plugin turns Hyprland's `misc:focus_on_activate` off, so an app cannot pull you to another workspace, and turns it back on afterwards.

Sessions live in `~/.local/share/omarchy-sessions/<name>.json`, readable only by you. Saves and deletes take a lock on that folder, so a save from the panel and one from the command line cannot mix. Logs of the last 30 runs live in `~/.local/state/omarchy-sessions/logs/`. Saving reads only the current workspace, and the logs hold app classes, never window titles. Since 1.0.4 the plugin deletes its own older logs that could hold titles from other workspaces. Versions up to 1.0.3 also let the bundled hypr-layout keep its run log in `~/.local/state/hypr-layout/`; the plugin leaves that folder alone, so delete it yourself if you don't use hypr-layout on its own.

## Keyboard and scripts

The panel's actions are also available over IPC, for keybindings or autostart:

```sh
omarchy-shell omarchy-sessions toggle            # open / close the panel
omarchy-shell omarchy-sessions saveDialog        # open it at the name field, to save
omarchy-shell omarchy-sessions save Work         # save as "Work", with the panel's last options
omarchy-shell omarchy-sessions restore Work      # restore it
omarchy-shell omarchy-sessions remove Work       # delete it
omarchy-shell omarchy-sessions list
```

The same commands work without the shell through `bin/omarchy-sessions list | save | restore | delete <name>`.

## Limitations

- **Single-window apps.** Some apps keep a single window, such as GNOME Disks, and Spotify or Discord in some setups. If one is already open on another workspace, it does not open a second window. The session then restores without it and the notification says where it is. Hyprland marks that workspace as urgent, which shows as red in the workspace widget.
- **Omarchy's agent terminal** (`omarchy-agent`, Super + Shift + Ctrl + A) has no `.desktop` entry yet, so it is not relaunched. See below for a workaround.
- **Terminals** come back as fresh terminals unless **tmux sessions** (everything inside comes back) or **Launch arguments** (the shell's folder) was chosen. A program running in a plain terminal, outside tmux, is not restarted.
- **App state** is the app's own business. A restore reopens apps; it does not reopen documents or tabs unless the app does that by itself, apart from Firefox tabs and nvim in tmux.
- **Chromium and Electron apps** share one process between their windows, so with **Launch arguments** each window is started with the same command line.

### Restoring an app that has no `.desktop` entry

You can write the entry yourself. The plugin still only runs what an installed `.desktop` entry says, and this one is yours.

Omarchy's agent terminal is the common case: it opens with the app-id `org.omarchy.agent`, and Omarchy does not ship an entry for it yet ([omacom/omarchy#13777](https://github.com/omacom/omarchy/pull/13777) adds one). Until then, save this as `~/.local/share/applications/org.omarchy.agent.desktop`:

```ini
[Desktop Entry]
Type=Application
Name=Agent
Comment=Omarchy coding agent
Exec=omarchy-agent
TryExec=omarchy-agent
Icon=utilities-terminal
Terminal=false
StartupWMClass=org.omarchy.agent
NoDisplay=true
```

Then save the session again. `StartupWMClass` must match the window's class (`hyprctl clients` shows it), and `NoDisplay=true` keeps the entry out of the app launcher. The same recipe works for any app that runs under its own class. Once Omarchy ships its own entry, delete yours, since a file in `~/.local/share/applications` takes precedence over the system one.

## Remove

```sh
omarchy plugin remove stateoff.sessions
rm -rf ~/.local/share/omarchy-sessions ~/.local/state/omarchy-sessions   # saved sessions and logs, if you want them gone
```

## Credits

The layout engine is a vendored copy of [hypr-layout](https://github.com/leftydevkit/hypr-layout) by leftydevkit (MIT, commit `f51756f`), with local changes listed in [`vendor/hypr-layout.patch`](vendor/hypr-layout.patch):

1. Floating windows are no longer counted as tiles, so arrangement is not skipped ([leftydevkit/hypr-layout#1](https://github.com/leftydevkit/hypr-layout/issues/1)).
2. `splitratio` is applied as an exact value. On Hyprland 0.56 a bare value is a delta (same issue).
3. `HYPR_LAYOUT_POOL_WORKSPACE` limits window reuse, and saving, to one workspace.
4. `HYPR_LAYOUT_NO_NOTIFY`, `HYPR_LAYOUT_NO_LAUNCH` and `HYPR_LAYOUT_NO_RUN_LOG` turn off its notifications, its app launching and its own run log; the plugin handles those itself.
5. A save also records each window's `pid` and `address`, so the plugin can look at its process (terminal, tmux client, Firefox profile). The plugin drops both before it writes the session.

Its license is in [`vendor/LICENSE.hypr-layout`](vendor/LICENSE.hypr-layout).

## License

MIT. The original is © csnasci; see [`LICENSE`](LICENSE). The fork's changes are under the same license.
