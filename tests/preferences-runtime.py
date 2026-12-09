"""Save center preferences through the host API (shell.updateEntryInline), offscreen.

The fake shell stores exactly what the host's updateEntryInline would: {id, ...settings}
replaces the plugins[] entry, and an unchanged entry returns false without writing.
XDG_CONFIG_HOME points at a decoy, because the host always reads ~/.config.
"""

import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import testhost
from testhost import hostenv

testhost.session(__file__, 60)
source = Path(__file__).resolve().parents[1]
base = Path(tempfile.mkdtemp(prefix="foamy-preferences-runtime-"))
app = base / "app"
app.mkdir()
home = base / "home"
home.mkdir()
runtime = base / "runtime"
runtime.mkdir(mode=0o700)
for name in ["Commons", "Ui"]:
    (app / name).symlink_to(hostenv.root() / "shell" / name, target_is_directory=True)
shutil.copytree(source, app / "plugin", ignore=shutil.ignore_patterns(".git", "__pycache__"))
# Hold the new Loader before migration/read while its IPC interface is available.
worker = app / "plugin/bin" / os.uname().machine / "foamy-notifications-helper"
worker.rename(worker.with_suffix(".real"))
worker.write_text(
    '#!/bin/sh\nif [ "$1" = serve ]; then while [ -f "$HOME/hold-read" ]; do sleep 0.02; done; fi\n'
    'if [ "$1" = settings-save ] && [ -f "$HOME/bad-save-reply" ]; then cat >/dev/null; cat "$HOME/bad-save-reply"; exit 0; fi\n'
    'exec "$0.real" "$@"\n'
)
worker.chmod(0o755)
service = (source / "Service.qml").read_text()
# Empty path leaves the real FileView idle until the fixture supplies shell.json.
service = service.replace(
    'path: service.home + "/.config/omarchy/shell.json"',
    'path: service.shell.holdConfig ? "" : service.home + "/.config/omarchy/shell.json"',
)
(app / "plugin/Service.qml").write_text(service[: service.index("  Variants {")] + "}\n")
(app / "shell.qml").write_text("""import QtQuick
import Quickshell
import Quickshell.Io
import "plugin" as Plugin
ShellRoot {
 FileView { id: hostConfig; path: Quickshell.env("HOME") + "/.config/omarchy/shell.json"; watchChanges: true; onFileChanged: reload() }
 QtObject {
  id: fakeShell
  property bool refuse: false
  property bool holdConfig: false
  property int writes: 0
  function updateEntryInline(id, settings) {
   if (refuse || id !== "foamy.notifications") return false
   var config = JSON.parse(hostConfig.text()), dirty = false
   config.plugins.forEach(function(entry, index) {
    if (entry.id !== id) return
    var next = {id: id}
    for (var key in settings) if (key !== "id") next[key] = settings[key]
    if (JSON.stringify(entry) !== JSON.stringify(next)) { config.plugins[index] = next; dirty = true }
   })
   if (!dirty) return false
   writes++
   hostConfig.setText(JSON.stringify(config, null, 2) + "\\n")
   return true
  }
 }
 Loader { id: loader; sourceComponent: Component { Plugin.Service { shell: fakeShell } } }
 property var notifications: loader.item
 property var shownTitles: []
 Connections {
  target: notifications
  function onDisplayGroupsChanged() {
   for (var group of notifications.displayGroups) shownTitles.push(group.summary)
  }
 }
 Timer { id: settle; interval: 350 }

 IpcHandler { target: "preferences-test"
  function holdConfig(on: bool): void { fakeShell.holdConfig = on }
  function wasShown(title: string): bool { return shownTitles.includes(title) }
  function refuse(on: bool): void { fakeShell.refuse = on }
  function detach(): void { notifications.shell = null }
  function storeReady(): bool { return notifications !== null && notifications.storeReady }
  function enableService(on: bool): void { loader.active = on }
  function disableDndAndUnload(): void {
   notifications.setDoNotDisturb(false)
   loader.active = false
  }
  function expireSnooze(): void {
   // Start the normal expiry timer with an elapsed synthetic deadline.
   notifications.quietNow = 0
   notifications.snoozes = {"app:Chat": 1}
  }
  function beginSettle(): void { settle.restart() }
  function settled(): bool { return !settle.running }
  function lastError(): string { return notifications.lastError }

  property var observedWriter: null
  property var normalCommand: null
  function allowWriterLaunch(allow: bool): void {
   var writer = notifications.settingsWriter
   if (!allow) normalCommand = writer.proc.command
   writer.proc.command = allow ? normalCommand : [Quickshell.env("HOME") + "/unavailable-wrapper"]
  }
  function overflowSnoozes(): string {
   // At least 257 distinct sources in one pending batch: more than the writer accepts.
   // Clear first: at most 128 sources can be snoozed at once.
   var replies = [notifications.resumeSnoozes("")]
   for (var round = 0; round < 3; round++) {
    for (var i = 0; i < (round < 2 ? 128 : 1); i++) replies.push(notifications.snoozeSource("app:Overflow" + round + "-" + i, 15))
    replies.push(notifications.resumeSnoozes(""))
   }
   return replies.every(function(reply) { return reply === "ok" }) ? "ok" : JSON.stringify(replies)
  }
  function holdWriter(hold: bool): void {
   // The real helper runs after the test removes the gate file; the writer is shared across reloads.
   var writer = notifications.settingsWriter
   observedWriter = writer
   if (hold) normalCommand = writer.proc.command
   writer.proc.command = hold ? [Quickshell.env("HOME") + "/hold-writer"].concat(normalCommand) : normalCommand
  }
  function writerBusy(): bool { return (observedWriter || notifications.settingsWriter).busy }
  function writerRunning(): bool { return notifications.settingsWriter.proc.running }
  function writes(): int { return fakeShell.writes }
  // omarchy-shell calls the service's peer IPC still has in flight (its "running" count).
  function peerCalls(): int {
   for (var i = 0; i < notifications.resources.length; i++) {
    var o = notifications.resources[i]
    if (o && typeof o.call === "function" && o.limit !== undefined) return o.running
   }
   return -1
  }
 }
}""")
config = home / ".config/omarchy"
config.mkdir(parents=True)
stored = {
    "version": 1,
    "bar": {"layout": {"right": [{"id": "foamy.notification-center", "compact": False}]}},
    "plugins": [
        {"id": "other.service", "value": 7},
        {"id": "foamy.notifications", "browserGrouping": "none", "custom": "preserve"},
    ],
}
(config / "shell.json").write_text(json.dumps(stored))
decoy = base / "xdg/omarchy"
decoy.mkdir(parents=True)
(decoy / "shell.json").write_text(
    json.dumps({"plugins": [{"id": "foamy.notifications", "compact": False, "normalTimeoutSec": 99}]})
)
env = dict(
    os.environ,
    HOME=str(home),
    XDG_CONFIG_HOME=str(base / "xdg"),
    XDG_STATE_HOME=str(home / ".local/state"),
    XDG_RUNTIME_DIR=str(runtime),
    QT_QPA_PLATFORM="offscreen",
    QT_QUICK_BACKEND="software",
    QT_QPA_PLATFORMTHEME="basic",
)
for key in ["DISPLAY", "WAYLAND_DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE"]:
    env.pop(key, None)
# Host QML/data only: OMARCHY_PATH exposes shell/ and default/; omarchy-* are stubs.
testhost.make(base, app, env, session_bus=os.environ["DBUS_SESSION_BUS_ADDRESS"])
log = (base / "runtime.log").open("w")
proc = None


gate = base / "writer-gate"
hold_writer = home / "hold-writer"
hold_writer.write_text(f'#!/bin/bash\nwhile [[ -e "{gate}" ]]; do sleep 0.05; done\nexec "$@"\n')
hold_writer.chmod(0o755)


def ipc(target, *args):
    return subprocess.check_output(
        ["qs", "ipc", "-n", "-p", str(app), "call", target, *args],
        env=env,
        text=True,
        timeout=10,
        stderr=subprocess.DEVNULL,
    ).strip()


def preferences():
    return json.loads(ipc("foamy.notifications", "preferences"))


def notify_chat(summary):
    subprocess.run(["notify-send", "-a", "Chat", summary], env=env, check=True, timeout=5)


def popup_count():
    return json.loads(ipc("foamy.notifications", "state"))["popups"]


def entry():
    return [p for p in json.loads((config / "shell.json").read_text())["plugins"] if p["id"] == "foamy.notifications"][
        0
    ]


def wait(fn, seconds=5, label="condition"):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if fn():
                return
        except (ValueError, subprocess.SubprocessError):
            pass
        time.sleep(0.05)
    # Name the failed check before the long runtime log.
    raise AssertionError("timed out: " + label + "\n" + (base / "runtime.log").read_text())


def center_pokes():
    # The center is told through omarchy-shell, which the test host logs.
    return sum(
        line.endswith(" foamy.notification-center.store peerChanged preferences") for line in hostenv.calls(base)
    )


def refused_on(changed, loaded, expected):
    # The service must have read the new file before the save, or it would judge the old one.
    (config / "shell.json").write_text(json.dumps(changed))
    wait(lambda: loaded(preferences()["settings"]), label="the service read the changed shell.json")
    before, writes = (config / "shell.json").read_bytes(), int(ipc("preferences-test", "writes"))
    assert save("showImages", False) == expected, preferences()
    assert (config / "shell.json").read_bytes() == before and int(ipc("preferences-test", "writes")) == writes, (
        "a refused save changed shell.json"
    )


def save(key, value):
    # Leading space: JSON stays out of the IPC CLI's option parser, as the center sends it.
    assert ipc("foamy.notifications", "setPreference", key, " " + json.dumps(value)) == "saving"
    wait(lambda: not preferences()["saving"])
    return preferences()["saveError"]


def edit_and_unload():
    ipc("notifications", "setDnd", "on")
    ipc("notifications", "snoozeAll", "15")
    # Let the service's 200 ms debounce expire before exercising QML destruction.
    ipc("preferences-test", "beginSettle")
    wait(lambda: ipc("preferences-test", "settled") == "true")
    ipc("preferences-test", "enableService", "false")


def enable_service():
    ipc("preferences-test", "enableService", "true")
    wait(lambda: ipc("preferences-test", "storeReady") == "true")


def critical_at_startup(state_dir, order):
    title = "Critical startup " + order
    config_path = config / "shell.json"
    hold_read = home / "hold-read"
    ipc("preferences-test", "enableService", "false")
    if order == "missing-config":
        config_path.unlink()
    if order == "config-first":
        hold_read.touch()
    else:
        ipc("preferences-test", "holdConfig", "true")
    ipc("preferences-test", "enableService", "true")
    if order == "config-first":
        wait(lambda: preferences()["settings"]["dndSilenceCritical"], label="config arrived before state")
    else:
        wait(lambda: "app:Chat" in json.loads(ipc("notifications", "snoozes")), label="state arrived before config")
    subprocess.run(["notify-send", "-a", "notify-send", "-u", "critical", title], env=env, check=True, timeout=5)
    assert ipc("preferences-test", "wasShown", title) == "false", f"{order}: critical popup appeared too early"
    if order == "config-first":
        hold_read.unlink()
    else:
        ipc("preferences-test", "holdConfig", "false")
    if order == "missing-config":
        wait(lambda: ipc("preferences-test", "wasShown", title) == "true", label="failed config read releases delivery")
        ipc("notifications", "dismissAll")
    else:
        wait(
            lambda: any(json.loads(p.read_text())["summary"] == title for p in (state_dir / "history").glob("*.json")),
            label=order + ": saved DND and silence-critical archived the arrival",
        )
        assert ipc("preferences-test", "wasShown", title) == "false", f"{order}: archived popup flashed on screen"
    print("PASS critical notification during startup:", order)


try:
    # A failed settings migration must not let snoozing in this session create a default state file.
    legacy = Path(env["XDG_STATE_HOME"]) / "omarchy/notifications.json"
    legacy.parent.mkdir(parents=True, exist_ok=True)
    legacy.write_text(
        json.dumps({"version": 4, "dnd": True, "snoozes": {"app:Chat": int(time.time() * 1000) + 3600000}})
    )
    legacy.chmod(0)
    hold_read = home / "hold-read"
    hold_read.touch()
    proc = hostenv.ProcessGroup(["qs", "-p", str(app), "--no-color"], env=env, stdout=log, stderr=log)
    wait(lambda: ipc("notifications", "ping") == "ok", 30)
    notify_chat("Session-only startup")
    assert popup_count() == 0, "notification appeared before the failed read settled"
    hold_read.unlink()
    wait(lambda: popup_count() == 1, label="session-only startup released the notification")
    wait(lambda: ipc("preferences-test", "storeReady") == "true")
    assert ipc("notifications", "setDnd", "on") == "on"
    assert ipc("notifications", "snoozeAll", "15") == "ok"
    assert ipc("notifications", "isDnd") == "on" and "*" in json.loads(ipc("notifications", "snoozes"))
    assert ipc("notifications", "unsnooze", "*") == "ok" and json.loads(ipc("notifications", "snoozes")) == {}
    assert preferences()["settingsPersistenceError"], "session-only edits lost the persistence warning"
    edit_and_unload()
    proc.stop()
    proc = None
    state = Path(env["XDG_STATE_HOME"]) / "foamy-notifications/state.json"
    assert not state.exists(), "starting with unreadable legacy settings published defaults"
    legacy.chmod(0o600)
    proc = hostenv.ProcessGroup(["qs", "-p", str(app), "--no-color"], env=env, stdout=log, stderr=log)
    wait(lambda: ipc("notifications", "ping") == "ok", 30)
    wait(lambda: ipc("notifications", "dndState") == "on", label="restored legacy DND")
    assert "app:Chat" in json.loads(ipc("notifications", "snoozes"))
    ipc("preferences-test", "enableService", "false")
    quiet_config = json.loads(json.dumps(stored))
    quiet_config["plugins"][1]["dndSilenceCritical"] = True
    (config / "shell.json").write_text(json.dumps(quiet_config))
    for order in ("state-first", "config-first", "missing-config"):
        critical_at_startup(state.parent, order)
    ipc("preferences-test", "enableService", "false")
    (config / "shell.json").write_text(json.dumps(stored))
    original = state.read_bytes()
    enable_service()
    wait(lambda: "app:Chat" in json.loads(ipc("notifications", "snoozes")), label="loaded settings")
    # A newer settings save while this service is running must survive expiry and unload.
    updated = json.dumps({"version": 5, "dnd": False, "snoozes": {}}).encode()
    replacement = base / "new-settings.json"
    replacement.write_bytes(updated)
    replacement.replace(state)
    ipc("preferences-test", "expireSnooze")
    wait(lambda: not json.loads(ipc("notifications", "snoozes")), label="snooze expired")
    ipc("preferences-test", "enableService", "false")
    assert state.read_bytes() == updated, "snooze expiry replaced a newer settings save"
    managed = base / "managed-state.json"
    state.unlink()
    state.symlink_to(managed)
    enable_service()
    managed.write_bytes(original)
    edit_and_unload()
    assert state.is_symlink() and managed.read_bytes() == original, "overwrote settings that became available later"
    for invalid in [
        b"{bad json",
        b"[]",
        b"",
        b'{"title":"Meeting agenda"}',
        b'{"version":6,"dnd":true,"snoozes":{}}',
    ]:
        managed.write_bytes(invalid)
        enable_service()
        wait(
            lambda: ipc("preferences-test", "lastError") == "Could not read notification settings",
            label="refused unreadable or unrecognized settings",
        )
        edit_and_unload()
        assert managed.read_bytes() == invalid, "replaced unreadable settings"
    annotated = json.loads(original)
    annotated["notes"] = "keep"
    annotated["snoozes"]["future:calendar"] = {"label": "Meeting"}
    managed.write_text(json.dumps(annotated))
    enable_service()
    wait(lambda: ipc("notifications", "dndState") == "on", label="restored linked DND")
    assert "app:Chat" in json.loads(ipc("notifications", "snoozes"))
    # A user edit immediately before unload must still reach the linked file.
    ipc("preferences-test", "disableDndAndUnload")
    wait(lambda: json.loads(managed.read_text())["dnd"] is False, label="saved pending DND change on unload")
    updated = json.loads(managed.read_text())
    assert updated["snoozes"] == annotated["snoozes"] and updated["notes"] == "keep"
    enable_service()
    wait(lambda: "app:Chat" in json.loads(ipc("notifications", "snoozes")), label="loaded managed settings")
    ipc("preferences-test", "allowWriterLaunch", "false")
    ipc("notifications", "setDnd", "on")
    wait(lambda: ipc("preferences-test", "writerBusy") == "false", label="failed launch settles pending settings")
    failure = "Notification settings could not be saved. Check the settings file and reload the service."
    assert preferences().get("settingsPersistenceError") == failure
    assert json.loads(managed.read_text()) == updated
    ipc("preferences-test", "allowWriterLaunch", "true")
    ipc("preferences-test", "enableService", "false")
    enable_service()
    assert preferences()["settingsPersistenceError"] == "" and ipc("notifications", "dndState") == "off"
    # A successful exit with a malformed receipt cannot confirm persistence.
    bad_reply = home / "bad-save-reply"
    bad_reply.write_text(json.dumps({"revision": ["not-a-revision"]}))
    ipc("notifications", "setDnd", "on")
    wait(lambda: ipc("preferences-test", "writerBusy") == "false", label="malformed receipt settles the writer")
    assert preferences()["settingsPersistenceError"] == failure, "malformed settings receipt confirmed a save"
    assert json.loads(managed.read_text()) == updated
    bad_reply.unlink()
    ipc("preferences-test", "enableService", "false")
    enable_service()
    newer = base / "new-managed.json"
    newer.write_bytes(managed.read_bytes())
    other_link = state.with_name("new-link")
    other_link.symlink_to(newer)
    pokes = center_pokes()
    # Another settings operation holds the daemon lock while this save starts.
    with (state.parent / "settings.lock").open() as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        ipc("notifications", "setDnd", "on")
        wait(lambda: ipc("preferences-test", "writerRunning") == "true", label="conditional save in flight")
        other_link.replace(state)
    wait(
        lambda: "Could not save notification settings" in ipc("preferences-test", "lastError"),
        label="reported changed settings",
    )
    assert (
        state.is_symlink() and json.loads(newer.read_text()) == updated and json.loads(managed.read_text()) == updated
    )
    wait(lambda: center_pokes() > pokes, label="Center heard the settings failure")
    assert preferences()["settingsPersistenceError"] == failure
    ipc("notifications", "snoozeAll", "15")
    assert preferences()["settingsPersistenceError"] == failure, "a later edit hid the unsaved settings"
    assert json.loads(newer.read_text()) == updated
    pokes = center_pokes()
    ipc("preferences-test", "enableService", "false")
    enable_service()
    wait(
        lambda: center_pokes() > pokes and preferences()["settingsPersistenceError"] == "",
        label="Center heard recovery",
    )
    loading = "error: Notification settings are loading. Try again."
    # A writer can fail while no Loader exists, or while its successor is loading.
    for replacement_active in (False, True):
        gate.touch()
        ipc("preferences-test", "holdWriter", "true")
        assert ipc("notifications", "setDnd", "on") == "on"
        wait(lambda: ipc("preferences-test", "writerRunning") == "true", label="held save before unload")
        ipc("preferences-test", "enableService", "false")
        hold_read = home / "hold-read"
        hold_read.touch()
        newer.write_bytes(newer.read_bytes() + b" ")
        if replacement_active:
            ipc("preferences-test", "enableService", "true")
            wait(lambda: ipc("notifications", "ping") == "ok")
        gate.unlink()
        wait(lambda: ipc("preferences-test", "writerBusy") == "false", label="detached save finished")
        if not replacement_active:
            ipc("preferences-test", "enableService", "true")
            wait(lambda: ipc("notifications", "ping") == "ok")
        assert preferences()["settingsPersistenceError"] == failure, "detached save failure went unreported"
        assert ipc("notifications", "setDnd", "on") == loading
        hold_read.unlink()
        wait(
            lambda: ipc("preferences-test", "storeReady") == "true" and not preferences()["settingsPersistenceError"],
            label="valid read recovered after detached save failure",
        )
        assert ipc("notifications", "dndState") == "off"
        ipc("preferences-test", "holdWriter", "false")
    # A save still running when the service reloads belongs to the edit: the next
    # service refuses edits until it has read the state that save wrote.
    assert ipc("notifications", "setDnd", "on") == "on"
    wait(lambda: ipc("preferences-test", "writerBusy") == "false", label="DND saved before the held write")
    gate.touch()
    ipc("preferences-test", "holdWriter", "true")
    assert ipc("notifications", "setDnd", "off") == "off"
    wait(lambda: ipc("preferences-test", "writerRunning") == "true", label="save in flight before reload")
    ipc("preferences-test", "enableService", "false")
    stamp = int(time.time() * 1000)
    popup_file = state.parent / "popups" / f"{stamp}-991.json"
    title = "Restored snoozed chat"
    popup_file.write_text(json.dumps(dict(timestamp=stamp, originalId=991, app="Chat", summary=title, queued=True)))
    enable_service()
    assert ipc("preferences-test", "wasShown", title) == "false", "waiting popup showed while the writer was held"
    assert ipc("notifications", "setDnd", "on") == loading, "accepted an edit before the earlier save settled"
    gate.unlink()
    wait(lambda: "app:Chat" in json.loads(ipc("notifications", "snoozes")), label="read after the held save")
    assert ipc("notifications", "dndState") == "off"
    assert json.loads(newer.read_text())["dnd"] is False and preferences()["settingsPersistenceError"] == ""
    wait(lambda: (state.parent / "history" / popup_file.name).exists(), label="restored waiting card archived")
    assert not popup_file.exists() and ipc("preferences-test", "wasShown", title) == "false"
    print("PASS restored waiting notification went to history after the held writer settled, with DND off")
    assert ipc("notifications", "setDnd", "on") == "on"
    wait(lambda: ipc("preferences-test", "writerBusy") == "false", label="DND restored before the refusal test")
    # A refusal while an earlier save runs makes later edits session-only. The
    # earlier save's success must not hide that warning or re-enable saving.
    gate.touch()
    assert ipc("notifications", "setDnd", "off") == "off"
    wait(lambda: ipc("preferences-test", "writerRunning") == "true", label="earlier save in flight")
    assert ipc("preferences-test", "overflowSnoozes") == "ok"
    wait(
        lambda: "Could not save notification settings" in ipc("preferences-test", "lastError"),
        label="reported the refused batch",
    )
    gate.unlink()
    wait(lambda: ipc("preferences-test", "writerBusy") == "false", label="earlier save finished")
    assert json.loads(newer.read_text()) == updated, "the earlier save did not land or the refused batch did"
    assert preferences()["settingsPersistenceError"] == failure, "an earlier save's success hid a newer refusal"
    assert ipc("notifications", "setDnd", "on") == "on"
    ipc("preferences-test", "beginSettle")
    wait(lambda: ipc("preferences-test", "settled") == "true")
    assert ipc("preferences-test", "writerBusy") == "false" and json.loads(newer.read_text()) == updated, (
        "a session-only edit was saved"
    )
    ipc("preferences-test", "holdWriter", "false")
    saved = newer.read_bytes()
    history = state.parent / "history"
    for valid in (False, True):
        ipc("preferences-test", "enableService", "false")
        newer.write_bytes(saved if valid else b"unrecognized settings")
        hold_read = home / "hold-read"
        hold_read.touch()
        ipc("preferences-test", "enableService", "true")
        wait(lambda: ipc("notifications", "ping") == "ok")
        assert ipc("notifications", "setDnd", "off") == loading
        assert preferences()["settingsPersistenceError"] == failure, "reload hid the warning before reading settings"
        if valid:
            notify_chat("Snoozed at startup")
            assert popup_count() == 0, "snoozed notification appeared before settings loaded"
        hold_read.unlink()
        wait(lambda: ipc("preferences-test", "storeReady") == "true")
        if valid:
            wait(lambda: preferences()["settingsPersistenceError"] == "", label="confirmed recovery")
            wait(
                lambda: any(
                    json.loads(path.read_text())["summary"] == "Snoozed at startup" for path in history.glob("*.json")
                ),
                label="startup sender snooze applied to history",
            )
            assert popup_count() == 0
        else:
            wait(lambda: ipc("preferences-test", "lastError") == "Could not read notification settings")
            assert preferences()["settingsPersistenceError"] == failure, "failed reload cleared the warning"
    assert ipc("notifications", "dndState") == "off"
    wait(lambda: preferences()["settings"]["normalTimeoutSec"] == 8)
    assert preferences()["settings"]["compact"] is True, "read the XDG_CONFIG_HOME decoy"
    # The full raw entry is written: unknown keys stay, defaults are not filled in.
    assert save("compact", False) == ""
    assert entry() == {
        "id": "foamy.notifications",
        "browserGrouping": "none",
        "custom": "preserve",
        "compact": False,
    }, entry()
    assert json.loads((config / "shell.json").read_text())["plugins"][0] == stored["plugins"][0]
    wait(lambda: preferences()["settings"]["compact"] is False)
    good_config = (config / "shell.json").read_text()
    (config / "shell.json").write_text('{"plugins":{}}')
    wait(lambda: json.loads(ipc("foamy.notifications", "state"))["configError"], label="rejected malformed plugins")
    assert preferences()["settings"]["compact"] is False
    (config / "shell.json").write_text(good_config)
    wait(lambda: not json.loads(ipc("foamy.notifications", "state"))["configError"], label="accepted repaired config")
    # Enabling duplicate grouping lifts the legacy browser override.
    assert save("groupDuplicates", True) == ""
    assert entry()["groupDuplicates"] is True and entry()["browserGrouping"] == "browser", entry()
    # The service reloads the written file and pokes the center for it; wait for
    # that reload, so its poke cannot land in the refused-save count below.
    wait(
        lambda: preferences()["settings"]["browserGrouping"] == "browser",
        label="the service reloaded the grouping save",
    )
    # An unchanged value is stored already: the host reports no change, the save succeeds.
    writes = int(ipc("preferences-test", "writes"))
    assert save("compact", False) == ""
    assert int(ipc("preferences-test", "writes")) == writes
    assert ipc("foamy.notifications", "setPreference", "normalTimeoutSec", " 0") == "error: invalid value"
    assert ipc("foamy.notifications", "setPreference", "browserGrouping", ' "none"') == "error: unknown setting"
    before = (config / "shell.json").read_text()
    # The center shows "saving" until it is told the result, so it is told about
    # a refused save too, once (nothing is written, so no reload tells it either).
    wait(lambda: int(ipc("preferences-test", "peerCalls")) == 0, label="no center call in flight")
    pokes = center_pokes()
    ipc("preferences-test", "refuse", "true")
    assert save("showImages", False) == "Could not save the setting"
    ipc("preferences-test", "refuse", "false")
    assert (config / "shell.json").read_text() == before
    wait(
        lambda: center_pokes() > pokes and int(ipc("preferences-test", "peerCalls")) == 0,
        label="the center heard the refused save",
    )
    assert center_pokes() == pokes + 1, hostenv.calls(base)
    # Saving never adds a missing entry.
    (config / "shell.json").write_text(json.dumps({**stored, "plugins": [stored["plugins"][0]]}))
    wait(lambda: preferences()["settings"]["compact"] is True)
    assert save("showImages", False) == "Foamy Notifications is not enabled"
    # Saving never enables a disabled plugin and never picks one of two entries.
    ours = {"id": "foamy.notifications", "lowTimeoutSec": 6}
    refused_on(
        {**stored, "disabledPlugins": ["foamy.notifications"], "plugins": [stored["plugins"][0], ours]},
        lambda settings: settings["lowTimeoutSec"] == 6,
        "Foamy Notifications is not enabled",
    )
    refused_on(
        {**stored, "plugins": [{**ours, "lowTimeoutSec": 7}, {**ours, "showImages": True}]},
        lambda settings: settings["lowTimeoutSec"] == 7,
        "Duplicate Foamy Notifications entries",
    )
    ipc("preferences-test", "detach")
    assert save("showImages", False) == "Omarchy cannot save plugin settings"
    print(
        "PASS DND and snooze settings wait for a save from an earlier Loader and stay session-only after a refusal an earlier save completes behind; center preferences save the full raw entry through shell.updateEntryInline; unchanged, refused, missing, disabled, duplicate and detached saves; the center hears a refused save"
    )
finally:
    if proc:
        proc.stop()
    log.close()
    print("Evidence:", base)
    hostenv.check(env, (base / "runtime.log").read_text(), testhost.calls(base))
testhost.passed(base)
