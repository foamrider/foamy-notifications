import QtQuick
import Quickshell.Io
import "kit/FoamyNative.js" as FoamyNative

// A settings write belongs to the user's edit and can finish after the service Loader unloads.
QtObject {
  id: writer

  property var pending: null
  property var sending: null
  property string pluginDir: ""
  property bool failed: false
  readonly property bool busy: !!pending || !!sending
  signal finished(string previous, string revision)
  signal idle

  function stage(dir, revision, patch) {
    if (!revision) {
      failed = true
      return
    }
    if ((pending && pending.revision !== revision) || (sending && sending.revision !== revision)) {
      failed = true
      finished(revision, "")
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
      failed = true
      finished(revision, "")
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
        revision = String(JSON.parse(reply.text).revision || "")
      } catch (e) {
        console.warn("foamy.notifications: invalid settings save reply")
      }
    }
    failed = !revision
    if (failed) {
      pending = null
      console.warn("foamy.notifications: could not save notification settings")
    } else if (pending)
      pending.revision = revision
    finished(previous, revision)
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
