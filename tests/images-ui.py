"""Real popup image intake on a private notification server: a D-Bus image
hint, the helper's conversion and the shipped card's Image, offscreen.
--desktop renders on the live desktop instead (GPU captures, FOAMY_TEST_DESKTOP=1)."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import testhost
from testhost import hostenv

SOURCE = Path(__file__).resolve().parents[1]
desktop = "--desktop" in sys.argv
if desktop:
    testhost.desktop_opt_in(__file__)
# The helper converts images with ImageMagick 7 and checks them with file(1);
# without them this test cannot check anything, so it must not read as a pass.
if not (shutil.which("magick") and shutil.which("file")):
    print("images-ui.py: needs ImageMagick 7 (magick) and file", file=sys.stderr)
    raise SystemExit(2)
testhost.session(__file__, 55, *(["--desktop"] if desktop else []), display=desktop)
base = Path(tempfile.mkdtemp(prefix="foamy-popup-images-"))
app = base / "app"
app.mkdir()
for name in ("Commons", "Ui"):
    (app / name).symlink_to(hostenv.root() / "shell" / name, target_is_directory=True)
shutil.copytree(SOURCE, app / "plugin", ignore=shutil.ignore_patterns(".git", "__pycache__"))
service = (SOURCE / "Service.qml").read_text()
start = service.index(
    "NotificationCard {", service.index("delegate: NotificationCard {", service.index("  Variants {"))
)
end = service.index("\n      }\n    }\n  }", start)
delegate = (
    service[start:end]
    .replace("NotificationCard {", "Cards.NotificationCard {")
    .replace("service.", "notifications.")
    .replace("popupWindow.screenName", '"TEST"')
)
(app / "plugin/Service.qml").write_text(service[: service.index("  Variants {")] + "}\n")
(app / "shell.qml").write_text(
    """import QtQuick
import QtTest
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import "plugin" as Plugin
import "plugin/components" as Cards
// The copied delegate uses the kit singletons (FoamyMotion, FoamyI18n).
import "plugin/kit"
ShellRoot {
 Plugin.Service { id:notifications }
 FloatingWindow {
  id:window;visible:true;implicitWidth:600;implicitHeight:500;color:Commons.Color.background
  Cards.NotificationStack {
   id:popupColumn;x:20;y:20;width:520;spacing:8;groups:notifications.displayGroups
   delegate:DELEGATE
  }
 }
 TestCase { id:tests;name:"PopupImages";when:false }
 IpcHandler {
  target:"images-test"
  function state():string {
   var card=popupColumn.itemAtIndex(0)
   var image=card ? tests.findChild(card,"notificationImage"):null,icon=card ? tests.findChild(card,"notificationAppIcon"):null
   var tile=card ? tests.findChild(card,"notificationImageTile"):null
   var tilePos=tile ? tile.mapToItem(popupColumn,0,0):null
   return JSON.stringify({count:notifications.popupModel.count,busy:notifications.popupFileQueue.length>0,
    image:image ? {source:String(image.source),status:image.status}:null,
    tile:tile && tile.visible ? {x:Math.round(tilePos.x),y:Math.round(tilePos.y),width:Math.round(tile.width),height:Math.round(tile.height)}:null,
    icon:icon ? {source:String(icon.source),status:icon.status}:null,
    title:card ? card.modelData.summary:"",
    error:notifications.lastError})
  }
  function capture(name:string,width:int,light:bool):void {
   popupColumn.width=width
   Commons.Color.background=light ? "#eff1f5":"#24273a";Commons.Color.foreground=light ? "#4c4f69":"#cad3f5";Commons.Color.accent=light ? "#1e66f5":"#8aadf4"
   captureTimer.name=name;captureTimer.restart()
  }
 }
 Timer {id:captureTimer;property string name:"";interval:200
  onTriggered:popupColumn.grabToImage(function(r){r.saveToFile(Qt.resolvedUrl(captureTimer.name+".png").toString().replace("file://",""))})
 }
}
""".replace("DELEGATE", delegate)
)
home = base / "home"
home.mkdir()
config = home / ".config/omarchy"
config.mkdir(parents=True)
(config / "shell.json").write_text(json.dumps({"plugins": [{"id": "foamy.notifications", "maxVisible": 1}]}))
cli = base / "bin"
cli.mkdir()
(cli / "hyprctl").write_text('#!/bin/sh\nprintf "[]\\n"\n')
(cli / "hyprctl").chmod(0o755)
(cli / "omarchy-shell").write_text("#!/bin/sh\nexit 0\n")
(cli / "omarchy-shell").chmod(0o755)
runtime = base / "runtime"
runtime.mkdir(mode=0o700)
env = dict(
    os.environ,
    HOME=str(home),
    XDG_CONFIG_HOME=str(home / ".config"),
    XDG_CACHE_HOME=str(base / "cache"),
    # Spelled with a "." part and a trailing slash, which the helper drops
    # (pathlib): the card must use the helper's spelling of its images directory.
    XDG_STATE_HOME=str(base) + "/./state/",
    XDG_RUNTIME_DIR=str(runtime),
    PATH=str(cli) + ":" + os.environ["PATH"],
    QT_QPA_PLATFORM="wayland" if desktop else "offscreen",
    QT_QPA_PLATFORMTHEME="basic",
    QT_STYLE_OVERRIDE="Fusion",
)
if desktop:
    env["WAYLAND_DISPLAY"] = str(Path(os.environ["XDG_RUNTIME_DIR"]) / os.environ["WAYLAND_DISPLAY"])
    for k in ["QT_QUICK_BACKEND", "DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE"]:
        env.pop(k, None)
else:
    env["QT_QUICK_BACKEND"] = "software"
    for k in ["DISPLAY", "WAYLAND_DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE"]:
        env.pop(k, None)
testhost.make(base, app, env, session_bus=os.environ["DBUS_SESSION_BUS_ADDRESS"], display=desktop)
# This test's own hyprctl and omarchy-shell come before the logging stubs.
env["PATH"] = str(cli) + ":" + env["PATH"]
picture = base / "picture.png"
icon = base / "progressive.jpg"
subprocess.run(["magick", "-size", "1440x900", "gradient:#8aadf4-#a6da95", str(picture)], check=True, timeout=5)
subprocess.run(
    [
        "magick",
        "-size",
        "64x64",
        "xc:none",
        "-fill",
        "steelblue",
        "-draw",
        "circle 32,32 32,12",
        "-interlace",
        "Plane",
        str(icon),
    ],
    check=True,
    timeout=5,
)
# Legacy on-screen images must be normalized before the first restored card renders.
legacy = base / "state/omarchy/notifications"
legacy.mkdir(parents=True)
stamp = int(time.time() * 1000)
(legacy / (str(stamp) + "-999.json")).write_text(
    json.dumps(
        {
            "timestamp": stamp,
            "originalId": 999,
            "id": 999,
            "app": "Image test",
            "appIcon": str(icon),
            "image": picture.as_uri(),
            "summary": "Restored file images",
            "body": "Legacy pictures remain available.",
            "urgency": 2,
        }
    )
)
log = (base / "runtime.log").open("w")
process = hostenv.ProcessGroup(
    ["quickshell", "-p", str(app), "--no-color"], env=env, stdout=log, stderr=subprocess.STDOUT
)


def ipc(method, *args):
    return subprocess.check_output(
        ["qs", "ipc", "-n", "-p", str(app), "call", "images-test", method, *map(str, args)],
        env=env,
        text=True,
        timeout=10,
    ).strip()


def state():
    return json.loads(ipc("state"))


def wait(check, label):
    until = time.monotonic() + 10
    while time.monotonic() < until:
        try:
            if check():
                return
        except (ValueError, subprocess.SubprocessError):
            pass
        if process.exit_status() is not None:
            raise AssertionError("Shell exited: " + label)
        time.sleep(0.05)
    raise AssertionError("Timed out: " + label + " " + json.dumps(state()))


def wait_state(check, label):
    # A new card can replace the old one between IPC reads; compare one snapshot.
    wait(lambda: check(state()), label)


def send(title, hints="{}", icon="foot", replace=0):
    out = subprocess.check_output(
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
            "Foamy image test",
            str(replace),
            icon,
            title,
            "Picture with working text and actions",
            "[]",
            hints,
            "0",
        ],
        env=env,
        text=True,
        timeout=10,
    )
    return int(out.split("uint32 ")[1].split(",")[0])


def hide_released():
    # A raw-image notification is released on arrival (README), so its replacement is a
    # new card. At maxVisible 1 that card would wait out the old one's 8 s timeout (on
    # the desktop a pointer resting on the window pauses it); hide the old card instead.
    subprocess.run(
        ["qs", "ipc", "-n", "-p", str(app), "call", "notifications", "dismissAll"],
        env=env,
        check=True,
        capture_output=True,
        timeout=10,
    )
    wait(lambda: state()["count"] == 0, "released raw card hidden")


def capture(name, width=520, light=False):
    ipc("capture", name, width, str(light).lower())
    wait(lambda: (app / (name + ".png")).exists(), "capture " + name)


def assert_tile_drawn(name):
    tile = state()["tile"]
    assert tile and tile["width"] > 20 and tile["height"] > 20, f"missing visible image tile for {name}: {tile}"
    cx = tile["x"] + tile["width"] // 2
    top_y = tile["y"] + round(tile["height"] * 0.32)
    bot_y = tile["y"] + round(tile["height"] * 0.68)
    samples = subprocess.check_output(
        [
            "magick",
            str(app / f"{name}.png"),
            "-format",
            f"%[fx:p{{{cx},{top_y}}}.r],%[fx:p{{{cx},{top_y}}}.g],%[fx:p{{{cx},{top_y}}}.b];"
            f"%[fx:p{{{cx},{bot_y}}}.r],%[fx:p{{{cx},{bot_y}}}.g],%[fx:p{{{cx},{bot_y}}}.b]",
            "info:",
        ],
        text=True,
        timeout=5,
    ).strip()
    top, bot = ([float(c) for c in part.split(",")] for part in samples.split(";"))
    # picture.png is a vertical gradient from #8aadf4 (blue > green) to #a6da95 (green > blue).
    # Under an unguarded MultiEffect on GraphicsInfo.Software, the tile renders flat card fill.
    assert top != bot and top[2] > top[1] and bot[1] > bot[2], (
        f"{name}: notificationImageTile drew no gradient pixels (top={top}, bot={bot})"
    )


try:
    wait_state(
        lambda s: (
            s["title"] == "Restored file images"
            and s["image"]
            and s["image"]["status"] == 1
            and s["icon"]["status"] == 1
        ),
        "legacy images normalized before restore",
    )
    assert state()["image"]["source"].endswith(".png") and state()["icon"]["source"].endswith(".png"), state()
    capture("images-restored")
    assert_tile_drawn("images-restored")
    subprocess.run(
        ["qs", "ipc", "-n", "-p", str(app), "call", "notifications", "dismissAll"],
        env=env,
        check=True,
        capture_output=True,
        timeout=10,
    )
    wait(lambda: state()["count"] == 0, "restore dismissed")
    identifier = send("File images retained", "{'image-path': <'" + picture.as_uri() + "'>}", str(icon))
    wait_state(
        lambda s: (
            s["title"] == "File images retained"
            and s["image"]
            and s["image"]["status"] == 1
            and s["icon"]["status"] == 1
        ),
        "normalized real popup images",
    )
    for role in ["image", "icon"]:
        assert "-" + ("image" if role == "image" else "appIcon") + "-" in state()[role]["source"], state()
        assert state()[role]["source"].endswith(".png")
    for width, label in [(520, "wide"), (280, "narrow")]:
        for light, theme in [(False, "dark"), (True, "light")]:
            capture("images-" + label + "-" + theme, width, light)
            assert_tile_drawn("images-" + label + "-" + theme)
    # The dangerous provider is never requested; its native notification is released,
    # and the card keeps the sender's own icon. A file icon, because offscreen Qt has
    # no icon theme. (Every raw-data alias reaches the same path: queue-runtime.py and
    # policy.test.cjs.)
    identifier = send(
        "Raw buffer safely omitted",
        "{'image-data': <(4096, 4096, 16384, true, 8, 4, [byte 255])>}",
        str(icon),
        replace=identifier,
    )
    wait_state(
        lambda s: (
            s["title"] == "Raw buffer safely omitted"
            and s["image"]
            and s["image"]["source"] == ""
            and s["icon"]
            and s["icon"]["status"] == 1
        ),
        "truncated image-data omitted, the sender's icon shown",
    )
    assert "-appIcon-" in state()["icon"]["source"] and state()["icon"]["source"].endswith(".png"), state()
    capture("images-raw-fallback", 280)
    hide_released()
    identifier = send(
        "Raw image with file fallback",
        "{'image-data': <(4096, 4096, 16384, true, 8, 4, [byte 255])>, 'image-path': <'" + picture.as_uri() + "'>}",
        replace=identifier,
    )
    wait_state(
        lambda s: s["title"] == "Raw image with file fallback" and s["image"] and s["image"]["status"] == 1,
        "raw buffer bypassed with local file",
    )
    # File-backed allocation attacks fail in the bounded worker, leaving text and theme icon.
    data = bytearray(icon.read_bytes())
    frame = data.index(b"\xff\xc2")
    data[frame + 5 : frame + 9] = (60000).to_bytes(2, "big") * 2
    rejected = base / "rejected.jpg"
    rejected.write_bytes(data)
    hide_released()
    identifier = send("Rejected file keeps text", "{'image-path': <'" + rejected.as_uri() + "'>}", replace=identifier)
    wait_state(
        lambda s: s["title"] == "Rejected file keeps text" and s["image"] and s["image"]["source"] == "",
        "invalid file fallback",
    )
    capture("images-rejected-file", 280)
    assert process.exit_status() is None
    assert not state()["error"], state()
    # The copied delegate must bind: a missing import only logs a ReferenceError.
    unbound = [line for line in (base / "runtime.log").read_text().splitlines() if "ReferenceError" in line]
    assert not unbound, unbound[:3]
    print(
        "PASS: actual popup file normalization, progressive JPEG icon, wide/narrow dark/light rendering, truncated raw-buffer rejection, local-file fallback, replacements, rejected-image fallback"
    )
finally:
    process.stop()
    log.close()
    print("Image captures:", app)
    print("Runtime log:", base / "runtime.log")
    hostenv.check(env, (base / "runtime.log").read_text(), testhost.calls(base))
testhost.passed(base, app.glob("*.png"))
