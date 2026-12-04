"""Exercise real desktop-notification D-Bus traffic on a private session bus."""

import json
import os
import re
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
            '    function focus(key: string): string { root.focusNotification(root.entries.find(function(row) { return row.key === key })); return "queued" }\n    function liveActions(): string { return JSON.stringify(root.liveActions) }\n    function press(key: string, index: int): string { root.pressAction(root.entries.find(function(row) { return row.key === key }), index); return "queued" }\n    function seed(count: int): string {',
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
  // Answers the open command approval prompt as its controls do. The prompt
  // view is not in this offscreen shell (windows-runtime.py clicks the real
  // one), so this also stands in for it reporting the command as seen.
  function answerApproval(choice: string): string {
   if(!notifications.approvalRequest) return "none"
   notifications.approvalSeen=true
   return String(notifications.answerApproval(notifications.approvalRequest.id, choice))
  }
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


def omarchy_send(app_name, summary, body, image, argv, replaces=0):
    """What `omarchy notification send -u critical --image … --exec …` sends, over the test's
    private bus, without running a host script (the same hints: image-path, omarchy-exec-argv).
    Returns the notification id."""

    def quote(text):
        return "'" + str(text).replace("\\", "\\\\").replace("'", "\\'") + "'"

    hints = (
        "{'urgency': <byte 2>, 'image-path': <"
        + quote(image)
        + ">, 'omarchy-exec-argv': <"
        + quote(json.dumps(argv))
        + ">}"
    )
    sent = subprocess.run(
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
            str(replaces),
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
        capture_output=True,
        text=True,
    ).stdout
    return int(sent.strip().strip("(),").split()[-1])


def close_notification(notification_id):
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
            str(notification_id),
        ],
        env=env,
        check=True,
        timeout=10,
        stdout=subprocess.DEVNULL,
    )


def answer_approval(choice):
    """Answer the open command approval prompt once its controls work."""
    wait_for(lambda: state()["approval"] and state()["approval"]["armed"], "command approval prompt armed")
    assert ipc("countdown-test", "answerApproval", choice) == "true", choice


def approved_commands(built_in=False):
    """The user's always-allowed argvs, or with `built_in` the built-in ones still allowed."""
    entries = json.loads(ipc("foamy.notifications", "approvedCommands"))["commands"]
    return [entry["argv"] for entry in entries if entry["builtIn"] == built_in]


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

    # The center's click (invokeDefault, the contract the center calls) on a live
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
        assert ipc("foamy.notifications", "invokeDefault", key) == "invoked", title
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
                assert ipc("foamy.notifications", "invokeDefault", key) == "unavailable"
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
            assert ipc("foamy.notifications", "invokeDefault", key) == "unavailable"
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
    image_argv = [sys.executable, str(action_script), str(image)]
    approvals_file = home / ".local/state/foamy-notifications/approved-commands.json"

    def screenshot(summary="Screenshot saved to clipboard and file", argv=image_argv, replaces=0):
        sent = omarchy_send("Foamy Test", summary, "Click this test image", image, argv, replaces)
        wait_for(lambda: state()["popups"] == 1 and not state()["busy"], "screenshot notification delivery " + summary)
        return sent, state()["groups"][0]["key"]

    # A sender's command runs only after the user approved that exact argv:
    # the click opens the prompt, runs nothing and keeps the card.
    assert state()["approvedCommands"] == 0 and state()["approvalsState"] == "ready", state()
    sent, key = screenshot()
    ipc("notifications", "invokeLast")
    wait_for(lambda: state()["approval"] and state()["approval"]["key"] == key, "click opens the approval prompt")
    time.sleep(0.3)
    assert not marker.exists() and state()["popups"] == 1 and not state()["busy"], "an unapproved command ran"
    # The center's click and a repeated click ask the helper again ("checking";
    # "invoked" on the older name, so an older center does nothing more),
    # then ask the user again; they do not run it.
    for name, answer in (("invokeDefault", "invoked"), ("invokeDefaultWithApproval", "checking")):
        assert ipc("foamy.notifications", name, key) == answer, name
        wait_for(lambda: not state()["checking"], name + ": the helper answered")
        assert state()["approval"] and state()["approval"]["key"] == key, (name, state()["approval"])
    assert not marker.exists()
    answer_approval("once")
    wait_for(lambda: marker.exists() and state()["popups"] == 0 and not state()["busy"], "Run once runs the command")
    assert marker.read_text() == str(image), "screenshot action changed the image path"
    assert state()["approval"] is None and approved_commands() == [] and not approvals_file.exists()
    # Run once is not remembered; Always allow stores the exact argv, privately.
    marker.unlink()
    sent, key = screenshot()
    ipc("notifications", "invokeLast")
    answer_approval("always")
    wait_for(lambda: marker.exists() and state()["popups"] == 0, "Always allow runs the command")
    assert approved_commands() == [image_argv]
    assert approvals_file.stat().st_mode & 0o777 == 0o600, oct(approvals_file.stat().st_mode)
    assert json.loads(approvals_file.read_text()) == {"version": 1, "commands": [image_argv]}
    marker.unlink()
    sent, key = screenshot()
    ipc("notifications", "invokeLast")
    wait_for(lambda: marker.exists() and state()["popups"] == 0 and not state()["busy"], "an approved command runs")
    assert state()["approval"] is None
    # The grant counts only when the helper finds it in the file at the
    # click: no cached list decides. Each change below is followed by a
    # click at once, with no read in between.
    marker.unlink()
    saved = approvals_file.read_text()
    state_dir = approvals_file.parent

    def replace_approvals(text):
        swap = approvals_file.with_name("approved-commands.swap")
        swap.write_text(text)
        swap.chmod(0o600)
        os.replace(swap, approvals_file)

    def click_asks(summary, argv=image_argv):
        marker.unlink(missing_ok=True)
        sent, key = screenshot(summary, argv)
        ipc("notifications", "invokeLast")
        wait_for(lambda: state()["approval"] and state()["approval"]["key"] == key, summary + ": the command asks")
        answer_approval("decline")
        wait_for(lambda: state()["approval"] is None, summary + ": declined")
        time.sleep(0.3)
        assert not marker.exists(), summary + ": a grant the file does not hold ran the command"
        ipc("notifications", "dismissAll")
        wait_for(lambda: state()["popups"] == 0 and not state()["busy"], summary + ": cleared")

    def click_runs(summary, argv=image_argv):
        marker.unlink(missing_ok=True)
        screenshot(summary, argv)
        ipc("notifications", "invokeLast")
        wait_for(lambda: marker.exists() and state()["popups"] == 0 and not state()["busy"], summary + ": runs")
        assert state()["approval"] is None, summary

    # Removed from the file by hand; broken; a symlink to a valid file.
    replace_approvals('{"version": 1, "commands": []}')
    click_asks("Grant removed by hand")
    replace_approvals("{broken")
    click_asks("Broken file")
    elsewhere = base / "elsewhere.json"
    elsewhere.write_text(saved)
    elsewhere.chmod(0o600)
    approvals_file.unlink()
    approvals_file.symlink_to(elsewhere)
    click_asks("Symlinked file")
    # The symlink removed again, the file repaired: the next click runs.
    approvals_file.unlink()
    replace_approvals(saved)
    click_runs("Repaired file")
    # The state directory moved away and made again, empty: no grant.
    marker.unlink()
    screenshot("State directory moved", image_argv)
    moved = state_dir.with_name("foamy-notifications.moved")
    state_dir.rename(moved)
    state_dir.mkdir(mode=0o700)
    ipc("notifications", "invokeLast")
    wait_for(lambda: state()["approval"] is not None, "a moved state directory: the command asks")
    answer_approval("decline")
    wait_for(lambda: state()["approval"] is None, "moved directory: declined")
    time.sleep(0.3)
    assert not marker.exists(), "a grant in a moved state directory ran the command"
    shutil.rmtree(state_dir)
    moved.rename(state_dir)
    ipc("notifications", "dismissAll")
    wait_for(lambda: state()["popups"] == 0 and not state()["busy"], "moved directory: cleared")
    click_runs("State directory back")
    # A lone UTF-16 surrogate has no UTF-8 form: the helper's pipe would drop
    # it and the launcher send U+FFFD, so the argv shown, stored and run would
    # differ. Such a command is no command: the click neither asks nor runs.
    for summary, argv in (
        ("An approved command and a lone surrogate", image_argv[:-1] + [image_argv[-1] + "\ud800"]),
        ("A lone surrogate inside an argument", image_argv[:-1] + ["x\ud800y"]),
    ):
        marker.unlink(missing_ok=True)
        screenshot(summary, argv)
        ipc("notifications", "invokeLast")
        time.sleep(2.5)
        assert state()["approval"] is None and not state()["checking"], (summary, state()["approval"])
        assert not marker.exists(), summary + ": ran"
        assert approved_commands() == [image_argv], (summary, approved_commands())
        ipc("notifications", "dismissAll")
        wait_for(lambda: state()["popups"] == 0 and not state()["busy"], summary + ": cleared")
    # One more argument is another command: the prompt again, and Cancel runs nothing.
    marker.unlink(missing_ok=True)
    other_argv = image_argv + ["extra"]
    sent, key = screenshot("Screenshot with another command", other_argv)
    ipc("notifications", "invokeLast")
    answer_approval("decline")
    wait_for(lambda: state()["approval"] is None, "Cancel closes the prompt")
    time.sleep(0.3)
    assert not marker.exists() and state()["popups"] == 1 and approved_commands() == [image_argv]
    # The prompt closes when the sender replaces or withdraws its notification.
    ipc("notifications", "invokeLast")
    wait_for(lambda: state()["approval"] and state()["approval"]["key"] == key, "prompt opens again")
    omarchy_send("Foamy Test", "Screenshot replaced", "Click this test image", image, other_argv, sent)
    wait_for(lambda: state()["approval"] is None, "a replaced notification closes its prompt")
    wait_for(lambda: state()["popups"] == 1 and not state()["busy"], "replacement shown")
    key = state()["groups"][0]["key"]
    ipc("notifications", "invokeLast")
    wait_for(lambda: state()["approval"] and state()["approval"]["key"] == key, "prompt for the replacement")
    close_notification(sent)
    # The card may stay (without its sender's buttons); its prompt closes.
    wait_for(lambda: state()["approval"] is None, "a withdrawn notification closes its prompt")
    time.sleep(0.3)
    assert not marker.exists()
    ipc("notifications", "dismissAll")
    wait_for(lambda: state()["popups"] == 0 and not state()["busy"], "withdrawn screenshot cleanup")
    # The user can remove an always-allowed command; only the prompt adds one.
    removed = ipc("foamy.notifications", "removeApprovedCommand", json.dumps({"argv": image_argv}))
    assert removed == "pending", (removed, approved_commands(), state()["approvalsState"])
    wait_for(lambda: json.loads(approvals_file.read_text())["commands"] == [], "removal is saved")
    wait_for(lambda: approved_commands() == [] and state()["approvedCommands"] == 0, "confirmed removal")
    assert ipc("foamy.notifications", "removeApprovedCommand", json.dumps({"argv": image_argv})) == "missing"

    # The built-in commands (README "Always-allowed commands"): allowed with
    # no file, by exact argv only, removable for good, back with Always allow,
    # never while the file is rejected; no IPC call or setting adds one. The
    # first-run notices' terminal commands are not built in.
    preset_marker = base / "preset.txt"
    for name in ("omarchy-menu-keybindings", "omarchy-launch-floating-terminal-with-presentation"):
        (bin_dir / name).write_text('#!/bin/sh\necho "$0 $*" >> ' + str(preset_marker) + "\n")
        (bin_dir / name).chmod(0o755)
    keys = ["omarchy-menu-keybindings"]
    update = ["omarchy-launch-floating-terminal-with-presentation", "omarchy-update"]
    presets = [
        keys,
        ["omarchy-shell", "shell", "toggle", "omarchy.network"],
        ["omarchy", "menu", "summon", "setup.default.agent"],
    ]

    def listed():
        """The list Settings shows: what was last read; this call reads the file again."""
        return json.loads(ipc("foamy.notifications", "approvedCommands"))

    approvals_file.unlink()
    wait_for(
        lambda: listed()["state"] == "ready" and approved_commands(True) == presets,
        "a new install allows every built-in command",
    )
    assert approved_commands() == []

    def click(argv, summary):
        sent, key = screenshot(summary, argv)
        ipc("notifications", "invokeLast")
        return key

    def runs_without_asking(argv, summary):
        preset_marker.unlink(missing_ok=True)
        click(argv, summary)
        wait_for(lambda: preset_marker.exists() and state()["popups"] == 0 and not state()["busy"], summary + " runs")
        assert state()["approval"] is None, summary

    def asks(argv, summary):
        preset_marker.unlink(missing_ok=True)
        key = click(argv, summary)
        wait_for(lambda: state()["approval"] and state()["approval"]["key"] == key, summary + " asks")
        answer_approval("decline")
        wait_for(lambda: state()["approval"] is None, summary + " declined")
        time.sleep(0.3)
        assert not preset_marker.exists(), summary + " ran"
        ipc("notifications", "dismissAll")
        wait_for(lambda: state()["popups"] == 0 and not state()["busy"], summary + " cleared")

    runs_without_asking(keys, "Keybindings")
    assert preset_marker.read_text().split() == [str(bin_dir / keys[0])]
    for argv, why in (
        (update, "the update terminal of the first-run notice"),
        (update[:1] + ["omarchy-setup-security-fingerprint"], "the fingerprint terminal"),
        (keys + ["--all"], "one more element"),
        (["omarchy-shell", "shell", "toggle"], "a built-in without its last element"),
        (["omarchy-shell", "shell", "toggle", "omarchy.wifi"], "one element differs"),
    ):
        asks(argv, "Not built in: " + why)
    # Removed in Settings: asks from now on, also once the file is read again
    # (as at a restart); the removal is in the file.
    assert ipc("foamy.notifications", "removeApprovedCommand", json.dumps({"argv": keys})) == "pending"
    # The IPC call answers before the helper wrote the file.
    wait_for(
        lambda: approvals_file.exists() and json.loads(approvals_file.read_text()).get("removedPresets") == [keys],
        "the removal is saved",
    )
    wait_for(lambda: keys not in approved_commands(True) and len(approved_commands(True)) == 2, "listed as removed")
    asks(keys, "A removed built-in")
    replace_approvals(approvals_file.read_text())
    asks(keys, "A removed built-in, written again")
    # Neither a setting nor an IPC call brings it back or adds one.
    cfg = json.loads((config / "shell.json").read_text())
    plugin = cfg["plugins"][0]
    plugin.update(
        {"approvedCommands": [keys, image_argv], "removedPresets": [], "presets": [image_argv], "maxVisible": 4}
    )
    (config / "shell.json").write_text(json.dumps(cfg))
    wait_for(lambda: state()["settings"]["maxVisible"] == 4, "settings read")
    asks(keys, "A removed built-in after a settings write")
    asks(image_argv, "A command a setting names")
    for name in ("approvedCommands", "removedPresets", "presets"):
        del plugin[name]
    plugin["maxVisible"] = 3
    (config / "shell.json").write_text(json.dumps(cfg))
    wait_for(lambda: state()["settings"]["maxVisible"] == 3, "settings restored")
    shown = subprocess.run(
        ["qs", "ipc", "-n", "-p", str(app), "show"], env=env, capture_output=True, text=True, timeout=10
    ).stdout
    calls = shown.split("target foamy.notifications")[1].split("target ")[0]
    approval_calls = sorted(set(re.findall(r"function (\w*[Aa]pprov\w*)\(", calls)))
    assert approval_calls == [
        "approvedCommands",
        "invokeCenterActionWithApproval",
        "invokeDefaultWithApproval",
        "removeApprovedCommand",
    ], approval_calls
    # Always allow in the prompt brings it back.
    preset_marker.unlink(missing_ok=True)
    click(keys, "Keybindings again")
    answer_approval("always")
    wait_for(lambda: preset_marker.exists() and state()["popups"] == 0, "Always allow runs a removed built-in")
    wait_for(lambda: "removedPresets" not in json.loads(approvals_file.read_text()), "the built-in is back")
    wait_for(lambda: approved_commands() == [] and approved_commands(True) == presets, "listed again")
    runs_without_asking(keys, "Keybindings, back")
    # A rejected file: every command asks, the built-ins too.
    replace_approvals("{broken")
    asks(keys, "A built-in while the file is rejected")
    # A misspelt key is no silent no-op: the file is rejected.
    replace_approvals(json.dumps({"version": 1, "commands": [], "removedPreset": [keys]}))
    asks(keys, "A built-in with a misspelt key in the file")
    wait_for(lambda: listed()["state"] == "unreadable", "a misspelt key is reported")

    # The user's own edit of the file (README "Editing the list by hand"):
    # written by hand, the next click uses it; a plausible mistake is
    # rejected with the documented message, and every command asks.
    approvals_file.unlink()
    approvals_file.write_text('{"version": 1, "commands": [' + json.dumps(image_argv) + "]}\n")
    click_runs("Hand-approved")
    wait_for(lambda: listed()["state"] == "ready" and approved_commands() == [image_argv], "a hand edit is listed")
    for wrong, why in (
        ('{"version": 1, "commands": [' + json.dumps(image_argv) + ",]}", "a trailing comma"),
        ('{"version": 1, "commands": [' + json.dumps(" ".join(image_argv)) + "]}", "a command as one string"),
        ('{"version": 1, "commands": [' + json.dumps(image_argv) + "]}", "a file others may write"),
    ):
        approvals_file.write_text(wrong)
        approvals_file.chmod(0o666 if why == "a file others may write" else 0o600)
        click_asks("Hand-approved, " + why)
        wait_for(lambda: listed()["state"] == "unreadable", why + " is reported")
        assert listed()["error"] == "Cannot read the always-allowed commands; none are allowed", listed()
        assert listed()["commands"] == [], listed()
        approvals_file.chmod(0o600)
    approvals_file.unlink()
    wait_for(lambda: listed()["state"] == "ready" and approved_commands() == [], "no file again")
    print("PASS: a sender's command runs only after Run once or Always allow; Cancel, replace and close run nothing")
    print(
        "PASS: built-in commands run by exact argv, stay removed across reads, return with Always allow and ask while the file is rejected; a hand-edited file approves and a mistaken one is rejected"
    )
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
        editor.write_text('#!/bin/sh\nprintf "%s" "$1" > ' + str(editor_marker) + "\nsleep 1\n")
        editor.chmod(0o755)
        spaced_image = base / "screenshot with spaces.png"
        shutil.copy(image, spaced_image)
        for mode in ["visible", "history", "reload", "missing", "launch-failure"]:
            editor_marker.unlink(missing_ok=True)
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
            # Within 24 h the live command still runs from the center, like the
            # popup ('history'); a reload releases it, and the center's fixed
            # opener (with its failure feedback) takes over.
            if mode in ["reload", "missing", "launch-failure"]:
                process.stop()
                process = hostenv.ProcessGroup(
                    ["quickshell", "-p", str(app), "--no-color"], env=env, stdout=log, stderr=log
                )
                wait_for(
                    lambda: json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 1,
                    "screenshot survives shell reload",
                )
                assert ipc("foamy.notifications", "invokeDefault", key) == "unavailable"
                assert ipc("foamy.notifications", "centerActions") == "{}", "a reload must release live commands"
            if mode == "missing":
                spaced_image.unlink()
            if mode == "launch-failure":
                editor.write_text("#!/bin/sh\nexit 3\n")
            ipc("foamy.notification-center.test", "focus", key)
            if mode in ["visible", "history"]:
                # The live command asks first. Foamy answers "checking" (its
                # helper decides), so the center makes way for the prompt like
                # after a run: no message, and the entry stays.
                wait_for(
                    lambda key=key: state()["approval"] and state()["approval"]["key"] == key,
                    "center click asks " + mode,
                )
                center = json.loads(ipc("foamy.notification-center.test", "state"))
                assert center["entries"] == 1 and not center["focusError"], center
                assert not editor_marker.exists(), "an unapproved command ran from the center"
                answer_approval("once")
            if mode in ["missing", "launch-failure"]:
                wait_for(
                    lambda: bool(json.loads(ipc("foamy.notification-center.test", "state"))["focusError"]),
                    "screenshot launch failure reports feedback",
                )
                assert json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 1, (
                    "failed screenshot launch lost history"
                )
                shutil.copy(image, spaced_image)
                editor.write_text('#!/bin/sh\nprintf "%s" "$1" > ' + str(editor_marker) + "\nsleep 1\n")
                ipc("foamy.notification-center.test", "focus", key)
            wait_for(
                lambda: (
                    editor_marker.exists()
                    and json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 0
                ),
                "center launches screenshot editor " + mode,
            )
            assert editor_marker.read_text() == str(spaced_image), "center changed screenshot filename"
            wait_for(lambda: state()["popups"] == 0 and not state()["busy"], "screenshot cleanup " + mode)
    if CENTER:
        # Omarchy click commands and --action buttons stay pressable from the
        # center after the popup (in Foamy's memory only); a press runs once.
        button_marker = base / "button.txt"
        button = bin_dir / "button-stub"
        button.write_text('#!/bin/sh\nprintf "%s" "$1" > ' + str(button_marker) + "\n")
        button.chmod(0o755)

        def send_buttons(summary):
            hints = (
                "{'urgency': <byte 1>, 'omarchy-exec-argv': <'"
                + json.dumps(["button-stub", "click"])
                + "'>, 'omarchy-actions': <'"
                + json.dumps(
                    [
                        {"label": "View in Zendesk", "argv": ["button-stub", "view"]},
                        {"label": "Mark as read", "argv": ["button-stub", "read"]},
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
                    "0",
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
        assert json.loads(ipc("foamy.notifications", "centerActions")) == {key: ["View in Zendesk", "Mark as read"]}
        ipc("foamy.notification-center.store", "peerChanged", "actions")
        wait_for(
            lambda: (
                json.loads(ipc("foamy.notification-center.test", "liveActions"))
                == {key: ["View in Zendesk", "Mark as read"]}
            ),
            "center reads the live buttons",
        )
        ipc("foamy.notification-center.test", "press", key, "1")
        # A button's command asks first, like a click; the center keeps the entry.
        wait_for(lambda: state()["approval"] and state()["approval"]["key"] == key, "center button asks")
        for name, answer in (("invokeCenterAction", "invoked"), ("invokeCenterActionWithApproval", "checking")):
            assert ipc("foamy.notifications", name, key, "1") == answer, name
            wait_for(lambda: not state()["checking"], name + ": the helper answered")
            assert state()["approval"] and state()["approval"]["key"] == key, (name, state()["approval"])
        assert not button_marker.exists() and json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 1
        answer_approval("once")
        wait_for(
            lambda: (
                button_marker.exists() and json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 0
            ),
            "center button runs once and clears the entry",
        )
        assert button_marker.read_text() == "read"
        wait_for(
            lambda: ipc("foamy.notifications", "centerActions") == "{}" and state()["retainedActions"] == 0,
            "pressed buttons are released",
        )
        button_marker.unlink()
        key = send_buttons("Click")
        ipc("foamy.notification-center.test", "focus", key)
        answer_approval("once")
        wait_for(
            lambda: (
                button_marker.exists() and json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 0
            ),
            "center click runs the live click command",
        )
        assert button_marker.read_text() == "click"
        # Do Not Disturb hides cards, not the prompt the user's own click opened.
        button_marker.unlink()
        key = send_buttons("Quiet")
        ipc("notifications", "setDnd", "on")
        wait_for(lambda: state()["doNotDisturb"], "DND on")
        ipc("foamy.notification-center.test", "focus", key)
        wait_for(
            lambda: state()["approval"] and state()["approval"]["screen"] == "TEST-1", "the prompt shows during DND"
        )
        answer_approval("once")
        wait_for(lambda: button_marker.exists(), "a command approved during DND runs")
        # Still silenced: a notification that only the center holds asks from
        # there, and its prompt closes when the sender reuses its id, with
        # nothing run. Quickshell writes a replaces_id update onto the object
        # it holds (refreshPopup), so this is the path a reuse takes.
        button_marker.unlink()

        def silenced_send(summary, replaces):
            hints = (
                "{'urgency': <byte 1>, 'omarchy-exec-argv': <'"
                + json.dumps(["button-stub", "reused"])
                + "'>, 'omarchy-actions': <'"
                + json.dumps([{"label": "Open", "argv": ["button-stub", "reused"]}])
                + "'>}"
            )
            sent = subprocess.run(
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
                    str(replaces),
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
                capture_output=True,
                text=True,
            ).stdout
            return int(sent.strip().strip("(),").split()[-1])

        before = set(json.loads(ipc("foamy.notifications", "centerActions")))
        silenced = silenced_send("Silenced", 0)
        wait_for(
            lambda: len(set(json.loads(ipc("foamy.notifications", "centerActions"))) - before) == 1,
            "the silenced notification's buttons are retained",
        )
        key = (set(json.loads(ipc("foamy.notifications", "centerActions"))) - before).pop()
        assert state()["popups"] == 0, state()
        ipc("foamy.notification-center.test", "focus", key)
        wait_for(lambda: state()["approval"] and state()["approval"]["key"] == key, "the retained entry asks")
        silenced_send("Silenced again", silenced)
        wait_for(lambda: state()["approval"] is None, "a reused id closes the retained entry's prompt")
        time.sleep(0.3)
        assert not button_marker.exists() and state()["popups"] == 0, state()
        ipc("foamy.notification-center.test", "clear")
        wait_for(
            lambda: json.loads(ipc("foamy.notification-center.test", "state"))["entries"] == 0,
            "clear the silenced notifications",
        )
        ipc("notifications", "setDnd", "off")
        wait_for(lambda: not state()["doNotDisturb"], "DND off")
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
            lambda: json.loads(ipc("foamy.notification-center.test", "liveActions")).get(key) == ["Mark read"],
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
