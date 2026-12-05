//! Compare-and-save for the settings the service actually loaded. Linux has
//! create-only rename, but no rename conditioned on an existing inode.
use std::fs::{self, DirBuilder, File, Metadata, OpenOptions};
use std::io::{self, Read, Write};
use std::os::fd::AsRawFd;
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt, PermissionsExt};
use std::path::{Path, PathBuf};
use std::time::Duration;

use crate::images::{Scratch, lease, rename_new};
use crate::{Error, paths, sha};
use foamy_helper::lock::FileLock;
use serde_json::{
    Map, Value, json,
    value::{RawValue, to_raw_value},
};
use std::collections::BTreeMap;

pub const LIMIT: usize = 256 * 1024;

fn conflict() -> Error {
    Error::Value(
        "Notification settings changed or are busy. Restore the file and reload the service."
            .into(),
    )
}

pub fn lock() -> Result<FileLock, Error> {
    let base = paths::base()?;
    FileLock::exclusive_within(&base.path().join("settings.lock"), Duration::from_secs(1))?
        .ok_or_else(conflict)
}

// Resolve even a dangling final link: a crash after claiming the original
// can leave its public name temporarily absent while the managed link survives.
fn destination() -> Result<PathBuf, Error> {
    let mut path = paths::base()?.path().join("state.json");
    for _ in 0..40 {
        let parent = path.parent().ok_or_else(conflict)?.canonicalize()?;
        path = parent.join(path.file_name().ok_or_else(conflict)?);
        match fs::read_link(&path) {
            Ok(next) => path = parent.join(next),
            Err(e)
                if matches!(
                    e.kind(),
                    io::ErrorKind::InvalidInput | io::ErrorKind::NotFound
                ) =>
            {
                return Ok(path);
            }
            Err(e) => return Err(e.into()),
        }
    }
    Err(conflict())
}

fn directory(path: &Path) -> io::Result<File> {
    File::options()
        .read(true)
        .custom_flags(libc::O_DIRECTORY | libc::O_NOFOLLOW)
        .open(path)
}

fn fd_path(dir: &File) -> PathBuf {
    PathBuf::from(format!("/proc/self/fd/{}", dir.as_raw_fd()))
}

fn open(path: &Path) -> io::Result<File> {
    OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(path)
}

fn bytes(file: &File) -> Result<Vec<u8>, Error> {
    if !file.metadata()?.is_file() {
        return Err(conflict());
    }
    let mut raw = Vec::new();
    file.take((LIMIT + 1) as u64).read_to_end(&mut raw)?;
    if raw.len() > LIMIT {
        return Err(Error::Value("Notification settings exceed 256 KiB".into()));
    }
    Ok(raw)
}

// A new inode can inherit a different group or ACL. Refuse metadata that
// this writer cannot faithfully reproduce before claiming the public entry.
fn check_access(original: &File, replacement: &File) -> Result<(), Error> {
    let old = original.metadata()?;
    let new = replacement.metadata()?;
    if old.mode() != new.mode()
        || old.uid() != new.uid()
        || old.gid() != new.gid()
        || rustix::fs::flistxattr_query(original) != Ok(0)
        || rustix::fs::flistxattr_query(replacement) != Ok(0)
    {
        return Err(Error::Value(
            "Cannot preserve notification settings permissions, ownership or extended attributes."
                .into(),
        ));
    }
    Ok(())
}

fn proof(target: &Path, meta: &Metadata, raw: &[u8]) -> String {
    let mut data = target.as_os_str().as_bytes().to_vec();
    data.push(0);
    data.extend(meta.dev().to_be_bytes());
    data.extend(meta.ino().to_be_bytes());
    data.extend(raw);
    sha::hex_digest(&data)
}

fn revision(proof: &str, meta: &Metadata) -> String {
    format!("{proof}.{}.{}", meta.ctime(), meta.ctime_nsec())
}

fn document(raw: &[u8]) -> Result<Value, Error> {
    let data: Value = serde_json::from_slice(raw).map_err(|_| conflict())?;
    if data["version"] != 5 || !data["dnd"].is_boolean() || !data["snoozes"].is_object() {
        return Err(conflict());
    }
    Ok(data)
}

struct Target {
    actual: PathBuf,
    parent: File,
    path: PathBuf,
    // Private directory on the same filesystem, including for a managed link.
    recovery: PathBuf,
}

impl Target {
    fn new() -> Result<Self, Error> {
        let actual = destination()?;
        let parent = directory(actual.parent().ok_or_else(conflict)?)?;
        let name = actual.file_name().ok_or_else(conflict)?;
        let path = fd_path(&parent).join(name);
        let recovery = fd_path(&parent).join(format!(
            ".foamy-settings-{}",
            sha::hex_digest(name.as_bytes())
        ));
        Ok(Self {
            actual,
            parent,
            path,
            recovery,
        })
    }

    fn recovery_dir(&self) -> Result<File, Error> {
        let dir = directory(&self.recovery)?;
        let meta = dir.metadata()?;
        if meta.uid() != rustix::process::geteuid().as_raw() || meta.mode() & 0o077 != 0 {
            return Err(conflict());
        }
        Ok(dir)
    }

    // Isolate a public recovery entry before cleanup. Only the inode covered
    // by our lease can be removed; a competing entry goes back without replacement.
    fn retire(&self, held: &Path, file: &File, preserve: Option<&Path>) -> Result<(), Error> {
        let scratch = Scratch::new(&fd_path(&self.parent))?;
        let retired = scratch.0.join("retired");
        rename_new(held, &retired)?;
        let captured = fs::symlink_metadata(&retired)?;
        let expected = file.metadata()?;
        // A waiting writer may still hold a reference to this inode.
        // SAFETY: F_GETLEASE queries the open descriptor without a third argument.
        if captured.dev() != expected.dev()
            || captured.ino() != expected.ino()
            || unsafe { libc::fcntl(file.as_raw_fd(), libc::F_GETLEASE) } != libc::F_RDLCK
        {
            rename_new(&retired, held)?;
            return Err(conflict());
        }
        if let Some(path) = preserve {
            rename_new(&retired, path)?;
        } else {
            fs::remove_file(retired)?;
        }
        Ok(())
    }

    // A completed save has no held entry. A stopped save leaves the exact
    // original under its proof. Never replace a newer file during recovery.
    fn recover(&self) -> Result<(), Error> {
        match fs::symlink_metadata(&self.recovery) {
            Err(e) if e.kind() == io::ErrorKind::NotFound => return Ok(()),
            other => {
                other?;
            }
        }
        let dir = self.recovery_dir()?;
        for (i, entry) in fs::read_dir(fd_path(&dir))?.enumerate() {
            if i >= 64 {
                return Err(conflict());
            }
            let entry = entry?;
            let name = entry.file_name();
            let Some(digest) = name.to_str().and_then(|s| s.strip_prefix("held-")) else {
                continue;
            };
            let file = open(&entry.path())?;
            lease(&file, libc::F_RDLCK).map_err(|_| conflict())?;
            let meta = file.metadata()?;
            if proof(&self.actual, &meta, &bytes(&file)?) != digest {
                return Err(conflict());
            }
            // Restore from the descriptor we verified, even if the recovery
            // entry is replaced. linkat never replaces a public document.
            let preserved = fd_path(&dir).join(format!("preserved-{digest}"));
            let recovery_copy = match rustix::fs::linkat(
                rustix::fs::CWD,
                fd_path(&file),
                rustix::fs::CWD,
                &self.path,
                rustix::fs::AtFlags::SYMLINK_FOLLOW,
            ) {
                Ok(()) => {
                    self.parent.sync_all()?;
                    None
                }
                Err(rustix::io::Errno::EXIST) => {
                    let current = fs::symlink_metadata(&self.path)?;
                    (current.dev() != meta.dev() || current.ino() != meta.ino())
                        .then_some(preserved.as_path())
                }
                Err(e) => return Err(io::Error::from(e).into()),
            };
            self.retire(&entry.path(), &file, recovery_copy)?;
            dir.sync_all()?;
        }
        Ok(())
    }
}

pub fn recover() -> Result<(), Error> {
    Target::new()?.recover()
}

pub fn recognized() -> Result<bool, Error> {
    let file = open(&Target::new()?.path)?;
    Ok(document(&bytes(&file)?).is_ok())
}

pub fn read(_: &Map<String, Value>, out: &mut Vec<u8>) -> Result<(), Error> {
    let _lock = lock()?;
    let target = Target::new()?;
    target.recover()?;
    let file = open(&target.path)?;
    let raw = bytes(&file)?;
    let meta = file.metadata()?;
    let state = document(&raw)?;
    let revision = revision(&proof(&target.actual, &meta, &raw), &meta);
    serde_json::to_writer(
        out,
        &json!({"revision": revision, "dnd": state["dnd"], "snoozes": state["snoozes"]}),
    )
    .map_err(io::Error::other)?;
    Ok(())
}

fn edited(raw: &[u8], edits: &Map<String, Value>) -> Result<Vec<u8>, Error> {
    document(raw)?;
    // Copy untouched JSON values verbatim. A future entry can hold numbers
    // or structures that the active QML snooze model cannot represent.
    type Fields = BTreeMap<String, Box<RawValue>>;
    let mut state: Fields = serde_json::from_slice(raw).map_err(io::Error::other)?;
    if let Some(dnd) = edits.get("dnd") {
        state.insert(
            "dnd".into(),
            to_raw_value(&dnd.as_bool().ok_or_else(conflict)?).map_err(io::Error::other)?,
        );
    }
    if let Some(changes) = edits.get("snoozes") {
        let changes = changes
            .as_object()
            .filter(|m| m.len() <= 256)
            .ok_or_else(conflict)?;
        if !changes.is_empty() {
            let mut snoozes: Fields =
                serde_json::from_str(state["snoozes"].get()).map_err(io::Error::other)?;
            for (key, value) in changes {
                let source = key
                    .strip_prefix("app:")
                    .or_else(|| key.strip_prefix("web:"));
                if key != "*"
                    && !source.is_some_and(|s| !s.is_empty() && s.encode_utf16().count() <= 256)
                {
                    return Err(conflict());
                }
                if value.is_null() {
                    snoozes.remove(key);
                } else {
                    let deadline = value
                        .as_u64()
                        .filter(|n| *n <= 9_007_199_254_740_991)
                        .ok_or_else(conflict)?;
                    snoozes.insert(
                        key.clone(),
                        to_raw_value(&deadline).map_err(io::Error::other)?,
                    );
                }
            }
            state.insert(
                "snoozes".into(),
                to_raw_value(&snoozes).map_err(io::Error::other)?,
            );
        }
    }
    let mut new = serde_json::to_vec_pretty(&state).map_err(io::Error::other)?;
    new.push(b'\n');
    if new.len() > LIMIT {
        return Err(conflict());
    }
    Ok(new)
}

pub fn save(edits: &Map<String, Value>, out: &mut Vec<u8>) -> Result<(), Error> {
    let _lock = lock()?;
    let target = Target::new()?;
    target.recover()?;
    let original = open(&target.path)?;
    // A read lease excludes writers and writable mappings but permits readers
    // of the previous complete settings during atomic publication.
    lease(&original, libc::F_RDLCK).map_err(|_| conflict())?;
    let meta = original.metadata()?;
    if meta.uid() != rustix::process::geteuid().as_raw() || meta.mode() & 0o200 == 0 {
        return Err(conflict());
    }
    let raw = bytes(&original)?;
    let digest = proof(&target.actual, &meta, &raw);
    if meta.nlink() != 1
        || edits.get("revision").and_then(Value::as_str) != Some(&revision(&digest, &meta))
    {
        return Err(conflict());
    }
    let new = edited(&raw, edits)?;
    let scratch = Scratch::new(&fd_path(&target.parent))?;
    let temp = scratch.0.join("input");
    let mut ready = File::options()
        .create_new(true)
        .write(true)
        .mode(0o600)
        .open(&temp)?;
    ready.write_all(&new)?;
    ready.set_permissions(fs::Permissions::from_mode(meta.mode() & 0o777))?;
    check_access(&original, &ready)?;
    ready.sync_all()?;
    match DirBuilder::new().mode(0o700).create(&target.recovery) {
        Err(e) if e.kind() == io::ErrorKind::AlreadyExists => (),
        other => other?,
    }
    let dir = target.recovery_dir()?;
    target.parent.sync_all()?;
    let held = fd_path(&dir).join(format!("held-{digest}"));
    rename_new(&target.path, &held)?;
    let publish = || -> Result<(), Error> {
        let captured = fs::symlink_metadata(&held)?;
        // A lease protects bytes, not names. Prove which entry was claimed.
        if captured.dev() != meta.dev() || captured.ino() != meta.ino() || captured.nlink() != 1
            || destination()? != target.actual
            // SAFETY: F_GETLEASE queries the still-open fd without a third argument.
            || unsafe { libc::fcntl(original.as_raw_fd(), libc::F_GETLEASE) } != libc::F_RDLCK
        {
            return Err(conflict());
        }
        dir.sync_all()?;
        target.parent.sync_all()?;
        check_access(&original, &ready)?;
        rename_new(&temp, &target.path)?;
        target.parent.sync_all()?;
        Ok(())
    };
    if let Err(error) = publish() {
        if rename_new(&held, &target.path).is_err() {
            return Err(Error::Value(format!(
                "Settings conflict. Original preserved in {}.",
                target
                    .actual
                    .parent()
                    .ok_or_else(conflict)?
                    .join(target.recovery.file_name().ok_or_else(conflict)?)
                    .display()
            )));
        }
        return Err(error);
    }
    let meta = ready.metadata()?;
    let visible = fs::metadata(paths::base()?.path().join("state.json"))?;
    if visible.dev() != meta.dev() || visible.ino() != meta.ino() {
        return Err(conflict());
    }
    // If a managed link or document changed during publication, leave the
    // original in recovery. Only retire it after identifying the visible save.
    check_access(&original, &ready)?;
    target.retire(&held, &original, None)?;
    dir.sync_all()?;
    let revision = revision(&proof(&target.actual, &meta, &new), &meta);
    serde_json::to_writer(out, &json!({"revision": revision})).map_err(io::Error::other)?;
    Ok(())
}
