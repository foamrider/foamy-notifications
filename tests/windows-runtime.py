"""The shipped popup windows, one per output, on a private session bus.

The other runtime tests replace the windows with an Item. Here the whole
Service.qml runs with its Variants of windows on two offscreen outputs; only
the layer-shell PanelWindow becomes a FloatingWindow (offscreen Qt has no
layer shell) and its layer-shell settings go. A real window maps when its
stack gets the first card and signals screenChanged then; that once made the
stack's `groups` binding run inside its own write ("Binding loop detected for
property groups"). Destroying a card once logged "TypeError: Cannot read
property 'width' of null" from each snooze button. This test sends real
notifications, dismisses two and lets the third expire, then verifies that a
structured click command and an action button run from one click with their
arguments preserved exactly."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import testhost
from testhost import hostenv

SOURCE = Path(__file__).resolve().parents[1]
testhost.session(__file__, 180)
base = Path(tempfile.mkdtemp(prefix="foamy-notifications-windows-"))
app = base / "app"
app.mkdir()
for name in ("Commons", "Ui"):
    (app / name).symlink_to(hostenv.root() / "shell" / name, target_is_directory=True)
shutil.copytree(SOURCE, app / "plugin", ignore=shutil.ignore_patterns(".git", "__pycache__"))
service = (SOURCE / "Service.qml").read_text()
assert service.count("PanelWindow {") == 2, "Service.qml no longer has its two layer-shell windows"
service = service.replace("PanelWindow {", "FloatingWindow {")
service = re.sub(r"\n\s*(WlrLayershell\.\w+|exclusionMode):[^\n]*", "", service)
# The popup window fills its output; the sharing prompt (not shown here)
# loses its place at the top right.
for anchors, size in (
    (
        "      anchors {\n        top: true\n        bottom: true\n        left: true\n        right: true\n      }",
        "      implicitWidth: 1920\n      implicitHeight: 1080",
    ),
    (
        "      anchors {\n        top: true\n        right: true\n      }\n      margins {\n"
        "        top: service.barClearanceFor(service.sharingPromptScreen) + Style.space(8)\n        right: Style.space(8)\n      }\n",
        "",
    ),
):
    assert anchors in service, "Service.qml no longer places its windows this way"
    service = service.replace(anchors, size)
(app / "plugin/Service.qml").write_text(service)
(app / "shell.qml").write_text("""import QtQuick
import QtTest
import Quickshell
import Quickshell.Io
import "plugin" as Plugin
ShellRoot {
 TestCase { id: input; name: "WindowsInput"; when: false }
 QtObject {
  id: fakeBar
  property bool barHidden: false
  property int barSize: 26
  property var sizes: ({"TEST-1": 26, "TEST-2": 48})
  function barSizeFor(name) { return sizes[name] || barSize }
 }
 QtObject {
  id: fakeShell
  property var barConfig: ({"position": "top"})
  property var bar: fakeBar
 }
 Plugin.Service { id: notifications; shell: fakeShell }
 IpcHandler {
  target: "windows-test"
  // Each popup window: its output, whether it shows, and its stack's cards.
  function windows(): string {
   var variants = notifications.resources.find(function (item) {
    return item.instances !== undefined && item.instances.length && item.instances[0].selected !== undefined
   })
   return JSON.stringify(variants.instances.map(function (window) {
    var stack = window.contentItem.children.find(function (item) { return item.groups !== undefined && item.waiting !== undefined })
    return { name: window.screen ? window.screen.name : "", visible: window.visible, topMargin: stack.anchors.topMargin, groups: stack.groups.map(function (group) { return group.key }), cards: stack.count, waiting: stack.waiting }
   }).sort(function (a, b) { return a.name < b.name ? -1 : 1 }))
  }
  function find(item, name) {
   if (item.objectName === name) return item
   for (var i = 0; i < item.children.length; i++) {
    var hit = find(item.children[i], name)
    if (hit) return hit
   }
   return null
  }
  function outputWindow(name) {
   var variants = notifications.resources.find(function (item) {
    return item.instances !== undefined && item.instances.length && item.instances[0].selected !== undefined
   })
   return variants.instances.find(function (window) { return window.screen && window.screen.name === name })
  }
  function titled(item, summary) {
   if (item.objectName === "notificationTitle" && item.text === summary) return item
   for (var i = 0; i < item.children.length; i++) {
    var hit = titled(item.children[i], summary)
    if (hit) return hit
   }
   return null
  }
  function rect(item) {
   var at = item.mapToItem(null, 0, 0)
   return { x: at.x, y: at.y, width: item.width, height: item.height }
  }
  function buttonFill(screen: string, summary: string, name: string, pointAt: bool): string {
   var card = titled(outputWindow(screen).contentItem, summary)
   while (card && card.cardClicked === undefined) card = card.parent
   var button = find(card, name)
   if (pointAt) input.mouseMove(button, button.width / 2, button.height / 2)
   return String(button.background.color)
  }
  function cardAction(screen: string, summary: string, label: string): string {
   var title = titled(outputWindow(screen).contentItem, summary), card = title, button = null
   while (card && card.cardClicked === undefined) card = card.parent
   var visit = function (item) {
    if (button) return
    if (item.objectName === "notificationAction" && item.entry && item.entry.text === label) button = item
    for (var i = 0; i < item.children.length; i++) visit(item.children[i])
   }
   if (card) visit(card)
   return JSON.stringify(button ? rect(button) : null)
  }
  function clickOn(screen: string, x: string, y: string): string {
   input.mouseClick(outputWindow(screen).contentItem, Number(x), Number(y))
   return "ok"
  }
 }
}
""")
home = base / "home"
home.mkdir()
runtime = base / "runtime"
runtime.mkdir(mode=0o700)
config = home / ".config/omarchy"
config.mkdir(parents=True)
# The cards stay (120 s, the longest) until the window checks are done.
settings = {"id": "foamy.notifications", "maxVisible": 2, "normalTimeoutSec": 120}


def configure(**values):
    settings.update(values)
    (config / "shell.json").write_text(json.dumps({"plugins": [settings]}))


configure()
outputs = [("TEST-1", 0), ("TEST-2", 1920)]
screens = base / "screens.json"
screens.write_text(
    json.dumps(
        {
            "screens": [
                {
                    "name": name,
                    "x": x,
                    "y": 0,
                    "width": 1920,
                    "height": 1080,
                    "logicalDpi": 96,
                    "logicalBaseDpi": 96,
                    "dpr": 1,
                }
                for name, x in outputs
            ]
        }
    )
)
env = dict(
    os.environ,
    HOME=str(home),
    XDG_CONFIG_HOME=str(home / ".config"),
    XDG_STATE_HOME=str(home / ".local/state"),
    XDG_RUNTIME_DIR=str(runtime),
    QT_QPA_PLATFORM=f"offscreen:configfile={screens}",
    QT_QUICK_BACKEND="software",
    QT_QPA_PLATFORMTHEME="basic",
    QT_STYLE_OVERRIDE="Fusion",
)
testhost.make(base, app, env, session_bus=os.environ["DBUS_SESSION_BUS_ADDRESS"])
log_path = base / "runtime.log"
log = log_path.open("w")
process = hostenv.ProcessGroup(["quickshell", "-p", str(app), "--no-color"], env=env, stdout=log, stderr=log)


def ipc(target, *args):
    result = subprocess.run(
        ["qs", "ipc", "-n", "-p", str(app), "call", target, *args], env=env, capture_output=True, text=True, timeout=10
    )
    if result.returncode:
        raise RuntimeError(result.stderr)
    return result.stdout.strip()


def windows():
    return json.loads(ipc("windows-test", "windows"))


def wait_for(predicate, message, timeout=10):
    """The first true value `predicate` returns."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            result = predicate()
            if result:
                return result
        except (ValueError, RuntimeError, subprocess.TimeoutExpired):
            pass
        time.sleep(0.1)
    raise AssertionError(message + "\n" + log_path.read_text())


def state():
    return json.loads(ipc("foamy.notifications", "state"))


def shows(groups, queue):
    """One state() snapshot, when it shows `groups` cards and `queue` wait."""
    snapshot = state()
    return snapshot if (len(snapshot["groups"]), len(snapshot["queue"])) == (groups, queue) else None


def send_command(summary, argv=None, actions=None):
    hints = []
    if argv is not None:
        hints.append("'omarchy-exec-argv': <" + json.dumps(json.dumps(argv)) + ">")
    if actions is not None:
        hints.append("'omarchy-actions': <" + json.dumps(json.dumps(actions)) + ">")
    subprocess.run(
        [
            "gdbus",
            "call",
            "--session",
            "--dest",
            "org.freedesktop.Notifications",
            "--object-path",
            "/org/freedesktop/Notifications",
            "--method",
            "org.freedesktop.Notifications.Notify",
            "Foamy Test",
            "0",
            "",
            summary,
            "Sample body",
            "[]",
            "{" + ", ".join(hints) + "}",
            "0",
        ],
        env=env,
        check=True,
        timeout=10,
        stdout=subprocess.DEVNULL,
    )


def send(summary):
    sent = subprocess.run(
        ["notify-send", "-p", "-a", "Foamy Test", summary, "Sample body"],
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert sent.returncode == 0 and sent.stdout.strip(), "notify-send failed: " + sent.stderr
    return sent.stdout.strip()


try:
    wait_for(lambda: [w["name"] for w in windows()] == ["TEST-1", "TEST-2"], "a popup window for each output", 30)
    assert all(not w["visible"] and w["cards"] == 0 for w in windows()), windows()
    # Each send shows its card (maxVisible 2), then the third waits.
    for summary, groups, queue in (("First", 1, 0), ("Second", 2, 0), ("Third", 2, 1)):
        send(summary)
        snapshot = wait_for(
            lambda groups=groups, queue=queue: shows(groups, queue), f"{summary}: {groups} cards show and {queue} waits"
        )
    # The first output (the default monitor "focused" with no compositor)
    # shows the service's cards, in its order, and the count of the one that
    # waits; the other shows nothing.
    shown = [group["key"] for group in snapshot["groups"]]
    wait_for(
        lambda: (
            [{k: v for k, v in w.items() if k != "topMargin"} for w in windows()]
            == [
                {"name": "TEST-1", "visible": True, "groups": shown, "cards": 2, "waiting": 1},
                {"name": "TEST-2", "visible": False, "groups": [], "cards": 0, "waiting": 1},
            ]
        ),
        "TEST-1 shows " + repr(shown) + " with one waiting, TEST-2 nothing",
    )
    # Asymmetric bar heights (26 px on TEST-1, 48 px on TEST-2): each output's
    # popup stack clears its own bar, not focusedMonitor's.
    w1, w2 = windows()
    assert w2["topMargin"] - w1["topMargin"] == 22, (
        f"expected TEST-2 topMargin 22 px thicker than TEST-1, got {w1['topMargin']} vs {w2['topMargin']}"
    )
    # The two on screen are dismissed; the waiting one then shows and expires
    # (normalTimeoutSec 1 by now): every card is destroyed and the window
    # unmaps.
    configure(normalTimeoutSec=1)
    wait_for(lambda: state()["settings"]["normalTimeoutSec"] == 1, "normalTimeoutSec 1")
    for summary in ("First", "Second"):
        assert ipc("notifications", "dismiss", summary) == "ok", summary + " was not on screen"
    wait_for(
        lambda: (
            [{k: v for k, v in w.items() if k != "topMargin"} for w in windows()]
            == [
                {"name": "TEST-1", "visible": False, "groups": [], "cards": 0, "waiting": 0},
                {"name": "TEST-2", "visible": False, "groups": [], "cards": 0, "waiting": 0},
            ]
        ),
        "every card went and the windows unmapped",
        timeout=20,
    )

    marker = base / "command-ran.txt"
    script = base / "command.py"
    script.write_text(
        "from pathlib import Path\nimport sys\n"
        "with Path(sys.argv[1]).open('a') as stream:\n    stream.write(sys.argv[2] + '\\n')\n"
    )

    def runs():
        return marker.read_text().splitlines() if marker.exists() else []

    def centre(rect):
        return rect["x"] + rect["width"] / 2, rect["y"] + rect["height"] / 2

    configure(normalTimeoutSec=120, maxVisible=2)
    wait_for(lambda: state()["settings"]["normalTimeoutSec"] == 120, "normalTimeoutSec 120")
    action_value = "action; && stays one argument"
    send_command(
        "One-click action",
        actions=[{"label": "Open", "argv": [sys.executable, str(script), str(marker), action_value]}],
    )
    wait_for(lambda: shows(1, 0), "the action card shows")
    for name in ("dismissButton", "notificationSnooze", "notificationAction"):
        idle = ipc("windows-test", "buttonFill", "TEST-1", "One-click action", name, "false")
        hovered = ipc("windows-test", "buttonFill", "TEST-1", "One-click action", name, "true")
        assert idle != hovered, f"{name} has no visible hover fill ({idle})"
    button = json.loads(ipc("windows-test", "cardAction", "TEST-1", "One-click action", "Open"))
    assert button, "the action card has no Open button"
    x, y = centre(button)
    ipc("windows-test", "clickOn", "TEST-1", str(x), str(y))
    wait_for(lambda: runs() == [action_value], "the first action click runs its argv once")
    wait_for(lambda: shows(0, 0), "the handled action card goes")

    click_value = "click; && stays one argument"
    send_command("One-click body", [sys.executable, str(script), str(marker), click_value])
    wait_for(lambda: shows(1, 0), "the click-command card shows")
    assert ipc("notifications", "invokeLast") == "ok"
    wait_for(lambda: runs() == [action_value, click_value], "the first body click runs its argv once")
    wait_for(lambda: shows(0, 0), "the handled click-command card goes")

    warnings = [line for line in log_path.read_text().splitlines() if "Binding loop" in line or "TypeError" in line]
    assert not warnings, "the popup windows logged:\n" + "\n".join(warnings[:6])
    print(
        "PASS: each output's window maps and unmaps cleanly; structured body and button commands run once on the first click with punctuation kept in one argv element"
    )
finally:
    process.stop()
    log.close()
    print("Runtime log:", log_path)
    hostenv.check(env, log_path.read_text(), testhost.calls(base))
testhost.passed(base)
