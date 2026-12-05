pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as Controls
import qs.Commons
import qs.Commons as Commons
import "../kit"

// The approval prompt for a command a notification carries (Service.qml,
// "command approval"). Everything on it is the plugin's own text except the
// command, which NotificationLogic.commandDisplay escaped: one quoted argument
// per line, drawn as one numbered row each. The service decides; this view
// only reports the user's answer.
Rectangle {
  id: root
  LayoutMirroring.enabled: FoamyI18n.rightToLeft
  LayoutMirroring.childrenInherit: true
  // NotificationLogic.commandDisplay(argv).text, and whether it is within the limit.
  property string command: ""
  property bool fits: true
  // "" when Always allow is offered, else why not: "unreadable", "full" or "loading".
  property string alwaysUnavailable: ""
  // The last "Always allow" could not be saved.
  property bool saveFailed: false
  // The approving controls work only once the service armed them (not on the
  // click or key that opened the prompt) and nothing is being saved.
  property bool armed: false
  property bool working: false
  // The control the keyboard selected: 0 Run once, 1 Always allow, 2 Cancel; -1 none.
  property int choice: -1
  // The whole command was on screen at least once (it fits, or it was scrolled to the end).
  property bool seen: false
  // The pointer has left the dead zone around where it was when the prompt
  // opened (Service.qml, approvalZone), or the keyboard answers. Only the
  // hint line's text changes with it: its height is always reserved, so the
  // buttons never move under a pointer that just left the zone.
  property bool pointerClear: true
  // The most height the prompt may take (0: no limit): the command box gives
  // way, so the buttons always stay on the output.
  property real maximumHeight: 0
  signal answered(string choice)

  // The notification card's colours. The host declares this colour group as a
  // plain QtObject, so its members are read through an untyped reference.
  readonly property var notificationColors: Commons.Color.notifications
  readonly property color surface: notificationColors.background
  readonly property color ink: notificationColors.text
  readonly property color footerFill: Qt.tint(root.surface, Util.alpha(root.ink, 0.055))
  readonly property color footerHoverFill: Qt.tint(root.surface, Util.alpha(root.ink, 0.10))
  readonly property bool canRun: fits && armed && seen && pointerClear && !working
  // The approving buttons take presses once armed and seen, also inside the
  // dead zone: a press far enough away (a tap) approves at once, which a
  // button left out of hit testing until a move was seen would not. They
  // look dimmed until canRun, and the service refuses an answer before.
  readonly property bool usable: fits && armed && seen && !working
  // One row per argument (commandDisplay puts each on its own line).
  readonly property var arguments: command.length ? command.split("\n") : []
  readonly property real lineHeight: Math.ceil(FoamyStyle.font.body * 1.4)
  // The header band is a full-width accent fill holding only the plugin's
  // own text and glyph. No card draws an accent band (a card's header is a
  // light tint and its own text), so a card cannot copy the prompt.
  readonly property int frameWidth: 2
  readonly property int bodyMargin: Style.space(13)
  // The card's text or surface colour, whichever reads better on the accent,
  // stepped to 4.5:1 when neither does (FoamyPalette.onSurface).
  readonly property color bandInk: FoamyPalette.onSurface(FoamyPalette.contrastRatio(root.ink, Commons.Color.accent) >= FoamyPalette.contrastRatio(root.surface, Commons.Color.accent) ? root.ink : root.surface, Commons.Color.accent)
  readonly property var controls: {
    var out = []
    if (fits)
      out.push({
        choice: "once",
        index: 0,
        text: FoamyI18n.t("Run once")
      })
    if (fits && !alwaysUnavailable)
      out.push({
        choice: "always",
        index: 1,
        text: FoamyI18n.t("Always allow")
      })
    out.push({
      choice: "decline",
      index: 2,
      text: FoamyI18n.t("Cancel")
    })
    return out
  }

  // Scroll the command by `step` lines (the keyboard's Up and Down).
  function scroll(step) {
    var line = root.lineHeight
    commandBox.contentY = Math.max(0, Math.min(commandBox.contentHeight - commandBox.height, commandBox.contentY + step * line))
  }
  // Only with real geometry: while the prompt is being made the box has no
  // width yet, its text is not wrapped and would look short enough.
  function checkSeen() {
    if (seen || commandBox.width <= 0 || commandBox.height <= 0 || commandRows.width <= 0 || commandBox.contentHeight <= 0)
      return
    if (commandBox.contentY + commandBox.height >= commandBox.contentHeight - 1)
      seen = true
  }
  // The text was laid out again (another width, another wrap): whether its
  // end is on screen is decided again.
  function recheckSeen() {
    seen = false
    Qt.callLater(checkSeen)
  }
  onCommandChanged: {
    seen = false
    commandBox.contentY = 0
    Qt.callLater(checkSeen)
  }
  Component.onCompleted: Qt.callLater(checkSeen)

  implicitWidth: Style.space(390)
  implicitHeight: content.implicitHeight + 2 * root.frameWidth
  height: maximumHeight > 0 ? Math.min(implicitHeight, maximumHeight) : implicitHeight
  radius: FoamyStyle.radius
  color: root.surface
  border.width: root.frameWidth
  border.color: Commons.Color.accent
  // Clicks on the prompt itself never reach a card below it.
  MouseArea {
    anchors.fill: parent
    acceptedButtons: Qt.AllButtons
  }

  ColumnLayout {
    id: content
    x: root.frameWidth
    y: root.frameWidth
    width: parent.width - 2 * root.frameWidth
    height: parent.height - 2 * root.frameWidth
    spacing: 0
    Item {
      Layout.fillWidth: true
      implicitHeight: header.implicitHeight + Style.space(8)
      clip: true
      Rectangle {
        width: parent.width
        height: Math.max(parent.height, topLeftRadius * 2)
        topLeftRadius: Math.max(0, root.radius - root.border.width)
        topRightRadius: topLeftRadius
        color: Commons.Color.accent
      }
      RowLayout {
        id: header
        anchors.fill: parent
        anchors.topMargin: Style.space(4)
        anchors.bottomMargin: Style.space(4)
        anchors.leftMargin: Style.space(13)
        anchors.rightMargin: Style.space(9)
        spacing: Style.space(8)
        Text {
          // A terminal glyph: the plugin's own mark, never a sender icon.
          text: "\u{f018d}"
          font.family: FoamyStyle.monoFamily
          font.pixelSize: FoamyStyle.font.title
          color: root.bandInk
        }
        Text {
          objectName: "approvalBand"
          Layout.fillWidth: true
          text: FoamyI18n.t("Command approval")
          textFormat: Text.PlainText
          font.family: FoamyStyle.fontFamily
          font.pixelSize: FoamyStyle.font.body
          font.weight: Font.DemiBold
          color: root.bandInk
          elide: Text.ElideRight
        }
      }
    }
    ColumnLayout {
      id: body
      Layout.fillWidth: true
      Layout.fillHeight: true
      Layout.margins: root.bodyMargin
      spacing: Style.space(6)
      Text {
        objectName: "approvalTitle"
        Layout.fillWidth: true
        text: FoamyI18n.t("Run this command?")
        textFormat: Text.PlainText
        font.family: FoamyStyle.fontFamily
        font.pixelSize: FoamyStyle.font.title
        font.weight: Font.DemiBold
        color: root.ink
        wrapMode: Text.Wrap
      }
      Text {
        Layout.fillWidth: true
        text: FoamyI18n.t("A notification asks to run this command on your computer. Run it only if you expected it.")
        textFormat: Text.PlainText
        font.family: FoamyStyle.fontFamily
        font.pixelSize: FoamyStyle.font.body
        color: Util.alpha(root.ink, 0.75)
        wrapMode: Text.Wrap
      }
      Rectangle {
        Layout.fillWidth: true
        // The command reads left to right whatever the language, and its
        // scroll bar stays on the right, clear of the text.
        LayoutMirroring.enabled: false
        LayoutMirroring.childrenInherit: true
        // Up to about twelve lines; a longer command scrolls. Down to two
        // lines when the prompt would not fit its output otherwise.
        Layout.preferredHeight: Math.min(commandRows.implicitHeight, root.lineHeight * 12) + Style.space(12)
        Layout.maximumHeight: Layout.preferredHeight
        Layout.minimumHeight: Math.min(Layout.preferredHeight, root.lineHeight * 2 + Style.space(12))
        Layout.fillHeight: true
        visible: root.command.length > 0
        radius: FoamyStyle.radiusSmall
        color: Qt.tint(root.surface, Util.alpha(root.ink, 0.07))
        border.width: 1
        border.color: Util.alpha(root.ink, 0.2)
        Flickable {
          id: commandBox
          objectName: "approvalCommandBox"
          anchors.fill: parent
          anchors.margins: Style.space(6)
          clip: true
          contentWidth: width
          contentHeight: commandRows.implicitHeight
          boundsBehavior: Flickable.StopAtBounds
          onContentYChanged: root.checkSeen()
          onHeightChanged: root.checkSeen()
          onWidthChanged: root.recheckSeen()
          onContentHeightChanged: root.recheckSeen()
          Controls.ScrollBar.vertical: Controls.ScrollBar {
            objectName: "approvalScrollBar"
            policy: commandBox.contentHeight > commandBox.height ? Controls.ScrollBar.AlwaysOn : Controls.ScrollBar.AlwaysOff
          }
          // One row per argument: its number in a gutter and a line above
          // it, which no argument's text can draw, so one argument never
          // looks like two (a wrapped line has no number).
          Column {
            id: commandRows
            objectName: "approvalCommand"
            readonly property real gutter: Style.space(18)
            width: commandBox.width - Style.space(10)
            Repeater {
              model: root.arguments
              Item {
                id: argumentRow
                required property int index
                required property string modelData
                width: commandRows.width
                implicitHeight: argumentText.implicitHeight + (index > 0 ? Style.space(5) : 0)
                Rectangle {
                  visible: argumentRow.index > 0
                  width: parent.width
                  height: 1
                  y: Style.space(2)
                  color: Util.alpha(root.ink, 0.2)
                }
                Text {
                  objectName: "approvalArgumentNumber"
                  y: argumentText.y
                  width: commandRows.gutter
                  text: String(argumentRow.index + 1)
                  textFormat: Text.PlainText
                  font.family: FoamyStyle.monoFamily
                  font.pixelSize: FoamyStyle.font.bodySmall
                  color: Util.alpha(root.ink, 0.6)
                  horizontalAlignment: Text.AlignRight
                }
                Text {
                  id: argumentText
                  objectName: "approvalArgument"
                  // Each starts with a left-to-right mark (commandDisplay).
                  x: commandRows.gutter + Style.space(6)
                  y: argumentRow.index > 0 ? Style.space(5) : 0
                  width: parent.width - x
                  text: argumentRow.modelData
                  textFormat: Text.PlainText
                  font.family: FoamyStyle.monoFamily
                  font.pixelSize: FoamyStyle.font.body
                  color: root.ink
                  wrapMode: Text.WrapAnywhere
                  horizontalAlignment: Text.AlignLeft
                }
              }
            }
          }
        }
      }
      Text {
        objectName: "approvalNotice"
        Layout.fillWidth: true
        readonly property string message: !root.fits ? FoamyI18n.t("This command is too long to show in full, so it cannot be run from a notification.") : root.saveFailed ? FoamyI18n.t("Could not save the approval. Try again or choose Run once.") : root.alwaysUnavailable === "unreadable" ? FoamyI18n.t("Always allow is not available: the list of always-allowed commands could not be read.") : root.alwaysUnavailable === "full" ? FoamyI18n.t("Always allow is not available: the list of always-allowed commands is full. Remove one in the Notification Center settings.") : !root.seen ? FoamyI18n.t("Scroll to the end of the command to run it.") : ""
        visible: message.length > 0
        text: message
        textFormat: Text.PlainText
        font.family: FoamyStyle.fontFamily
        font.pixelSize: FoamyStyle.font.bodySmall
        color: !root.fits || root.saveFailed || root.alwaysUnavailable === "unreadable" ? FoamyPalette.onSurface(FoamyPalette.error, root.surface) : Util.alpha(root.ink, 0.75)
        wrapMode: Text.Wrap
      }
      Text {
        Layout.fillWidth: true
        visible: root.fits && !root.alwaysUnavailable
        text: FoamyI18n.t("Always allow: any notification may then run this exact command when you click it, without asking.")
        textFormat: Text.PlainText
        font.family: FoamyStyle.fontFamily
        font.pixelSize: FoamyStyle.font.bodySmall
        color: Util.alpha(root.ink, 0.75)
        wrapMode: Text.Wrap
      }
      // Why Run once and Always allow are dimmed, and how to go on. Always
      // laid out with its text, only shown or not, so its height never
      // changes and the buttons never move.
      Text {
        objectName: "approvalHint"
        readonly property bool shown: root.fits && !root.pointerClear
        Layout.fillWidth: true
        text: FoamyI18n.t("Move the pointer, or tap another spot, to use these buttons.")
        textFormat: Text.PlainText
        font.family: FoamyStyle.fontFamily
        font.pixelSize: FoamyStyle.font.bodySmall
        font.weight: Font.DemiBold
        color: root.ink
        opacity: shown ? 1 : 0
        wrapMode: Text.Wrap
        Accessible.ignored: !shown
      }
    }
    GridLayout {
      id: footer
      Layout.fillWidth: true
      columns: Math.min(2, root.controls.length)
      columnSpacing: 0
      rowSpacing: 0
      uniformCellWidths: true
      Repeater {
        model: root.controls
        Controls.AbstractButton {
          id: control
          required property int index
          required property var modelData
          objectName: "approval-" + modelData.choice
          readonly property bool selected: root.choice === modelData.index
          readonly property bool firstInLastRow: index === root.controls.length - (root.controls.length % 2 === 0 ? 2 : 1)
          readonly property bool lastInLastRow: index === root.controls.length - 1
          readonly property bool roundLeft: FoamyI18n.rightToLeft ? lastInLastRow : firstInLastRow
          readonly property bool roundRight: FoamyI18n.rightToLeft ? firstInLastRow : lastInLastRow
          Layout.fillWidth: true
          Layout.fillHeight: true
          Layout.minimumWidth: 0
          Layout.preferredWidth: 1
          Layout.columnSpan: index === root.controls.length - 1 && index % 2 === 0 ? footer.columns : 1
          implicitHeight: Math.max(Style.space(34), label.implicitHeight + Style.space(12))
          text: modelData.text
          // Cancel always works, also while Always allow is being saved.
          enabled: modelData.choice === "decline" || root.usable
          readonly property bool ready: modelData.choice === "decline" || root.canRun
          // Never takes the focus from the keyboard: the service's choice draws the ring.
          focusPolicy: Qt.NoFocus
          hoverEnabled: true
          Accessible.name: text
          background: Rectangle {
            bottomLeftRadius: control.roundLeft ? Math.max(0, root.radius - 1) : 0
            bottomRightRadius: control.roundRight ? Math.max(0, root.radius - 1) : 0
            color: control.hovered && control.ready ? root.footerHoverFill : root.footerFill
            Rectangle {
              anchors.top: parent.top
              width: parent.width
              height: 1
              color: Util.alpha(root.ink, 0.15)
            }
            Rectangle {
              visible: control.index % 2 === 1
              anchors.left: parent.left
              width: 1
              height: parent.height
              color: Util.alpha(root.ink, 0.15)
            }
            Rectangle {
              anchors.fill: parent
              anchors.margins: 2
              visible: control.selected
              color: "transparent"
              border.width: 1
              border.color: Commons.Color.accent
              radius: Style.cornerRadius
            }
          }
          contentItem: Item {
            Text {
              id: label
              anchors.centerIn: parent
              width: Math.min(implicitWidth, Math.max(0, parent.width - Style.space(16)))
              text: control.text
              textFormat: Text.PlainText
              font.family: FoamyStyle.fontFamily
              font.pixelSize: FoamyStyle.font.body
              font.weight: control.modelData.choice === "decline" ? Font.Normal : Font.DemiBold
              color: root.ink
              opacity: control.ready ? 1 : FoamyStyle.disabledOpacity
              horizontalAlignment: Text.AlignHCenter
              wrapMode: Text.Wrap
              maximumLineCount: 2
              elide: Text.ElideRight
            }
          }
          // A press counts in the dead zone before the button sees it
          // (Service.notePointer), so a tap far enough away is ready here.
          onClicked: if (ready)
            root.answered(modelData.choice)
        }
      }
    }
  }
}
