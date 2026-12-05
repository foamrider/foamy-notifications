"""The omarchy-sticky hint with real D-Bus traffic on a private session bus:
boolean true and integer 1 keep a normal card on screen while plain cards
expire around it, an update (replaces_id) adds or drops the hint, Do Not
Disturb still sends a sticky card to history, a restart restores sticky
cards on screen and in the overflow queue without a deadline, and an
explicit dismissal moves them to history with the hint kept. The real
service, D-Bus server and persistence helper run; the layer-shell windows
do not (motion and drawing have their own tests)."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import testhost
from testhost import hostenv

SOURCE = Path(__file__).resolve().parents[1]
testhost.session(__file__, 240)
base = Path(tempfile.mkdtemp(prefix="foamy-notifications-sticky-"))
app = base / "app"
app.mkdir()
for name in ("Commons", "Ui"):
    (app / name).symlink_to(hostenv.root() / "shell" / name, target_is_directory=True)
shutil.copytree(SOURCE, app / "plugin", ignore=shutil.ignore_patterns(".git", "__pycache__"))
full = (SOURCE / "Service.qml").read_text()
screens = "Quickshell.screens.map(function (s) {\n    return s.name\n  })"
assert screens in full, "Service.qml no longer lists its screens this way"
(app / "plugin/Service.qml").write_text(full[: full.index("  Variants {")].replace(screens, '["TEST-1"]') + "}\n")
(app / "shell.qml").write_text(
    """import Quickshell
import Quickshell.Io
import "plugin" as Plugin
ShellRoot {
 Plugin.Service { id: notifications }
 IpcHandler {
  target: "sticky-test"
  // Each shown card's display time left (0: it never expires) and its
  // restart deadline, by summary: ids start over with a restarted server.
  function clocks(): string {
   var out = {}
   notifications.displayGroups.forEach(function (group) {
    out[group.summary] = { left: notifications.lifetimes[group.key], deadline: notifications.shownDeadlines[group.key] || 0 }
   })
   return JSON.stringify(out)
  }
 }
}
"""
)
home = base / "home"
config = home / ".config/omarchy"
config.mkdir(parents=True)
# Plain normal cards expire after 1 s; sticky ones must outlive them.
settings = {"id": "foamy.notifications", "maxVisible": 3, "normalTimeoutSec": 1, "restoreMaxAgeSec": 3600}


def configure(**values):
    settings.update(values)
    (config / "shell.json").write_text(json.dumps({"plugins": [settings]}))


configure()
runtime = base / "runtime"
runtime.mkdir(mode=0o700)
cli = base / "bin"
cli.mkdir()
(cli / "hyprctl").write_text('#!/bin/sh\nprintf "[]\\n"\n')
(cli / "hyprctl").chmod(0o755)
env = dict(
    os.environ,
    HOME=str(home),
    XDG_CONFIG_HOME=str(home / ".config"),
    XDG_STATE_HOME=str(home / ".local/state"),
    XDG_RUNTIME_DIR=str(runtime),
    QT_QPA_PLATFORM="offscreen",
    QT_QUICK_BACKEND="software",
    QT_QPA_PLATFORMTHEME="basic",
    QT_STYLE_OVERRIDE="Fusion",
)
for key in ["DISPLAY", "WAYLAND_DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE"]:
    env.pop(key, None)
testhost.make(base, app, env, session_bus=os.environ["DBUS_SESSION_BUS_ADDRESS"])
env["PATH"] = str(cli) + ":" + env["PATH"]
state_dir = home / ".local/state/foamy-notifications"
log = (base / "runtime.log").open("w")


def start():
    return hostenv.ProcessGroup(["quickshell", "-p", str(app), "--no-color"], env=env, stdout=log, stderr=log)


def ipc(target, *args):
    result = subprocess.run(
        ["qs", "ipc", "-n", "-p", str(app), "call", target, *map(str, args)],
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    if result.returncode:
        raise RuntimeError(result.stderr)
    return result.stdout.strip()


def state():
    return json.loads(ipc("foamy.notifications", "state"))


def clocks():
    return json.loads(ipc("sticky-test", "clocks"))


# Cards are told apart by their summaries, each used once: notification ids
# start over when the shell restarts.
def files(folder):
    rows = [json.loads(path.read_text()) for path in (state_dir / folder).glob("*.json")]
    return {row["summary"]: row for row in rows}


def shown():
    return sorted(clocks())


def queue():
    """The waiting cards, from their files once the queue and the disk agree."""
    waiting = sorted(summary for summary, row in files("popups").items() if row.get("queued") is True)
    return waiting if len(waiting) == len(state()["queue"]) else None


def settled():
    return not state()["busy"]


def wait(check, label, seconds=8):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if check():
                return
        except (ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError):
            pass
        time.sleep(0.05)
    raise AssertionError(
        label
        + "\nstate: "
        + ipc("foamy.notifications", "state")
        + "\nclocks: "
        + ipc("sticky-test", "clocks")
        + "\n"
        + (base / "runtime.log").read_text()[-4000:]
    )


def send(summary, extra=(), replaces=None):
    replace = ("-r", replaces) if replaces else ()
    sent = subprocess.run(
        ["notify-send", "-p", "-a", "Foamy sticky test", "-u", "normal", *replace, *extra, summary, "Sample body"],
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert sent.returncode == 0 and sent.stdout.strip(), "notify-send failed: " + sent.stderr
    return sent.stdout.strip()


def expired(summary):
    """A plain card's lifetime ran out: it left the screen for history."""
    return summary not in shown() and summary in files("history") and settled()


STICKY = ("-h", "boolean:omarchy-sticky:true")


process = start()
try:
    wait(lambda: ipc("notifications", "ping") == "ok", "service startup", 30)

    # Boolean true and integer 1 wait; a plain card and a string "true" expire.
    send("Agent ready", STICKY)
    number = send("Tests passed", ("-h", "int:omarchy-sticky:1"))
    send("Build finished")
    wait(lambda: expired("Build finished"), "the plain card expires")
    wait(lambda: shown() == ["Agent ready", "Tests passed"], "boolean true and integer 1 stay on screen")
    send("Text hint", ("-h", "string:omarchy-sticky:true"))
    wait(lambda: expired("Text hint"), "a string hint is not sticky")
    assert shown() == ["Agent ready", "Tests passed"], shown()
    assert all(card == {"left": 0, "deadline": 0} for card in clocks().values()), clocks()
    saved = files("popups")
    assert saved["Agent ready"]["sticky"] is True and saved["Tests passed"]["sticky"] is True, saved
    assert not any("deadline" in row for row in saved.values()), saved
    print("PASS sticky boolean and integer hints wait while plain and string-hinted cards expire")

    # An update that drops the hint starts the card's clock; one that adds it stops it.
    send("Tests passed again", replaces=number)
    wait(
        lambda: files("popups").get("Tests passed again", {}).get("deadline", 0) > 0,
        "dropping sticky persists the new expiry for restart",
    )
    wait(lambda: expired("Tests passed again"), "an update without the hint expires")
    assert files("history")["Tests passed again"]["sticky"] is False
    timed = send("Deploy started")
    wait(lambda: "Deploy started" in shown(), "a plain card shows")
    send("Deploy needs you", STICKY, replaces=timed)
    wait(
        lambda: files("popups")["Deploy needs you"]["sticky"] is True and settled(),
        "the update that adds the hint is saved",
    )
    send("Control card")
    wait(lambda: expired("Control card"), "a later plain card expires")
    assert shown() == ["Agent ready", "Deploy needs you"], "the card made sticky by its update expired: " + repr(
        shown()
    )
    assert clocks()["Deploy needs you"] == {"left": 0, "deadline": 0}, clocks()
    print("PASS an update adds or drops the hint, on screen and on disk")

    # Do Not Disturb silences a sticky card like any other: history, no card.
    ipc("notifications", "setDnd", "on")
    wait(lambda: state()["doNotDisturb"], "DND on")
    send("Agent ready while busy", STICKY)
    wait(lambda: "Agent ready while busy" in files("history") and settled(), "a silenced sticky card goes to history")
    assert files("history")["Agent ready while busy"]["sticky"] is True
    assert "Agent ready while busy" not in shown() and "Agent ready while busy" not in files("popups"), state()
    ipc("notifications", "setDnd", "off")
    wait(lambda: not state()["doNotDisturb"], "DND off")
    print("PASS Do Not Disturb sends a sticky card to history")

    # Two shown and one queued sticky card survive a restart, with no deadline.
    configure(maxVisible=2)
    wait(lambda: state()["settings"]["maxVisible"] == 2, "limit of 2 loads")
    send("Review requested", STICKY)
    wait(lambda: queue() == ["Review requested"] and settled(), "the third sticky card waits")
    process.stop()
    process = start()
    wait(lambda: ipc("notifications", "ping") == "ok", "service restart", 30)
    wait(
        lambda: shown() == ["Agent ready", "Deploy needs you"] and queue() == ["Review requested"] and settled(),
        "shown and queued sticky cards restored",
    )
    assert all(card == {"left": 0, "deadline": 0} for card in clocks().values()), clocks()
    assert not any("deadline" in row for row in files("popups").values()), files("popups")
    # Slots free: the queued sticky card shows and gets no clock either, and a
    # plain card has room beside the three.
    configure(maxVisible=4)
    wait(lambda: len(shown()) == 3 and settled(), "the queued sticky card shows")
    send("After restart")
    wait(lambda: expired("After restart"), "a plain card expires after the restart")
    assert shown() == ["Agent ready", "Deploy needs you", "Review requested"], "a restored card expired: " + repr(
        shown()
    )
    assert all(card == {"left": 0, "deadline": 0} for card in clocks().values()), clocks()
    assert not any("deadline" in row for row in files("popups").values()), files("popups")
    print("PASS shown and queued sticky cards survive a restart and never get a deadline")

    # Only an explicit dismissal ends them; history keeps the hint.
    ipc("notifications", "dismissOne")
    wait(lambda: len(shown()) == 2 and settled(), "dismissOne removes one sticky card")
    ipc("notifications", "dismissAll")
    wait(lambda: state()["popups"] == 0 and settled(), "dismissAll removes the rest")
    history = files("history")
    assert all(
        history[summary]["sticky"] is True for summary in ("Agent ready", "Deploy needs you", "Review requested")
    ), history
    assert not files("popups"), files("popups")
    print("PASS explicit dismissal moves sticky cards to history with the hint kept")
finally:
    process.stop()
    log.close()
    print("Runtime log:", base / "runtime.log")
    hostenv.check(env, (base / "runtime.log").read_text(), testhost.calls(base))
testhost.passed(base)
