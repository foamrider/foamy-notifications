//! Sender images: bounded reads and conversion by ImageMagick (`file`
//! picks the coder) into content-addressed private PNGs of at most 720 px.

use std::ffi::{CString, OsString};
use std::fs::{self, DirBuilder, File, OpenOptions};
use std::io::{self, Read, Write};
use std::os::fd::AsRawFd;
use std::os::unix::ffi::{OsStrExt, OsStringExt};
use std::os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt, PermissionsExt};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use foamy_helper::child::Bounded;
use foamy_helper::process::Resource;

use crate::focus::checked;
use crate::paths::{self, PyPath};
use crate::{Error, is_key, list_dir, mkdir_p, sha};

/// Largest image read or written.
pub const IMAGE_LIMIT: u64 = 5 * 1024 * 1024;
/// Largest converted PNG side.
const MAX_SIDE: u32 = 720;

/// `<key>-<appIcon|image>-<sha256>.png` → `(key, role)`.
pub fn image_name(name: &[u8]) -> Option<(&str, &str)> {
    let name = std::str::from_utf8(name).ok()?;
    let stem = name.strip_suffix(".png")?;
    let (rest, digest) = stem.rsplit_once('-')?;
    if digest.len() != 64
        || !digest
            .bytes()
            .all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'))
    {
        return None;
    }
    legacy_name(rest.as_bytes())
}

/// `<key>-<appIcon|image>` → `(key, role)` (the older unhashed copies).
pub fn legacy_name(name: &[u8]) -> Option<(&str, &str)> {
    let name = std::str::from_utf8(name).ok()?;
    for role in ["appIcon", "image"] {
        if let Some(key) = name.strip_suffix(role).and_then(|k| k.strip_suffix('-'))
            && is_key(key)
        {
            return Some((key, role));
        }
    }
    None
}

fn open_image(path: &Path) -> io::Result<File> {
    OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NONBLOCK | libc::O_NOFOLLOW | libc::O_CLOEXEC)
        .open(path)
}

/// Reads a regular file of at most [`IMAGE_LIMIT`] bytes, without following
/// a final symlink or blocking on a FIFO.
pub fn image_bytes(path: &Path) -> Result<Vec<u8>, Error> {
    read_image(&open_image(path)?)
}

fn read_image(file: &File) -> Result<Vec<u8>, Error> {
    if !file.metadata()?.file_type().is_file() {
        return Err(Error::Value("Image is not a regular file".into()));
    }
    let mut data = Vec::new();
    file.take(IMAGE_LIMIT + 1).read_to_end(&mut data)?;
    if data.len() as u64 > IMAGE_LIMIT {
        return Err(Error::Value("Image exceeds the size limit".into()));
    }
    Ok(data)
}

// The input digest in the URL is a cache key. Bind a separate receipt to the
// generated inode, its intended name and the bytes actually written by magick.
const RECEIPT: &std::ffi::CStr = c"user.foamy-notifications.png-v1";

fn receipt(file: &File, name: &[u8], data: &[u8]) -> io::Result<String> {
    let meta = file.metadata()?;
    let mut record = meta.dev().to_be_bytes().to_vec();
    record.extend_from_slice(&meta.ino().to_be_bytes());
    record.extend_from_slice(name);
    record.extend_from_slice(sha::hex_digest(data).as_bytes());
    Ok(sha::hex_digest(&record))
}

fn mark_generated(file: &File, name: &[u8], data: &[u8]) -> io::Result<()> {
    let value = receipt(file, name, data)?;
    // SAFETY: the descriptor and both buffers live through the call.
    if unsafe {
        libc::fsetxattr(
            file.as_raw_fd(),
            RECEIPT.as_ptr(),
            value.as_ptr().cast(),
            value.len(),
            0,
        )
    } < 0
    {
        return Err(io::Error::last_os_error());
    }
    Ok(())
}

fn verified(file: &File, name: &[u8]) -> bool {
    let mut stored = [0u8; 64];
    // SAFETY: the destination buffer has exactly the size passed here.
    let len = unsafe {
        libc::fgetxattr(
            file.as_raw_fd(),
            RECEIPT.as_ptr(),
            stored.as_mut_ptr().cast(),
            stored.len(),
        )
    };
    if len != stored.len() as isize {
        return false;
    }
    read_image(file)
        .is_ok_and(|data| receipt(file, name, &data).is_ok_and(|proof| proof.as_bytes() == stored))
}

fn rename_new(from: &Path, to: &Path) -> io::Result<()> {
    let from = CString::new(from.as_os_str().as_bytes())?;
    let to = CString::new(to.as_os_str().as_bytes())?;
    // SAFETY: both paths are NUL terminated and live through this Linux syscall.
    let rc = unsafe {
        libc::syscall(
            libc::SYS_renameat2,
            libc::AT_FDCWD,
            from.as_ptr(),
            libc::AT_FDCWD,
            to.as_ptr(),
            libc::RENAME_NOREPLACE,
        )
    };
    if rc < 0 {
        Err(io::Error::last_os_error())
    } else {
        Ok(())
    }
}

// The helper has no asynchronous I/O consumer. Ignore the lease-break signal
// and inspect the lease on this descriptor before unlinking. Closing it
// releases any waiting opener, including on the preservation path.
fn exclusive_lease(file: &File) -> io::Result<()> {
    // SAFETY: SIG_IGN is a valid signal disposition, and fcntl takes an integer lock type.
    unsafe {
        if libc::signal(libc::SIGIO, libc::SIG_IGN) == libc::SIG_ERR
            || libc::fcntl(file.as_raw_fd(), libc::F_SETLEASE, libc::F_WRLCK) < 0
        {
            return Err(io::Error::last_os_error());
        }
    }
    Ok(())
}

pub fn remove_generated(path: &PyPath) -> Result<(), Error> {
    let Ok(file) = open_image(path.path()) else {
        return Ok(());
    };
    // Take the lease before moving the only public name. Existing opens
    // (including writable mappings) and files with other names stay put.
    let meta = file.metadata()?;
    if !meta.is_file()
        || meta.nlink() != 1
        || exclusive_lease(&file).is_err()
        || !verified(&file, path.name())
    {
        return Ok(());
    }
    let scratch = Scratch::new(path.parent().path())?;
    let held = scratch.0.join("held");
    match rename_new(path.path(), &held) {
        Err(e) if e.kind() == io::ErrorKind::NotFound => return Ok(()),
        result => result?,
    }
    // Prove the isolated entry is the inode we verified, and that the lease
    // held continuously across validation and removal of its public name.
    // Linux reports the target lease as soon as any opener requests a break.
    if fs::symlink_metadata(&held).is_ok_and(|held_meta| {
        held_meta.dev() == meta.dev() && held_meta.ino() == meta.ino() && held_meta.nlink() == 1
    })
        // SAFETY: fcntl queries the still-open descriptor without a third argument.
        && unsafe { libc::fcntl(file.as_raw_fd(), libc::F_GETLEASE) } == libc::F_WRLCK
    {
        fs::remove_file(&held)?;
        return Ok(());
    }
    if let Err(error) = rename_new(&held, path.path()) {
        // Scratch never unlinks held. Keep both files on a restore conflict.
        return Err(Error::Value(format!(
            "Changed image preserved at {}: {error}",
            held.display()
        )));
    }
    Ok(())
}

/// The size of a converted PNG, at most 720 × 720.
pub fn png_dimensions(data: &[u8]) -> Result<(u32, u32), Error> {
    if data.len() < 33 || &data[..16] != b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" {
        return Err(Error::Value("Converter did not produce a PNG".into()));
    }
    let width = u32::from_be_bytes([data[16], data[17], data[18], data[19]]);
    let height = u32::from_be_bytes([data[20], data[21], data[22], data[23]]);
    if !(1..=MAX_SIDE).contains(&width) || !(1..=MAX_SIDE).contains(&height) {
        return Err(Error::Value(
            "Converted image dimensions exceed the limit".into(),
        ));
    }
    Ok((width, height))
}

/// `bin/policy.xml` beside the helper's architecture directory.
fn policy() -> Option<PathBuf> {
    let exe = std::env::current_exe().ok()?;
    Some(exe.parent()?.parent()?.join("policy.xml"))
}

/// `shutil.which(name)`: an executable file on `PATH`.
fn which(name: &str) -> bool {
    let path = std::env::var_os("PATH").unwrap_or_else(|| OsString::from("/bin:/usr/bin"));
    path.as_bytes().split(|&b| b == b':').any(|dir| {
        let dir = if dir.is_empty() {
            Path::new(".")
        } else {
            Path::new(std::ffi::OsStr::from_bytes(dir))
        };
        let candidate = dir.join(name);
        let Ok(c_path) = std::ffi::CString::new(candidate.as_os_str().as_bytes()) else {
            return false;
        };
        // SAFETY: `c_path` is a valid NUL-terminated string for the call.
        let executable = unsafe { libc::access(c_path.as_ptr(), libc::X_OK) } == 0;
        executable && fs::metadata(&candidate).is_ok_and(|meta| !meta.is_dir())
    })
}

/// A private scratch directory (`.foamy-image-…`, 0700), removed on drop.
struct Scratch(PathBuf);

impl Scratch {
    fn new(parent: &Path) -> Result<Scratch, Error> {
        static COUNTER: AtomicU64 = AtomicU64::new(0);
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map_or(0, |d| d.subsec_nanos());
        for _ in 0..100 {
            let n = COUNTER.fetch_add(1, Ordering::Relaxed);
            let path = parent.join(format!(".foamy-image-{}{nanos:x}{n:x}", std::process::id()));
            match DirBuilder::new().mode(0o700).create(&path) {
                Ok(()) => return Ok(Scratch(path)),
                Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => continue,
                Err(error) => return Err(error.into()),
            }
        }
        Err(Error::Os(std::io::Error::other(
            "cannot create a scratch directory",
        )))
    }
}

impl Drop for Scratch {
    fn drop(&mut self) {
        for name in ["input", "output.png"] {
            let _ = fs::remove_file(self.0.join(name));
        }
        let _ = fs::remove_dir(self.0.join("empty"));
        let _ = fs::remove_dir(&self.0);
    }
}

/// Preserve the legacy source and publish its copy only at an unused name.
pub fn copy_legacy(from: &PyPath, to: &PyPath) -> Result<(), Error> {
    // Source images are optional. A failed destination write still fails the migration.
    let Ok(source) = open_image(from.path()) else {
        return Ok(());
    };
    let Ok(meta) = source.metadata() else {
        return Ok(());
    };
    if !meta.is_file() || meta.len() > IMAGE_LIMIT {
        return Ok(());
    }
    let mut data = Vec::new();
    if source.take(meta.len() + 1).read_to_end(&mut data).is_err()
        || data.len() as u64 != meta.len()
    {
        return Ok(());
    }
    publish_new(to, &data)?;
    Ok(())
}

/// Publish complete bytes without replacing a file or link that appeared concurrently.
pub fn publish_new(to: &PyPath, data: &[u8]) -> Result<bool, Error> {
    let scratch = Scratch::new(to.parent().path())?;
    let temp = scratch.0.join("input");
    let mut file = File::options()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(&temp)?;
    file.write_all(data)?;
    file.sync_all()?;
    match rename_new(&temp, to.path()) {
        Ok(()) => {
            File::open(to.parent().path())?.sync_all()?;
            Ok(true)
        }
        Err(e) if e.kind() == io::ErrorKind::AlreadyExists => Ok(false),
        Err(e) => Err(e.into()),
    }
}

fn coder(mime: &[u8]) -> Option<&'static str> {
    Some(match mime {
        b"image/png" => "PNG",
        b"image/jpeg" => "JPEG",
        b"image/gif" => "GIF",
        b"image/webp" => "WEBP",
        b"image/bmp" | b"image/x-ms-bmp" => "BMP",
        b"image/vnd.microsoft.icon" | b"image/x-icon" => "ICO",
        b"image/svg+xml" => "RSVG",
        _ => return None,
    })
}

/// Converts `source` into `images/<key>-<role>-<sha256>.png` (or reuses it)
/// and returns that path. Earlier conversions for the same key and role go.
pub fn normalize_image(source: &PyPath, key: &str, role: &str) -> Result<PyPath, Error> {
    let data = image_bytes(source.path())?;
    let images = paths::base()?.join("images");
    mkdir_p(&images)?;
    let digest = sha::hex_digest(&data);
    // Content-addressed private outputs are reusable on text-only updates and restores.
    if source.parent() == images && image_name(source.name()) == Some((key, role)) {
        png_dimensions(&data)?;
        return Ok(source.clone());
    }
    let destination = images.join(&format!("{key}-{role}-{digest}.png"));
    if open_image(destination.path()).is_ok_and(|file| verified(&file, destination.name())) {
        return Ok(destination);
    }
    let policy = policy().filter(|p| fs::metadata(p).is_ok_and(|m| m.is_file()));
    let (Some(policy), true, true) = (policy, which("magick"), which("file")) else {
        return Err(Error::Value(
            "Image conversion requires file and ImageMagick 7".into(),
        ));
    };
    let scratch = Scratch::new(images.path())?;
    let incoming = scratch.0.join("input");
    File::options()
        .write(true)
        .create_new(true)
        .mode(0o666)
        .open(&incoming)?
        .write_all(&data)?;
    let mime = checked(
        Bounded::new("file")
            .arg("-b")
            .arg("--mime-type")
            .arg(&incoming)
            .timeout(Duration::from_secs(2)),
        "file",
        2,
    )?;
    let Some(coder) = coder(mime.stdout.trim_ascii()) else {
        return Err(Error::Value("Unsupported image format".into()));
    };
    let output = scratch.0.join("output.png");
    let empty = scratch.0.join("empty");
    DirBuilder::new().create(&empty)?;
    // SVG receives stdin in an empty directory, without a base path for linked resources.
    let input = if coder == "RSVG" {
        OsString::from("RSVG:-[0]")
    } else {
        let mut spec = format!("{coder}:").into_bytes();
        spec.extend_from_slice(incoming.as_os_str().as_bytes());
        spec.extend_from_slice(b"[0]");
        OsString::from_vec(spec)
    };
    let mut target = b"PNG:".to_vec();
    target.extend_from_slice(output.as_os_str().as_bytes());
    let mut magick = Bounded::new("magick")
        .args(["-background", "none"])
        .arg(input)
        .args(["-auto-orient", "-resize", "720x720>", "-strip"])
        .arg(OsString::from_vec(target))
        .env(
            "MAGICK_CONFIGURE_PATH",
            policy.parent().unwrap_or(Path::new("/")),
        )
        .current_dir(&empty)
        .timeout(Duration::from_secs(5))
        // The decoder alone gets these limits; Qt never owns its allocations.
        .rlimit(Resource::Core, 0)
        .rlimit(Resource::As, 512 * 1024 * 1024)
        .rlimit(Resource::Fsize, IMAGE_LIMIT)
        .rlimit(Resource::Cpu, 5);
    if coder == "RSVG" {
        magick = magick.stdin(data);
    }
    checked(magick, "magick", 5)?;
    let file = open_image(&output)?;
    let normalized = read_image(&file)?;
    png_dimensions(&normalized)?;
    file.set_permissions(fs::Permissions::from_mode(0o600))?;
    // Only publish images this filesystem lets us identify and clean up.
    mark_generated(&file, destination.name(), &normalized)?;
    exclusive_lease(&file)?;
    file.sync_all()?;
    drop(file);
    match rename_new(&output, destination.path()) {
        // A legacy cache entry (or a competing conversion) is usable if the
        // bytes agree. Never claim or overwrite the file in that case.
        Err(e)
            if e.kind() == io::ErrorKind::AlreadyExists
                && image_bytes(destination.path()).is_ok_and(|current| current == normalized) => {}
        result => result?,
    }
    File::open(images.path())?.sync_all()?;
    // A new URL keeps Qt from reusing the original or a previous replacement's cached image.
    for entry in list_dir(&images)? {
        let (name, path) = entry?;
        if path != destination && image_name(&name) == Some((key, role)) {
            remove_generated(&path)?;
        }
    }
    Ok(destination)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn unsupported_receipts_fail_before_publication() {
        // This thread owns its procfs entry, but procfs cannot store user xattrs.
        let file = File::open("/proc/thread-self/comm").unwrap();
        assert!(mark_generated(&file, b"image.png", b"png").is_err());
    }

    #[test]
    fn names() {
        let hash = "a".repeat(64);
        assert_eq!(
            image_name(format!("1-2-image-{hash}.png").as_bytes()),
            Some(("1-2", "image"))
        );
        assert_eq!(
            image_name(format!("1-2-appIcon-{hash}.png").as_bytes()),
            Some(("1-2", "appIcon"))
        );
        assert_eq!(image_name(format!("1-2-icon-{hash}.png").as_bytes()), None);
        assert_eq!(
            image_name(format!("1-2-image-{}.png", "A".repeat(64)).as_bytes()),
            None
        );
        assert_eq!(legacy_name(b"9-9-image"), Some(("9-9", "image")));
        assert_eq!(legacy_name(b"9-9-x-image"), None);
    }

    #[test]
    fn png_limits() {
        let png = |w: u32, h: u32| {
            let mut data = b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR".to_vec();
            data.extend_from_slice(&w.to_be_bytes());
            data.extend_from_slice(&h.to_be_bytes());
            data.resize(33, 0);
            data
        };
        assert_eq!(png_dimensions(&png(720, 1)).unwrap(), (720, 1));
        assert!(png_dimensions(&png(721, 1)).is_err());
        assert!(png_dimensions(&png(0, 1)).is_err());
        assert!(png_dimensions(&png(1, 1)[..32]).is_err());
    }
}
