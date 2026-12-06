//! Per-agent cgroups, so a Run's processes can be frozen or killed as a tree.
//!
//! Tool commands may move themselves into a new process group (GNU `timeout`
//! does exactly that), so a process-group signal is not enough to stop a
//! runaway Writer. Each agent guardian moves itself into its thread's cgroup
//! before starting the engine process; every descendant inherits it, whatever
//! process group or session it later creates.
//!
//! The subtree is best-effort: a system that does not delegate a writable
//! cgroup to the server falls back to process-group signals and the `/proc`
//! workspace scan in `runs::disk_guard`.
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::OnceLock;

pub const ENV: &str = "MUTEKI_WORKER_CGROUP";

static ROOT: OnceLock<Option<PathBuf>> = OnceLock::new();

fn own_cgroup() -> Option<PathBuf> {
    let raw = fs::read_to_string("/proc/self/cgroup").ok()?;
    let path = raw
        .lines()
        .find_map(|line| line.strip_prefix("0::"))?
        .trim();
    if !path.starts_with('/') {
        return None;
    }
    Some(Path::new("/sys/fs/cgroup").join(path.trim_start_matches('/')))
}

fn scope_key(state_dir: &Path) -> u64 {
    let path = state_dir
        .canonicalize()
        .unwrap_or_else(|_| state_dir.to_path_buf());
    let mut hash = 0xcbf2_9ce4_8422_2325u64;
    for byte in path.as_os_str().as_encoded_bytes() {
        hash ^= *byte as u64;
        hash = hash.wrapping_mul(0x100_0000_01b3);
    }
    hash
}

/// Create `<own cgroup>/muteki-workers-<state hash>` and point new guardians
/// at it. Per state directory, so two servers (or a test instance) never share
/// a subtree and cannot freeze or kill each other's workers.
/// Returns whether a writable cgroup subtree is available.
pub fn init(state_dir: &Path) -> bool {
    let root = ROOT.get_or_init(|| {
        let base = own_cgroup()?;
        let dir = base.join(format!("muteki-workers-{:016x}", scope_key(state_dir)));
        fs::create_dir_all(&dir).ok()?;
        // The server itself must stay outside `muteki-workers`: freezing the
        // subtree must never freeze the HTTP/SQLite server. Opening `procs`
        // for writing proves the subtree is delegated without moving anything.
        fs::OpenOptions::new()
            .write(true)
            .open(dir.join("cgroup.procs"))
            .ok()?;
        Some(dir)
    });
    let available = root.is_some();
    if let Some(dir) = root.as_ref().filter(|_| available).and_then(|dir| dir.to_str()) {
        // Guardians read this before starting the engine process. `set_var`
        // is process-global and children inherit it.
        #[cfg(unix)]
        unsafe {
            std::env::set_var(ENV, dir);
        }
    }
    available
}

/// Boot-time cleanup for this state directory's subtree: clear a stale global
/// freeze and kill writers left in per-thread cgroups by a crashed server.
/// Called from lifecycle activation, when no worker of this server exists yet.
pub fn reset() {
    let Some(root) = ROOT.get().and_then(Option::as_ref) else {
        return;
    };
    let _ = fs::write(root.join("cgroup.freeze"), "0");
    for entry in fs::read_dir(root).into_iter().flatten().filter_map(Result::ok) {
        if !entry.file_type().is_ok_and(|kind| kind.is_dir()) {
            continue;
        }
        let _ = fs::write(entry.path().join("cgroup.kill"), "1");
        let _ = fs::write(entry.path().join("cgroup.freeze"), "0");
    }
}

pub fn available() -> bool {
    ROOT.get().is_some_and(Option::is_some)
}

fn safe_name(name: &str) -> String {
    let cleaned: String = name
        .chars()
        .map(|c| if c.is_ascii_alphanumeric() || c == '-' || c == '_' { c } else { '_' })
        .take(80)
        .collect();
    if cleaned.is_empty() {
        "thread".to_owned()
    } else {
        cleaned
    }
}

/// One cgroup per conversation thread / worker. Created before the agent
/// starts, so the guardian can join it by path.
pub fn ensure(thread_id: &str) -> Option<PathBuf> {
    let root = ROOT.get()?.as_ref()?;
    let dir = root.join(safe_name(thread_id));
    fs::create_dir_all(&dir).ok()?;
    // A cgroup survives a server restart; clear a stale freeze before the new
    // session joins. stale processes are killed once at boot by `reset`.
    let _ = fs::write(dir.join("cgroup.freeze"), "0");
    Some(dir)
}

fn control(thread_id: &str, file: &str, value: &str) -> bool {
    let root = ROOT.get().and_then(Option::as_ref);
    let Some(root) = root else {
        return false;
    };
    fs::write(root.join(safe_name(thread_id)).join(file), value).is_ok()
}

pub fn freeze_thread(thread_id: &str, frozen: bool) -> bool {
    control(thread_id, "cgroup.freeze", if frozen { "1" } else { "0" })
}

pub fn kill_thread(thread_id: &str) -> bool {
    control(thread_id, "cgroup.kill", "1")
}

/// Freeze the whole agent subtree. Child cgroups that have their own
/// `cgroup.freeze=1` stay frozen after the parent is thawed.
pub fn freeze_all(frozen: bool) -> bool {
    let Some(root) = ROOT.get().and_then(Option::as_ref) else {
        return false;
    };
    fs::write(root.join("cgroup.freeze"), if frozen { "1" } else { "0" }).is_ok()
}

/// Called by `--runtime-guardian` before it starts the engine process.
pub(crate) fn adopt_self() {
    let Some(path) = std::env::var_os(ENV) else {
        return;
    };
    if path.is_empty() {
        return;
    }
    let _ = fs::write(Path::new(&path).join("cgroup.procs"), std::process::id().to_string());
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn cgroup_name_is_a_single_safe_path_segment() {
        assert_eq!(safe_name("cli-pi-171"), "cli-pi-171");
        assert_eq!(safe_name("a/b c"), "a_b_c");
        assert_eq!(safe_name(""), "thread");
        assert!(!safe_name("../../etc").contains('/'));
    }

    #[test]
    fn scope_key_is_stable_and_path_specific() {
        let base = std::env::temp_dir();
        assert_eq!(scope_key(&base), scope_key(&base));
        assert_ne!(scope_key(&base), scope_key(&base.join("other")));
    }

    /// Manual: `cargo test -p muteki-server --profile local --lib process_scope -- --ignored`.
    /// Needs a delegated cgroup subtree (container hosts often do not have one).
    #[cfg(all(unix, target_os = "linux"))]
    #[test]
    #[ignore = "requires a writable cgroup subtree"]
    fn freeze_thread_stops_an_escaped_child() {
        use std::time::{Duration, Instant};
        let state = tempfile::tempdir().unwrap();
        if !init(state.path()) {
            eprintln!("no writable cgroup subtree; skipping");
            return;
        }
        let dir = ensure("freeze-probe").expect("cgroup");
        let ticks = state.path().join("ticks");
        let script = format!(
            "echo $$ > '{}/cgroup.procs'; while true; do date +%s%N >> '{}'; sleep 0.05; done",
            dir.display(),
            ticks.display()
        );
        let mut child = std::process::Command::new("setsid")
            .arg("sh")
            .arg("-c")
            .arg(script)
            .spawn()
            .expect("spawn probe");
        let lines = |path: &std::path::Path| {
            std::fs::read_to_string(path)
                .map(|text| text.lines().count())
                .unwrap_or(0)
        };
        let deadline = Instant::now() + Duration::from_secs(5);
        while lines(&ticks) < 3 {
            assert!(Instant::now() < deadline, "probe never started writing");
            std::thread::sleep(Duration::from_millis(50));
        }
        assert!(freeze_thread("freeze-probe", true));
        let frozen = lines(&ticks);
        std::thread::sleep(Duration::from_millis(300));
        assert_eq!(frozen, lines(&ticks), "cgroup freeze did not stop the writer");
        assert!(freeze_thread("freeze-probe", false));
        std::thread::sleep(Duration::from_millis(300));
        assert!(lines(&ticks) > frozen, "cgroup thaw did not resume the writer");
        assert!(kill_thread("freeze-probe"));
        let _ = child.wait();
        let _ = std::fs::remove_dir(dir);
    }

    #[test]
    fn own_cgroup_is_absolute_or_absent() {
        if let Some(path) = own_cgroup() {
            assert!(path.is_absolute(), "{}", path.display());
        }
    }
}
