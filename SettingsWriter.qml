import QtQuick
import Quickshell.Io
import "kit/FoamyNative.js" as FoamyNative
import "NotificationLogic.js" as NotificationLogic

// A settings write belongs to the user's edit and can finish after the service Loader unloads.
QtObject {
  id: writer

  // The last confirmed read or save outlives the Loader that requested it.
  property var confirmedState: null
  property var pending: null
  property var sending: null
  property string pluginDir: ""
  readonly property bool busy: !!pending || !!sending
  signal saveFailed
  signal idle

  // The result belongs to the writer even when no Loader is listening.
  function settle(previous, revision) {
    if (!confirmedState || confirmedState.phase !== "writable" || confirmedState.revision !== previous)
      return
    if (revision) {
      confirmedState = {
        phase: "writable",
        revision: revision
      }
    } else {
      confirmedState = {
        phase: "sessionOnly",
        reason: "save"
      }
      saveFailed()
    }
  }

  function stage(dir, revision, patch) {
    if ((pending && pending.revision !== revision) || (sending && sending.revision !== revision)) {
      settle(revision, "")
      return
    }
    pluginDir = dir
    var next = pending || {
      revision: revision,
      snoozes: {}
    }
    if (patch.dnd !== undefined)
      next.dnd = patch.dnd
    Object.assign(next.snoozes, patch.snoozes || {})
    // Bound one in-flight batch and one pending batch even under repeated IPC edits.
    if (Object.keys(next.snoozes).length > 256) {
      pending = null
      settle(revision, "")
      return
    }
    pending = next
    if (!debounce.running)
      debounce.start()
  }

  function flush() {
    if (sending || !pending)
      return
    debounce.stop()
    sending = pending
    pending = null
    proc.stdinEnabled = true
    proc.running = true
  }

  function complete(code) {
    if (!sending)
      return
    var previous = sending.revision, revision = ""
    if (code === 0) {
      try {
        const saved = JSON.parse(reply.text)
        if (saved && NotificationLogic.validRevision(saved.revision))
          revision = saved.revision
      } catch (e) {
        console.warn("foamy.notifications: invalid settings save reply")
      }
    }
    // Pending edits were staged against the old revision; they cannot be saved now.
    if (!revision) {
      pending = null
      console.warn("foamy.notifications: could not save notification settings")
    } else if (pending)
      pending.revision = revision
    settle(previous, revision)
    sending = null
    if (pending)
      Qt.callLater(flush)
    else
      idle()
  }

  property Timer debounce: Timer {
    interval: 200
    onTriggered: writer.flush()
  }

  property Process proc: Process {
    command: ["timeout", "--kill-after=1s", "5s"].concat(FoamyNative.command(writer.pluginDir || ".", "foamy-notifications-helper", ["settings-save"]))
    stdout: StdioCollector {
      id: reply
    }
    stderr: StdioCollector {}
    onStarted: {
      write(JSON.stringify(writer.sending))
      stdinEnabled = false
    }
    onExited: function (code, status) {
      writer.complete(status === 0 ? code : 1)
    }
    // A missing executable only reports running -> false. complete settles once.
    onRunningChanged: if (!running)
      writer.complete(1)
  }
}
