# Foamy Notifications

Compact notification popups for Omarchy 4.5 or 4.6, styled to match
[Foamy Notification Center](https://github.com/foamrider/foamy-notification-center).

![Foamy Notifications: a grouped chat message with actions, a screen recording with Omarchy action buttons, and a critical sign-in code alert with a copy button](preview.png)

## Install

Requires Omarchy 4.5 or 4.6, Quickshell and the standard Omarchy tools (including `hyprctl` and
`omarchy-shell`) on an x86_64 or aarch64 CPU: persistence, window focus and
favicons run in the bundled helper (`bin/<arch>/foamy-notifications-helper`),
so no Python is needed. On other CPUs popups still show, but nothing is saved,
focused or converted from image files, and popups stay on the last known
monitor. Notification Center is optional.
File-backed app icons and sender pictures also need `file` and ImageMagick 7
(`magick`). The image cache requires user extended attributes and Linux file
leases. When these or the conversion tools are unavailable, notifications keep
their text, actions and icon fallback.

Sender files are converted outside the shell to PNGs of at most 720 × 720 pixels,
with the same decoder policy as Notification Center: no delegates or disk pixel
cache, 128 MiB pixel cache, a 512 MiB process-memory limit and a five-second
deadline. Input and output are limited to 5 MiB. Failed conversions never expose
the original image to Qt. Existing popup images are normalized before restoration.

Quickshell removes raw `image-data` buffers before plugins can validate them.
The popup therefore never renders its raw-image provider and immediately releases
native notifications carrying it, including raw-image replacements. For these
notifications, only bounded primitive snapshots enter monitor-context and
persistence queues. Text, website
favicons, named app icons and the normal app-focus fallback remain available.
A local `image-path` or file app icon can still be converted, but the sender may
delete that file when notified of closure; unavailable files use the icon fallback.
No network image retrieval is used.

This release ends sender callbacks and further in-place updates for raw-image
notifications. For example, a chat avatar sent as raw pixels means buttons such
as Reply or Mark read disappear, and clicking focuses the app rather than
invoking its notification-specific action. A raw image combined with a local-file
hint has the same tradeoff because Quickshell still holds the raw buffer. File-only
images, named theme icons and text-only notifications keep their live callbacks
and replacement behavior. Structured Omarchy command hints remain independent of
sender callbacks. The plugin cannot prevent Quickshell's initial buffer allocation;
it prevents those buffers accumulating in retained popup or history callbacks.

Sender metadata is checked before tracking notifications or queuing snapshots:
app names are limited to 256 characters, app icons/local paths to 4096, titles to
4096, bodies to 16384, desktop entries to 512, glyphs to 64, and command hints to
8192. Encoded image URLs may use up to 12288 characters. At most 32 incoming
actions are accepted, with identifiers limited to 256 characters and labels to
512. Oversized notifications or updates are rejected rather than truncating a
path, action identifier or command. A rejected update releases its live callback;
the previous popup text remains available.

Persistence runs in one long-lived helper process fed newline-delimited JSON, so
a burst of notifications no longer spawns a process per write. If the queue is
full, the popup is still shown; only its restart survival is skipped and logged.
Persistence packets are limited to 128 KiB of UTF-8 before entering the queue.
Pending work is limited to 128 jobs and 1 MiB of serialized payload/command data;
notification writes may use at most 64 jobs and 768 KiB, reserving the rest for
actions, reads and cleanup. There is only one running file job. The service tracks
at most 256 live notification sources, plus at most 100 briefly waiting for monitor
context. New work is rejected when a limit is reached, and the error is reported
through logs and `foamy.notifications state`. Rejected/cancelled DND writes release
their callbacks without retrying. Handling, replacement removal and history
clearing cancel obsolete pending writes; expiry still archives ordinary messages.
Normal delivery resumes as the backlog drains. These limits protect the plugin's
retained work; they do not change Quickshell's D-Bus implementation.

```sh
omarchy plugin add https://github.com/foamrider/foamy-notifications.git --enable
omarchy restart shell
```

Enabling the plugin replaces `omarchy.notifications`. Run only one notification
server. The Omarchy notification commands, keybindings and do-not-disturb control
continue to work (see "Omarchy 4.5" below).

## Use

- Website favicons or app icons stay in a slim header; sender images appear beside the message.
- Hover to pause the timer. A smooth, optional line shows the remaining time.
- Left-click or use an action to handle a notification and remove it from history.
  Right-click hides the popup and keeps it in history. × does the same by default;
  enable **X removes from history** in the center's Foamy Notifications settings
  to remove the popup's whole duplicate group from history instead.
- Left-clicking a notification with no action from an app that has no window
  (such as a screenshot tool's "copied" notice) just closes it, like right-click.
- Exact duplicates share a card. At most `maxVisible` cards show (5 by
  default, fewer if they do not fit the screen). The rest wait in a queue
  instead of going to history, and show as cards leave (dismissed, expired or
  handled), oldest first. A waiting card's timer starts when it shows, so it
  gets its full time on screen, and it joins the bottom of the stack, so the
  cards already there do not move. Critical alerts go first, but when the
  limit is 2 or more one slot stays for normal notifications, so a stack of
  critical alerts that never expire cannot keep everything else waiting. A
  newer critical alert rotates the oldest one back into the queue, and
  waiting critical alerts show newest first, so they cannot keep a new alert
  off the screen either. For example, at a limit of 3, one normal
  notification followed by three critical alerts shows the normal one and
  the two newest criticals, and the first critical waits. A normal
  notification that waits more than 5 minutes (`maxWaitSec`) goes to
  history, where the center still lists it, so a flood of notifications
  cannot keep a later one waiting for longer than that. A small
  "+N waiting" note under the stack counts the queue. Details, and how the
  queue survives a restart: [overflow queue](CONFIGURATION.md#overflow-queue).
- As in stock Omarchy 4.6, a notification with the `omarchy-sticky` hint
  (`omarchy-notification-send --sticky`, or `-h boolean:omarchy-sticky:true`
  or `-h int:omarchy-sticky:1`) has no popup timeout. Updates keep it on screen while the hint is set.
  A restart restores it within the configured `restoreMaxAgeSec` limit. An update that drops
  the hint starts the normal timeout. Do Not Disturb and snoozes still send it
  to history, and it takes a normal card's place in the overflow queue, so
  cards waiting behind sticky ones still go to history after `maxWaitSec`.
- As in stock Omarchy 4.5, new notifications, critical alerts too, wait while
  the pointer is over the stack, so nothing moves under it. They show on top
  when the pointer leaves, or after 30 seconds at most:
  [hold while hovered](CONFIGURATION.md#hold-while-hovered).
- Hover the card to reveal the snooze button to the left of the timestamp.
  It also appears on keyboard focus. The button snoozes that sender for
  15 minutes, 30 minutes, 1 hour, or 4 hours. Browser notifications use the
  identified website. Snoozed arrivals
  stay in history; expiry resumes new arrivals without replaying the backlog.
- Detected verification codes have a copy button. New saved notifications with
  a detected code become a redacted placeholder, including their sender metadata,
  image paths and commands. Detection is heuristic; unrecognized codes are not redacted.
  Copy uses the existing `wl-copy --sensitive` command and attempts to clear the clipboard
  after 60 seconds while the service is running only when it still contains that code. Clipboard failures
  leave the popup available with an error.
- Omarchy's own action buttons (`omarchy-notification-send --action …`, the
  4.5 `omarchy-actions` hint, up to three, e.g. "Open" and "Omacut" on a screen
  recording) appear first in the footer. They run like a click command: handling
  is saved first, then the command starts.
- A command that a notification asks to run (Omarchy's click command,
  `omarchy-exec-argv`, and these buttons, `omarchy-actions`) runs only when you
  approved that exact command. The first click opens a prompt above the card,
  with a 2 px accent frame and a solid accent band "Command approval" that no
  card can draw. It shows the whole command, each quoted argument in its own
  row with its number in a gutter and a line above it, so one argument never
  looks like two. Only the visible printable ASCII characters show as
  themselves; every other character shows as its code, for example `\u{E5}` for å and
  `\u{410}` for the Cyrillic А (a newline, tab or carriage return as `\n`,
  `\t` or `\r`). Letters of different scripts can look the
  same in the prompt's font (Latin A and Cyrillic А), so two different
  commands could otherwise look alike. A space inside an argument shows as
  `\u{20}` too, so it stays visible where a long argument wraps; two or more
  spaces show as one escape with their count, for example `\u{20×120}`. So
  one rule covers the box: every character but the visible printable ASCII
  ones shows as an escape. A double quote or a backslash inside an argument
  gets a backslash before it, so a sender's own text `\u{20}` shows as
  `\\u{20}`, never as a space. A command with text that is not valid UTF-16
  (a lone surrogate) is no command: the click neither asks nor runs it,
  because the text shown, stored and run would differ. Choose **Run once**, **Always allow** or
  **Cancel**. The prompt opens on the output where you clicked. The approving
  controls work only after a short delay, only when the whole command was on
  screen (scroll a long one to its end; a change of width asks for that
  again) and only after the pointer was seen at least 32 px from where it was
  when the prompt opened. Until then they are dimmed, and a line below the
  command says "Move the pointer, or tap another spot, to use these buttons."
  The release of the click that opened the prompt does not count, so a second
  click on the same place, also on a card made to look like the prompt,
  approves nothing. A press on Run once or Always allow 32 px or more from
  that place approves at once, so one touch tap there is enough; with touch,
  when the prompt opened without a pointer on its output (from the keyboard,
  the center or IPC), the first tap sets the place and a tap on another spot
  of the button, 32 px or more away, approves. The command box gets smaller on a
  low output, so all three buttons stay on screen. **Cancel** always works, also
  while **Always allow** is being saved: the command then does not run, but the
  saved approval stays. A command longer than 2,048 shown characters cannot be approved. The
  card stays while the prompt is open; the prompt closes when the notification
  changes, is replaced or closed by its sender, or is dismissed, and a click
  then asks again. The prompt also shows for a click from Notification Center
  and during Do Not Disturb. With keyboard mode (`act`) the prompt starts on
  Cancel; Tab and the arrow keys move, Up/Down scroll, Enter answers and Escape
  declines. **Always allow** stores the exact argument list: after that, any
  notification from any sender that carries the same list runs it on click
  without asking. At each click Foamy's helper reads the file of
  always-allowed commands again and answers for that exact list; a command
  runs without the prompt only when the answer is "allowed". When the file
  cannot be read, the helper is busy or does not answer within 2 seconds, the
  prompt opens. Three Omarchy commands are always allowed from the start
  (see [Always-allowed commands](#always-allowed-commands)). Remove
  always-allowed commands in Notification Center's settings. The app's own D-Bus actions (`--action` with `notify-send`) are
  callbacks to the sender, not commands, and never ask.
- Body text renders the stock 4.5 markup subset (bold, italic, underline,
  strike, line breaks); other tags stay literal and entities are decoded.
- Explicit link/meeting buttons open validated HTTP(S) destinations. Normal
  body clicks and sender actions keep their existing behavior. No links open automatically.
- Actions share a compact footer with centered icons and labels. Link buttons use
  an external-link icon; copied codes show a green check. Multiple actions use
  equal-width sections, with additional rows when needed. The footer follows the
  active theme and disappears when there are no actions.
- A Hyprland portal screen-sharing stream offers a 30-minute global snooze.
  Nothing is muted automatically. If PipeWire or stream metadata is unavailable,
  manual snooze and DND still work. Turn the prompt off in the center's settings.
- Critical alerts have a colored edge and stay until dismissed by default.
  Enable **Do Not Disturb also silences critical alerts** in the center’s Foamy
  Notifications settings to send them directly to history during DND, including
  Omarchy crash alerts. The option is off by default; transient alerts are not stored.
- Cards fade in and out. While the pointer is inside the stack, cards that
  leave above it keep their space, so the hovered card does not move away;
  closing a card (or one leaving below the pointer) slides the cards below up.
  A waiting card that shows joins below the others, and a new one waits until
  the pointer leaves, so neither pushes the hovered card, and the hovered card
  keeps its slot.
  With Omarchy's animations off, they move at once.

Configure timeout, compact layout, images, monitor placement, fullscreen
suppression, and browser app matching in `shell.json`. See
[configuration and validation](CONFIGURATION.md) for all settings and checks.

Actions supplied by an app work while that app is connected, except for raw-image
notifications released as described above. Restored messages
cannot recover old app callbacks. Failed actions keep the notification available
for retry. The center retains its own history and optional image previews.

Notification Center can invoke a live default action through
`foamy.notifications invokeDefaultWithApproval <timestamp-id>` (older centers
call `invokeDefault`). The method returns `invoked`, `checking` (a sender's
command: Foamy asks its helper whether the command is always allowed, then
runs it or opens its approval prompt), `approval` (Foamy opened its approval
prompt and nothing ran), `unavailable`, `busy`, or `invalid`. The older name
`invokeDefault` returns `invoked` in place of `checking` and `approval`: an
older center takes every other answer but `busy` as a failure, and would then
open the picture or focus the app and remove the entry while Foamy runs the
command or asks. With such a center the click still asks in Foamy's prompt,
and the center closes as after a run. It accepts only an exact current notification
key and handles that notification without clearing its whole duplicate group.
For a visible popup with its current tracked native identity, its structured
command runs with the same persist-before-launch ordering as a popup click.

With the center enabled, a notification's live actions stay available after
popup expiry, hiding, and DND silencing, so the center offers the same click and
buttons as the popup: the sender's own actions, and Omarchy's structured click
command (`omarchy-exec-argv`) and `--action` buttons (`omarchy-actions`).
`foamy.notifications centerActions` returns `{ "<timestamp-id>": ["label", …] }`
for every notification whose buttons the center may still press, and
`invokeCenterActionWithApproval <timestamp-id> <index>` (or the older name
`invokeCenterAction`) presses one (the same results as
`invokeDefaultWithApproval`, and as `invokeDefault` for the older name). Foamy runs the action itself, with the popup's
persist-before-launch ordering; the center only shows labels.

These actions live only in this shell's memory, taken from the notification as
it arrived: restored and archived command vectors are never used, and nothing is
read back from a file. They are released 24 hours after the notification arrived,
when at most `historyLimit` (100) are retained (oldest first), on sender closure,
successful handling, history dismissal/clearing, disabling the center, and on any
shell or browser restart. Replacements update the retained entry. Foamy tells the
center (`peerChanged actions`) when the set changes. Unavailable actions still use
the center's fixed image opener or app-focus fallback. The center preserves
standard Omasnap and legacy Tensaku screenshot actions as a fixed image-editing intent through
expiry and reload.

After durable history removal, the center calls `releaseHistory <keysCsv>`
(up to 100 exact keys), or `releaseHistoryBefore <timestamp>` after clearing.
The cutoff preserves notifications received after the clear request. Cleanup
also covers visible popups and silenced notifications still being written.
These cleanup calls are optional when using stock or older notifications.

### Always-allowed commands

**Built-in commands.** Three of Omarchy 4.5's first-run notices (the files
`welcome.sh`, `wifi.sh` and `setup-agent.hook` in
`~/.local/share/omarchy/install/user/first-run/`) ask for a click that runs
one of these commands. Foamy allows these three exact commands without the
prompt:

- `omarchy-menu-keybindings` (opens the keybindings menu)
- `omarchy-shell shell toggle omarchy.network` (opens the network panel)
- `omarchy menu summon setup.default.agent` (opens the agent setup menu)

This means that any sender, also a sandboxed app, can send a notification
whose click runs one of these three. Each only opens a menu or a panel where
you choose what happens.

The other first-run notices start a command in a floating terminal:
`omarchy-update`, `omarchy-setup-security-fingerprint` and
`omarchy-setup-git`. These are not built in, so a click on them asks. The
first two change the system after sudo authentication without a further
question (the update starts, packages are installed and PAM files change),
and the third changes your Git settings and can sign you in to GitHub. Choose
**Always allow** if you want one of them to run without asking.

The list of built-in commands is fixed in
Foamy's helper: only the exact argument lists above match (one more, one less
or one different argument asks), and no file, setting, IPC call or
notification adds to it. They do not count against the 100 commands, so
**Always allow** brings back a removed one also when the list is full.

To remove one, select it in Notification Center's settings (the list marks it
**Built in**) and remove it. A click on it then asks again, also after a
restart or an update; the removal is stored in the file below. Choose
**Always allow** in the prompt to allow it again.

**Editing the list by hand.** You can approve your own commands in the file
`~/.local/state/foamy-notifications/approved-commands.json` (in
`$XDG_STATE_HOME` when that is set). Its format is JSON, one argument list
(the program, then each argument as its own string) per command:

```json
{"version": 1, "commands": [["notify-send", "Backup", "done"]]}
```

The optional `"removedPresets": [[…], …]` holds the built-in commands you
removed; delete an entry there to allow that built-in again. The helper reads
the file only when all of these are true:

- it has only the keys `version`, `commands` and `removedPresets` (a
  misspelt key, such as `removedPreset`, is rejected);
- it is a regular file, not a symlink, owned by you, and no other user or
  group can write it (mode 0600 or 0644; a new file made with umask 002 is
  0664, which is rejected);
- it is at most 256 KiB, valid JSON (no trailing comma), with `"version": 1`;
- `commands` holds at most 100 commands, and `removedPresets` at most 100
  entries; an entry written twice counts once, and Foamy writes it once;
- each command is a list of 1 to 32 strings, each at most 4,096 characters
  and without NUL, whose program is not empty and does not start with `-`.
  A command written as one string (`"notify-send Backup done"`) is rejected.

Foamy does not watch the file. The helper reads it at each click, so an edit
takes effect at the next click. A file that breaks a rule is kept as it is,
and every command asks, the built-in ones too (Foamy cannot know which ones
you removed); this is also true when the file is replaced by a symlink.
When you repair the file (or replace the symlink with a regular file), the
next click uses it. When the state directory is moved or made again, the
helper reads the file at the path above, so commands in the moved folder no
longer count. Notification Center's settings read the list when they show it
and after Foamy changed it. For a file that breaks a rule they say "The list
of always-allowed commands could not be read, so none are allowed."
(`approvedCommands` reports the state `unreadable` and the error "Cannot
read the always-allowed commands; none are allowed"), and **Always allow** is
off until you fix or delete the file. A deleted file means no commands of
your own and all three built-in commands.

Foamy writes the file when you choose **Always allow** and when you remove a
command in the settings. It then reads the file, changes it and replaces it in
one step, holding the lock file `approved-commands.lock` beside it from the
read to the replace, so two of Foamy's helper processes never undo each
other's change; a change that cannot take the lock within 2 seconds fails and
is shown as not saved. An edit saved while Foamy writes, or an editor that saves a copy it
opened before Foamy wrote, can lose one of the two changes. Open the file
again after you used the prompt or the settings.

This is safe because only a process that can write your files can change
this file, and such a process can already run any command as you.

## Omarchy 4.5

The `notifications` IPC target matches stock 4.5.0, so the default bindings work:
**SUPER+comma** (`act`: dismiss the newest card, press its only button, or click
it; with several choices it hands over the keyboard), **SUPER+CTRL+comma**
(`keyboard`), SUPER+SHIFT+comma (`dismissAll`), SUPER+ALT+comma (`dismissOne`)
and SUPER+SHIFT+ALT+comma (`showHistory`). Also available: `invokeAction <n>`,
`invokeLast`, `count`, `expand`, `probe`, `isDnd`, `toggleDnd`, `setDnd`,
`dismiss <summary>`, `clear` (empties history, keeps the popups), `snoozes`
and `ping`. IPC is answered over the shell socket.

Keyboard mode: Up/Down, `j`/`k` or Tab move between cards, Enter or Space clicks,
Delete dismisses, `1`–`9` press the numbered button, Escape (or ten idle seconds)
gives the keyboard back. Notifications never take the keyboard on their own.
`dismissOne` hides the whole newest card, including grouped duplicates, and
`dismissAll` hides every popup, waiting ones too; both preserve history. The close button and
keyboard Delete follow `closeButtonRemovesHistory`. The empty-history message
can always be dismissed and is never written to history.

**State directory.** Foamy keeps its state in its own folder,
`~/.local/state/foamy-notifications/`. On its first start this version moves its
popups, history, images, DND and snoozes out of `~/.local/state/omarchy/notifications`
(the older layout), once. Stock files (`live.json`, `history.json`, `quiet.json`) are
never touched. Foamy imports settings from the old `omarchy/notifications.json` into
a new `foamy-notifications/state.json`. Startup leaves an existing destination
in place. DND and snooze changes update only the selected settings, including
when the file is managed through a link. If the file was edited or replaced
since loading, the service reports a save conflict. Reload the service to use
the newer settings. An unrecognized destination keeps a pending legacy import
available for retry after the destination is restored or moved aside.

Settings saves require a filesystem that supports Linux file leases and
no-replace renames. The helper keeps a private `.foamy-settings-…` recovery
directory beside the resolved settings file. It refuses a save if the new inode
would change the owner, group or permission bits, or if either inode carries
extended attributes such as a POSIX ACL. The existing file keeps its metadata.

Linux cannot condition an atomic replacement on the identity of the old inode.
Between moving that inode to recovery and publishing the prepared file, a
direct reader can briefly see a missing file. Foamy serializes its own reads,
saves and migration. After an interrupted save it restores the original if
the target is missing. If a newer document is already there, it keeps the
older copy under `preserved-…` in the recovery directory.

Until the initial settings read finishes, DND and snooze changes return
`error: Notification settings are loading. Try again.` and can be retried.
If that read fails, these controls work for the current session and Center
continues to show the persistence warning.

The center's More options menu offers global snooze and resume. CLI equivalents:

```sh
omarchy-shell notifications snoozeAll 30
omarchy-shell notifications unsnooze ""
```

`foamy.notifications state` reports snooze deadlines and screen-sharing state.
Stock Omarchy has no timed snooze; the center hides that menu there.
DND bypass rules also apply to snoozes; normal Omarchy action feedback still appears.

### Notification Center contract

The two plugins talk over IPC only; neither reads, writes or deletes the other's
files or runs the other's scripts. Foamy publishes its read-only file locations
with `foamy.notifications storeInfo`, and answers `invokeDefaultWithApproval`,
`invokeCenterActionWithApproval`, `invokeDefault`, `centerActions`,
`invokeCenterAction`, `approvedCommands`, `removeApprovedCommand`,
`releaseHistory`, `releaseHistoryBefore` (which now also delete Foamy's own copies),
`preferences` and `setPreference` (Foamy saves its own `shell.json` entry through
the host's `shell.updateEntryInline`). It
appends handled keys to its `handled` journal before running a click command,
then calls `foamy.notification-center.store handled` and `peerChanged`
(`store`, `preferences`, `actions` when its live actions change, or
`approvals` when the always-allowed commands change). The
foamy-kit `FoamyPeerIpc` answers in-process on 4.5 and falls back
to `omarchy-shell`. Shared files are listed in `tests/shared-files.sha256`.

The `preferences` reply includes `settingsPersistenceError` for DND and timed
snoozes. An empty string means there is no known settings persistence error.
A failure returns a fixed recovery message and triggers
`peerChanged("preferences")`. Later edits apply to the session only and keep
the error available until Foamy reads valid settings on reload; a save that
started before the failure and finishes after it does not clear it. Each
reload triggers `peerChanged("preferences")` again once it has read the
settings, or failed to.

`storeInfo` has `"commandApproval": true`: this Foamy runs a sender's command
only after the user approved it in Foamy's own prompt, and its click and button
calls can return `checking` and `approval`. Only a Foamy with the prompt has
`invokeDefaultWithApproval` and `invokeCenterActionWithApproval`; a center calls
only those, so an older Foamy (which ran commands without asking) answers with
an error and runs nothing, even when the center's last `storeInfo` is out of
date. `invokeDefault` and `invokeCenterAction` stay, with the same approval,
for older centers; they answer `invoked` for a click Foamy took (see above). `approvedCommands` returns the list Foamy read last and reads it again (a
later call has the new list):
`{"state": "ready" | "loading" | "unreadable", "error": "…", "limit": 100,
"commands": [{"argv": […], "display": "…", "builtIn": true | false}, …]}`,
the built-in commands first, where `display` is the escaped text the prompt
shows and `limit` bounds the commands that are not built in. `removeApprovedCommand '{"argv": […]}'` removes
one. It returns `pending` while the helper saves the removal. The row leaves the list after confirmation.
Other replies are `missing`, `busy`, `unavailable` (the list could not be
read) or `invalid`; the argument is an object because `qs ipc call` splits an
argument written as `[…]`; for a built-in command it stores the removal. No
IPC call, setting or notification adds an approval or brings a removed
built-in back: only the prompt's **Always allow** and your own edit of the
file do.

## Verifying the helper binaries

`bin/x86_64/foamy-notifications-helper` and `bin/aarch64/foamy-notifications-helper` are compiled from the Rust source in this repository: `native/`, the
shared crate in `kit/rust/`, the dependencies locked in `Cargo.lock` and the
toolchain pinned in `rust-toolchain.toml`, with the build tool in
`kit/native/`. The build is reproducible. `native/native.pin` records the
toolchain, a hash of every build input (`source`) and the SHA-256 of each
binary.

**CI.** The [Verify native helpers](https://github.com/foamrider/foamy-notifications/actions/workflows/verify-native.yml)
workflow rebuilds both binaries on a GitHub-hosted runner for every push,
compares them byte for byte with `bin/`, and attests the rebuilt files. To
check the committed files against that attestation (GitHub CLI):

```sh
gh attestation verify bin/x86_64/foamy-notifications-helper --repo foamrider/foamy-notifications \
  --signer-workflow foamrider/foamy-notifications/.github/workflows/verify-native.yml \
  --deny-self-hosted-runners
gh attestation verify bin/aarch64/foamy-notifications-helper --repo foamrider/foamy-notifications \
  --signer-workflow foamrider/foamy-notifications/.github/workflows/verify-native.yml \
  --deny-self-hosted-runners
```

Add `--source-digest <commit>` to require a particular commit.

**Yourself.** You need `rustup`, Python 3.11 or newer and `file`. From a
checkout of this repository at the commit you want to check:

```sh
rustup toolchain install "$(awk '$1 == "toolchain" { print $2 }' native/native.pin)" \
  --profile minimal --target x86_64-unknown-linux-musl,aarch64-unknown-linux-musl
kit/native/build-native.sh . --verify
```

It builds both binaries from scratch in `~/.cache/foamy-native/` (nothing is
written to the checkout), compares them byte for byte with `bin/`, checks
that the kit files are unmodified and that `native.pin` matches the source,
and ends with `verify OK (foamy-notifications-helper, <toolchain>, both arches reproducible)`.

### Building the helper yourself

To run binaries you built instead of the committed ones, build them in the
installed plugin with the same toolchain, then run `omarchy restart shell`:

```sh
cd ~/.config/omarchy/plugins/foamy.notifications
kit/native/build-native.sh .
```

The build is reproducible, so `git status` shows no change when your
binaries match the release, and `omarchy plugin update` still applies.

## Remove

```sh
omarchy plugin remove foamy.notifications
omarchy restart shell
```

Removing an enabled plugin restores stock notifications. If you disabled it
first, explicitly enable `omarchy.notifications`. History and do-not-disturb
state remain on disk in `~/.local/state/foamy-notifications/`; delete that
directory to remove them. Omarchy manages the plugin entry in `shell.json`; packages
and data outside the plugin directory remain in place.

## License

`kit/` holds shared components copied from [foamy-kit](https://github.com/foamrider/foamy-kit); edit them there, not here.

[MIT](LICENSE), with [Omarchy attribution](LICENSE-OMARCHY).
The preview uses synthetic messages (`preview/Preview.qml`, state `readme`).

Provided **as is**, without warranty or guaranteed support. Use at your own risk.

Language follows **Omarchy → Setup → Language** on Omarchy 4.5 (shared foamy-kit i18n). Plugin language overrides are no longer used. Missing translations fall back to English.

Translation checks: foamy-kit's `preview/i18n_runtime.py .` checks the catalogs under a live language switch on the installed Omarchy 4.5 shell, and `python3 tests/i18n-runtime.py` checks a notification card's text and right-to-left order through the same switch. `tests/suite.sh` runs both.
