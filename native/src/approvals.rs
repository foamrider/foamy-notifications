//! The commands the user always allows a notification to run
//! (`approved-commands.json` in the state directory). Service.qml runs a
//! notification's command only when the user approved that exact argv; this
//! file keeps the "Always allow" answers, and which of the built-in commands
//! ([`PRESETS`]) the user removed. Only Service.qml's approval prompt adds an
//! entry or brings a removed built-in back (`approve`, worker only); `revoke`
//! removes one. `allowed` answers, from the file as it is at that moment,
//! whether one argv may run without the prompt. The user may also edit the
//! file by hand (README).

use std::fs::{File, OpenOptions};
use std::io::{self, Read};
use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
use std::time::Duration;

use foamy_helper::lock::FileLock;
use serde_json::{Map, Value, json};

use crate::paths::{self, PyPath};
use crate::pyjson;
use crate::{Error, atomic, get, mkdir_p};

/// The most commands the file may hold.
pub const ENTRY_LIMIT: usize = 100;
/// The largest file read.
pub const FILE_LIMIT: u64 = 262144;
const FILE_NAME: &str = "approved-commands.json";
/// The lock file beside it (see [`changing`]).
const LOCK_NAME: &str = "approved-commands.lock";
/// How long `approve` and `revoke` wait for another helper process that is
/// changing the file before they fail with reason `busy`.
const LOCK_WAIT: Duration = Duration::from_secs(2);

/// The built-in approved commands: the click commands of Omarchy 4.5's
/// first-run notices (install/user/first-run: welcome.sh, wifi.sh,
/// setup-agent.hook) that only open a menu or a panel. The notices' terminal
/// commands (omarchy-launch-floating-terminal-with-presentation with
/// omarchy-update, omarchy-setup-git or omarchy-setup-security-fingerprint)
/// are not built in: they change the system after sudo authentication. They
/// are allowed until the user removes them (`removedPresets` in the file);
/// nothing else can add to this list.
pub const PRESETS: [&[&str]; 3] = [
    &["omarchy-menu-keybindings"],
    &["omarchy-shell", "shell", "toggle", "omarchy.network"],
    &["omarchy", "menu", "summon", "setup.default.agent"],
];

fn preset_values() -> Vec<Value> {
    PRESETS.iter().map(|argv| json!(argv)).collect()
}

/// What the file holds: the user's commands and the built-ins they removed.
#[derive(Debug, Default, PartialEq)]
struct Approvals {
    commands: Vec<Value>,
    removed: Vec<Value>,
}

impl Approvals {
    /// The built-in commands still allowed.
    fn presets(&self) -> Vec<Value> {
        preset_values()
            .into_iter()
            .filter(|preset| !self.removed.contains(preset))
            .collect()
    }
}

fn file() -> Result<PyPath, Error> {
    Ok(paths::base()?.join(FILE_NAME))
}

fn refused(reason: &'static str, message: impl Into<String>) -> Error {
    Error::Refused {
        reason,
        message: message.into(),
    }
}

/// A runnable argv, the rules of NotificationLogic.parseExecArgv: 1–32
/// strings of at most 4096 UTF-16 units, no NUL, a program that is not empty
/// and does not start with `-`.
fn valid_argv(value: &Value) -> bool {
    let Value::Array(items) = value else {
        return false;
    };
    if items.is_empty() || items.len() > 32 {
        return false;
    }
    let strings = items.iter().all(|item| {
        item.as_str()
            .is_some_and(|text| text.encode_utf16().count() <= 4096 && !text.contains('\0'))
    });
    strings
        && items[0]
            .as_str()
            .is_some_and(|program| !program.is_empty() && !program.starts_with('-'))
}

/// `list` with each argv once, in the order first written.
fn unique(list: &[Value]) -> Vec<Value> {
    let mut seen: Vec<Value> = Vec::with_capacity(list.len());
    for argv in list {
        if !seen.contains(argv) {
            seen.push(argv.clone());
        }
    }
    seen
}

/// The file: `{"version": 1, "commands": [argv, …], "removedPresets":
/// [argv, …]}` with at most [`ENTRY_LIMIT`] valid argvs in `commands` and in
/// `removedPresets` (optional), and no other key. A repeated argv counts
/// once. Anything else is an error.
fn parse(raw: &[u8]) -> Result<Approvals, String> {
    let value = pyjson::loads(raw)?;
    let Value::Object(map) = value else {
        return Err("is not a JSON object".into());
    };
    // A misspelt key ("removedPreset") would otherwise change nothing without a word.
    if let Some(key) = map
        .keys()
        .find(|key| !["version", "commands", "removedPresets"].contains(&key.as_str()))
    {
        return Err(format!("has an unknown key {}", pyjson::repr(&json!(key))));
    }
    if map.get("version") != Some(&json!(1)) {
        return Err("has an unknown version".into());
    }
    let Some(Value::Array(commands)) = map.get("commands") else {
        return Err("has no command list".into());
    };
    if commands.len() > ENTRY_LIMIT {
        return Err(format!("holds more than {ENTRY_LIMIT} commands"));
    }
    if !commands.iter().all(valid_argv) {
        return Err("holds a command that is not a list of strings".into());
    }
    let removed = match map.get("removedPresets") {
        None => Vec::new(),
        Some(Value::Array(removed))
            if removed.len() <= ENTRY_LIMIT && removed.iter().all(valid_argv) =>
        {
            unique(removed)
        }
        Some(_) => {
            return Err(format!(
                "has a removedPresets entry that is not a list of at most {ENTRY_LIMIT} commands"
            ));
        }
    };
    Ok(Approvals {
        commands: unique(commands),
        removed,
    })
}

/// Opens without following a final symlink or blocking on a FIFO.
fn open(path: &PyPath) -> io::Result<File> {
    OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NONBLOCK | libc::O_NOFOLLOW | libc::O_CLOEXEC)
        .open(path.path())
}

/// What the file at `path` holds; nothing when it does not exist. The file
/// must be a regular file (not a symlink) owned by `owner`, not writable by
/// its group or others, at most [`FILE_LIMIT`] bytes, in the format of
/// [`parse`].
fn read_from(path: &PyPath, owner: u32) -> Result<Approvals, Error> {
    let unreadable = |why: &str| refused("unreadable", format!("{FILE_NAME} {why}"));
    let file = match open(path) {
        Ok(file) => file,
        Err(error) if error.kind() == io::ErrorKind::NotFound => return Ok(Approvals::default()),
        Err(error) if error.raw_os_error() == Some(libc::ELOOP) => {
            return Err(unreadable("is a symlink"));
        }
        Err(error) => return Err(unreadable(&format!("cannot be opened: {error}"))),
    };
    let meta = file.metadata()?;
    if !meta.file_type().is_file() {
        return Err(unreadable("is not a regular file"));
    }
    if meta.uid() != owner {
        return Err(unreadable("is not owned by the current user"));
    }
    // Another user who may write it could approve any command.
    if meta.mode() & 0o022 != 0 {
        return Err(unreadable("may be written by other users"));
    }
    let mut raw = Vec::new();
    file.take(FILE_LIMIT + 1).read_to_end(&mut raw)?;
    if raw.len() as u64 > FILE_LIMIT {
        return Err(unreadable(&format!("is larger than {FILE_LIMIT} bytes")));
    }
    parse(&raw).map_err(|why| unreadable(&why))
}

fn owner() -> u32 {
    rustix::process::geteuid().as_raw()
}

/// Replaces the file at `path` with `approvals`. A removal of a command that
/// is no longer built in is dropped, so at most [`PRESETS`]`.len()` are
/// written. A list whose encoding is larger than
/// [`FILE_LIMIT`] would make the file unreadable (the reader refuses it), so
/// it is refused with reason `full` and the file is kept.
fn write_to(path: &PyPath, approvals: &Approvals) -> Result<(), Error> {
    let presets = preset_values();
    let removed: Vec<&Value> = approvals
        .removed
        .iter()
        .filter(|argv| presets.contains(argv))
        .collect();
    let mut file = json!({"version": 1, "commands": approvals.commands});
    if !removed.is_empty() {
        file["removedPresets"] = json!(removed);
    }
    let mut text = pyjson::dumps(&file).into_bytes();
    text.push(b'\n');
    if text.len() as u64 > FILE_LIMIT {
        return Err(refused(
            "full",
            format!("{FILE_NAME} would be larger than {FILE_LIMIT} bytes"),
        ));
    }
    atomic(path, &text)
}

/// `{"commands": [the user's argvs], "presets": [the built-ins still
/// allowed], "removedPresets": [the built-ins the user removed]}`.
fn listing(approvals: &Approvals) -> Map<String, Value> {
    let presets = preset_values();
    let removed: Vec<&Value> = presets
        .iter()
        .filter(|preset| approvals.removed.contains(preset))
        .collect();
    let mut map = Map::new();
    map.insert("commands".into(), json!(approvals.commands));
    map.insert("presets".into(), json!(approvals.presets()));
    map.insert("removedPresets".into(), json!(removed));
    map
}

fn print(approvals: &Approvals, out: &mut Vec<u8>) {
    out.extend_from_slice(pyjson::dumps(&Value::Object(listing(approvals))).as_bytes());
}

fn argv_of(data: &Map<String, Value>) -> Result<Value, Error> {
    let argv = get(data, "argv")?;
    if !valid_argv(argv) {
        return Err(Error::Value("Invalid command".into()));
    }
    Ok(argv.clone())
}

/// `approvals {}`: prints the list ([`print`]).
pub fn approvals(_data: &Map<String, Value>, out: &mut Vec<u8>) -> Result<(), Error> {
    print(&read_from(&file()?, owner())?, out);
    Ok(())
}

/// `allowed {argv}`: whether `argv` may run without the prompt, from the
/// file as it is now: the list ([`print`]) with `"allowed": bool`. Fails
/// with reason `unreadable` when the file is rejected (nothing is allowed).
pub fn allowed(data: &Map<String, Value>, out: &mut Vec<u8>) -> Result<(), Error> {
    let argv = argv_of(data)?;
    let (approvals, granted) = allowed_at(&file()?, &argv, owner())?;
    let mut map = listing(&approvals);
    map.insert("allowed".into(), json!(granted));
    out.extend_from_slice(pyjson::dumps(&Value::Object(map)).as_bytes());
    Ok(())
}

/// The file at `path` and whether it lets `argv` run: the user's exact argv
/// or a built-in one they did not remove.
fn allowed_at(path: &PyPath, argv: &Value, owner: u32) -> Result<(Approvals, bool), Error> {
    let approvals = read_from(path, owner)?;
    let granted = approvals.commands.contains(argv) || approvals.presets().contains(argv);
    Ok((approvals, granted))
}

/// `approve {argv}`: adds `argv` (once), or brings it back when it is a
/// built-in the user removed, then prints the list. Fails with reason
/// `unreadable` (the file is kept as it is) or `full` (too many commands, or
/// too many bytes); a built-in never counts against [`ENTRY_LIMIT`].
pub fn approve(data: &Map<String, Value>, out: &mut Vec<u8>) -> Result<(), Error> {
    let argv = argv_of(data)?;
    print(&approve_at(&file()?, argv, owner())?, out);
    Ok(())
}

/// Runs `change` (read the file, change it, replace it in one step) while
/// this process holds the exclusive lock on [`LOCK_NAME`] beside `path`.
/// The worker and a one-shot `revoke` may run at the same time: without the
/// lock both could change the same old copy, and the last replace would
/// bring back what the first removed. A lock not taken within [`LOCK_WAIT`]
/// fails with reason `busy` and changes nothing.
fn changing<T>(path: &PyPath, change: impl FnOnce() -> Result<T, Error>) -> Result<T, Error> {
    let dir = path.parent();
    mkdir_p(&dir)?;
    let lock = dir.join(LOCK_NAME);
    let Some(_held) = FileLock::exclusive_within(lock.path(), LOCK_WAIT)? else {
        return Err(refused(
            "busy",
            format!("{LOCK_NAME} stayed locked for {} ms", LOCK_WAIT.as_millis()),
        ));
    };
    change()
}

fn approve_at(path: &PyPath, argv: Value, owner: u32) -> Result<Approvals, Error> {
    changing(path, || approve_locked(path, argv, owner))
}

fn approve_locked(path: &PyPath, argv: Value, owner: u32) -> Result<Approvals, Error> {
    let mut approvals = read_from(path, owner)?;
    if preset_values().contains(&argv) {
        if approvals.removed.contains(&argv) {
            approvals.removed.retain(|removed| *removed != argv);
            write_to(path, &approvals)?;
        }
    } else if !approvals.commands.contains(&argv) {
        if approvals.commands.len() >= ENTRY_LIMIT {
            return Err(refused(
                "full",
                format!("{FILE_NAME} already holds {ENTRY_LIMIT} commands"),
            ));
        }
        approvals.commands.push(argv);
        write_to(path, &approvals)?;
    }
    Ok(approvals)
}

/// `revoke {argv}`: removes `argv`, and stores the removal when it is a
/// built-in, then prints the list. Fails with reason `unreadable` when the
/// file cannot be read (it is kept as it is).
pub fn revoke(data: &Map<String, Value>, out: &mut Vec<u8>) -> Result<(), Error> {
    let argv = get(data, "argv")?.clone();
    print(&revoke_at(&file()?, argv, owner())?, out);
    Ok(())
}

fn revoke_at(path: &PyPath, argv: Value, owner: u32) -> Result<Approvals, Error> {
    changing(path, || revoke_locked(path, argv, owner))
}

fn revoke_locked(path: &PyPath, argv: Value, owner: u32) -> Result<Approvals, Error> {
    let mut approvals = read_from(path, owner)?;
    let before = approvals.commands.len();
    approvals.commands.retain(|command| *command != argv);
    let mut changed = approvals.commands.len() != before;
    if preset_values().contains(&argv) && !approvals.removed.contains(&argv) {
        approvals.removed.push(argv);
        changed = true;
    }
    if changed {
        write_to(path, &approvals)?;
    }
    Ok(approvals)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::symlink;

    fn temp(tag: &str) -> std::path::PathBuf {
        let dir =
            std::env::temp_dir().join(format!("foamy-approvals-{tag}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir(&dir).unwrap();
        dir
    }

    fn path(dir: &std::path::Path, name: &str) -> PyPath {
        PyPath::from_os(dir.join(name).as_os_str())
    }

    fn me() -> u32 {
        rustix::process::geteuid().as_raw()
    }

    #[test]
    fn a_change_waits_for_the_lock_and_fails_busy_when_it_stays_held() {
        let dir = temp("lock");
        let file = path(&dir, FILE_NAME);
        approve_at(&file, json!(["a"]), me()).unwrap();
        let before = std::fs::read(file.path()).unwrap();
        let held = FileLock::exclusive(&dir.join(LOCK_NAME)).unwrap();
        let start = std::time::Instant::now();
        for result in [
            approve_at(&file, json!(["b"]), me()),
            revoke_at(&file, json!(["a"]), me()),
        ] {
            assert!(matches!(result, Err(Error::Refused { reason: "busy", .. })));
        }
        assert!(start.elapsed() >= LOCK_WAIT * 2);
        assert_eq!(std::fs::read(file.path()).unwrap(), before);
        drop(held);
        assert_eq!(
            revoke_at(&file, json!(["a"]), me()).unwrap().commands,
            Vec::<Value>::new()
        );
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn accepts_only_runnable_argvs() {
        assert!(valid_argv(&json!(["omarchy-shell", "-q", "x"])));
        for bad in [
            json!([]),
            json!("prog"),
            json!([""]),
            json!(["-rf"]),
            json!(["prog", 1]),
            json!(["prog", "a\u{0}b"]),
            json!(["prog", "x".repeat(4097)]),
            Value::Array(vec![json!("p"); 33]),
        ] {
            assert!(!valid_argv(&bad), "{bad}");
        }
        // 4096 UTF-16 units: an astral character counts twice, as in JavaScript.
        assert!(valid_argv(&json!(["p", "\u{1F600}".repeat(2048)])));
        assert!(!valid_argv(&json!(["p", "\u{1F600}".repeat(2049)])));
    }

    #[test]
    fn a_missing_file_holds_no_commands_and_a_bad_one_is_refused() {
        let dir = temp("read");
        let file = path(&dir, FILE_NAME);
        assert_eq!(read_from(&file, me()).unwrap(), Approvals::default());
        for bad in [
            &b"not json"[..],
            br#"[["prog"]]"#,
            br#"{"version": 2, "commands": []}"#,
            br#"{"version": 1, "commands": [["prog", 1]]}"#,
            br#"{"version": 1}"#,
        ] {
            std::fs::write(file.path(), bad).unwrap();
            let error = read_from(&file, me()).unwrap_err();
            assert!(matches!(
                error,
                Error::Refused {
                    reason: "unreadable",
                    ..
                }
            ));
        }
        let many: Vec<Value> = (0..=ENTRY_LIMIT)
            .map(|i| json!([format!("p{i}")]))
            .collect();
        std::fs::write(
            file.path(),
            json!({"version": 1, "commands": many}).to_string(),
        )
        .unwrap();
        assert!(read_from(&file, me()).is_err());
        std::fs::write(file.path(), vec![b' '; FILE_LIMIT as usize + 1]).unwrap();
        assert!(read_from(&file, me()).is_err());
        std::fs::write(
            file.path(),
            br#"{"version": 1, "commands": [["prog", "a b"]]}"#,
        )
        .unwrap();
        assert_eq!(
            read_from(&file, me()).unwrap().commands,
            vec![json!(["prog", "a b"])]
        );
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn a_list_too_large_to_read_back_is_never_written() {
        let dir = temp("size");
        let file = path(&dir, FILE_NAME);
        let small = Approvals {
            commands: vec![json!(["prog"])],
            removed: Vec::new(),
        };
        write_to(&file, &small).unwrap();
        let before = std::fs::read(file.path()).unwrap();
        // 32 arguments of 4096 characters that each escape to six bytes: one
        // valid command, far over the read limit once encoded.
        let big = json!(
            std::iter::once("prog".to_owned())
                .chain(std::iter::repeat_n("\u{1}".repeat(4096), 31))
                .collect::<Vec<_>>()
        );
        assert!(valid_argv(&big));
        let error = write_to(
            &file,
            &Approvals {
                commands: vec![small.commands[0].clone(), big],
                removed: Vec::new(),
            },
        )
        .unwrap_err();
        assert!(
            matches!(error, Error::Refused { reason: "full", .. }),
            "{}",
            error.message()
        );
        assert_eq!(std::fs::read(file.path()).unwrap(), before);
        assert_eq!(read_from(&file, me()).unwrap(), small);
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn a_symlink_or_a_file_of_another_user_is_refused() {
        let dir = temp("owner");
        let real = path(&dir, "real.json");
        std::fs::write(real.path(), br#"{"version": 1, "commands": [["prog"]]}"#).unwrap();
        let link = path(&dir, FILE_NAME);
        symlink(real.path(), link.path()).unwrap();
        let error = read_from(&link, me()).unwrap_err();
        assert!(error.message().contains("symlink"), "{}", error.message());
        // The same valid file, read as if another user ran the helper.
        assert!(read_from(&real, me()).is_ok());
        let error = read_from(&real, me().wrapping_add(1)).unwrap_err();
        assert!(error.message().contains("not owned"), "{}", error.message());
        let _ = std::fs::remove_dir_all(&dir);
    }

    /// What `op` prints for the file at `file`.
    fn run(file: &PyPath, op: &str, argv: Value) -> Value {
        let approvals = match op {
            "approve" => approve_at(file, argv, me()),
            _ => revoke_at(file, argv, me()),
        }
        .unwrap();
        let mut out = Vec::new();
        print(&approvals, &mut out);
        serde_json::from_slice(&out).unwrap()
    }

    #[test]
    fn built_in_commands_are_allowed_until_removed_and_back_with_always_allow() {
        let dir = temp("presets");
        let file = path(&dir, FILE_NAME);
        // A new install: every built-in is allowed, none counts as the user's.
        let fresh = read_from(&file, me()).unwrap();
        assert_eq!(fresh.presets(), preset_values());
        assert!(fresh.commands.is_empty());
        assert!(PRESETS.iter().all(|argv| valid_argv(&json!(argv))));
        let keys = json!(["omarchy-menu-keybindings"]);
        let listed = run(&file, "revoke", keys.clone());
        assert!(!listed["presets"].as_array().unwrap().contains(&keys));
        assert_eq!(
            listed["presets"].as_array().unwrap().len(),
            PRESETS.len() - 1
        );
        // The removal is in the file, so a restart reads it again.
        let raw: Value = serde_json::from_slice(&std::fs::read(file.path()).unwrap()).unwrap();
        assert_eq!(raw["removedPresets"], json!([keys]));
        assert_eq!(read_from(&file, me()).unwrap().removed, vec![keys.clone()]);
        let listed = run(&file, "approve", keys.clone());
        assert_eq!(listed["presets"], json!(preset_values()));
        assert_eq!(listed["commands"], json!([]));
        // A removal of something that is not built in is not kept.
        write_to(
            &file,
            &Approvals {
                commands: Vec::new(),
                removed: vec![json!(["not-built-in"])],
            },
        )
        .unwrap();
        let raw: Value = serde_json::from_slice(&std::fs::read(file.path()).unwrap()).unwrap();
        assert_eq!(raw, json!({"version": 1, "commands": []}));
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn removed_built_ins_are_bounded_and_a_rejected_file_allows_none() {
        let dir = temp("removed");
        let file = path(&dir, FILE_NAME);
        let all: Vec<Value> = preset_values();
        std::fs::write(
            file.path(),
            json!({"version": 1, "commands": [], "removedPresets": all}).to_string(),
        )
        .unwrap();
        assert!(read_from(&file, me()).unwrap().presets().is_empty());
        let too_many: Vec<Value> = (0..=ENTRY_LIMIT)
            .map(|i| json!([format!("p{i}")]))
            .collect();
        for bad in [
            json!({"version": 1, "commands": [], "removedPresets": too_many}),
            json!({"version": 1, "commands": [], "removedPresets": "omarchy-update"}),
            json!({"version": 1, "commands": [], "removedPresets": [["-x"]]}),
        ] {
            std::fs::write(file.path(), bad.to_string()).unwrap();
            assert!(read_from(&file, me()).is_err(), "{bad}");
        }
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn a_repeated_entry_counts_once_and_is_written_once() {
        let dir = temp("repeat");
        let file = path(&dir, FILE_NAME);
        let [first, second, third] = [0, 1, 2].map(|i| json!(PRESETS[i]));
        std::fs::write(
            file.path(),
            json!({"version": 1, "commands": [["p"], ["p"], ["q"]],
                   "removedPresets": [first, first, second]})
            .to_string(),
        )
        .unwrap();
        let read = read_from(&file, me()).unwrap();
        assert_eq!(read.commands, vec![json!(["p"]), json!(["q"])]);
        assert_eq!(read.removed, vec![first.clone(), second.clone()]);
        // Removing the last built-in writes each removal once: the file stays
        // one the helper reads back.
        run(&file, "revoke", third.clone());
        let raw: Value = serde_json::from_slice(&std::fs::read(file.path()).unwrap()).unwrap();
        assert_eq!(
            raw,
            json!({"version": 1, "commands": [["p"], ["q"]], "removedPresets": [first, second, third]})
        );
        assert!(read_from(&file, me()).unwrap().presets().is_empty());
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn an_unknown_key_is_refused() {
        let dir = temp("keys");
        let file = path(&dir, FILE_NAME);
        // A misspelt "removedPresets" would leave every built-in allowed.
        for bad in [
            json!({"version": 1, "commands": [], "removedPreset": [PRESETS[0]]}),
            json!({"version": 1, "commands": [], "comment": "mine"}),
        ] {
            std::fs::write(file.path(), bad.to_string()).unwrap();
            let error = read_from(&file, me()).unwrap_err();
            assert!(
                error.message().contains("unknown key"),
                "{}",
                error.message()
            );
        }
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn allowed_answers_from_the_file_as_it_is_now() {
        let dir = temp("allowed");
        let file = path(&dir, FILE_NAME);
        let allowed = |argv: Value| allowed_at(&file, &argv, me()).map(|(_, granted)| granted);
        let keys = json!(PRESETS[0]);
        assert!(allowed(keys.clone()).unwrap());
        assert!(!allowed(json!(["p"])).unwrap());
        std::fs::write(file.path(), br#"{"version": 1, "commands": [["p"]]}"#).unwrap();
        assert!(allowed(json!(["p"])).unwrap());
        assert!(!allowed(json!(["p", "x"])).unwrap());
        std::fs::write(file.path(), br#"{"version": 1, "commands": []}"#).unwrap();
        assert!(!allowed(json!(["p"])).unwrap());
        run(&file, "revoke", keys.clone());
        assert!(!allowed(keys.clone()).unwrap());
        std::fs::write(file.path(), b"{broken").unwrap();
        assert!(allowed(keys).is_err());
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn a_file_others_may_write_is_refused() {
        use std::os::unix::fs::PermissionsExt;
        let dir = temp("mode");
        let file = path(&dir, FILE_NAME);
        std::fs::write(file.path(), br#"{"version": 1, "commands": [["prog"]]}"#).unwrap();
        for (mode, ok) in [(0o600, true), (0o644, true), (0o664, false), (0o646, false)] {
            std::fs::set_permissions(file.path(), std::fs::Permissions::from_mode(mode)).unwrap();
            let read = read_from(&file, me());
            assert_eq!(read.is_ok(), ok, "{mode:o}");
            if let Err(error) = read {
                assert!(
                    error.message().contains("other users"),
                    "{}",
                    error.message()
                );
            }
        }
        let _ = std::fs::remove_dir_all(&dir);
    }
}
