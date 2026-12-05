"""The notification helper's contract, run as a process (see helperproc.py)."""

import json
import os
import resource
import signal
import struct
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path

from helperproc import Sandbox, prefix

LIMIT = 131072
FOCUS = 'hl.dsp.focus({ window = "address:'
QML_JS = Path(__file__).with_name("qml-js.cjs")
# The helper's built-in approved commands (native/src/approvals.rs PRESETS).
PRESETS = [
    ["omarchy-menu-keybindings"],
    ["omarchy-shell", "shell", "toggle", "omarchy.network"],
    ["omarchy", "menu", "summon", "setup.default.agent"],
]


def listing(commands, removed=()):
    """The list the helper prints: commands, active and removed built-ins."""
    removed = [preset for preset in PRESETS if preset in removed]
    return {"commands": commands, "presets": [p for p in PRESETS if p not in removed], "removedPresets": removed}


def card_image(uri, images_dir):
    """What the card's NotificationLogic.normalizedImage keeps of an image URI."""
    script = "process.stdout.write(require(process.argv[1])('NotificationLogic.js').normalizedImage(process.argv[2], process.argv[3]))"
    result = subprocess.run(
        ["node", "-e", script, str(QML_JS), uri, images_dir], capture_output=True, text=True, timeout=10, check=True
    )
    return result.stdout


class HelperTest(unittest.TestCase):
    def setUp(self):
        self.box = Sandbox()
        self.addCleanup(self.box.cleanup)

    def focus(self, data, clients):
        """Runs one focus job in `serve`; returns (reply, dispatch argv lists)."""
        self.box.hypr("clients", clients)
        self.box.clear_calls()
        reply = self.box.job("focus", data)
        return reply, self.box.dispatches()

    def focused(self, data, clients):
        """The address a focus job brought forward, or 'none'."""
        reply, dispatches = self.focus(data, clients)
        self.assertTrue(reply["ok"], reply)
        if reply["out"].strip() == "none":
            self.assertEqual(dispatches, [])
            return "none"
        self.assertEqual(reply["out"], "")
        self.assertEqual(len(dispatches), 1, dispatches)
        self.assertTrue(dispatches[0][0].startswith(FOCUS) and dispatches[0][0].endswith('" })'), dispatches)
        return dispatches[0][0][len(FOCUS) : -len('" })')]

    def miss(self, data, clients):
        reply, dispatches = self.focus(data, clients)
        self.assertFalse(reply["ok"], reply)
        self.assertTrue(reply["error"])
        self.assertEqual(dispatches, [])
        return reply.get("reason")

    def assertOrigin(self, body, host):
        clients = [
            {"class": "vivaldi", "address": "0x10"},
            {"class": "vivaldi-" + host + "__-Profile_1", "address": "0x11"},
        ]
        self.assertEqual(self.focused({"app": "Vivaldi", "body": body}, clients), "0x11", body)

    def assertNoOrigin(self, body):
        # Without an origin a browser sender is matched by its own window class.
        self.assertEqual(
            self.focused({"app": "Vivaldi", "body": body}, [{"class": "vivaldi", "address": "0x10"}]), "0x10", body
        )

    def test_browser_identity_is_exact_and_profiles_are_not_guessed(self):
        data = {"app": "Vivaldi", "body": '<a href="https://teams.microsoft.com/">teams.microsoft.com</a>\nAlex: Hi'}
        clients = [
            {"class": "vivaldi", "address": "0x10"},
            {"class": "vivaldi-teams.microsoft.com__-Profile_1", "address": "0x11"},
        ]
        self.assertEqual(self.focused(data, clients), "0x11")
        clients.append({"class": "vivaldi-teams.microsoft.com__-Profile_2", "address": "0x12"})
        self.assertEqual(self.miss(data, clients), "browser")
        data["mappings"] = [{"origin": "teams.microsoft.com", "windowClass": "vivaldi-teams.microsoft.com__-Profile_2"}]
        self.assertEqual(self.focused(data, clients), "0x12")
        self.assertNoOrigin("Alex says visit https://evil.invalid")
        self.assertNoOrigin('<a href="javascript:alert(1)">x</a>')

    def test_link_origins_use_the_url_host_only(self):
        self.assertOrigin("https://Teams.Microsoft.com/chat?x=1", "teams.microsoft.com")
        self.assertOrigin("<A HREF='https://teams.microsoft.com/x'>Teams</A> hi", "teams.microsoft.com")
        self.assertOrigin(
            '<a class="x" href="https://first.example/" data="2" href="https://teams.microsoft.com/">t</a>',
            "teams.microsoft.com",
        )
        self.assertOrigin("  \n https://teams.microsoft.com", "teams.microsoft.com")
        # A ">" inside the quoted href does not end the link.
        self.assertOrigin('<a href="https://x.example/?a>b">t</a>', "x.example")
        # Leading space is what JavaScript's trim() removes, as in BrowserIdentity.hostname.
        self.assertOrigin("\ufeffteams.microsoft.com\nHi", "teams.microsoft.com")
        self.assertNoOrigin("\x1cteams.microsoft.com\nHi")
        self.assertNoOrigin("\x85teams.microsoft.com\nHi")
        for edge in ["chrome", "msedge", "brave"]:
            clients = [{"class": edge + "-teams.microsoft.com__-Default", "address": "0x21"}]
            self.assertEqual(self.focused({"app": "Chromium", "body": "teams.microsoft.com"}, clients), "0x21")
        self.assertNoOrigin('<abbr href="https://teams.microsoft.com/">x</abbr>')
        self.assertNoOrigin('<a href="https://teams.microsoft.com/"')
        self.assertNoOrigin("ftp://teams.microsoft.com/")
        # Only a plain hostname is a site identity, as BrowserIdentity.hostname decides.
        for body in [
            "<A HREF='https://user@teams.microsoft.com:443/x'>Teams</A> hi",
            "https://user@teams.microsoft.com/x",
            "https://teams.microsoft.com:443/x",
            "https://teams.microsoft.com@evil.invalid/",
            "https://[::1]:80/",
            "https://[::1/",
            "https://[nope]/",
        ]:
            with self.subTest(body=body):
                self.assertNoOrigin(body)

    def test_sender_is_not_a_regex_or_dispatch_expression(self):
        self.assertEqual(self.focused({"app": ".*"}, [{"class": "anything", "address": "0x1"}]), "none")
        reply, dispatches = self.focus({"app": "Chat"}, [{"class": "Chat", "address": "0x1;evil"}])
        self.assertFalse(reply["ok"])
        self.assertIn("Invalid window address", reply["error"])
        self.assertNotIn("reason", reply)
        self.assertEqual(dispatches, [])

    def test_bare_browser_origin_selects_teams_instead_of_browser(self):
        data = {"app": "Vivaldi", "desktopEntry": "vivaldi-stable", "body": "teams.microsoft.com\nAlex: Hi"}
        clients = [
            {"class": "vivaldi-stable", "address": "0x10"},
            {"class": "vivaldi-teams.microsoft.com__-Profile_1", "address": "0x11"},
        ]
        self.assertEqual(self.focused(data, clients), "0x11")
        # A recognized web app must not fall back to the general browser if absent.
        self.assertEqual(self.miss(data, clients[:1]), "browser")
        clients.append({"class": "vivaldi-teams.microsoft.com__-Profile_2", "address": "0x12"})
        self.assertEqual(self.miss(data, clients), "browser")
        data["mappings"] = [{"origin": "teams.microsoft.com", "windowClass": "vivaldi-teams.microsoft.com__-Profile_2"}]
        self.assertEqual(self.focused(data, clients), "0x12")

    def test_bare_origin_requires_a_complete_hostname_line(self):
        for body in ["teams.microsoft.com", "  TEAMS.MICROSOFT.COM\r\nAlex: Hi", "teams.cloud.microsoft\nMessage"]:
            with self.subTest(body=body):
                self.assertOrigin(body, body.strip().splitlines()[0].lower())
        for body in [
            "Alex says visit teams.microsoft.com",
            "teams.microsoft.com is mentioned here",
            "Message\nteams.microsoft.com",
            "teams.microsoft.com/path",
            "teams.microsoft.com@evil.invalid",
            "-teams.microsoft.com",
            "teams..microsoft.com",
            "localhost",
            "a" * 64 + ".com",
            "teams.microsoft.c0m-",
            "x." * 126 + "com",
        ]:
            with self.subTest(body=body):
                self.assertNoOrigin(body)

    def test_non_browser_message_hostname_is_not_app_identity(self):
        clients = [
            {"class": "Chat", "address": "0x10"},
            {"class": "vivaldi-teams.microsoft.com__-Profile_1", "address": "0x11"},
        ]
        self.assertEqual(self.focused({"app": "Chat", "body": "teams.microsoft.com\nMessage"}, clients), "0x10")

    def test_browser_names_count_only_as_whole_words(self):
        # A native app whose name only contains a browser name keeps its own window.
        for app in [
            "Ledger Live",
            "Chromecast Controller",
            "Cooperate",
            "Bravery",
            "Knowledge Base",
            "Vivaldify",
            "Edge Impulse",
        ]:
            with self.subTest(app=app):
                clients = [{"class": app, "address": "0x30"}]
                self.assertEqual(self.focused({"app": app, "body": "ledger.com\nUpdate ready"}, clients), "0x30")
        clients = [
            {"class": "chrome-teams.microsoft.com__-Default", "address": "0x31"},
            {"class": "msedge-teams.microsoft.com__-Default", "address": "0x32"},
            {"class": "brave-teams.microsoft.com__-Default", "address": "0x33"},
            {"class": "vivaldi-teams.microsoft.com__-Default", "address": "0x34"},
        ]
        for app, address in [
            ("Google Chrome", "0x31"),
            ("chromium-browser", "0x31"),
            ("Microsoft Edge", "0x32"),
            ("msedge", "0x32"),
            ("Brave Browser", "0x33"),
            ("Vivaldi", "0x34"),
        ]:
            with self.subTest(app=app):
                window = [client for client in clients if client["address"] == address]
                self.assertEqual(self.focused({"app": app, "body": "teams.microsoft.com\nHi"}, window), address)
        self.assertEqual(self.miss({"app": "Opera", "body": "teams.microsoft.com\nHi"}, clients), "browser")

    def test_app_matching_desktop_entry_substring_and_agent_windows(self):
        clients = [
            {"class": "org.gnome.Nautilus", "address": "0xa"},
            {"class": "Slack", "address": "0xb"},
            {
                "class": "org.omarchy.agent",
                "initialClass": "org.omarchy.agent",
                "initialTitle": "Claude Code",
                "address": "0xc",
            },
        ]
        self.assertEqual(self.focused({"app": "Files", "desktopEntry": "org.gnome.Nautilus.desktop"}, clients), "0xa")
        self.assertEqual(self.focused({"app": "SLACK"}, clients), "0xb")
        self.assertEqual(self.focused({"app": "nautilus"}, clients), "0xa")
        self.assertEqual(self.focused({"app": "claude"}, clients), "0xc")
        self.assertEqual(self.focused({"app": "", "desktopEntry": ""}, clients), "none")
        self.assertEqual(self.focused({}, clients), "none")

    def test_focus_miss_reasons_separate_windowless_senders_from_mapping_problems(self):
        clients = [
            {"class": "vivaldi-stable", "address": "0x10"},
            {"class": "Chat", "address": "0x11"},
            {"class": "Chat", "address": "0x12"},
        ]
        self.assertEqual(self.focused({"app": "omasnap"}, clients), "none")
        self.assertEqual(self.miss({"app": "Chat"}, clients), "ambiguous")
        self.assertEqual(self.miss({"app": "Vivaldi", "body": "teams.microsoft.com\nHi"}, clients), "browser")
        mapped = {
            "app": "Vivaldi",
            "body": "teams.microsoft.com",
            "mappings": [{"origin": "teams.microsoft.com", "windowClass": "gone"}],
        }
        self.assertEqual(self.miss(mapped, clients), "browser")
        self.assertIsNone(self.miss({"app": "Vivaldi", "body": "teams.microsoft.com", "mappings": None}, clients))

    def test_focus_dispatch_uses_lua_syntax_then_the_legacy_dispatcher(self):
        self.box.hypr("clients", [{"class": "Chat", "address": "0xAbC1"}])
        self.assertEqual(self.box.ok("focus", {"app": "chat"}), "")
        self.assertEqual(self.box.calls(), [["-j", "clients"], ["dispatch", FOCUS + '0xAbC1" })']])
        (self.box.bin / "dispatch-fail-lua").touch()
        self.box.clear_calls()
        self.assertEqual(self.box.ok("focus", {"app": "chat"}), "")
        self.assertEqual(self.box.dispatches(), [[FOCUS + '0xAbC1" })'], ["focuswindow", "address:0xAbC1"]])
        (self.box.bin / "dispatch-fail-legacy").touch()
        self.assertEqual(self.box.run("focus", {"app": "chat"}).returncode, 1)

    def test_hyprland_failures_fail_the_job(self):
        (self.box.bin / "clients.json").write_text("not json")
        self.assertFalse(self.box.job("focus", {"app": "Chat"})["ok"])
        (self.box.bin / "clients.json").write_text("[" + " " * (4 * 1024 * 1024) + "]")
        self.assertFalse(self.box.job("focus", {"app": "Chat"})["ok"])
        self.assertEqual(self.box.dispatches(), [])
        (self.box.bin / "hyprctl").unlink()
        self.assertFalse(self.box.job("focus", {"app": "Chat"})["ok"])

    def test_hung_hyprctl_fails_the_job_and_serve_goes_on(self):
        # One serve worker runs every write, archive and forget: a hyprctl that
        # never answers must fail its job at the 3 s deadline, not hold the queue.
        pid_file = self.box.root / "hung.pid"
        (self.box.bin / "hyprctl").write_text(
            "#!%s\nimport os, time\nopen(%r, 'w').write(str(os.getpid()))\ntime.sleep(60)\n"
            % (sys.executable, str(pid_file))
        )
        started = time.monotonic()
        first, second = self.box.serve(
            [{"id": 1, "op": "focus", "data": {"app": "Chat"}}, {"id": 2, "op": "read", "data": {}}], timeout=10
        )
        self.assertEqual((first["id"], first["ok"], second["id"], second["ok"]), (1, False, 2, True))
        self.assertNotIn("reason", first)
        # The serve timeout above is 10 s; this bound fails a deadline that grew
        # well past 3 s and leaves room for qemu start-up and a loaded machine.
        self.assertLess(time.monotonic() - started, 7)
        # The pid file proves the fake ran; it was killed and reaped, not left behind.
        with self.assertRaises(ProcessLookupError):
            os.kill(int(pid_file.read_text()), 0)

    def test_serve_reports_the_focus_miss_reason(self):
        self.box.hypr("clients", [])
        jobs = [
            {"id": 1, "op": "focus", "data": {"app": "omasnap"}},
            {"id": 2, "op": "focus", "data": {"app": "Vivaldi", "body": "teams.microsoft.com"}},
        ]
        first, second = self.box.serve(jobs)
        self.assertEqual((first["ok"], first["out"], first.get("reason")), (True, "none\n", None))
        self.assertEqual((second["ok"], second["reason"]), (False, "browser"))
        self.assertEqual(set(first), {"id", "ok", "out", "error"})
        self.assertEqual(set(second), {"id", "ok", "out", "error", "reason"})

    def test_atomic_private_persistence_and_handled_removal(self):
        row = {"timestamp": 1000, "originalId": 3, "summary": "Hello", "body": "$(touch nope)"}
        self.box.write(dict(row, actionsJson='[{"identifier":"reply"}]'))
        path = self.box.popups / "1000-3.json"
        self.assertEqual(json.loads(path.read_text()), dict(row, appIcon="", image="", imageFormat=1))
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.box.ok("forget", {"keys": ["1000-3"]})
        self.assertFalse(path.exists())
        # The center reads this journal; Foamy never runs the center's scripts.
        self.assertEqual((self.box.base / "handled").read_text().split(), ["1000-3"])
        self.box.ok("forget", {"keys": ["1000-4", "1000-3"]})
        self.assertEqual((self.box.base / "handled").read_text(), "1000-4\n1000-3\n")
        self.assertEqual((self.box.base / "handled").stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.box.run("forget", {"keys": ["../secrets"]}).returncode, 1)
        self.assertEqual(self.box.run("forget", {"keys": ["1-1"] * 101}).returncode, 1)
        self.assertEqual(self.box.run("forget", {}).returncode, 1)
        self.assertFalse((self.box.root / "nope").exists())

    def test_approved_commands_are_added_once_removed_and_kept_private(self):
        file = self.box.base / "approved-commands.json"
        [empty] = self.box.serve([{"id": 1, "op": "approvals", "data": {}}])
        self.assertEqual((empty["ok"], json.loads(empty["out"])), (True, listing([])))
        self.assertFalse(file.exists(), "reading must not create the file")
        argv = ["omarchy-shell", "-q", "foamy.zendesk", "show", "48 21"]
        replies = self.box.serve(
            [
                {"id": 1, "op": "approve", "data": {"argv": argv}},
                {"id": 2, "op": "approve", "data": {"argv": argv}},
                {"id": 3, "op": "approve", "data": {"argv": ["other"]}},
            ]
        )
        self.assertTrue(all(reply["ok"] for reply in replies), replies)
        self.assertEqual(json.loads(replies[-1]["out"]), listing([argv, ["other"]]))
        self.assertEqual(json.loads(file.read_text()), {"version": 1, "commands": [argv, ["other"]]})
        self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        # Only an exact argv is removed: a near match leaves the list alone.
        near = self.box.job("revoke", {"argv": argv[:-1] + ["48", "21"]})
        self.assertEqual(json.loads(near["out"])["commands"], [argv, ["other"]])
        gone = self.box.job("revoke", {"argv": argv})
        self.assertEqual(json.loads(gone["out"]), listing([["other"]]))
        self.assertEqual(json.loads(file.read_text())["commands"], [["other"]])
        for bad in [[], ["-rf"], [""], ["prog", 1], "prog", ["prog", "a\0b"]]:
            reply = self.box.job("approve", {"argv": bad})
            self.assertFalse(reply["ok"], bad)
        self.assertEqual(json.loads(file.read_text())["commands"], [["other"]])

    def test_built_in_commands_stay_removed_until_approved_and_add_to_nothing(self):
        file = self.box.base / "approved-commands.json"
        keys, network = PRESETS[0], PRESETS[1]
        removed = self.box.job("revoke", {"argv": keys})
        self.assertEqual(json.loads(removed["out"]), listing([], [keys]))
        self.assertEqual(json.loads(file.read_text()), {"version": 1, "commands": [], "removedPresets": [keys]})
        # Read again (a restart): still removed. A near match removes nothing more.
        self.assertEqual(json.loads(self.box.job("approvals", {})["out"])["presets"], PRESETS[1:])
        self.box.job("revoke", {"argv": network + ["x"]})
        self.assertEqual(json.loads(file.read_text())["removedPresets"], [keys])
        # A built-in does not count as one of the 100, and Always allow brings it back.
        file.write_text(
            json.dumps({"version": 1, "commands": [["p%d" % i] for i in range(100)], "removedPresets": [keys]})
        )
        back = self.box.job("approve", {"argv": keys})
        self.assertTrue(back["ok"], back)
        self.assertEqual(json.loads(back["out"])["presets"], PRESETS)
        self.assertNotIn("removedPresets", json.loads(file.read_text()))
        self.assertEqual(len(json.loads(file.read_text())["commands"]), 100)
        # A repeated entry (a hand edit) counts once and is written once.
        file.write_text(
            json.dumps({"version": 1, "commands": [["a"], ["a"]], "removedPresets": [keys] * 7 + [network]})
        )
        self.assertEqual(json.loads(self.box.job("approvals", {})["out"]), listing([["a"]], [keys, network]))
        self.assertTrue(self.box.job("revoke", {"argv": PRESETS[2]})["ok"])
        written = json.loads(file.read_text())
        self.assertEqual((written["commands"], len(written["removedPresets"])), ([["a"]], 3), written)
        self.assertEqual(json.loads(self.box.job("approvals", {})["out"])["presets"], [])
        # An unknown key (a misspelt "removedPresets") makes the file unreadable.
        file.write_text(json.dumps({"version": 1, "commands": [], "removedPreset": [keys]}))
        unknown = self.box.job("allowed", {"argv": keys})
        self.assertEqual((unknown["ok"], unknown.get("reason")), (False, "unreadable"), unknown)
        self.assertIn("unknown key", unknown["error"])

    def test_two_helper_processes_never_bring_back_what_the_other_removed(self):
        # The worker and one-shot `revoke` calls change the file at the same
        # time; each change holds the lock from its read to its replace.
        file = self.box.base / "approved-commands.json"
        self.box.base.mkdir(parents=True)
        names = ["p%d" % i for i in range(80)]
        file.write_text(json.dumps({"version": 1, "commands": [[name] for name in names]}))
        file.chmod(0o600)
        done, lock = [], threading.Lock()

        def one_shot(part):
            for name in part:
                if self.box.run("revoke", {"argv": [name]}).returncode == 0:
                    with lock:
                        done.append(name)

        threads = [threading.Thread(target=one_shot, args=(names[40 + i :: 4],)) for i in range(4)]
        for thread in threads:
            thread.start()
        replies = self.box.serve([{"id": i, "op": "revoke", "data": {"argv": [names[i]]}} for i in range(40)])
        for thread in threads:
            thread.join()
        done += [names[reply["id"]] for reply in replies if reply["ok"]]
        self.assertGreater(len(done), 60, "most removals went through")
        left = [argv[0] for argv in json.loads(file.read_text())["commands"]]
        self.assertEqual([name for name in done if name in left], [], "a removal that reported success came back")
        self.assertEqual(sorted(left + done, key=names.index), names)
        # Another process holding the lock: a change fails as busy and changes nothing.
        before = file.read_bytes()
        holder = subprocess.Popen(
            ["flock", str(self.box.base / "approved-commands.lock"), "sleep", "4"], cwd=self.box.root
        )
        self.addCleanup(holder.wait)
        self.addCleanup(holder.kill)
        time.sleep(0.5)
        busy = self.box.job("revoke", {"argv": [left[0]] if left else ["p0"]})
        self.assertEqual((busy["ok"], busy.get("reason")), (False, "busy"), busy)
        self.assertEqual(file.read_bytes(), before)

    def test_allowed_answers_for_one_exact_argv_from_the_file_now(self):
        file = self.box.base / "approved-commands.json"
        reply = self.box.job("allowed", {"argv": PRESETS[1]})
        self.assertEqual(json.loads(reply["out"]), dict(listing([]), allowed=True))
        self.assertFalse(file.exists(), "asking must not create the file")
        self.assertTrue(self.box.job("approve", {"argv": ["prog", "a b"]})["ok"])
        for argv, granted in ((["prog", "a b"], True), (["prog", "a", "b"], False), (["prog"], False)):
            self.assertEqual(json.loads(self.box.job("allowed", {"argv": argv})["out"])["allowed"], granted, argv)
        # A hand edit counts at the next question; nothing is cached.
        file.write_text(json.dumps({"version": 1, "commands": [], "removedPresets": [PRESETS[1]]}))
        for argv in (["prog", "a b"], PRESETS[1]):
            self.assertFalse(json.loads(self.box.job("allowed", {"argv": argv})["out"])["allowed"], argv)
        self.assertTrue(json.loads(self.box.job("allowed", {"argv": PRESETS[0]})["out"])["allowed"])
        self.assertFalse(self.box.job("allowed", {"argv": []})["ok"])
        file.write_text("{not json")
        self.assertEqual(self.box.job("allowed", {"argv": PRESETS[0]}).get("reason"), "unreadable")

    def test_a_broken_symlinked_or_full_approvals_file_approves_nothing_and_is_kept(self):
        file = self.box.base / "approved-commands.json"
        self.box.base.mkdir(parents=True)
        real = self.box.root / "elsewhere.json"
        real.write_text(json.dumps({"version": 1, "commands": [["prog"]]}))
        cases = {
            "broken": lambda: file.write_text("{not json"),
            "wrong shape": lambda: file.write_text(json.dumps({"version": 1, "commands": [["prog", 7]]})),
            "oversized": lambda: file.write_text(json.dumps({"version": 1, "commands": []}) + " " * 262144),
            "symlink": lambda: file.symlink_to(real),
            "writable by others": lambda: (
                file.write_text(json.dumps({"version": 1, "commands": []})),
                file.chmod(0o620),
            ),
        }
        for name, make in cases.items():
            file.unlink(missing_ok=True)
            make()
            before = file.read_bytes() if not file.is_symlink() else None
            for op, data in (("approvals", {}), ("approve", {"argv": ["new"]}), ("revoke", {"argv": ["prog"]})):
                reply = self.box.job(op, data)
                self.assertEqual((reply["ok"], reply.get("reason")), (False, "unreadable"), (name, op, reply))
            if before is None:
                self.assertTrue(file.is_symlink(), name)
                self.assertEqual(json.loads(real.read_text())["commands"], [["prog"]])
            else:
                self.assertEqual(file.read_bytes(), before, name + ": the file was changed")
        file.unlink()
        file.write_text(json.dumps({"version": 1, "commands": [["p%d" % i] for i in range(100)]}))
        full = self.box.job("approve", {"argv": ["one more"]})
        self.assertEqual((full["ok"], full.get("reason")), (False, "full"), full)
        self.assertTrue(self.box.job("approve", {"argv": ["p7"]})["ok"], "an approved command is no new entry")

    def test_empty_state_home_means_the_default(self):
        # Service reads ~/.local/state when XDG_STATE_HOME is empty; the helper must write there too.
        env = dict(self.box.env, XDG_STATE_HOME="")
        row = {"timestamp": 1000, "originalId": 3, "summary": "Hello"}
        for op, data in [("serve", ""), ("write", json.dumps({"entry": row}))]:
            result = subprocess.run(
                prefix() + [op], input=data.encode(), capture_output=True, env=env, timeout=10, cwd=self.box.root
            )
            self.assertEqual(result.returncode, 0, result.stderr)
        base = self.box.home / ".local/state/foamy-notifications"
        self.assertEqual(json.loads((base / "popups/1000-3.json").read_text())["summary"], "Hello")
        self.assertEqual(base.stat().st_mode & 0o777, 0o700)
        self.assertFalse((self.box.root / "foamy-notifications").exists())

    def test_handled_journal_keeps_the_newest_thousand(self):
        self.box.base.mkdir(parents=True)
        (self.box.base / "handled").write_text(" ".join("%d-1" % i for i in range(1100)) + "\nbad ../x 5-5\n")
        self.box.ok("forget", {"keys": ["5-5", "9999-9"]})
        lines = (self.box.base / "handled").read_text().splitlines()
        self.assertEqual(len(lines), 1000)
        self.assertEqual(lines[-2:], ["5-5", "9999-9"])
        self.assertEqual(lines[0], "102-1")
        self.assertNotIn("bad", lines)

    def test_written_files_keep_every_json_value(self):
        entry = {
            "timestamp": 1000,
            "originalId": 3,
            "summary": "Hei på deg ☃ \U0001f600",
            "body": 'a\tb\n"q"\\ \x7f\x01/',
            "urgency": 2,
            "ratio": 0.5,
            "big": 1e16,
            "small": 1e-05,
            "neg": -0.0,
            "whole": 3.0,
            "flag": True,
            "none": None,
            "list": [1, [2, {}], []],
            "nested": {"k": "v", "n": -12345678901},
            "image": 3,
        }
        self.box.write(entry)
        # Service and the center parse these files: every value must come back
        # unchanged, as one JSON line.
        expected = dict(entry, appIcon="", image="", imageFormat=1)
        text = (self.box.popups / "1000-3.json").read_text()
        self.assertTrue(text.endswith("\n") and text.count("\n") == 1, text)
        self.assertEqual(json.loads(text), expected)
        self.assertEqual(json.loads(self.box.ok("read", {})), expected)

    def test_write_reports_sources_and_rejects_bad_identities(self):
        out = self.box.write(
            {"timestamp": 7, "originalId": 8, "summary": "S", "appIcon": "foot"}, sources={"image": "x"}, imageVersion=4
        )
        self.assertEqual(
            json.loads(out), {"key": "7-8", "version": 4, "sources": {"image": "x"}, "appIcon": "foot", "image": ""}
        )
        self.assertEqual(
            json.loads(self.box.write({"timestamp": 7, "originalId": 8, "summary": "S"}, sources=None))["version"], 0
        )
        self.assertEqual(self.box.write({"timestamp": "7", "originalId": "9", "summary": "S"}), "")
        self.assertTrue((self.box.popups / "7-9.json").exists())
        for entry in [
            {"timestamp": 1.5, "originalId": 1},
            {"timestamp": -1, "originalId": 1},
            {"timestamp": "x/../1", "originalId": 1},
            {"timestamp": 1},
            {"originalId": 1},
            {"timestamp": True, "originalId": 1},
        ]:
            with self.subTest(entry=entry):
                result = self.box.run("write", {"entry": dict(entry, summary="S")})
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertTrue(result.stderr.decode().startswith("foamy.notifications: "))
        self.assertEqual(self.box.run("write", {}).returncode, 1)
        self.assertEqual(sorted(p.name for p in self.box.popups.iterdir()), ["7-8.json", "7-9.json"])

    def test_one_shot_limits_and_errors(self):
        self.assertEqual(self.box.run("read", raw=b'{"x":"' + b"a" * LIMIT + b'"}').returncode, 1)
        self.assertEqual(self.box.run("read", raw=b'{"x":"' + b"a" * (LIMIT - 8) + b'"}').returncode, 0)
        self.assertEqual(self.box.run("read", raw=b"[]").returncode, 1)
        self.assertEqual(self.box.run("read", raw=b"not json").returncode, 1)
        result = self.box.run("no-such-op", {})
        self.assertEqual(result.returncode, 1)
        self.assertTrue(result.stderr.decode().startswith("foamy.notifications: "))
        self.assertEqual(self.box.run(None, {}, args=[]).returncode, 1)
        self.assertEqual(self.box.ok("read", raw=b"{}"), "")
        # Only the worker may approve: the command line adds no grant and
        # brings back no removed built-in.
        file = self.box.base / "approved-commands.json"
        self.assertEqual(self.box.run("approve", {"argv": ["prog"]}).returncode, 1)
        self.assertFalse(file.exists())
        self.assertTrue(self.box.job("revoke", {"argv": PRESETS[0]})["ok"])
        before = file.read_bytes()
        refused = self.box.run("approve", {"argv": PRESETS[0]})
        self.assertEqual(refused.returncode, 1)
        self.assertIn("approve runs only in the worker", refused.stderr.decode())
        self.assertEqual(file.read_bytes(), before)

    def test_fifo_image_cannot_block_storage(self):
        fifo = self.box.root / "fifo"
        os.mkfifo(fifo)
        destination = self.box.images / "1000-3-appIcon"
        row = {"timestamp": 1000, "originalId": 3, "summary": "Hello", "appIcon": "file://" + str(destination)}
        result = self.box.run(
            "write", {"entry": row, "copies": [{"from": str(fifo), "to": str(destination)}]}, timeout=2
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.box.saved("1000-3")["appIcon"], "")

    def test_copies_must_target_the_entry_image_names(self):
        for to in [
            str(self.box.images / "1000-4-appIcon"),
            str(self.box.root / "1000-3-appIcon"),
            "images/1000-3-image",
        ]:
            with self.subTest(to=to):
                row = {"timestamp": 1000, "originalId": 3, "summary": "Hello"}
                self.assertEqual(
                    self.box.run("write", {"entry": row, "copies": [{"from": "/dev/null", "to": to}]}).returncode, 1
                )
        self.assertFalse((self.box.popups / "1000-3.json").exists())

    def test_corrupt_and_oversized_restores_are_skipped(self):
        root = self.box.popups
        root.mkdir(parents=True)
        (root / "1000-1.json").write_text("")
        (root / "1000-2.json").write_text("x" * (LIMIT + 1))
        (root / "1000-4.json").write_text(json.dumps({"timestamp": 1000, "originalId": 5, "summary": "Wrong name"}))
        (root / "1000-6.json").write_text(json.dumps({"timestamp": 1000, "originalId": 6}))
        (root / "0-7.json").write_text(json.dumps({"timestamp": 0, "originalId": 7, "summary": "Zero"}))
        (root / "1000-10.json").write_text("[1]")
        (root / "notes.json").write_text(json.dumps({"timestamp": 1, "originalId": 1, "summary": "x"}))
        (root / "1000-9.json").write_text(json.dumps({"timestamp": 1000, "originalId": 8, "summary": "Via link"}))
        (root / "1000-8.json").symlink_to(root / "1000-9.json")
        self.box.write({"timestamp": 1000, "originalId": 3, "summary": "Good"})
        result = self.box.run("read", {}, timeout=2)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(result.stdout.splitlines()), 1)
        self.assertEqual(json.loads(result.stdout)["summary"], "Good")

    def test_read_orders_newest_first_and_normalizes_old_rows(self):
        self.box.popups.mkdir(parents=True)
        for stamp, ident in [(5, 1), (40, 2), (40, 10), (300, 1)]:
            (self.box.popups / ("%d-%d.json" % (stamp, ident))).write_text(
                json.dumps(
                    {
                        "timestamp": stamp,
                        "originalId": ident,
                        "summary": "S",
                        "imageFormat": 1,
                        "appIcon": "",
                        "image": "",
                    }
                )
            )
        (self.box.popups / "7-7.json").write_text(
            json.dumps({"summary": "Old", "timestamp": 7, "originalId": 7, "image": "image://raw"})
        )
        out = self.box.ok("read", {})
        rows = [json.loads(line) for line in out.splitlines()]
        self.assertEqual(
            [(r["timestamp"], r["originalId"]) for r in rows], [(300, 1), (40, 2), (40, 10), (7, 7), (5, 1)]
        )
        self.assertEqual(
            json.loads(out.splitlines()[3]),
            {"summary": "Old", "timestamp": 7, "originalId": 7, "image": "", "appIcon": "", "imageFormat": 1},
        )
        self.assertEqual((self.box.popups / "7-7.json").read_text(), out.splitlines()[3] + "\n")
        self.assertEqual(self.box.ok("read", {"history": True}), "")

    def test_read_returns_at_most_a_thousand_rows(self):
        self.box.popups.mkdir(parents=True)
        for stamp in range(1, 1003):
            (self.box.popups / ("%d-1.json" % stamp)).write_text(
                json.dumps(
                    {"timestamp": stamp, "originalId": 1, "summary": "S", "appIcon": "", "image": "", "imageFormat": 1}
                )
            )
        rows = [json.loads(line) for line in self.box.ok("read", {}).splitlines()]
        self.assertEqual((len(rows), rows[0]["timestamp"], rows[-1]["timestamp"]), (1000, 1002, 3))

    def test_context_reports_fullscreen_and_pointer_monitors(self):
        self.box.hypr(
            "monitors",
            [
                {
                    "name": "eDP-1",
                    "x": 0,
                    "y": 0,
                    "width": 2880,
                    "height": 1800,
                    "scale": 2,
                    "transform": 0,
                    "activeWorkspace": {"id": 1},
                    "specialWorkspace": {"id": 0},
                },
                {
                    "name": "DP-1",
                    "x": 1440,
                    "y": 0,
                    "width": 1920,
                    "height": 1080,
                    "scale": 1.0,
                    "transform": 1,
                    "activeWorkspace": {"id": 2},
                    "specialWorkspace": {"id": -98},
                },
            ],
        )
        self.box.hypr(
            "clients", [{"workspace": {"id": 1}, "fullscreen": 1}, {"workspace": {"id": -98}, "fullscreen": 2}]
        )
        self.box.hypr("cursorpos", {"x": 2000, "y": 1500})
        self.assertEqual(
            json.loads(self.box.ok("context", {"fullscreen": True, "pointer": True})),
            {"fullscreen": ["DP-1"], "pointer": "DP-1"},
        )
        self.assertEqual(self.box.calls(), [["-j", "monitors"], ["-j", "clients"], ["-j", "cursorpos"]])
        self.box.clear_calls()
        self.assertEqual(json.loads(self.box.ok("context", {})), {"fullscreen": [], "pointer": ""})
        self.assertEqual(self.box.calls(), [["-j", "monitors"]])
        self.box.hypr("cursorpos", {"x": 100, "y": 100})
        self.assertEqual(json.loads(self.box.ok("context", {"pointer": 1}))["pointer"], "eDP-1")
        self.box.hypr("monitors", [{"name": "X"}])
        self.assertEqual(self.box.run("context", {}).returncode, 1)

    def test_one_time_migration_from_the_4_0_layout(self):
        old = self.box.state / "omarchy/notifications"
        (old / "history").mkdir(parents=True)
        (old / "images").mkdir()
        image = "1000-1-image-" + "a" * 64 + ".png"
        (old / "images" / image).write_bytes(b"png")
        (old / "images/notes.txt").write_bytes(b"stock")
        (old / "1000-1.json").write_text(
            json.dumps(
                {"timestamp": 1000, "originalId": 1, "summary": "Live", "image": (old / "images" / image).as_uri()}
            )
        )
        (old / "history/900-2.json").write_text(json.dumps({"timestamp": 900, "originalId": 2, "summary": "Old"}))
        for stock in ("live.json", "history.json", "quiet.json"):
            (old / stock).write_text("[]")
        (self.box.state / "omarchy/notifications.json").write_text(json.dumps({"dnd": True, "snoozes": {"Chat": 5}}))
        self.assertEqual(json.loads(self.box.ok("migrate", {})), {"migrated": True, "moved": 2})
        live = self.box.saved("1000-1")
        self.assertEqual(live["image"], (self.box.images / image).as_uri())
        self.assertEqual((self.box.images / image).read_bytes(), b"png")
        self.assertEqual((self.box.images / image).stat().st_mode & 0o777, 0o600)
        self.assertTrue((self.box.history / "900-2.json").exists())
        self.assertFalse((old / "1000-1.json").exists())
        self.assertEqual((old / "images" / image).read_bytes(), b"png")
        self.assertTrue((old / "images/notes.txt").exists())
        for stock in ("live.json", "history.json", "quiet.json"):
            self.assertTrue((old / stock).exists())
        state = json.loads((self.box.base / "state.json").read_text())
        self.assertEqual(state, {"version": 5, "dnd": True, "snoozes": {"Chat": 5}})
        for folder in (self.box.base, self.box.popups, self.box.history, self.box.images):
            self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
        # Once only: later 4.0-layout files belong to whoever wrote them (stock 4.0).
        (old / "1100-3.json").write_text(json.dumps({"timestamp": 1100, "originalId": 3, "summary": "Stock"}))
        self.assertEqual(json.loads(self.box.ok("migrate", {})), {"migrated": False})
        self.assertTrue((old / "1100-3.json").exists())

    def test_changed_settings_are_preserved_and_reported(self):
        self.box.ok("migrate")
        path = self.box.base / "state.json"
        initial = {"version": 5, "dnd": False, "snoozes": {"future:project": {"label": "Review", "number": 10**60 + 1}}}
        path.write_text(json.dumps(initial))
        loaded = json.loads(self.box.ok("settings-read"))
        request = {"revision": loaded["revision"], "dnd": True, "snoozes": {"app:Mail": 10000}}
        with path.open("r+") as editor:
            self.assertNotEqual(
                self.box.run("settings-save", request).returncode, 0, "an open editor must retain its document"
            )
            self.assertEqual(json.load(editor), initial)
        saved = json.loads(self.box.ok("settings-save", request))
        updated = json.loads(path.read_text())
        self.assertEqual(updated["snoozes"], {**initial["snoozes"], "app:Mail": 10000})
        self.assertTrue(updated["dnd"])
        # An editor saves a byte-identical copy under a new inode.
        newer = self.box.base / "editor-save"
        newer.write_bytes(path.read_bytes())
        newer.replace(path)
        self.assertNotEqual(self.box.run("settings-save", {"revision": saved["revision"], "dnd": False}).returncode, 0)
        self.assertEqual(json.loads(path.read_text()), updated)

        refreshed = json.loads(self.box.ok("settings-read"))
        path.write_text(json.dumps({**updated, "notes": "keep"}))
        self.assertNotEqual(
            self.box.run("settings-save", {"revision": refreshed["revision"], "dnd": False}).returncode, 0
        )
        self.assertEqual(json.loads(path.read_text())["notes"], "keep")

    def test_managed_settings_keep_access_and_attributes(self):
        self.box.ok("migrate")
        state = self.box.base / "state.json"
        managed = self.box.root / "managed.json"
        state.rename(managed)
        state.symlink_to(managed)
        managed.chmod(0o640)

        def edit():
            revision = json.loads(self.box.ok("settings-read"))["revision"]
            return self.box.run("settings-save", {"revision": revision, "dnd": True})

        before = managed.stat()
        self.assertEqual(edit().returncode, 0)
        after = managed.stat()
        self.assertEqual((after.st_mode, after.st_uid, after.st_gid), (before.st_mode, before.st_uid, before.st_gid))
        self.assertTrue(state.is_symlink())
        self.assertTrue(json.loads(managed.read_bytes())["dnd"])
        # Special mode bits and a different owning group may also require refusal.
        for mode, group in [(0o1640, after.st_gid)] + [(0o640, gid) for gid in os.getgroups() if gid != after.st_gid][
            :1
        ]:
            os.chown(managed, -1, group)
            managed.chmod(mode)
            original = managed.stat()
            edit()
            current = managed.stat()
            self.assertEqual((current.st_mode, current.st_gid), (original.st_mode, original.st_gid))
        os.chown(managed, -1, after.st_gid)
        managed.chmod(0o640)
        # The editor's note and a read-only grant for a named user must survive.
        acl = struct.pack("<I", 2) + b"".join(
            struct.pack("<HHI", tag, perm, who)
            for tag, perm, who in [
                (1, 6, 0xFFFFFFFF),
                (2, 4, 65534),
                (4, 0, 0xFFFFFFFF),
                (16, 4, 0xFFFFFFFF),
                (32, 0, 0xFFFFFFFF),
            ]
        )
        for name, value in [("user.review", b"checked"), ("system.posix_acl_access", acl)]:
            with self.subTest(attribute=name):
                os.setxattr(managed, name, value)
                original = managed.stat()
                content = managed.read_bytes()
                result = edit()
                self.assertEqual(os.getxattr(managed, name), value)
                if result.returncode:
                    self.assertEqual(managed.stat().st_ino, original.st_ino)
                    self.assertEqual(managed.read_bytes(), content)
                    self.assertTrue(result.stderr.strip())
                os.removexattr(managed, name)

    def test_interrupted_publish_recovers_the_managed_original(self):
        self.box.ok("migrate")
        state = self.box.base / "state.json"
        managed = self.box.root / "managed.json"
        state.rename(managed)
        state.symlink_to(managed)
        loaded = json.loads(self.box.ok("settings-read"))
        saved = json.loads(self.box.ok("settings-save", {"revision": loaded["revision"], "dnd": True}))
        original = managed.read_bytes()
        recovery = next(self.box.root.glob(".foamy-settings-*"))
        held = recovery / ("held-" + saved["revision"].split(".")[0])
        managed.rename(held)
        self.box.ok("migrate")
        self.assertTrue(state.is_symlink())
        self.assertEqual(managed.read_bytes(), original)
        self.assertFalse(held.exists())
        # A successful editor save during an interruption wins; its predecessor is recoverable.
        managed.rename(held)
        newer = json.dumps({"version": 5, "dnd": False, "snoozes": {}}).encode()
        managed.write_bytes(newer)
        self.box.ok("migrate")
        self.assertEqual(managed.read_bytes(), newer)
        self.assertIn(original, [entry.read_bytes() for entry in recovery.iterdir() if entry.is_file()])

    def test_unrecognized_destination_defers_legacy_import_until_restored(self):
        old = self.box.state / "omarchy/notifications.json"
        old.parent.mkdir(parents=True)
        old.write_text('{"version":3,"dnd":true}')
        self.box.base.mkdir()
        state = self.box.base / "state.json"
        state.write_text('{"title":"Agenda"}')
        self.assertNotEqual(self.box.run("migrate", {}).returncode, 0)
        self.assertFalse((self.box.base / ".migrated-from-omarchy-notifications").exists())
        state.rename(self.box.base / "agenda.json")
        self.box.ok("migrate")
        self.assertTrue(json.loads(state.read_text())["dnd"])

    def test_migration_waits_for_recognized_legacy_settings(self):
        old = self.box.state / "omarchy/notifications.json"
        old.parent.mkdir(parents=True)
        state = self.box.base / "state.json"
        marker = self.box.base / ".migrated-from-omarchy-notifications"
        for document in ({"entries": ["meeting"]}, {"version": 2, "dnd": True, "pending": {}, "past": []}):
            original = json.dumps(document)
            old.write_text(original)
            self.assertNotEqual(self.box.run("migrate", {}).returncode, 0, "accepted an unknown legacy document")
            self.assertEqual(old.read_text(), original)
            self.assertFalse(state.exists())
            self.assertFalse(marker.exists())

        for document in (
            {"version": 1, "dnd": True, "entries": []},
            {"version": 2, "dnd": True, "pending": [], "past": []},
            {"version": 3, "dnd": True},
            {"version": 4, "dnd": True, "snoozes": {"app:Mail": 15}},
        ):
            with self.subTest(version=document["version"]):
                original = json.dumps(document)
                old.write_text(original)
                self.box.ok("migrate")
                self.assertEqual(
                    json.loads(state.read_text()), {"version": 5, "dnd": True, "snoozes": document.get("snoozes", {})}
                )
                self.assertEqual(old.read_text(), original)
                state.unlink()
                marker.unlink()

    def test_migration_reads_dnd_from_stock_quiet_after_the_4_5_migration(self):
        old = self.box.state / "omarchy/notifications"
        old.mkdir(parents=True)
        (old / "quiet.json").write_text(json.dumps({"dnd": True, "snoozes": {}}))
        self.box.ok("migrate", {})
        self.assertTrue(json.loads((self.box.base / "state.json").read_text())["dnd"])

    def test_migration_without_old_state_and_with_existing_state(self):
        self.assertEqual(json.loads(self.box.ok("migrate", {})), {"migrated": True, "moved": 0})
        self.assertEqual(
            json.loads((self.box.base / "state.json").read_text()), {"version": 5, "dnd": False, "snoozes": {}}
        )
        other = Sandbox()
        self.addCleanup(other.cleanup)
        other.base.mkdir(parents=True)
        os.chmod(other.base, 0o755)
        (other.base / "state.json").write_text('{"mine": 1}')
        other.ok("migrate", {})
        self.assertEqual((other.base / "state.json").read_text(), '{"mine": 1}')
        self.assertEqual(other.base.stat().st_mode & 0o777, 0o700)

    def test_serve_answers_each_job_and_drop_removes_own_copies(self):
        jobs = [
            {
                "id": 1,
                "op": "write",
                "data": {"entry": {"timestamp": 10, "originalId": 1, "summary": "A"}, "history": True},
            },
            {"id": 2, "op": "write", "data": {"entry": {"timestamp": 20, "originalId": 2, "summary": "B"}}},
            {"id": 3, "op": "drop", "data": {"before": 15}},
            {"id": 4, "op": "archive", "data": {"key": "20-2"}},
            {"id": 5, "op": "read", "data": {"history": True}},
            {"id": 6, "op": "unknown", "data": {}},
        ]
        replies = self.box.serve(jobs)
        self.assertEqual([r["id"] for r in replies], [1, 2, 3, 4, 5, 6])
        self.assertEqual([r["ok"] for r in replies], [True, True, True, True, True, False])
        self.assertEqual([json.loads(line)["summary"] for line in replies[4]["out"].splitlines()], ["B"])

    def test_serve_survives_bad_lines_and_creates_private_dirs(self):
        lines = [
            b"not json\n",
            b"\n",
            b"[1]\n",
            b'{"id": "x", "op": "read", "data": 5}\n',
            b'{"id": [1], "op": "read", "data": null}\n',
            b'{"id": 9, "op": "read", "data": {"pad": "' + b"a" * (LIMIT + 5000) + b'"}}\n',
            b'{"id": 10, "op": ["read"]}\n',
            b'{"id": 11, "op": "read"}\n',
            b'{"id": 12, "op": "read"}',
        ]
        replies = self.box.serve(None, raw=b"".join(lines))
        self.assertEqual([r["id"] for r in replies], [None, None, None, "x", [1], None, 10, 11, None])
        self.assertEqual([r["ok"] for r in replies], [False, False, False, False, True, False, False, True, False])
        for reply in replies:
            self.assertEqual(set(reply), {"id", "ok", "out", "error"})
            self.assertTrue(reply["ok"] or reply["error"])
        for folder in (self.box.base, self.box.popups, self.box.history, self.box.images):
            self.assertEqual(folder.stat().st_mode & 0o777, 0o700)

    def test_serve_accepts_a_line_up_to_the_limit(self):
        pad = LIMIT + 4096 - len(b'{"id": 1, "op": "read", "data": {"p": ""}}\n')
        line = b'{"id": 1, "op": "read", "data": {"p": "' + b"a" * pad + b'"}}\n'
        self.assertEqual(len(line), LIMIT + 4096)
        self.assertTrue(self.box.serve(None, raw=line + line)[1]["ok"])
        line = b'{"id": 1, "op": "read", "data": {"p": "' + b"a" * (pad + 1) + b'"}}\n'
        replies = self.box.serve(None, raw=line + b'{"id": 2, "op": "read"}\n')
        self.assertEqual([(r["id"], r["ok"]) for r in replies], [(None, False), (2, True)])

    def test_history_write_removes_the_stale_popup_copy(self):
        self.box.ok("migrate", {})
        image = self.box.images / ("5-5-image-" + "a" * 64 + ".png")
        image.write_bytes(b"png")
        self.box.write({"timestamp": 5, "originalId": 5, "summary": "Shown"})
        self.assertTrue((self.box.popups / "5-5.json").exists())
        # A queued update converted into a history write after the popup was dismissed.
        self.box.write({"timestamp": 5, "originalId": 5, "summary": "Updated"}, history=True)
        self.assertFalse((self.box.popups / "5-5.json").exists())
        self.assertEqual(self.box.saved("5-5", history=True)["summary"], "Updated")
        self.assertTrue(image.exists())

    def test_history_keeps_the_newest_hundred_with_their_images(self):
        self.box.ok("migrate", {})
        (self.box.images / "1-1-image").write_bytes(b"x")
        (self.box.images / ("1-1-appIcon-" + "b" * 64 + ".png")).write_bytes(b"x")
        (self.box.images / "1-1-notes").write_bytes(b"x")
        jobs = [
            {
                "id": i,
                "op": "write",
                "data": {"entry": {"timestamp": i, "originalId": 1, "summary": "S"}, "history": True},
            }
            for i in range(1, 106)
        ]
        self.assertTrue(all(r["ok"] for r in self.box.serve(jobs)))
        stamps = sorted(int(p.name.split("-")[0]) for p in self.box.history.iterdir())
        self.assertEqual(stamps, list(range(6, 106)))
        self.assertEqual(
            sorted(p.name for p in self.box.images.iterdir()),
            ["1-1-appIcon-" + "b" * 64 + ".png", "1-1-image", "1-1-notes"],
        )

    def test_clear_missing_and_unreadable_history(self):
        self.box.ok("clear")
        self.box.base.mkdir(exist_ok=True)
        self.box.history.write_bytes(b"user file")
        result = self.box.run("clear")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"Not a directory", result.stderr)
        self.assertEqual(self.box.history.read_bytes(), b"user file")

    def test_archive_delete_clear_drop_and_sweep(self):
        self.box.ok("migrate", {})
        for key in ["1-1", "2-2", "3-3", "4-4"]:
            stamp, ident = key.split("-")
            self.box.write({"timestamp": int(stamp), "originalId": int(ident), "summary": key})
            (self.box.images / (key + "-image")).write_bytes(b"x")
            (self.box.images / (key + "-extra")).write_bytes(b"x")
        preserved = {p.name for p in self.box.images.iterdir()}
        self.box.ok("archive", {"keys": ["1-1", "2-2", "9-9"]})
        self.assertEqual(sorted(p.name for p in self.box.history.iterdir()), ["1-1.json", "2-2.json"])
        self.assertEqual(sorted(p.name for p in self.box.popups.iterdir()), ["3-3.json", "4-4.json"])
        self.box.ok("delete", {"key": "3-3"})
        self.assertFalse((self.box.popups / "3-3.json").exists())
        self.assertEqual({p.name for p in self.box.images.iterdir()}, preserved)
        self.box.ok("clear", {})
        self.assertEqual(list(self.box.history.iterdir()), [])
        self.assertEqual({p.name for p in self.box.images.iterdir()}, preserved)
        self.box.write({"timestamp": 30, "originalId": 1, "summary": "H"}, history=True)
        self.box.ok("drop", {"keys": ["4-4"]})
        self.assertFalse((self.box.popups / "4-4.json").exists())
        self.box.ok("drop", {"before": 30})
        self.assertEqual(list(self.box.history.iterdir()), [])
        for bad in [{"before": -1}, {"before": 1.0}, {"before": True}, {"before": "3"}, {"keys": "x"}, {}]:
            with self.subTest(bad=bad):
                self.assertEqual(self.box.run("drop", bad).returncode, 1)
        for bad in [{"keys": ["x"]}, {"keys": ["1-1"] * 2049}, {"key": None}, {}]:
            with self.subTest(bad=bad):
                self.assertEqual(self.box.run("archive", bad).returncode, 1)
                self.assertEqual(self.box.run("delete", bad).returncode, 1)
        self.box.write({"timestamp": 50, "originalId": 5, "summary": "Live"})
        legacy = {
            "50-5-image",
            "50-5-appIcon-ab.png",
            "60-6-image",
            "60-6-appIcon-" + "c" * 64 + ".png",
            "leftover.tmp",
            ".foamy-x",
            "keep.txt",
        }
        for name in legacy:
            (self.box.images / name).write_bytes(b"x")
        (self.box.images / ".foamy-image-dir").mkdir()
        (self.box.images / ".foamy-image-dir/input").write_bytes(b"x")
        self.box.ok("sweep", {})
        self.assertEqual((self.box.images / ".foamy-image-dir/input").read_bytes(), b"x")
        for name in ["leftover.tmp", ".foamy-x"]:
            self.assertEqual((self.box.images / name).read_bytes(), b"x")
        self.assertEqual({p.name for p in self.box.images.iterdir()}, preserved | legacy | {".foamy-image-dir"})

    def test_migration_retries_unreadable_quiet_settings(self):
        old = self.box.state / "omarchy"
        quiet = old / "notifications/quiet.json"
        quiet.parent.mkdir(parents=True)
        primary = old / "notifications.json"
        marker = self.box.base / ".migrated-from-omarchy-notifications"
        state = self.box.base / "state.json"
        quiet.write_text('{"dnd":false}')
        for source in (primary, quiet):
            with self.subTest(source=source):
                source.write_text('{"dnd":true,"snoozes":{"Chat":5}}')
                source.chmod(0)
                try:
                    self.assertNotEqual(self.box.run("migrate", {}).returncode, 0)
                    self.assertFalse(state.exists())
                    self.assertFalse(marker.exists())
                finally:
                    source.chmod(0o600)
                self.box.ok("migrate")
                expected = {"version": 5, "dnd": True, "snoozes": {"Chat": 5} if source == primary else {}}
                self.assertEqual(json.loads(state.read_text()), expected)
                state.unlink()
                marker.unlink()
                source.unlink()

    def test_migration_waits_for_unavailable_settings_links(self):
        for name in ("primary", "quiet", "parent", "destination"):
            with self.subTest(name=name):
                box = Sandbox()
                self.addCleanup(box.cleanup)
                old = box.state / "omarchy"
                state = box.base / "state.json"
                marker = box.base / ".migrated-from-omarchy-notifications"
                link = {
                    "primary": old / "notifications.json",
                    "quiet": old / "notifications/quiet.json",
                    "parent": old,
                    "destination": state,
                }[name]
                link.parent.mkdir(parents=True, exist_ok=True)
                target = box.root / "temporarily-unavailable"
                link.symlink_to(target)
                self.assertNotEqual(box.run("migrate", {}).returncode, 0)
                self.assertFalse(marker.exists())
                self.assertFalse(state.exists())
                self.assertTrue(link.is_symlink())
                if name == "parent":
                    target.mkdir()
                    target = target / "notifications.json"
                settings = {"version": 5, "dnd": True, "snoozes": {} if name == "quiet" else {"Chat": 5}}
                target.write_text(json.dumps(settings))
                self.assertTrue(json.loads(box.ok("migrate"))["migrated"])
                self.assertEqual(json.loads(state.read_text()), settings)
                self.assertTrue(link.is_symlink())

    def test_completed_migration_checks_destination_and_marker(self):
        self.box.ok("migrate")
        marker = self.box.base / ".migrated-from-omarchy-notifications"
        state = self.box.base / "state.json"
        target = self.box.root / "managed-state"
        state.unlink()
        state.symlink_to(target)
        self.assertNotEqual(self.box.run("migrate", {}).returncode, 0)
        self.assertTrue(marker.is_file())
        self.assertTrue(state.is_symlink())
        target.write_text('{"dnd": true}')
        self.assertFalse(json.loads(self.box.ok("migrate"))["migrated"])
        self.assertEqual(target.read_text(), '{"dnd": true}')

        state.unlink()
        self.assertFalse(json.loads(self.box.ok("migrate"))["migrated"])
        self.assertEqual(json.loads(state.read_text()), {"version": 5, "dnd": False, "snoozes": {}})
        marker.unlink()
        marker.symlink_to(self.box.root / "unavailable-marker")
        self.assertNotEqual(self.box.run("migrate", {}).returncode, 0)
        self.assertTrue(marker.is_symlink())

    def test_migration_retries_a_failed_row_write_and_keeps_invalid_sources(self):
        old = self.box.state / "omarchy/notifications/history"
        old.mkdir(parents=True)
        valid = old / "1-1.json"
        valid.write_text(json.dumps({"summary": "a" * 2048}))
        invalid = {old / "2-1.json": b"[]", old / "3-1.json": b"x" * (LIMIT + 1)}
        for path, data in invalid.items():
            path.write_bytes(data)

        legacy = {"dnd": True, "snoozes": {"Chat": 5}}
        (self.box.state / "omarchy/notifications.json").write_text(json.dumps(legacy))

        # Leave room for the marker so a swallowed row error would report success.
        def limit_writes():
            signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
            resource.setrlimit(resource.RLIMIT_FSIZE, (1024, 1024))

        result = subprocess.run(
            [*prefix(), "migrate"],
            input=b"{}",
            env=self.box.env,
            cwd=self.box.root,
            capture_output=True,
            preexec_fn=limit_writes,
            timeout=10,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(valid.exists())
        self.assertFalse((self.box.base / ".migrated-from-omarchy-notifications").exists())
        state_file = self.box.base / "state.json"
        state = json.loads(state_file.read_text())
        self.assertEqual(state, {"version": 5, **legacy})
        state["snoozes"]["Mail"] = 10
        state_file.write_text(json.dumps(state))
        self.assertEqual(json.loads(self.box.ok("migrate"))["moved"], 1)
        self.assertEqual(json.loads(state_file.read_text()), state)
        self.assertEqual(self.box.saved("1-1", history=True)["summary"], "a" * 2048)
        for path, data in invalid.items():
            self.assertEqual(path.read_bytes(), data)

    def test_migration_preserves_legacy_unhashed_image_copies(self):
        old = self.box.state / "omarchy/notifications"
        (old / "history").mkdir(parents=True)
        (old / "images").mkdir()
        (old / "images/900-2-image").write_bytes(b"legacy")
        (old / "history/900-2.json").write_text(
            json.dumps(
                {"timestamp": 900, "originalId": 2, "summary": "Old", "image": (old / "images/900-2-image").as_uri()}
            )
        )
        self.box.ok("migrate", {})
        moved = self.box.images / "900-2-image"
        self.assertEqual(moved.read_bytes(), b"legacy")
        self.assertEqual((old / "images/900-2-image").read_bytes(), b"legacy")
        self.assertEqual(self.box.saved("900-2", history=True)["image"], moved.as_uri())

    def test_migration_keeps_text_when_the_legacy_image_directory_is_unreadable(self):
        old = self.box.state / "omarchy/notifications"
        images = old / "images"
        images.mkdir(parents=True)
        source = images / "1-1-image"
        source.write_bytes(b"original")
        history = old / "history"
        history.mkdir()
        (history / "1-1.json").write_text(json.dumps({"summary": "readable text", "image": source.as_uri()}))
        images.chmod(0)
        try:
            self.box.ok("migrate")
            self.assertEqual(self.box.saved("1-1", history=True), {"summary": "readable text", "image": ""})
        finally:
            images.chmod(0o700)
        self.assertEqual(source.read_bytes(), b"original")

    def test_migration_copies_only_complete_images_within_the_limit(self):
        old = self.box.state / "omarchy/notifications/images"
        old.mkdir(parents=True)
        limit = 5 * 1024 * 1024
        accepted = old / "1-1-image"
        rejected = old / "2-1-image"
        for path, size in [(accepted, limit), (rejected, limit + 1)]:
            with path.open("wb") as source:
                source.seek(size - 1)
                source.write(b"Z")
        history = old.parent / "history"
        history.mkdir()
        unreadable = old / "4-1-image"
        unreadable.write_bytes(b"unavailable")
        unreadable.chmod(0)
        for path in [accepted, rejected, unreadable]:
            key = path.name.removesuffix("-image")
            (history / (key + ".json")).write_text(json.dumps({"image": path.as_uri(), "summary": key}))
        invalid = {"summary": "still readable", "timestamp": 3, "originalId": 1, "image": (old / ("x" * 256)).as_uri()}
        (history / "3-1.json").write_text(json.dumps(invalid))
        self.box.ok("migrate")
        self.assertEqual(self.box.saved("4-1", history=True), {"image": "", "summary": "4-1"})
        self.assertTrue(unreadable.is_file())
        self.assertFalse((self.box.images / unreadable.name).exists())
        self.assertEqual(self.box.saved("3-1", history=True), {**invalid, "image": ""})
        self.assertEqual(self.box.saved("1-1", history=True)["image"], (self.box.images / accepted.name).as_uri())
        self.assertEqual(self.box.saved("2-1", history=True), {"summary": "2-1", "image": ""})
        self.assertEqual((self.box.images / accepted.name).read_bytes(), accepted.read_bytes())
        self.assertEqual(rejected.stat().st_size, limit + 1)
        self.assertFalse((self.box.images / rejected.name).exists())

    def test_image_uris_match_the_card_prefix_for_any_state_path(self):
        # The card shows a converted image only under the prefix that
        # NotificationLogic.normalizedImage builds from Service's imagesDir.
        image = "1000-1-image-" + "a" * 64 + ".png"
        root = str(self.box.root)
        # A trailing slash gives Service a double slash that the helper's path
        # does not have. pathlib keeps exactly two leading slashes, folds
        # three or more into one and drops "." parts.
        for state_home in [
            root + "/st!'()* ate",
            root + "/tilstand ø",
            root + "/trailing/",
            "/" + root + "/two",
            "//" + root + "/three",
            root + "/./dot",
        ]:
            with self.subTest(state_home=state_home):
                old = Path(state_home) / "omarchy/notifications"
                (old / "images").mkdir(parents=True)
                (old / "images" / image).write_bytes(b"png")
                (old / "1000-1.json").write_text(
                    json.dumps(
                        {
                            "timestamp": 1000,
                            "originalId": 1,
                            "summary": "Live",
                            "image": (old / "images" / image).as_uri(),
                        }
                    )
                )
                env = dict(self.box.env, XDG_STATE_HOME=state_home)
                result = subprocess.run(
                    prefix() + ["migrate"], input=b"{}", capture_output=True, env=env, timeout=10, cwd=self.box.root
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                uri = json.loads((Path(state_home) / "foamy-notifications/popups/1000-1.json").read_text())["image"]
                self.assertTrue(uri.endswith("/" + image), uri)
                # Service.qml: stateDir is XDG_STATE_HOME + "/foamy-notifications/", imagesDir adds "images/".
                self.assertEqual(card_image(uri, state_home + "/foamy-notifications/images/"), uri)


if __name__ == "__main__":
    unittest.main()
