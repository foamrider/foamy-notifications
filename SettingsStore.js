.pragma library

// The writer outlives one Service Loader, including a save begun during unload.
// Keep one writer per QML engine so the next service waits for pending edits.
var writer = null
function sharedWriter(url, owner) {
  if (!writer) {
    var component = Qt.createComponent(url)
    writer = component.createObject(owner)
  }
  return writer
}
