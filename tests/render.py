"""Render the actual popup card at wide/narrow sizes with synthetic messages."""

import os
from pathlib import Path
import sys
import tempfile
import testhost
from testhost import hostenv

source = Path(__file__).resolve().parents[1]
if "--desktop" in sys.argv:
    testhost.desktop_opt_in(__file__)
base = Path(tempfile.mkdtemp(prefix="foamy-notifications-render-"))
app = base / "app"
app.mkdir()
for name in ("Commons", "Ui"):
    (app / name).symlink_to(hostenv.root() / "shell" / name, target_is_directory=True)
(app / "plugin").symlink_to(source, target_is_directory=True)
(app / "avatar.svg").write_text(
    '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64"><rect width="64" height="64" fill="#435d5b"/><text x="32" y="42" text-anchor="middle" fill="#d9ede5" font-size="28" font-family="sans-serif">AJ</text></svg>'
)
(app / "screenshot.svg").write_text(
    '<svg xmlns="http://www.w3.org/2000/svg" width="640" height="360"><rect width="640" height="360" fill="#172535"/><rect x="55" y="40" width="530" height="280" rx="12" fill="#dfe6ed"/><path d="M55 65H585" stroke="#647997" stroke-width="40"/><rect x="75" y="100" width="75" height="190" fill="#aebed0"/><path d="M185 125H540M185 165H540M185 205H540M185 245H420" stroke="#819ab1" stroke-width="14"/></svg>'
)
(app / "shell.qml").write_text("""import QtQuick
import Quickshell
import qs.Commons
import qs.Commons as Commons
import "plugin/NotificationLogic.js" as NotificationLogic
import "plugin/components"
ShellRoot {
  FloatingWindow {
    id: window
    visible: true
    implicitWidth: 500; implicitHeight: 360
    color: "#151521"
    NotificationCard {
      id: card
      property var actions: [{identifier:"open",text:"Open Teams"},{identifier:"read",text:"Mark as read"}]
      property var offers: ({codes:"",link:"",meeting:false})
      x: 20; y: 20
      width: 420
      image: Qt.resolvedUrl("avatar.svg").toString()
      app: "Vivaldi"; appIcon: "vivaldi"; summary: "Alex · Design review"
      body: "The updated files are ready. Have a look when you have a moment."
      timestamp: 1790930400000
      deeds: NotificationLogic.deeds({actionsJson: JSON.stringify(actions || []), execActions: ""}, offers || {})
      count: 3
      timeoutMs: 8000; remainingMs: 8000
    }
    // The first visible text that leaves the card, or a single-line text wider
    // than its box (neither wrapped nor elided, so it spills); "" when all fit.
    function overflow(item) {
      for (var i = 0; i < item.children.length; i++) {
        var child = item.children[i]
        if (!child.visible || child.opacity <= 0 || child.width <= 0) continue
        if (typeof child.text === "string" && typeof child.contentWidth === "number" && child.text.length) {
          var at = child.mapToItem(card, 0, 0), name = JSON.stringify(child.text.slice(0, 40))
          if (at.x < -0.5 || at.y < -0.5 || at.x + child.width > card.width + 0.5 || at.y + child.height > card.height + 0.5)
            return name + " lies outside the card"
          if (child.wrapMode === Text.NoWrap && child.elide === Text.ElideNone && child.contentWidth > child.width + 0.5)
            return name + " is " + child.contentWidth + " px wide in a " + child.width + " px box"
        }
        var inner = window.overflow(child)
        if (inner) return inner
      }
      return ""
    }
    function child(item, name) {
      if (item.objectName === name) return item
      for (var i = 0; i < item.children.length; i++) {
        var found = window.child(item.children[i], name)
        if (found) return found
      }
      return null
    }
    // A throw inside a handler stops the chain and the run waits for its timeout: exit at once.
    function fail(reason) {
      console.log("FAIL: state " + step.index + ": " + reason)
      Qt.exit(1)
    }
    Timer {
      id: step
      interval: 500; running: true; repeat: false
      property int index: 0
      readonly property var actionStates: [0, 1, 5, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22]
      onTriggered: {
        if (card.implicitHeight > 330) return window.fail("card overflow: " + card.implicitHeight + " px")
        var footer = window.child(card, "notificationFooter"), more = window.child(card, "moreActionsButton")
        var expectsFooter = step.actionStates.indexOf(step.index) >= 0
        if (footer.visible !== expectsFooter) return window.fail("footer visible=" + footer.visible + " expected " + expectsFooter)
        if (more.visible !== (step.index === 5)) return window.fail("moreActionsButton visible=" + more.visible)
        if (step.index === 5 && !window.child(card, "overflowAction-settings").visible) return window.fail("overflowAction-settings not visible")
        var spill = window.overflow(card)
        if (spill) return window.fail(spill)
        card.grabToImage(function(result) {
          if (!result.saveToFile(Qt.resolvedUrl("capture-"+step.index+".png").toString().replace("file://",""))) return window.fail("capture failed")
          step.index++
          card.remainingMs = step.index % 3 === 0 ? 8000 : step.index % 3 === 1 ? 4000 : 1000
          if (step.index===1) { card.width=280; card.urgency=2; card.app="System";card.summary="Backup needs attention";card.body="Connect your backup drive to continue." }
          else if (step.index===2) { card.image="";card.actions=[];card.app="A very long application name that must not overlap the clock";card.summary="A_long_unbroken_title_that_needs_to_fit_in_a_narrow_notification_without_overflow";card.body="<b>Bold text</b> and a deliberately long notification body that must wrap cleanly without covering the actions or the bottom border." }
          else if (step.index===3) { card.width=420;card.image=Qt.resolvedUrl("screenshot.svg").toString();card.app="Files";card.summary="Transfer complete";card.body="";card.count=1;card.urgency=1;Commons.Color.background="#eff1f5";Commons.Color.foreground="#4c4f69";Commons.Color.accent="#1e66f5";Commons.Color.urgent="#d20f39" }
          else if (step.index===4) { card.image="";card.width=390;card.urgency=2;card.app="omarchy-action";card.summary="Process crashed: xdg-desktop-portal-hyprland";card.body="Click to diagnose with AI";card.actions=[];Commons.Color.background="#202030";Commons.Color.foreground="#bdcafa";Commons.Color.accent="#a8bfff";Commons.Color.urgent="#f7768e" }
          else if (step.index===5) { card.width=280;card.actions=[{identifier:"reply",text:"Reply"},{identifier:"read",text:"Mark as read"},{identifier:"settings",text:"Innstillinger"},{identifier:"snooze",text:"Snooze"},{identifier:"open",text:"Open the original message in the application"}];card.actionsExpanded=true }
          else if (step.index===6) { card.width=390;card.urgency=1;card.app="omarchy-action";card.appIcon="";card.glyph="󰚩";card.summary="Screenshot saved to clipboard and file";card.body="Edit with Super + Alt + , (or click this)";card.image=Qt.resolvedUrl("screenshot.svg").toString();card.actions=[] }
          else if (step.index===7) { card.width=280 }
          else if (step.index===8) { card.image=Qt.resolvedUrl("missing-image.png").toString() }
          else if (step.index===9) { card.image=Qt.resolvedUrl("avatar.svg").toString();card.showImages=false }
          else if (step.index===10) { card.compact=false;card.showImages=true;card.width=390;card.app="Vivaldi";card.summary="Alex · Design review";card.body="The updated files are ready. Have a look when you have a moment.";card.actions=[{identifier:"open",text:"Open Teams"},{identifier:"read",text:"Mark as read"}] }
          else if (step.index===11) { card.width=280;Commons.Color.background="#eff1f5";Commons.Color.foreground="#4c4f69";Commons.Color.accent="#1e66f5";Commons.Color.urgent="#d20f39" }
          else if (step.index===12) { card.compact=true;card.width=420;card.image="";card.actions=[];card.snoozeAvailable=true;card.offers={codes:"482913",link:"https://meet.google.com/abc",meeting:true};card.summary="Sign in to your meeting";card.body="Your verification code is 482913.";Commons.Color.background="#202030";Commons.Color.foreground="#bdcafa" }
          else if (step.index===13) { card.width=280;card.snoozeExpanded=true }
          else if (step.index===14) { Commons.Color.background="#eff1f5";Commons.Color.foreground="#4c4f69";card.width=390 }
          else if (step.index===15) { card.snoozeAvailable=false;card.snoozeExpanded=false;card.offers={};card.app="Notifications";card.summary="Screen sharing is active";card.body="Snooze notifications while you share?";card.actions=[{identifier:"snooze",text:"Snooze for 30 minutes"},{identifier:"keep",text:"Keep notifications"}] }
          else if (step.index===16) { card.width=390;card.app="GitHub";card.appIcon="";card.glyph="󰊤";card.summary="Review is ready";card.body="The latest changes are ready to review.";card.actions=[];card.offers={codes:"",link:"https://example.com/review",meeting:false};Commons.Color.background="#1e1e2e";Commons.Color.foreground="#cdd6f4";Commons.Color.accent="#89b4fa" }
          else if (step.index===17) { card.app="Account security";card.glyph="󰌾";card.summary="Your sign-in code";card.body="Use 482913 to finish signing in.";card.offers={codes:"482913",link:"",meeting:false} }
          else if (step.index===18) { card.copiedCode="482913" }
          else if (step.index===19) { card.width=280;card.offers={codes:"482913 731208",link:"https://example.com",meeting:false};card.body="Sign-in code: 482913. Approval code: 731208." }
          else if (step.index===20) { card.width=390;card.copiedCode="";card.app="Calendar";card.summary="Design review starts now";card.body="Product team · 30 minutes";card.offers={codes:"",link:"https://meet.google.com/abc",meeting:true} }
          else if (step.index===21) { card.app="Messages";card.summary="Review requested";card.body="Could you check the latest changes?";card.actions=[{identifier:"reply",text:"Reply"}];card.offers={codes:"",link:"https://example.com",meeting:false} }
          else if (step.index===22) { card.width=280;card.actions=[{identifier:"read",text:"Mark this notification as read"}];card.offers={codes:"12345678",link:"https://example.com",meeting:false};card.copiedCode="12345678";Commons.Color.background="#eff1f5";Commons.Color.foreground="#4c4f69";Commons.Color.accent="#1e66f5" }
          else { console.log("PASS: compact and roomy modes, wide/narrow, urgent, long text, actions, empty body, light/dark themes, avatars/screenshots, failed/disabled images, footer links/codes/meetings/copy feedback and wrapped actions");Qt.quit();return }
          step.restart()
        })
      }
    }
  }
}
""")
home = base / "home"
home.mkdir()
runtime = base / "runtime"
runtime.mkdir(mode=0o700)
desktop = "--desktop" in sys.argv
env = dict(
    os.environ,
    HOME=str(home),
    XDG_CONFIG_HOME=str(home / ".config"),
    XDG_STATE_HOME=str(home / ".local/state"),
    QT_QPA_PLATFORM="wayland" if desktop else "offscreen",
    QT_QUICK_BACKEND="rhi" if desktop else "software",
    QT_QPA_PLATFORMTHEME="basic",
    QT_STYLE_OVERRIDE="Fusion",
    LANG="en_US.UTF-8",
)
command = ["quickshell", "-p", str(app), "--no-color"]
if not desktop:
    env["XDG_RUNTIME_DIR"] = str(runtime)
    for key in ["DISPLAY", "WAYLAND_DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE"]:
        env.pop(key, None)
    command = ["dbus-run-session", "--", *command]
testhost.make(base, app, env, display=desktop)
# Desktop rendering uses the GPU for rounded image masks; it owns only this test window.
status, output = testhost.run(command, env, base / "qs.log", 60)
print(output)
assert status == 0 and "PASS:" in output
# A broken binding only logs a warning and still renders.
for unexpected in ["TypeError", "ReferenceError", "Binding loop", "Unable to assign"]:
    assert not any(unexpected in line for line in output.splitlines()), unexpected
if not desktop:
    hostenv.check(env, output, testhost.calls(base))
print("Renders:", app)
testhost.passed(base, app.glob("*.png"))
