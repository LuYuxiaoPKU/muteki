//! Host CLI login detection.
//!
//! Detection reads the files and keychain items each engine's own CLI writes.
//! It never runs a model turn and never copies a credential: a `present`
//! result only means the engine will find a login when it starts, and
//! `unknown` means this build cannot tell, which callers treat as usable.

use std::{
    collections::HashMap,
    path::PathBuf,
    sync::Mutex,
    time::{Duration, Instant},
};

pub const PRESENT: &str = "present";
pub const ABSENT: &str = "absent";
pub const UNKNOWN: &str = "unknown";
pub const DISABLED: &str = "disabled";

const CACHE_TTL: Duration = Duration::from_secs(30);

/// `MUTEKI_HOST_DISCOVERY=0` turns host login discovery off for this service.
pub fn discovery_enabled() -> bool {
    std::env::var("MUTEKI_HOST_DISCOVERY").map_or(true, |value| value.trim() != "0")
}

fn cache() -> &'static Mutex<HashMap<String, (&'static str, Instant)>> {
    static CACHE: std::sync::OnceLock<Mutex<HashMap<String, (&'static str, Instant)>>> =
        std::sync::OnceLock::new();
    CACHE.get_or_init(|| Mutex::new(HashMap::new()))
}

pub fn invalidate() {
    if let Ok(mut rows) = cache().lock() {
        rows.clear();
    }
}

fn var(name: &str) -> Option<String> {
    crate::shell_env::var(name)
        .map(|v| v.trim().to_owned())
        .filter(|v| !v.is_empty())
}

fn home() -> Option<PathBuf> {
    var("HOME").map(PathBuf::from)
}

/// `$VAR` when set (authoritative, no fallback), else `~/<relative>`.
fn root(variable: &str, relative: &str) -> Option<PathBuf> {
    match var(variable) {
        Some(value) => Some(PathBuf::from(value)),
        None => home().map(|home| home.join(relative)),
    }
}

/// What the host's own `pi` login looks like: its agent directory holds an
/// `auth.json` (logged in) or a `models.json` (a registered endpoint).
async fn uncached(engine: &str) -> &'static str {
    match engine {
        "pi" => match root("PI_CODING_AGENT_DIR", ".pi/agent") {
            Some(dir) if dir.join("auth.json").exists() || dir.join("models.json").exists() => PRESENT,
            Some(_) => ABSENT,
            None => UNKNOWN,
        },
        _ => UNKNOWN,
    }
}

/// `present`, `absent`, `unknown` or `disabled` for the host's own login.
pub async fn detect(engine: &str, fresh: bool) -> &'static str {
    if !discovery_enabled() {
        return DISABLED;
    }
    let engine = engine.trim().to_ascii_lowercase();
    if super::descriptors::find(&engine).is_none() {
        return UNKNOWN;
    }
    if !fresh
        && let Ok(rows) = cache().lock()
        && let Some((status, at)) = rows.get(&engine)
        && at.elapsed() < CACHE_TTL
    {
        return status;
    }
    let file_credential = super::descriptors::find(&engine).is_some_and(|descriptor| {
        descriptor.public()["credentials"]["env_keys"].as_array().into_iter().flatten()
            .filter_map(serde_json::Value::as_str).filter(|key| key.ends_with("_FILE"))
            .any(|key| var(key).and_then(|path| std::fs::read_to_string(path).ok())
                .is_some_and(|value| !value.trim().is_empty()))
    });
    let status = if file_credential { PRESENT } else { uncached(&engine).await };
    if let Ok(mut rows) = cache().lock() {
        rows.insert(engine, (status, Instant::now()));
    }
    status
}

/// The root an engine's host login lives in, for diagnostics only.
pub fn login_root(engine: &str) -> Option<PathBuf> {
    match engine {
        "pi" => root("PI_CODING_AGENT_DIR", ".pi/agent"),
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn unknown_engines_are_never_reported_present() {
        if discovery_enabled() {
            assert_eq!(detect("no-such-engine", true).await, UNKNOWN);
        }
    }
}
