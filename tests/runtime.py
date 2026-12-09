"""Exercise real desktop-notification D-Bus traffic on a private session bus."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import struct
import zlib
import testhost
from testhost import hostenv

from gi.repository import Gio, GLib

# Optional real center checkout enables the cross-plugin archive/badge regression.
CENTER = os.environ.get("FOAMY_CENTER_SOURCE", "")

SOURCE = Path(__file__).resolve().parents[1]
testhost.session(__file__, 300)
base = Path(tempfile.mkdtemp(prefix="foamy-notifications-runtime-"))
app = base / "app"
app.mkdir()
(app / "Commons").symlink_to(hostenv.root() / "shell/Commons", target_is_directory=True)
(app / "Ui").symlink_to(hostenv.root() / "shell/Ui", target_is_directory=True)
# Offscreen Qt has no layer-shell backend. Keep the real service and D-Bus server,
# with presentation tested independently by render.py and the installed desktop.
shutil.copytree(SOURCE, app / "plugin", ignore=shutil.ignore_patterns("__pycache__"))
service = (SOURCE / "Service.qml").read_text()
service = service[: service.index("  Variants {")] + "}\n"
screens = "Quickshell.screens.map(function (s) {\n    return s.name\n  })"
assert screens in service, "Service.qml no longer lists its screens this way"
service = service.replace(screens, '["TEST-1"]')
(app / "plugin/Service.qml").write_text(service)
home = base / "home"
home.mkdir()
runtime = base / "runtime"
runtime.mkdir(mode=0o700)
config = home / ".config/omarchy"
config.mkdir(parents=True)
(config / "shell.json").write_text(json.dumps({"plugins": [{"id": "foamy.notifications", "maxVisible": 3}]}))
bin_dir = base / "bin"
bin_dir.mkdir()
context_path = base / "context.json"
dispatch_path = base / "dispatches.jsonl"
context_path.write_text(
    json.dumps(
        {
            "clients": [{"class": "Foamy Test", "address": "0x123"}],
            "monitors": [
                {
                    "name": "TEST-1",
                    "x": 0,
                    "y": 0,
                    "width": 1920,
                    "height": 1080,
                    "scale": 1,
                    "activeWorkspace": {"id": 1},
                }
            ],
            "cursorpos": {"x": 100, "y": 100},
        }
    )
)
(bin_dir / "hyprctl").write_text(
    "#!"
    + sys.executable
    + """
import json,sys
from pathlib import Path
data=json.loads(Path(CONTEXT_PATH).read_text())
if sys.argv[1] == 'dispatch':
    with Path(DISPATCH_PATH).open('a') as stream: stream.write(json.dumps(sys.argv[2:])+'\\n')
command=next((arg for arg in sys.argv[1:] if arg in data),None)
print(json.dumps(data[command]) if command else "ok")
""".replace("CONTEXT_PATH", repr(str(context_path))).replace("DISPATCH_PATH", repr(str(dispatch_path)))
)
(bin_dir / "hyprctl").chmod(0o755)
if CENTER:
    shutil.copytree(CENTER, app / "center", ignore=shutil.ignore_patterns(".git", "__pycache__"))
    center_service = app / "center/Service.qml"
    center_service.write_text(
        center_service.read_text().replace(
            "    function seed(count: int): string {",
            """    function capture(key: string): string {
      const row = root.entries.find(entry => entry.key === key)
      const live = root.liveActions[key]
      return JSON.stringify({row: row, live: row && live && live.revision === row.actionRevision ? live : null})
    }
    function focus(key: string): string {
      const view = JSON.parse(capture(key))
      root.focusNotification(view.row, true, "", null, view.live)
      return "queued"
    }
    function liveActions(): string { return JSON.stringify(root.liveActions) }
    function press(key: string, index: int): string { return pressSnapshot(capture(key), index) }
    function pressSnapshot(snapshot: string, index: int): string {
      const view = JSON.parse(snapshot)
      root.pressAction(view.row, index, null, view.live)
      return "queued"
    }
    function idle(): bool { return root.rowAction === null }
    function seed(count: int): string {""",
        )
    )
    candidate = os.environ.get("FOAMY_CENTER_SERVICE", "")
    if candidate:
        shutil.copy(candidate, app / "center/Service.qml")
    plugins = config / "plugins"
    plugins.mkdir()
    (plugins / "foamy.notification-center").symlink_to(app / "center", target_is_directory=True)
    (plugins / "foamy.notifications").symlink_to(app / "plugin", target_is_directory=True)
    (config / "shell.json").write_text(
        json.dumps(
            {
                "bar": {"layout": {"right": [{"id": "foamy.notification-center"}]}},
                "plugins": [{"id": "foamy.notifications", "maxVisible": 3}],
            }
        )
    )
(bin_dir / "omarchy-shell").write_text(
    '#!/bin/sh\n[ "$1" = "-q" ] && shift\nexec qs ipc -n -p ' + str(app) + ' call "$@"\n'
)
(bin_dir / "omarchy-shell").chmod(0o755)
# Exercise the installed stack delegate rather than a second copy of its bindings.
full_service = (SOURCE / "Service.qml").read_text()
card_start = full_service.index(
    "NotificationCard {", full_service.index("delegate: NotificationCard {", full_service.index("  Variants {"))
)
card_end = full_service.index("\n      }\n    }\n  }", card_start)
card_delegate = (
    full_service[card_start:card_end]
    .replace("NotificationCard {", "Cards.NotificationCard {")
    .replace("service.", "notifications.")
    .replace("popupWindow.screenName", '"TEST-1"')
    # Count the shipped card's remaining-time changes: the per-frame clock check reads them.
    .replace(
        "Cards.NotificationCard {",
        "Cards.NotificationCard {\n property int progressUpdates: 0\n onRemainingMsChanged: progressUpdates++",
        1,
    )
)
(app / "shell.qml").write_text(
    """import QtQuick
import QtTest
import qs.Commons
import Quickshell
import "plugin" as Plugin
import Quickshell.Io
import "plugin/components" as Cards
// The copied delegate uses the kit singletons (FoamyMotion, FoamyI18n).
import "plugin/kit"
ShellRoot {
 Plugin.Service { id: notifications }
 FloatingWindow { id: testWindow; visible:true;implicitWidth:500;implicitHeight:600
  Cards.NotificationStack { id:popupColumn;x:20;y:20;width:420;spacing:8;groups:notifications.displayGroups
   delegate: STACK_DELEGATE
  }
  TestCase {id:input;name:"StackRuntimeInput";when:false}
 }
 IpcHandler {
  target: "countdown-test"
  function leave(): void { input.mouseMove(testWindow.contentItem,480,580) }
  function clickFirst(): void { input.mouseClick(popupColumn.itemAtIndex(0),100,50,Qt.LeftButton) }
  function rightClickFirst(): void { input.mouseClick(popupColumn.itemAtIndex(0),100,50,Qt.RightButton) }
  function deleteFirst(): void { notifications.startKeyboard(""); notifications.keyboardPressed(Qt.Key_Delete, "") }
  function enterFirst(): void { notifications.startKeyboard(""); notifications.keyboardPressed(Qt.Key_Return, "") }
  function closeFirst(): void { input.mouseClick(input.findChild(popupColumn.itemAtIndex(0),"dismissButton")) }
  function stackState(): string {
   var settled=true
   for(var i=0;i<popupColumn.count;i++){var card=popupColumn.itemAtIndex(i);if(!card || card.entranceOffset!==0)settled=false}
   return JSON.stringify({count:popupColumn.count,settled:settled})
  }
  // The timeout line of the newest card, as the shipped delegate binds it.
  function state(): string {
   var card=popupColumn.itemAtIndex(0)
   if(!card) return JSON.stringify({present:false,updates:0,remaining:0,progress:0,duration:0,enabled:false})
   return JSON.stringify({present:true,updates:card.progressUpdates,remaining:card.remainingMs,progress:card.timeoutProgress,duration:card.timeoutMs,enabled:card.showTimeoutIndicator})
  }
  function actionError(key: string): string { return notifications.actionErrors[key] || "" }
  function pause(mode: string): void {
   var key=notifications.displayGroups[0].key
   notifications.hoveredKeys["TEST-1|"+key]=mode === "hover"
   var busy={};if(mode === "busy")busy[key]=true;notifications.busyKeys=busy
  }
 }
}
""".replace("STACK_DELEGATE", card_delegate).replace(
        "ShellRoot {",
        'import "center" as Center\nimport qs.Ui as Ui\nShellRoot { Center.Service {} Ui.Panel { ipcTarget: "foamy.notification-center" }'
        if CENTER
        else "ShellRoot {",
    )
)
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
# Host QML only: omarchy-* are stubs, omarchy-shell reaches this test shell, no host script runs.
testhost.make(base, app, env, session_bus=os.environ["DBUS_SESSION_BUS_ADDRESS"])
env["PATH"] = str(bin_dir) + ":" + env["PATH"]
for key in ["DISPLAY", "WAYLAND_DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE"]:
    env.pop(key, None)
if CENTER:
    env["FOAMY_NOTIFICATION_CENTER_TEST_IPC"] = "1"
log = (base / "runtime.log").open("w")
process = hostenv.ProcessGroup(["quickshell", "-p", str(app), "--no-color"], env=env, stdout=log, stderr=log)


def ipc(target, *args):
    result = subprocess.run(
        ["qs", "ipc", "-n", "-p", str(app), "call", target, *args], env=env, capture_output=True, text=True, timeout=10
    )
    if result.returncode:
        raise RuntimeError(result.stderr)
    return result.stdout.strip()


def state():
    return json.loads(ipc("foamy.notifications", "state"))


def wait_for(predicate, message, timeout=5):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            if predicate():
                return
        except (ValueError, RuntimeError, subprocess.TimeoutExpired):
            pass
        time.sleep(0.1)
    print("Failure state:", state(), flush=True)
    raise AssertionError(message + "\n" + (base / "runtime.log").read_text())


def send(summary, extra=(), body="Sample body"):
    sent = subprocess.run(
        ["notify-send", "-p", "-a", "Foamy Test", "-u", "critical", *extra, summary, body],
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    # A notify-send that cannot run (e.g. a foreign libnotify) must not read as a plugin timeout.
    assert sent.returncode == 0 and sent.stdout.strip(), "notify-send failed: " + sent.stderr
    return sent.stdout.strip()


def omarchy_send(app_name, summary, body, image, argv):
    """What `omarchy notification send -u critical --image … --exec …` sends, over the test's
    private bus, without running a host script (the same hints: image-path, omarchy-exec-argv)."""

    def quote(text):
        return "'" + str(text).replace("\\", "\\\\").replace("'", "\\'") + "'"

    hints = (
        "{'urgency': <byte 2>, 'image-path': <"
        + quote(image)
        + ">, 'omarchy-exec-argv': <"
        + quote(json.dumps(argv))
        + ">}"
    )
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
            app_name,
            "0",
            "",
            summary,
            body,
            "[]",
            hints,
            "0",
        ],
        env=env,
        check=True,
        timeout=10,
        stdout=subprocess.DEVNULL,
    )


def omarchy_calls():
    return [line[line.rfind("/") + 1 :] for line in hostenv.calls(base)]


def dispatches():
    return dispatch_path.read_text().splitlines() if dispatch_path.exists() else []


def countdown():
    return json.loads(ipc("countdown-test", "state"))


try:
    wait_for(lambda: ipc("notifications", "ping") == "ok", "service startup", 30)
    # A dismiss shortcut hides one visible card, not one member of a duplicate group.
    send("Keep older card")
    for _ in range(3):
        send("Dismiss grouped card")
    wait_for(
        lambda: (
            state()["popups"] == 4
            and len(state()["groups"]) == 2
            and state()["groups"][0]["count"] == 3
            and not state()["busy"]
        ),
        "grouped dismissal fixture",
    )
    ipc("notifications", "dismissOne")
    wait_for(
        lambda: state()["popups"] == 1 and len(state()["groups"]) == 1 and not state()["busy"],
        "whole newest group dismissed",
    )
    history = home / ".local/state/foamy-notifications/history"
    assert len(list(history.glob("*.json"))) == 3, "dismissOne did not preserve all duplicate history"
    ipc("notifications", "dismissOne")
    wait_for(lambda: state()["popups"] == 0 and not state()["busy"], "older card remains independently dismissible")
    assert ipc("notifications", "dismissOne") == "none", "empty dismissal should be harmless"
    ipc("notifications", "clear")
    wait_for(lambda: not state()["busy"] and state()["queuedJobs"] == 0, "clear dismissal fixture")
    # Placeholders have no persisted key: every close path must remain local.
    cfg = json.loads((config / "shell.json").read_text())
    # The placeholder stays 5 s while it is closed by hand (a slow IPC poll must
    # still find it), and 3 s for the expiry case: each row first sees it shown.
    before = len(dispatches())
    for method in ["closeFirst", "deleteFirst", "enterFirst", "dismissOne", "dismissAll", "expire"]:
        timeout = 3 if method == "expire" else 5
        settings = state()["settings"]
        if not (settings["closeButtonRemovesHistory"] and settings["lowTimeoutSec"] == timeout):
            cfg["plugins"][0].update(closeButtonRemovesHistory=True, lowTimeoutSec=timeout)
            (config / "shell.json").write_text(json.dumps(cfg))
            wait_for(
                lambda: (
                    state()["settings"]["closeButtonRemovesHistory"] and state()["settings"]["lowTimeoutSec"] == timeout
                ),
                "placeholder close settings",
            )
        ipc("notifications", "showHistory")
        wait_for(
            lambda: (
                state()["popups"] == 1
                and len(state()["groups"]) == 1
                and json.loads(ipc("countdown-test", "stackState"))["settled"]
            ),
            "empty-history placeholder",
        )
        if method in ["closeFirst", "deleteFirst", "enterFirst"]:
            ipc("countdown-test", method)
        elif method != "expire":
            ipc("notifications", method)
        wait_for(lambda: state()["popups"] == 0 and not state()["busy"], "placeholder " + method)
        assert state()["lastError"] == "", state()["lastError"]
        assert not list(history.glob("*.json")), "placeholder entered history"
    assert len(dispatches()) == before, "placeholder tried to focus an app"
    cfg["plugins"][0].update(closeButtonRemovesHistory=False, lowTimeoutSec=5)
    (config / "shell.json").write_text(json.dumps(cfg))
    wait_for(lambda: not state()["settings"]["closeButtonRemovesHistory"], "restore close settings")
    print(
        "PASS: grouped dismissOne preserves history and unrelated cards; empty-history X, Delete, Enter, dismissOne, dismissAll and expiry never persist or focus"
    )

    if CENTER:
        wait_for(lambda: state()["centerEnabled"], "center config loaded")
        ipc("foamy.notification-center", "close")
    cfg = json.loads((config / "shell.json").read_text())
    assert state()["settings"]["dndSilenceCritical"] is False
    ipc("notifications", "setDnd", "on")
    for app_name in ["omarchy-action", "notify-send"]:
        send("DND policy default " + app_name, ("-a", app_name))
        wait_for(lambda: state()["popups"] == 1 and not state()["busy"], "default trusted critical bypass")
        ipc("notifications", "dismissAll")
        wait_for(lambda: state()["popups"] == 0 and not state()["busy"], "default bypass cleanup")
    # Under the default option a critical from an ordinary app is still silenced:
    # it goes to history and shows no card.
    send("DND policy default chat")
    wait_for(
        lambda: (
            any(json.loads(p.read_text()).get("summary") == "DND policy default chat" for p in history.glob("*.json"))
            and not state()["busy"]
        ),
        "an ordinary critical reaches history during DND",
    )
    assert state()["popups"] == 0, "an ordinary critical escaped DND"
    cfg["plugins"][0]["dndSilenceCritical"] = True
    (config / "shell.json").write_text(json.dumps(cfg))
    wait_for(lambda: state()["settings"]["dndSilenceCritical"], "critical DND option reloads")
    for app_name in ["omarchy-action", "notify-send", "Foamy Test"]:
        title = "DND policy silenced " + app_name
        send(title, ("-a", app_name))
        wait_for(
            lambda: (
                any(json.loads(p.read_text()).get("summary") == title for p in history.glob("*.json"))
                and not state()["busy"]
            ),
            "critical alert reaches history",
        )
        assert state()["popups"] == 0, "critical alert escaped DND"
    if CENTER:
        # Native app actions must still work directly from silenced history.
        action = subprocess.Popen(
            [
                "notify-send",
                "-a",
                "notify-send",
                "-u",
                "critical",
                "--wait",
                "--action=default=Open",
                "DND policy native action",
                "Sample body",
            ],
            env=env,
            stdout=subprocess.PIPE,
            text=True,
        )
        wait_for(
            lambda: (
                any(
                    json.loads(p.read_text()).get("summary") == "DND policy native action"
                    for p in history.glob("*.json")
                )
                and state()["retainedActions"] == 1
            ),
            "silenced critical callback retained",
        )
        key = next(
            p.stem
            for p in history.glob("*.json")
            if json.loads(p.read_text()).get("summary") == "DND policy native action"
        )
        ipc("foamy.notification-center.test", "focus", key)
        assert action.communicate(timeout=4)[0].strip() == "default"
        wait_for(lambda: state()["retainedActions"] == 0 and not state()["busy"], "critical history action handled")
    send("DND policy transient", ("-a", "omarchy-action", "-h", "boolean:transient:true"))
    # Jobs run in order: once a later silenced critical is in history, a stored
    # transient would be there too.
    send("DND policy sentinel")
    wait_for(
        lambda: (
            any(json.loads(p.read_text()).get("summary") == "DND policy sentinel" for p in history.glob("*.json"))
            and not state()["busy"]
        ),
        "the critical after the transient reaches history",
    )
    assert not any(
        json.loads(p.read_text()).get("summary") == "DND policy transient" for p in history.glob("*.json")
    ), "a transient notification was stored"
    send("DND policy normal feedback", ("-a", "omarchy-action", "-u", "normal"))
    wait_for(lambda: state()["popups"] == 1, "normal action feedback still bypasses DND")
    ipc("notifications", "dismissAll")
    wait_for(lambda: state()["popups"] == 0 and not state()["busy"], "normal feedback cleanup")
    ipc("notifications", "setDnd", "off")
    send("DND policy unmuted", ("-a", "omarchy-action"))
    wait_for(lambda: state()["popups"] == 1, "critical alert appears outside DND")
    ipc("notifications", "dismissAll")
    wait_for(lambda: state()["popups"] == 0 and not state()["busy"], "unmuted alert cleanup")
    cfg["plugins"][0]["dndSilenceCritical"] = False
    (config / "shell.json").write_text(json.dumps(cfg))
    wait_for(lambda: not state()["settings"]["dndSilenceCritical"], "default policy restored")
    if CENTER:
        ipc("foamy.notification-center.test", "clear")
        wait_for(
            lambda: json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 0 and not state()["busy"],
            "policy fixture cleanup",
        )
    else:
        for entry in history.glob("*.json"):
            if json.loads(entry.read_text()).get("summary", "").startswith("DND policy "):
                entry.unlink()
    # A sender without a window (omasnap's "copied" toast) has nothing to focus: the click closes the card quietly.
    before = len(dispatches())
    send("Windowless sender", ("-a", "omasnap"))
    wait_for(lambda: state()["popups"] == 1 and not state()["busy"], "windowless popup ready")
    ipc("notifications", "invokeLast")
    wait_for(lambda: state()["popups"] == 0 and not state()["busy"], "windowless click closes the card")
    assert state()["lastError"] == "", state()["lastError"]
    assert len(dispatches()) == before, "windowless click focused an app"
    if CENTER:
        wait_for(
            lambda: json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 1,
            "windowless click keeps center history",
        )
        ipc("foamy.notification-center.test", "clear")
        wait_for(
            lambda: json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 0 and not state()["busy"],
            "windowless fixture cleanup",
        )
    else:
        for entry in history.glob("*.json"):
            if json.loads(entry.read_text()).get("summary") == "Windowless sender":
                entry.unlink()
    prior_tombstones = (
        set((home / ".local/state/omarchy-notification-center/dismissed").read_text().splitlines()) if CENTER else set()
    )
    first = send("Duplicate")
    send("Duplicate")
    wait_for(lambda: len(state()["groups"]) == 1 and state()["groups"][0]["count"] == 2, "duplicate grouping")
    wait_for(lambda: countdown()["present"], "duplicate card shown")
    assert countdown()["progress"] == 0, "persistent popup showed a timeout"
    wait_for(lambda: not state()["busy"], "writes drain")
    if CENTER:
        wait_for(
            lambda: json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 2,
            "center ingests duplicate group",
        )
    ipc("notifications", "invokeLast")
    wait_for(lambda: state()["popups"] == 0, "handled click removes duplicate group")
    if CENTER:
        wait_for(
            lambda: (
                json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 0
                and json.loads(ipc("foamy.notification-center.test", "state"))["unread"] == 0
            ),
            "handled click removes center entry and badge",
        )
        tombstones = (home / ".local/state/omarchy-notification-center/dismissed").read_text().splitlines()
        assert len(tombstones) == len(prior_tombstones) + 2 and len(set(tombstones)) == len(tombstones), (
            "handled keys were removed more than once"
        )
        # Exercise the actual card inputs and shared removal queue against real history.
        for enabled, click in [(False, "closeFirst"), (True, "rightClickFirst"), (True, "closeFirst")]:
            cfg = json.loads((config / "shell.json").read_text())
            cfg["plugins"][0]["closeButtonRemovesHistory"] = enabled
            (config / "shell.json").write_text(json.dumps(cfg))
            wait_for(lambda: state()["settings"]["closeButtonRemovesHistory"] == enabled, "X preference reload")
            before = len(dispatches())
            actions = [
                subprocess.Popen(
                    [
                        "notify-send",
                        "-a",
                        "Foamy Test",
                        "-u",
                        "critical",
                        "--wait",
                        "--action=default=Open",
                        "Close behavior " + click,
                        "Sample body",
                    ],
                    env=env,
                    stdout=subprocess.PIPE,
                    text=True,
                )
                for _ in range(2)
            ]
            wait_for(
                lambda: (
                    state()["popups"] == 2
                    and len(state()["groups"]) == 1
                    and state()["groups"][0]["count"] == 2
                    and not state()["busy"]
                    and json.loads(ipc("countdown-test", "stackState"))["settled"]
                ),
                "duplicate cards ready",
            )
            wait_for(
                lambda: json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 2,
                "close test history ingested",
            )
            ipc("countdown-test", click)
            wait_for(lambda: state()["popups"] == 0 and not state()["busy"], "close test popup removed")
            if enabled and click == "closeFirst":
                wait_for(
                    lambda: (
                        json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 0
                        and json.loads(ipc("foamy.notification-center.test", "state"))["unread"] == 0
                    ),
                    "X clears history and badge",
                )
                assert not list((home / ".local/state/foamy-notifications/history").glob("*.json")), "X entered history"
                assert not list((home / ".local/state/foamy-notifications/popups").glob("*-*.json")), (
                    "X popup persisted"
                )
                ipc("foamy.notification-center.test", "reload")
                time.sleep(0.3)
                assert json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 0, (
                    "X entry reappeared after refresh"
                )
            else:
                wait_for(lambda: state()["retainedActions"] == 2, "hidden callbacks retained")
                assert json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 2, (
                    "hide removed history"
                )
                assert all(action.poll() is None for action in actions), "hide closed sender callbacks"
                ipc("foamy.notification-center.test", "clear")
                wait_for(
                    lambda: json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 0,
                    "close test cleanup",
                )
            for action in actions:
                assert action.communicate(timeout=4)[0].strip() == "", "close invoked default action"
            assert len(dispatches()) == before, "close focused an app"
            ipc("countdown-test", "leave")
        replacement = send("Before replacement")
        wait_for(
            lambda: json.loads(ipc("foamy.notification-center.test", "state"))["newest"] == "Before replacement",
            "initial center entry",
        )
        send("After replacement", ("-r", replacement))
        wait_for(
            lambda: json.loads(ipc("foamy.notification-center.test", "state"))["newest"] == "After replacement",
            "center receives in-place updates",
        )
        ipc("foamy.notification-center.test", "focus", state()["groups"][0]["key"])
        wait_for(
            lambda: json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 0,
            "center uses stock focus and removes only on success",
        )
        assert not json.loads(ipc("foamy.notification-center.test", "state"))["focusError"]
        ipc("notifications", "dismissAll")
        wait_for(lambda: not state()["busy"], "focus cleanup drains")
        # A failed/ambiguous target must keep the center entry available for retry.
        ctx = json.loads(context_path.read_text())
        ctx["clients"].append({"class": "Foamy Test", "address": "0x456"})
        context_path.write_text(json.dumps(ctx))
        send("Ambiguous popup focus")
        wait_for(
            lambda: json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 1, "popup failure ingested"
        )
        ipc("notifications", "invokeLast")
        wait_for(lambda: bool(state()["lastError"]) and not state()["busy"], "popup failure reports error")
        assert state()["popups"] == 1
        assert json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 1, (
            "failed popup lost center history"
        )
        assert len(list((home / ".local/state/foamy-notifications/popups").glob("*.json"))) == 1, (
            "failed popup lost persistence"
        )
        ctx["clients"] = ctx["clients"][:1]
        context_path.write_text(json.dumps(ctx))
        ipc("notifications", "invokeLast")
        wait_for(
            lambda: (
                state()["popups"] == 0 and json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 0
            ),
            "popup retry succeeds",
        )
        saved_clients = ctx["clients"]
        # Missing-window focus is intentionally silent in the current center; query failures are retryable errors.
        send("Unavailable center focus")
        wait_for(
            lambda: json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 1,
            "ambiguous entry ingested",
        )
        key = state()["groups"][0]["key"]
        context_path.write_text("{")
        ipc("foamy.notification-center.test", "focus", key)
        wait_for(
            lambda: bool(json.loads(ipc("foamy.notification-center.test", "state"))["focusError"]),
            "ambiguous focus reports error",
        )
        assert json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 1, (
            "failed focus removed notification"
        )
        ctx["clients"] = saved_clients
        context_path.write_text(json.dumps(ctx))
        ipc("foamy.notification-center.test", "focus", key)
        wait_for(
            lambda: json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 0, "focus retry succeeds"
        )
        ipc("notifications", "dismissAll")
        wait_for(lambda: not state()["busy"], "retry cleanup drains")
        time.sleep(0.4)
        reads = json.loads(ipc("foamy.notification-center.test", "state"))["listLoads"]
        time.sleep(10.2)
        assert json.loads(ipc("foamy.notification-center.test", "state"))["listLoads"] == reads, (
            "idle center still polls the archive"
        )

    assert not list((home / ".local/state/foamy-notifications/history").glob("*.json")), "handled click entered history"
    # Use Vivaldi's actual identity format through both consumers of the shared helper.
    ctx = json.loads(context_path.read_text())
    original_clients = ctx["clients"]
    browser = {"class": "vivaldi-stable", "address": "0x100"}
    teams = {"class": "vivaldi-teams.microsoft.com__-Profile_1", "address": "0x101"}
    other_teams = {"class": "vivaldi-teams.microsoft.com__-Profile_2", "address": "0x102"}
    cfg = json.loads((config / "shell.json").read_text())
    for target in ["popup", "center"] if CENTER else ["popup"]:
        for ambiguous in [False, True]:
            ctx["clients"] = [browser, teams] + ([other_teams] if ambiguous else [])
            context_path.write_text(json.dumps(ctx))
            cfg["plugins"][0]["browserMappings"] = []
            (config / "shell.json").write_text(json.dumps(cfg))
            wait_for(lambda: not state()["settings"]["browserMappings"], "clear browser mapping")
            send(
                "Teams identity " + target,
                ("-a", "Vivaldi", "-h", "string:desktop-entry:vivaldi-stable"),
                body="teams.microsoft.com\nAlex: Hi",
            )
            wait_for(lambda: state()["popups"] == 1 and not state()["busy"], "Teams popup ready")
            key = state()["groups"][0]["key"]
            if CENTER:
                wait_for(
                    lambda: json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 1,
                    "Teams center entry ready",
                )
            if target == "center":
                ipc("notifications", "dismissAll")
                wait_for(lambda: state()["popups"] == 0 and not state()["busy"], "archive Teams popup")
            else:
                wait_for(
                    lambda: json.loads(ipc("countdown-test", "stackState"))["settled"], "Teams card ready for click"
                )
            before = len(dispatches())

            def click_teams():
                if target == "popup":
                    ipc("countdown-test", "clickFirst")
                else:
                    ipc("foamy.notification-center.test", "focus", key)

            calls = omarchy_calls()
            click_teams()
            wait_for(lambda: len(dispatches()) == before + 1, "Teams focus dispatched once")
            expected = "0x101" if target == "popup" else "0x100"
            assert json.loads(dispatches()[-1]) == ['hl.dsp.focus({ window = "address:' + expected + '" })'], (
                "incorrect focus fallback"
            )
            # Omarchy's focus-app picks the site's app window through its literal class
            # pattern (the newest of one per browser profile), never a browser tab.
            asked = [line for line in omarchy_calls()[len(calls) :] if line.startswith("omarchy-hyprland-focus-app ^")]
            assert asked == (
                ["omarchy-hyprland-focus-app ^(chrome|vivaldi|msedge|brave)-teams\\.microsoft\\.com__"]
                if target == "popup"
                else []
            ), asked
            if target == "popup":
                wait_for(
                    lambda: state()["popups"] == 0 and not state()["busy"] and not state()["lastError"],
                    "Teams popup handled",
                )
            if CENTER:
                wait_for(
                    lambda: json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 0,
                    "Teams history handled",
                )
            ipc("countdown-test", "leave")
            if ambiguous and target == "popup":
                # A browserMappings entry names the exact window, asked for before the site pattern.
                cfg["plugins"][0]["browserMappings"] = [
                    {"origin": "teams.microsoft.com", "windowClass": other_teams["class"]}
                ]
                (config / "shell.json").write_text(json.dumps(cfg))
                wait_for(lambda: bool(state()["settings"]["browserMappings"]), "Teams mapping loaded")
                send(
                    "Teams mapped",
                    ("-a", "Vivaldi", "-h", "string:desktop-entry:vivaldi-stable"),
                    body="teams.microsoft.com\nAlex: Hi",
                )
                wait_for(lambda: state()["popups"] == 1 and not state()["busy"], "mapped Teams popup ready")
                wait_for(
                    lambda: json.loads(ipc("countdown-test", "stackState"))["settled"],
                    "mapped Teams card ready for click",
                )
                before = len(dispatches())
                calls = omarchy_calls()
                ipc("countdown-test", "clickFirst")
                wait_for(lambda: len(dispatches()) == before + 1, "mapped Teams focus dispatched once")
                assert json.loads(dispatches()[-1]) == ['hl.dsp.focus({ window = "address:0x102" })'], "mapping ignored"
                asked = [
                    line for line in omarchy_calls()[len(calls) :] if line.startswith("omarchy-hyprland-focus-app ^")
                ]
                assert asked == ["omarchy-hyprland-focus-app ^vivaldi-teams\\.microsoft\\.com__-Profile_2$"], asked
                wait_for(lambda: state()["popups"] == 0 and not state()["busy"], "mapped Teams popup handled")
                if CENTER:
                    wait_for(
                        lambda: json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 0,
                        "mapped Teams history handled",
                    )
                ipc("countdown-test", "leave")
    # A browser notification whose site has an app window: Foamy focuses that window
    # and never hands the click to the browser, which would open the site in a new
    # tab (no activation token reaches it). The sender only sees its notification close.
    ctx["clients"] = [browser, teams]
    context_path.write_text(json.dumps(ctx))
    cfg["plugins"][0]["browserMappings"] = []
    (config / "shell.json").write_text(json.dumps(cfg))
    wait_for(lambda: not state()["settings"]["browserMappings"], "clear browser mapping for live clicks")
    for target in ["popup", "center"] if CENTER else ["popup"]:
        before = len(dispatches())
        action = subprocess.Popen(
            [
                "notify-send",
                "-a",
                "Vivaldi",
                "-u",
                "critical",
                "--wait",
                "--action=default=Open",
                "Teams app window",
                "teams.microsoft.com\nAlex: Hi",
            ],
            env=env,
            stdout=subprocess.PIPE,
            text=True,
        )
        wait_for(
            lambda: state()["popups"] == 1 and json.loads(ipc("countdown-test", "stackState"))["settled"],
            "live Teams popup ready",
        )
        if target == "center":
            wait_for(
                lambda: json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 1,
                "live Teams archived",
            )
            ipc("foamy.notification-center.test", "focus", state()["groups"][0]["key"])
        else:
            ipc("countdown-test", "clickFirst")
        output = action.communicate(timeout=4)[0].strip()
        assert output == "", output
        assert [json.loads(d) for d in dispatches()[before:]] == [['hl.dsp.focus({ window = "address:0x101" })']], (
            dispatches()[before:]
        )
        wait_for(lambda: state()["popups"] == 0 and not state()["busy"], "live Teams click handled")
        if CENTER:
            wait_for(
                lambda: json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 0,
                "live Teams click clears center",
            )
    # Without an app window for the site, both entry points deliver the native
    # callback without local window focus.
    ctx["clients"] = [browser]
    context_path.write_text(json.dumps(ctx))
    for target in ["popup", "center"] if CENTER else ["popup"]:
        before = len(dispatches())
        action = subprocess.Popen(
            [
                "notify-send",
                "-a",
                "Vivaldi",
                "-u",
                "critical",
                "--wait",
                "--action=default=Open",
                "Teams live callback",
                "teams.microsoft.com\nAlex: Hi",
            ],
            env=env,
            stdout=subprocess.PIPE,
            text=True,
        )
        wait_for(
            lambda: state()["popups"] == 1 and json.loads(ipc("countdown-test", "stackState"))["settled"],
            "native Teams popup ready",
        )
        if target == "center":
            wait_for(
                lambda: json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 1,
                "live callback archived",
            )
            ipc("foamy.notification-center.test", "focus", state()["groups"][0]["key"])
        else:
            ipc("countdown-test", "clickFirst")
        output = action.communicate(timeout=4)[0].strip()
        assert output == "default", output
        wait_for(lambda: state()["popups"] == 0 and not state()["busy"], "native callback handled")
        assert len(dispatches()) == before, "native callback unexpectedly focused a window"
        if CENTER:
            wait_for(
                lambda: json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 0,
                "native callback clears center",
            )
    # A focus-app that hangs (killed by its 5 s deadline) or is missing (an older
    # Omarchy) still hands the click to the sender, although the site has an app
    # window: the card is not left busy and no focus Process outlives the click.
    ctx["clients"] = [browser, teams]
    context_path.write_text(json.dumps(ctx))
    focus_app = Path(env["OMARCHY_PATH"]) / "bin/omarchy-hyprland-focus-app"
    focus_app_text = focus_app.read_text()
    hang_pid = base / "focus-app-hang.pid"
    for broken in ["hang", "missing"]:
        if broken == "hang":
            focus_app.write_text("#!/bin/sh\necho $$ > " + str(hang_pid) + "\nexec sleep 60\n")
            focus_app.chmod(0o755)
        else:
            focus_app.unlink()
        before = len(dispatches())
        action = subprocess.Popen(
            [
                "notify-send",
                "-a",
                "Vivaldi",
                "-u",
                "critical",
                "--wait",
                "--action=default=Open",
                "Teams focus " + broken,
                "teams.microsoft.com\nAlex: Hi",
            ],
            env=env,
            stdout=subprocess.PIPE,
            text=True,
        )
        wait_for(
            lambda: state()["popups"] == 1 and json.loads(ipc("countdown-test", "stackState"))["settled"],
            "broken focus popup ready " + broken,
        )
        clicked = time.monotonic()
        ipc("countdown-test", "clickFirst")
        if broken == "hang":
            wait_for(
                lambda: state()["cardsBusy"] == 1 and state()["siteFocusProcesses"] == 1, "focus-app still running", 3
            )
        output = action.communicate(timeout=12)[0].strip()
        assert output == "default", (broken, output)
        assert broken == "missing" or time.monotonic() - clicked >= 4.5, "the hang ended before its deadline"
        wait_for(
            lambda: (
                state()["popups"] == 0
                and state()["cardsBusy"] == 0
                and state()["siteFocusProcesses"] == 0
                and not state()["busy"]
            ),
            "broken focus handled " + broken,
        )
        assert len(dispatches()) == before, "broken focus-app focused a window"
        if broken == "hang":
            pid = int(hang_pid.read_text())
            try:
                os.kill(pid, 0)
                alive = True
            except ProcessLookupError:
                alive = False
            assert not alive, "the hung focus-app outlived its deadline"
        if CENTER:
            wait_for(
                lambda: json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 0,
                "broken focus clears center " + broken,
            )
        ipc("countdown-test", "leave")
    focus_app.write_text(focus_app_text)
    focus_app.chmod(0o755)
    print("PASS: a hung or missing focus-app falls back to the sender callback; no busy card, no leaked Process")

    # The center's click (invokeDefaultV2, the contract the center calls) on a live
    # browser notification that names its site. With the site's app window
    # (Outlook's and Teams' case) Omarchy's focus-app raises it and the sender's
    # callback is not run, exactly as a popup click.
    def center_click(title, live, expect):
        if live:
            sender = subprocess.Popen(
                [
                    "notify-send",
                    "-a",
                    "Vivaldi",
                    "-u",
                    "critical",
                    "--wait",
                    "--action=default=Open",
                    title,
                    "teams.microsoft.com\nAlex: Hi",
                ],
                env=env,
                stdout=subprocess.PIPE,
                text=True,
            )
        else:
            send(title, ("-a", "Vivaldi"), body="teams.microsoft.com\nAlex: Hi")
        wait_for(lambda: state()["popups"] == 1 and not state()["busy"], "center click fixture " + title)
        key = state()["groups"][0]["key"]
        before = len(dispatches())
        calls = omarchy_calls()
        offer = json.loads(ipc("foamy.notifications", "centerActionsV2"))[key]
        assert ipc("foamy.notifications", "invokeDefaultV2", key, offer["revision"]) == "invoked", title
        wait_for(
            lambda: state()["cardsBusy"] == 0 and state()["siteFocusProcesses"] == 0 and not state()["busy"],
            "center click settles " + title,
        )
        asked = [line for line in omarchy_calls()[len(calls) :] if line.startswith("omarchy-hyprland-focus-app ")]
        result = {
            "dispatches": [json.loads(d) for d in dispatches()[before:]],
            "asked": asked,
            "popups": state()["popups"],
            "error": ipc("countdown-test", "actionError", key),
        }
        if live:
            result["sender"] = sender.communicate(timeout=4)[0].strip()
        assert result == expect, (title, result)
        ipc("notifications", "dismissAll")
        wait_for(lambda: state()["popups"] == 0 and not state()["busy"], "center click cleanup " + title)
        if CENTER:
            ipc("foamy.notification-center.test", "clear")
            wait_for(
                lambda: json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 0,
                "center click history cleanup " + title,
            )

    site = ["omarchy-hyprland-focus-app ^(chrome|vivaldi|msedge|brave)-teams\\.microsoft\\.com__"]
    teams_focus = [['hl.dsp.focus({ window = "address:0x101" })']]
    ctx["clients"] = [browser, teams]
    context_path.write_text(json.dumps(ctx))
    center_click(
        "Center site window", True, {"dispatches": teams_focus, "asked": site, "popups": 0, "error": "", "sender": ""}
    )
    # Without a live "default" action a miss used to end the click silently
    # (nothing focused, no error, the row still "invoked"). It now takes the popup
    # click's app-focus path: the helper finds the site window when focus-app
    # can't (missing here), and reports the popup's error when there is none.
    focus_app.unlink()
    center_click("Center fallback focus", False, {"dispatches": teams_focus, "asked": [], "popups": 0, "error": ""})
    focus_app.write_text(focus_app_text)
    focus_app.chmod(0o755)
    ctx["clients"] = [browser]
    context_path.write_text(json.dumps(ctx))
    center_click(
        "Center fallback error",
        False,
        {
            "dispatches": [],
            "asked": site,
            "popups": 1,
            "error": "Could not identify the window. Configure browserMappings or dismiss this popup.",
        },
    )
    print(
        "PASS: a center click on a site notification focuses the site window like a popup click, and without a live action falls back to app focus"
    )
    if CENTER:
        # Hiding a popup must not send NotificationClosed before the history click.
        cfg["plugins"][0]["normalTimeoutSec"] = 1
        (config / "shell.json").write_text(json.dumps(cfg))
        wait_for(lambda: state()["settings"]["normalTimeoutSec"] == 1, "short history test timeout")
        ipc("countdown-test", "leave")
        for mode in ["expiry", "dismiss", "silenced", "remove", "clear", "sender-close"]:
            if mode == "silenced":
                ipc("notifications", "setDnd", "on")
            before = len(dispatches())
            action = subprocess.Popen(
                [
                    "notify-send",
                    "-a",
                    "Vivaldi",
                    "-u",
                    "normal",
                    "-t",
                    "0",
                    "--wait",
                    "--action=default=Open",
                    "Zendesk history " + mode,
                    "Ticket update",
                ],
                env=env,
                stdout=subprocess.PIPE,
                text=True,
            )
            wait_for(
                lambda: json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 1,
                "history callback archived " + mode,
            )
            if mode == "silenced":
                wait_for(lambda: state()["retainedActions"] == 1, "silenced callback retained")
                files = list((home / ".local/state/foamy-notifications/history").glob("*-*.json"))
                key = next(
                    p.stem for p in files if json.loads(p.read_text()).get("summary") == "Zendesk history " + mode
                )
                ipc("notifications", "setDnd", "off")
            else:
                key = state()["groups"][0]["key"]
                if mode != "expiry":
                    ipc("notifications", "dismissAll")
            wait_for(
                lambda: state()["popups"] == 0 and state()["retainedActions"] == 1 and not state()["busy"],
                "popup gone but callback retained " + mode,
            )
            assert action.poll() is None, "popup closure destroyed native callback " + mode
            if mode == "remove":
                ipc("foamy.notification-center.store", "remove", key)
            elif mode == "clear":
                ipc("foamy.notification-center.test", "clear")
            elif mode == "sender-close":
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
                        "org.freedesktop.Notifications.CloseNotification",
                        key.split("-")[1],
                    ],
                    env=env,
                    check=True,
                    capture_output=True,
                    timeout=10,
                )
                wait_for(lambda: state()["retainedActions"] == 0, "sender closure releases callback")
                assert ipc("foamy.notifications", "invokeDefaultV2", key, "") == "unavailable"
                ipc("foamy.notification-center.test", "clear")
            else:
                ipc("foamy.notification-center.test", "focus", key)
            output = action.communicate(timeout=4)[0].strip()
            assert output == ("" if mode in ["remove", "clear", "sender-close"] else "default"), (mode, output)
            wait_for(
                lambda: (
                    state()["retainedActions"] == 0
                    and json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 0
                ),
                "history callback cleaned " + mode,
            )
            assert len(dispatches()) == before, "history action unexpectedly focused another browser window"
    # Raw pixels close the native notification, so both click paths use app focus.
    ctx["clients"] = original_clients
    context_path.write_text(json.dumps(ctx))
    raw_bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    raw_closed = []
    raw_actions = []

    def raw_signal(connection, sender, path, interface, name, arguments):
        (raw_closed if name == "NotificationClosed" else raw_actions).append(arguments.unpack()[0])

    raw_bus.signal_subscribe(
        None,
        "org.freedesktop.Notifications",
        None,
        "/org/freedesktop/Notifications",
        None,
        Gio.DBusSignalFlags.NONE,
        raw_signal,
    )

    def pump_signals():
        while GLib.MainContext.default().pending():
            GLib.MainContext.default().iteration(False)

    for target in ["popup", "center-visible", "center-history", "center-silenced"] if CENTER else ["popup"]:
        before = len(dispatches())
        ipc("notifications", "setDnd", "on" if target == "center-silenced" else "off")
        args = GLib.Variant(
            "(susssasa{sv}i)",
            (
                "Foamy Test",
                0,
                "foot",
                "Raw focus " + target,
                "Text survives native closure",
                ["default", "Open", "reply", "Reply"],
                {
                    "urgency": GLib.Variant("y", 2),
                    "image-data": GLib.Variant("(iiibiiay)", (1, 1, 4, True, 8, 4, bytes([40, 80, 120, 255]))),
                },
                0,
            ),
        )
        identifier = raw_bus.call_sync(
            "org.freedesktop.Notifications",
            "/org/freedesktop/Notifications",
            "org.freedesktop.Notifications",
            "Notify",
            args,
            GLib.VariantType.new("(u)"),
            Gio.DBusCallFlags.NONE,
            3000,
            None,
        ).unpack()[0]
        wait_for(
            lambda: state()["tracked"] == state()["retainedActions"] == 0 and not state()["busy"],
            "raw native source released",
        )
        # The NotificationClosed signal can still be in transit: pump until it arrives.
        wait_for(
            lambda identifier=identifier: (pump_signals(), identifier in raw_closed)[1],
            "raw sender was not told of closure",
        )
        if target == "popup":
            wait_for(
                lambda: state()["popups"] == 1 and json.loads(ipc("countdown-test", "stackState"))["settled"],
                "raw popup ready",
            )
            assert state()["groups"][0]["actions"] == 0
            ipc("countdown-test", "clickFirst")
            wait_for(lambda: state()["popups"] == 0 and not state()["busy"], "raw popup app-focus fallback")
        else:
            wait_for(
                lambda: json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 1,
                "raw text reaches center",
            )
            if target == "center-history":
                ipc("notifications", "dismissAll")
            center_rows = list(
                (
                    home / ".local/state/foamy-notifications/history"
                    if target == "center-silenced"
                    else home / ".local/state/foamy-notifications/popups"
                ).glob("*.json")
            )
            if target == "center-history":
                wait_for(lambda: state()["popups"] == 0 and not state()["busy"], "raw popup archived")
                center_rows = list((home / ".local/state/foamy-notifications/history").glob("*.json"))
            key = next(p.stem for p in center_rows if json.loads(p.read_text()).get("summary") == "Raw focus " + target)
            assert ipc("foamy.notifications", "invokeDefaultV2", key, "") == "unavailable"
            ipc("foamy.notification-center.test", "focus", key)
        if CENTER:
            wait_for(
                lambda: json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 0,
                "raw fallback clears center only after focus",
            )
        wait_for(lambda: len(dispatches()) == before + 1, "raw click focuses sending app once")
        pump_signals()
        assert identifier not in raw_actions, "raw callback survived native closure"
        ipc("notifications", "dismissAll")
        ipc("notifications", "setDnd", "off")
        wait_for(lambda: not state()["busy"], "raw focus cleanup")
    ctx["clients"] = original_clients
    context_path.write_text(json.dumps(ctx))
    cfg["plugins"][0]["browserMappings"] = []
    (config / "shell.json").write_text(json.dumps(cfg))
    # Overflow waits in the queue rather than going to history.
    for i in range(5):
        send("Overflow " + str(i))
    wait_for(
        lambda: state()["popups"] == 5 and len(state()["groups"]) == 3 and len(state()["queue"]) == 2,
        "visible popup cap queues the rest",
    )
    ipc("notifications", "dismissAll")
    wait_for(
        lambda: state()["popups"] == 0 and not state()["queue"] and not state()["busy"],
        "dismissAll also clears the queue",
    )

    action = subprocess.Popen(
        [
            "notify-send",
            "-a",
            "Foamy Test",
            "-u",
            "critical",
            "--wait",
            "--action=default=Open",
            "--action=read=Mark read",
            "Action test",
            "Sample body",
        ],
        env=env,
        stdout=subprocess.PIPE,
        text=True,
    )
    wait_for(lambda: len(state()["groups"]) == 1 and state()["groups"][0]["actions"] == 1, "native action labels")
    # Pressed as the keybindings press it: button 1 of the newest card. "default"
    # is the card click, not a button, so button 1 is "read".
    assert ipc("notifications", "invokeAction", "1") == "ok", "button 1 of the newest card was not pressed"
    output = action.communicate(timeout=4)[0].strip()
    assert output == "read", output
    wait_for(lambda: state()["popups"] == 0, "native action handles popup")
    assert not state()["lastError"], state()["lastError"]
    # Exercise the same image-path and structured action used by Omarchy screenshots.
    image = base / "screenshot.png"

    def chunk(kind, data):
        return struct.pack("!I", len(data)) + kind + data + struct.pack("!I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    image.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack("!IIBBBBB", 64, 40, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress((b"\0" + b"\x43\x5d\x5b" * 64) * 40))
        + chunk(b"IEND", b"")
    )
    marker = base / "image-action.txt"
    action_script = base / "image-action.py"
    action_script.write_text(
        "from pathlib import Path\nimport sys\nPath(" + repr(str(marker)) + ").write_text(sys.argv[1])\n"
    )
    omarchy_send(
        "Foamy Test",
        "Screenshot saved to clipboard and file",
        "Click this test image",
        image,
        [sys.executable, str(action_script), str(image)],
    )
    wait_for(lambda: state()["popups"] == 1 and not state()["busy"], "screenshot notification delivery")
    ipc("notifications", "invokeLast")
    wait_for(lambda: marker.exists() and state()["popups"] == 0 and not state()["busy"], "screenshot default action")
    assert marker.read_text() == str(image), "screenshot action changed the image path"
    if CENTER:
        wait_for(
            lambda: (
                not any(
                    "Screenshot saved to clipboard and file" in item.read_text()
                    for item in (home / ".local/state/foamy-notifications/history").glob("*.json")
                )
            ),
            "handled screenshot stays out of history",
        )
    if CENTER:
        ipc("foamy.notification-center.test", "clear")
        wait_for(
            lambda: json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 0,
            "clear unrelated history before editor scenarios",
        )
        # Use a long-lived fake editor so the center must release its launch process.
        # It is omasnap, the editor 4.5 names and the center's opener prefers, so the
        # stub (first on PATH) shadows an installed one on every launch path.
        editor_marker = base / "screenshot-editor.txt"
        editor = bin_dir / "omasnap"
        editor.write_text('#!/bin/bash\nprintf "%s" "${!#}" > ' + str(editor_marker) + "\nsleep 1\n")
        editor.chmod(0o755)
        viewer_marker = base / "screenshot-viewer.txt"
        viewer = bin_dir / "xdg-open"
        viewer.write_text('#!/bin/sh\nprintf "%s" "$1" > ' + str(viewer_marker) + "\nsleep 1\n")
        viewer.chmod(0o755)
        spaced_image = base / "screenshot with spaces.png"
        shutil.copy(image, spaced_image)
        for mode in ["visible", "history", "reload", "missing", "launch-failure"]:
            editor_marker.unlink(missing_ok=True)
            viewer_marker.unlink(missing_ok=True)
            omarchy_send(
                "omarchy-action",
                "Screenshot editor " + mode,
                "Click to edit",
                spaced_image,
                ["omasnap", str(spaced_image)],
            )
            wait_for(lambda: state()["popups"] == 1 and not state()["busy"], "screenshot ready " + mode)
            key = state()["groups"][0]["key"]
            wait_for(
                lambda: json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 1,
                "screenshot archived " + mode,
            )
            if mode != "visible":
                ipc("notifications", "dismissAll")
                wait_for(lambda: state()["popups"] == 0 and not state()["busy"], "screenshot outlives popup " + mode)
            # Screenshot rows always use the center's fixed opener. A reload
            # also proves that no sender command survives as a live action.
            if mode in ["reload", "missing", "launch-failure"]:
                old_offer = json.loads(ipc("foamy.notifications", "centerActionsV2"))[key]
                process.stop()
                process = hostenv.ProcessGroup(
                    ["quickshell", "-p", str(app), "--no-color"], env=env, stdout=log, stderr=log
                )
                wait_for(
                    lambda: json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 1,
                    "screenshot survives shell reload",
                )
                assert ipc("foamy.notifications", "invokeDefaultV2", key, old_offer["revision"]) == "stale"
                assert ipc("foamy.notifications", "invokeDefaultV2", key, "") == "unavailable"
                assert ipc("foamy.notifications", "centerActionsV2") == "{}", "a reload must release live commands"
            if mode == "missing":
                spaced_image.unlink()
            if mode == "launch-failure":
                editor.write_text("#!/bin/sh\nexit 3\n")
            ipc("foamy.notification-center.test", "focus", key)
            if mode in ["missing", "launch-failure"]:
                wait_for(
                    lambda: bool(json.loads(ipc("foamy.notification-center.test", "state"))["focusError"]),
                    "screenshot launch failure reports feedback",
                )
                failed = json.loads(ipc("foamy.notification-center.test", "state"))
                assert failed["entries"] == 1, "failed screenshot launch lost history"
                assert not editor_marker.exists(), "the fixed opener passed an unavailable image to the editor"
                if mode == "missing":
                    assert "Showing the saved preview" in failed["focusError"], failed["focusError"]
                    wait_for(viewer_marker.exists, "the saved screenshot preview opens")
                    viewed = Path(viewer_marker.read_text())
                    assert viewed.parent == home / ".local/state/omarchy-notification-center/viewed-images", (
                        "the viewer received a path outside Center's private cache"
                    )
                else:
                    assert not viewer_marker.exists(), "an editor failure unexpectedly opened the viewer"
                shutil.copy(image, spaced_image)
                editor.write_text('#!/bin/bash\nprintf "%s" "${!#}" > ' + str(editor_marker) + "\nsleep 1\n")
                ipc("foamy.notification-center.test", "focus", key)
            wait_for(
                lambda: (
                    editor_marker.exists()
                    and ipc("foamy.notification-center.test", "idle") == "true"
                    and json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 1
                ),
                "center launches screenshot editor " + mode,
            )
            opened = Path(editor_marker.read_text())
            sessions = home / ".local/state/omarchy-notification-center/opened-images"
            assert opened.parent.parent == sessions and opened.name == "input.png", (
                "center did not give the editor a private screenshot session"
            )
            ipc("foamy.notification-center.store", "remove", key)
            wait_for(
                lambda: (
                    state()["popups"] == 0
                    and not state()["busy"]
                    and json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 0
                ),
                "screenshot cleanup " + mode,
            )
    if CENTER:
        # Omarchy click commands and --action buttons stay pressable from the
        # center after the popup (in Foamy's memory only); a press runs once.
        button_marker = base / "button.txt"
        button = bin_dir / "button-stub"
        button.write_text('#!/bin/sh\nprintf "%s" "$1" > ' + str(button_marker) + "\n")
        button.chmod(0o755)

        def send_buttons(summary, replacement=None):
            hints = (
                "{'urgency': <byte 1>, 'omarchy-exec-argv': <'"
                + json.dumps(["button-stub", "click"])
                + "'>, 'omarchy-actions': <'"
                + json.dumps(
                    [
                        {"label": "View in Zendesk", "argv": ["button-stub", "view"]},
                        {"label": "Mark as read", "argv": ["button-stub", "updated" if replacement else "read"]},
                    ]
                )
                + "'>}"
            )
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
                    "Zendesk",
                    replacement.split("-")[1] if replacement else "0",
                    "",
                    summary,
                    "Anna: a reply",
                    "[]",
                    hints,
                    "0",
                ],
                env=env,
                check=True,
                timeout=10,
                stdout=subprocess.DEVNULL,
            )
            if replacement:
                return replacement
            wait_for(lambda: state()["popups"] == 1 and not state()["busy"], "button notification " + summary)
            key = state()["groups"][0]["key"]
            wait_for(
                lambda: json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 1,
                "button notification archived " + summary,
            )
            ipc("notifications", "dismissAll")
            wait_for(
                lambda: state()["popups"] == 0 and not state()["busy"],
                "button notification leaves the screen " + summary,
            )
            return key

        ipc("foamy.notification-center.test", "clear")
        wait_for(
            lambda: json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 0,
            "clear before button scenarios",
        )
        key = send_buttons("Buttons")
        labels = ["View in Zendesk", "Mark as read"]

        def capture():
            return json.loads(ipc("foamy.notification-center.test", "capture", key))

        wait_for(lambda: bool(capture()["live"]), "archive and buttons agree on the initial action revision")
        first = capture()
        assert first["live"]["labels"] == labels
        assert json.loads(ipc("foamy.notifications", "centerActionsV2")) == {key: first["live"]}
        send_buttons("Updated buttons", replacement=key)
        wait_for(
            lambda: (
                (current := capture())["live"]
                and current["live"]["revision"] != first["live"]["revision"]
                and current["row"]["summary"] == "Updated buttons"
            ),
            "retained replacement reaches both archive and live buttons",
        )
        assert capture()["live"]["labels"] == labels
        ipc("foamy.notification-center.test", "pressSnapshot", json.dumps(first), "1")
        wait_for(lambda: ipc("foamy.notification-center.test", "idle") == "true", "stale press settles")
        assert not button_marker.exists() and capture()["row"]["key"] == key, "stale press changed the retained row"
        ipc("foamy.notification-center.test", "press", key, "1")
        wait_for(
            lambda: (
                button_marker.exists() and json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 0
            ),
            "center button runs once and clears the entry",
        )
        assert button_marker.read_text() == "updated"
        wait_for(
            lambda: ipc("foamy.notifications", "centerActionsV2") == "{}" and state()["retainedActions"] == 0,
            "pressed buttons are released",
        )
        button_marker.unlink()
        key = send_buttons("Click")
        ipc("foamy.notification-center.test", "focus", key)
        wait_for(
            lambda: (
                button_marker.exists() and json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 0
            ),
            "center click runs the live click command",
        )
        assert button_marker.read_text() == "click"
        # A sender that withdraws its notification after the popup left takes its
        # buttons with it: the center is told, without any other change.
        closing = subprocess.Popen(
            [
                "notify-send",
                "-a",
                "Zendesk",
                "-u",
                "normal",
                "-t",
                "0",
                "--wait",
                "--action=default=Open",
                "--action=read=Mark read",
                "Withdrawn",
                "Ticket update",
            ],
            env=env,
            stdout=subprocess.PIPE,
            text=True,
        )
        wait_for(lambda: state()["popups"] == 1 and not state()["busy"], "withdrawn notification shown")
        key = state()["groups"][0]["key"]
        wait_for(
            lambda: json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 1,
            "withdrawn notification archived",
        )
        ipc("notifications", "dismissAll")
        wait_for(lambda: state()["popups"] == 0 and state()["retainedActions"] == 1, "withdrawn notification retained")
        wait_for(
            lambda: (
                json.loads(ipc("foamy.notification-center.test", "liveActions")).get(key, {}).get("labels")
                == ["Mark read"]
            ),
            "center shows the retained button",
        )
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
                "org.freedesktop.Notifications.CloseNotification",
                key.split("-")[1],
            ],
            env=env,
            check=True,
            capture_output=True,
            timeout=10,
        )
        assert closing.communicate(timeout=4)[0].strip() == ""
        wait_for(
            lambda: key not in json.loads(ipc("foamy.notification-center.test", "liveActions")),
            "sender closure refreshes the center buttons",
        )
        ipc("foamy.notification-center.test", "clear")
    cfg = json.loads((config / "shell.json").read_text())
    settings = cfg["plugins"][0]
    settings.update(
        {"suppressFullscreen": True, "fullscreenCritical": False, "criticalTimeoutSec": 2, "normalTimeoutSec": 1}
    )
    ctx = json.loads(context_path.read_text())
    ctx["clients"][0].update({"fullscreen": 2, "workspace": {"id": 1}})
    context_path.write_text(json.dumps(ctx))
    (config / "shell.json").write_text(json.dumps(cfg))
    wait_for(
        lambda: state()["settings"]["suppressFullscreen"] and state()["fullscreenMonitors"] == ["TEST-1"],
        "fullscreen state loads",
    )
    send("Fullscreen suppressed")
    wait_for(
        lambda: not state()["busy"] and state()["pending"] == 0 and not state()["contextBusy"],
        "fullscreen archive drains",
    )
    assert state()["popups"] == 0, "fullscreen suppression leaked a popup"
    settings["fullscreenCritical"] = True
    (config / "shell.json").write_text(json.dumps(cfg))
    wait_for(lambda: state()["settings"]["fullscreenCritical"], "critical exception loads")
    send("Critical allowed")
    wait_for(lambda: state()["popups"] == 1, "critical fullscreen exception")
    wait_for(lambda: state()["popups"] == 0, "configured critical expiry")
    # The pause below takes several IPC calls after the send; a 1 s popup could
    # expire before the first of them on a loaded machine, so this one gets 4 s.
    settings.update({"suppressFullscreen": False, "normalTimeoutSec": 4})
    (config / "shell.json").write_text(json.dumps(cfg))
    wait_for(
        lambda: not state()["settings"]["suppressFullscreen"] and state()["settings"]["normalTimeoutSec"] == 4,
        "fullscreen suppression disabled",
    )
    send("Normal expiry", ("-u", "normal"))
    wait_for(lambda: state()["popups"] == 1, "normal popup visible")
    wait_for(lambda: 0 < countdown()["progress"] < 1, "indicator receives shared clock ticks")
    before = countdown()
    time.sleep(0.2)
    after = countdown()
    assert after["updates"] - before["updates"] >= 5, "countdown still advances in coarse steps"
    assert after["remaining"] < before["remaining"], "countdown stopped between frames"
    for mode in ["hover", "busy"]:
        ipc("countdown-test", "pause", mode)
        before = countdown()["remaining"]
        time.sleep(0.3)
        assert countdown()["remaining"] == before, "indicator moved while " + mode + " paused expiry"
        assert state()["popups"] == 1, "paused popup expired"
    ipc("countdown-test", "pause", "resume")
    wait_for(lambda: state()["popups"] == 0, "configured normal expiry", 8)
    settings.update({"showTimeoutIndicator": False, "normalTimeoutSec": 1})
    (config / "shell.json").write_text(json.dumps(cfg))
    wait_for(
        lambda: state()["settings"]["showTimeoutIndicator"] is False and state()["settings"]["normalTimeoutSec"] == 1,
        "indicator setting updates live",
    )
    send("Hidden indicator still expires", ("-u", "normal"))

    def line_hidden():
        # One snapshot: an expired card reads as hidden too, so it must be present.
        line = countdown()
        return line["present"] and not line["enabled"] and line["progress"] == 0

    wait_for(lambda: state()["popups"] == 1 and line_hidden(), "the turned-off timeout line still shows")
    wait_for(lambda: state()["popups"] == 0, "disabled indicator retains normal expiry")
    settings.update({"groupDuplicates": False, "criticalTimeoutSec": 0})
    (config / "shell.json").write_text(json.dumps(cfg))
    wait_for(lambda: not state()["settings"]["groupDuplicates"], "disable grouping")
    send("Merge these")
    send("Merge these")
    wait_for(lambda: json.loads(ipc("countdown-test", "stackState"))["count"] == 2, "separate cards displayed")
    settings["groupDuplicates"] = True
    (config / "shell.json").write_text(json.dumps(cfg))
    wait_for(
        lambda: json.loads(ipc("countdown-test", "stackState"))["count"] == 1, "merged stack removes obsolete delegate"
    )
    ipc("notifications", "invokeLast")
    wait_for(lambda: state()["popups"] == 0, "merged stack cleanup")
    # Invalid edits must leave the last valid configuration running.
    settings["normalTimeoutSec"] = -1
    (config / "shell.json").write_text(json.dumps(cfg))
    wait_for(lambda: bool(state()["configError"]), "invalid configuration reported")
    assert state()["settings"]["normalTimeoutSec"] == 1
    # The copied delegate must bind: a missing import only logs a ReferenceError.
    unbound = [
        line
        for line in (base / "runtime.log").read_text().splitlines()
        if "ReferenceError" in line and "center/" not in line
    ]
    assert not unbound, unbound[:3]
    print(
        "PASS: timeout indicator progression, hover/busy pause, persistence and disabled expiry; center replacements, single removal, shared focus/retry, idle event-driven refresh; raw-image native closure and popup/visible/archived/DND center focus fallbacks; actual D-Bus delivery, duplicates, click handling, dismissal history, DND, overflow, native action callback, screenshot image delivery, structured action and center editor parity through expiry/reload with missing-file and launch-failure retries, configurable fullscreen/critical exceptions, expiry, invalid settings"
    )
finally:
    process.stop()
    log.close()
    print("Runtime log:", base / "runtime.log")
    hostenv.check(env, (base / "runtime.log").read_text(), testhost.calls(base))
testhost.passed(base)
