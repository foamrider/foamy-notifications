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
- As in stock Omarchy, a structured command attached to a notification runs
  on its first click. Foamy passes it as an argument array to the fixed process
  launcher, so shell operators such as `;` and `&&` inside an argument stay
  inside that argument. Any session-bus client can send these hints, so this is
  a same-user trust boundary. The app's own D-Bus actions (`--action` with
  `notify-send`) are callbacks to the sender and use the same one-click flow.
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

The daemon advertises live notification actions through
`foamy.notifications centerActionsV2`. Each actionable notification key maps to
`{"revision":"…","labels":["…"]}`. A default-only notification has an empty label
list. Its popup or history file carries the same opaque `actionRevision`. The
center offers an action when its displayed row and the live offer agree.

`invokeDefaultV2 <timestamp-id> <revision>` invokes the click action.
`invokeCenterActionV2 <timestamp-id> <index> <revision>` invokes a button.
Both check the current native notification and handle only that key. A matching
command uses the popup's persist-before-launch ordering. A replacement that
arrives while the old click is being saved gets its own history key. The daemon
saves the replacement before launching a command that could restart the shell.

An `invoked` reply acknowledges acceptance. A refused command returns `failed`,
and a replaced, released or expired revision returns `stale`. Other results
are `unavailable`, `busy`, and `invalid`. An empty revision on `invokeDefaultV2`
checks whether the center can use its archive fallback. Only `unavailable`
permits that fallback.

With the center enabled, the daemon keeps sender callbacks and Omarchy click
and button commands after popup expiry, hiding, and DND silencing.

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
with `foamy.notifications storeInfo`, and answers `invokeDefaultV2`,
`centerActionsV2`, `invokeCenterActionV2`,
`releaseHistory`, `releaseHistoryBefore` (which now also delete Foamy's own copies),
`preferences` and `setPreference` (Foamy saves its own `shell.json` entry through
the host's `shell.updateEntryInline`). It
appends handled keys to its `handled` journal before running a click command,
then calls `foamy.notification-center.store handled` and `peerChanged`
(`store`, `preferences`, or `actions` when its live actions change). The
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
