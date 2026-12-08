//! Kernel-owned Pi directories.
//!
//! Pi keeps everything user-level in one directory (`auth.json`,
//! `settings.json`, `mcp.json`, `sessions/`, `skills/`, `themes/`,
//! `tmp/extensions/`, its debug log) and only that directory is relocatable, via
//! `PI_CODING_AGENT_DIR`. Leaving it unset makes the child fall back to
//! `~/.pi/agent`, which is the machine's own pi — its sessions and skills, and
//! its login.
//!
//! So every pi child this service spawns is given an agent directory under the
//! service's state dir. That single rule is what keeps this build's Pi isolated
//! from any other pi on the machine: nothing under `$HOME/.pi` is read or
//! written, and the kernel launcher (`pi-kernel/pi-home/bin/pi`) applies the
//! same default for direct CLI use.
//!
//! The one directory that intentionally comes from outside is the host login
//! used by the `system:` credential: it is copied in once (see
//! [`seed_from_host`]) instead of being shared, because a shared directory would
//! also share sessions, skills, extensions and logs.

use std::path::{Path, PathBuf};

/// The variable pi reads for its agent directory.
pub const AGENT_DIR_ENV: &str = "PI_CODING_AGENT_DIR";

/// Files a host login needs in order to keep working after the copy.
const SEED_FILES: [&str; 2] = ["auth.json", "models.json"];

/// `$STATE/pi-agent/<scope>` — never `~/.pi`, never a caller-supplied path.
pub fn agent_home(state_dir: &Path, scope: &str) -> PathBuf {
    state_dir.join("pi-agent").join(scope)
}

/// Create `dir` (and its parents) owner-only. A pi agent directory holds
/// credentials, so it is never group- or world-readable.
pub fn ensure_private(dir: &Path) -> Result<(), String> {
    std::fs::create_dir_all(dir).map_err(|error| format!("create {}: {error}", dir.display()))?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt as _;
        std::fs::set_permissions(dir, std::fs::Permissions::from_mode(0o700))
            .map_err(|error| format!("chmod {}: {error}", dir.display()))?;
    }
    Ok(())
}

/// Copy the host pi login into `dir`, so a `system:` credential can run without
/// pi ever touching `~/.pi/agent`.
///
/// `source` is the host agent directory (`host_login::login_root`). Only
/// `auth.json` and `models.json` are copied; sessions, skills, extensions and
/// settings stay behind — they are the state this build must not share. A file
/// is re-copied when ours is missing or older, so re-running `pi` against the
/// host login after a refresh works, and editing our copy is not overwritten.
pub fn seed_from_host(source: &Path, dir: &Path) -> Result<(), String> {
    ensure_private(dir)?;
    for name in SEED_FILES {
        let from = source.join(name);
        if !from.is_file() {
            continue;
        }
        let to = dir.join(name);
        let stale = match (std::fs::metadata(&to), std::fs::metadata(&from)) {
            (Ok(target), Ok(origin)) => match (target.modified(), origin.modified()) {
                (Ok(target_at), Ok(origin_at)) => origin_at > target_at,
                _ => false,
            },
            (Err(_), _) => true,
            (Ok(_), Err(_)) => false,
        };
        if stale {
            std::fs::copy(&from, &to)
                .map_err(|error| format!("copy {} to {}: {error}", from.display(), to.display()))?;
            #[cfg(unix)]
            {
                use std::os::unix::fs::PermissionsExt as _;
                let _ = std::fs::set_permissions(&to, std::fs::Permissions::from_mode(0o600));
            }
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_agent_home_is_always_under_the_state_dir() {
        let root = Path::new("/state");
        assert_eq!(agent_home(root, "system"), Path::new("/state/pi-agent/system"));
        assert_eq!(agent_home(root, "default"), Path::new("/state/pi-agent/default"));
    }

    #[test]
    fn seeding_copies_only_the_login_files() {
        let root = tempfile::tempdir().expect("tempdir");
        let host = root.path().join("host");
        let ours = root.path().join("ours");
        std::fs::create_dir_all(host.join("sessions")).expect("host dir");
        std::fs::write(host.join("auth.json"), "{\"openai\":{\"key\":\"a\"}}").expect("auth");
        std::fs::write(host.join("sessions").join("s1.jsonl"), "{}").expect("session");

        seed_from_host(&host, &ours).expect("seed");
        assert!(ours.join("auth.json").is_file());
        assert!(!ours.join("models.json").exists(), "an absent host file is skipped, not invented");
        assert!(!ours.join("sessions").exists(), "only auth.json and models.json are copied");

        // A deleted copy is restored on the next resolve.
        std::fs::remove_file(ours.join("auth.json")).expect("remove");
        seed_from_host(&host, &ours).expect("reseed");
        assert!(ours.join("auth.json").is_file());
    }
}
