//! Offline maintenance for Run event logs.
//!
//! Compaction used to live in an ops shell script that POSTed each Run to
//! `/api/runs/{id}/events/compact`. The rewrite itself is Rust either way, so it
//! lives here now: the server compacts finished Runs on its own, and the same
//! code is reachable offline as `muteki-server compact-events`.
//!
//! `SERVER_LOCK_FILE` is the interlock. The server takes it for its lifetime;
//! the offline command takes it too and refuses to run while the server holds
//! it, because renaming `events.jsonl` under a live writer would strand the
//! server's cached append descriptor on the old inode.
use crate::AppState;
use crate::store::Store;
use walkdir::WalkDir;
use serde_json::{Value, json};
use std::fs::{self, File, OpenOptions};
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::Duration;
use tokio::sync::watch;

pub const SERVER_LOCK_FILE: &str = "server.lock";
const COMPACT_RECORD_COLLECTION: &str = "run_event_compactions";
const COMPACT_INTERVAL: Duration = Duration::from_secs(300);
const DEFAULT_AUTO_COMPACT_MB: u64 = 32;

/// Take the state-directory lock. `Ok(None)` means another process holds it.
pub fn acquire_server_lock(state_dir: &Path) -> std::io::Result<Option<File>> {
    fs::create_dir_all(state_dir)?;
    let file = OpenOptions::new()
        .create(true)
        .read(true)
        .write(true)
        .truncate(false)
        .open(state_dir.join(SERVER_LOCK_FILE))?;
    match fs2::FileExt::try_lock_exclusive(&file) {
        Ok(()) => Ok(Some(file)),
        Err(error) if error.kind() == std::io::ErrorKind::WouldBlock => Ok(None),
        Err(error) if error.raw_os_error() == Some(11) => Ok(None),
        Err(error) => Err(error),
    }
}

fn terminal_run(run: &Value) -> bool {
    matches!(
        run["status"].as_str(),
        Some("completed" | "failed" | "stopped" | "cancelled" | "finished" | "solved")
    ) || run["finished"] == true
}

fn auto_min_bytes() -> u64 {
    match std::env::var("MUTEKI_AUTO_COMPACT_MB")
        .ok()
        .and_then(|raw| raw.trim().parse::<u64>().ok())
    {
        Some(0) => 0,
        Some(mb) => mb.saturating_mul(1 << 20),
        None => DEFAULT_AUTO_COMPACT_MB << 20,
    }
}

fn already_compacted(state: &AppState, run_id: &str, bytes: u64) -> bool {
    state
        .store
        .get(COMPACT_RECORD_COLLECTION, run_id)
        .ok()
        .flatten()
        .is_some_and(|record| record["bytes_after"].as_u64() == Some(bytes))
}

fn compact_one(state: &AppState, run_id: &str, path: &Path) -> Option<Value> {
    match crate::runs::compact_events_file(run_id, path) {
        Ok(result) => {
            let _ = state
                .store
                .put(COMPACT_RECORD_COLLECTION, run_id, &result);
            tracing::info!(
                run_id,
                bytes_before = result["bytes_before"].as_u64().unwrap_or(0),
                bytes_after = result["bytes_after"].as_u64().unwrap_or(0),
                rows_before = result["rows_before"].as_u64().unwrap_or(0),
                rows_after = result["rows_after"].as_u64().unwrap_or(0),
                "Compacted Run event log"
            );
            Some(result)
        }
        Err(error) => {
            tracing::warn!(run_id, %error, "Run event compaction failed");
            None
        }
    }
}

/// Compact every finished Run whose log is large enough and that nothing in this
/// process can still be appending to.
fn auto_compact_once(state: &AppState) -> Vec<Value> {
    let min_bytes = auto_min_bytes();
    if min_bytes == 0 {
        return Vec::new();
    }
    let Ok(runs) = state.store.list("runs") else {
        return Vec::new();
    };
    let mut compacted = Vec::new();
    for run in runs {
        let Some(run_id) = run["run_id"].as_str().filter(|id| !id.is_empty()) else {
            continue;
        };
        if !terminal_run(&run) {
            continue;
        }
        // A live handle means the coordinator or an SSE reader may still append
        // or hold a cursor into this file.
        if state.runs.existing_handle(run_id).is_some() {
            continue;
        }
        let path = crate::runs::session_dir(state, run_id).join("events.jsonl");
        let Ok(meta) = fs::metadata(&path) else {
            continue;
        };
        if meta.len() < min_bytes || already_compacted(state, run_id, meta.len()) {
            continue;
        }
        if let Some(result) = compact_one(state, run_id, &path) {
            compacted.push(result);
        }
    }
    compacted
}

pub async fn auto_compact_loop(state: Arc<AppState>, mut shutdown: watch::Receiver<bool>) {
    let mut ticker = tokio::time::interval(COMPACT_INTERVAL);
    ticker.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Skip);
    loop {
        tokio::select! {
            _ = ticker.tick() => {
                let run_state = state.clone();
                let _ = tokio::task::spawn_blocking(move || auto_compact_once(&run_state)).await;
            }
            _ = async { let _ = shutdown.wait_for(|stop| *stop).await; } => break,
        }
    }
}

fn dir_bytes(path: &std::path::Path) -> u64 {
    if !path.exists() {
        return 0;
    }
    WalkDir::new(path)
        .follow_links(false)
        .into_iter()
        .filter_map(Result::ok)
        .filter_map(|entry| entry.metadata().ok())
        .filter(|meta| meta.is_file())
        .map(|meta| {
            #[cfg(unix)]
            {
                use std::os::unix::fs::MetadataExt;
                meta.blocks().saturating_mul(512)
            }
            #[cfg(not(unix))]
            {
                meta.len()
            }
        })
        .fold(0u64, u64::saturating_add)
}

/// `muteki-server workspace-usage [--state-dir DIR] [--run ID]`
/// Read-only: report the disk each Run's workspace and logs occupy.
pub fn workspace_usage_entry() -> anyhow::Result<()> {
    let mut state_dir: Option<PathBuf> = None;
    let mut only: Option<String> = None;
    let mut args = std::env::args().skip(2);
    while let Some(arg) = args.next() {
        match arg.as_str() {
            "--state-dir" => state_dir = args.next().map(PathBuf::from),
            "--run" => only = args.next(),
            "--help" | "-h" => {
                println!("usage: muteki-server workspace-usage [--state-dir DIR] [--run ID]");
                return Ok(());
            }
            other => anyhow::bail!("unknown argument `{other}`"),
        }
    }
    let state_dir = state_dir
        .or_else(|| {
            std::env::var("MUTEKI_STATE_DIR")
                .ok()
                .map(|raw| raw.trim().to_owned())
                .filter(|raw| !raw.is_empty())
                .map(PathBuf::from)
        })
        .unwrap_or_else(|| PathBuf::from(".state"));
    let store = Store::open(state_dir.join("muteki.sqlite"))?;
    let state_root = store
        .get("system", "state_dir")
        .ok()
        .flatten()
        .and_then(|value| value.as_str().map(PathBuf::from))
        .unwrap_or_else(|| state_dir.clone());
    let mut rows = Vec::new();
    let mut total = 0u64;
    for run in store.list("runs")? {
        let Some(run_id) = run["run_id"].as_str().filter(|id| !id.is_empty()) else {
            continue;
        };
        if only.as_deref().is_some_and(|wanted| wanted != run_id) {
            continue;
        }
        let dir = state_root
            .join("sessions")
            .join(crate::runs::encode_run_id(run_id));
        let shared = dir_bytes(&dir.join("shared"));
        let work = dir_bytes(&dir.join("work"));
        let events = std::fs::metadata(dir.join("events.jsonl"))
            .map(|meta| meta.len())
            .unwrap_or(0);
        let used = shared + work + events;
        total = total.saturating_add(used);
        rows.push(json!({
            "run_id": run_id,
            "status": run["status"],
            "shared_bytes": shared,
            "work_bytes": work,
            "events_bytes": events,
            "total_bytes": used,
        }));
    }
    rows.sort_by_key(|row| std::cmp::Reverse(row["total_bytes"].as_u64().unwrap_or(0)));
    println!(
        "{}",
        serde_json::to_string_pretty(&json!({"total_bytes": total, "runs": rows}))?
    );
    Ok(())
}

fn usage() -> &'static str {
    "usage: muteki-server compact-events [--state-dir DIR] [--run ID]... [--all] [--min-mb N] [--dry-run]\n\
     \n\
     Rewrites events.jsonl of finished Runs, merging adjacent streaming fragments.\n\
     Merged rows keep the first row's seq_start and the last row's seq, so ?after= cursors still work.\n\
     The server must be stopped: it holds <state-dir>/server.lock while it runs."
}

fn parse_size_mb(raw: Option<String>) -> u64 {
    raw.and_then(|value| value.trim().parse::<u64>().ok())
        .unwrap_or(0)
}

/// `muteki-server compact-events …`
pub fn compact_entry() -> anyhow::Result<()> {
    let mut state_dir: Option<PathBuf> = None;
    let mut requested: Vec<String> = Vec::new();
    let mut include_active = false;
    let mut min_mb: u64 = 0;
    let mut dry_run = false;
    let mut args = std::env::args().skip(2);
    while let Some(arg) = args.next() {
        match arg.as_str() {
            "--state-dir" => state_dir = args.next().map(PathBuf::from),
            "--run" => {
                let id = args
                    .next()
                    .ok_or_else(|| anyhow::anyhow!("--run needs a Run id"))?;
                requested.push(id);
            }
            "--all" => include_active = true,
            "--min-mb" => min_mb = parse_size_mb(args.next()),
            "--dry-run" => dry_run = true,
            "--help" | "-h" => {
                println!("{}", usage());
                return Ok(());
            }
            other => anyhow::bail!("unknown argument `{other}`\n{}", usage()),
        }
    }
    if let Some(raw) = state_dir.as_ref().and_then(|dir| dir.to_str())
        && raw.is_empty()
    {
        anyhow::bail!("--state-dir must not be empty");
    }
    let state_dir = state_dir
        .or_else(|| {
            std::env::var("MUTEKI_STATE_DIR")
                .ok()
                .map(|raw| raw.trim().to_owned())
                .filter(|raw| !raw.is_empty())
                .map(PathBuf::from)
        })
        .unwrap_or_else(|| PathBuf::from(".state"));

    let _lock = match acquire_server_lock(&state_dir)? {
        Some(file) => file,
        None => anyhow::bail!(
            "Muteki server is running on {}; stop it first, or use POST /api/runs/{{id}}/events/compact",
            state_dir.display()
        ),
    };

    let store = Store::open(state_dir.join("muteki.sqlite"))?;
    // The server stores the canonical state root; prefer it over a relative path.
    let state_root = store
        .get("system", "state_dir")
        .ok()
        .flatten()
        .and_then(|value| value.as_str().map(PathBuf::from))
        .unwrap_or(state_dir);
    let min_bytes = min_mb.saturating_mul(1 << 20);

    let candidates: Vec<(String, PathBuf)> = if !requested.is_empty() {
        requested
            .into_iter()
            .map(|id| {
                let path = state_root
                    .join("sessions")
                    .join(crate::runs::encode_run_id(&id))
                    .join("events.jsonl");
                (id, path)
            })
            .collect()
    } else {
        store
            .list("runs")?
            .into_iter()
            .filter(|run| include_active || terminal_run(run))
            .filter_map(|run| {
                let id = run["run_id"].as_str()?.to_owned();
                let path = state_root
                    .join("sessions")
                    .join(crate::runs::encode_run_id(&id))
                    .join("events.jsonl");
                Some((id, path))
            })
            .collect()
    };

    let mut summary = Vec::new();
    for (run_id, path) in candidates {
        let Ok(meta) = fs::metadata(&path) else {
            summary.push(json!({"run_id": run_id, "skipped": "no_events_file"}));
            continue;
        };
        if meta.len() < min_bytes {
            summary.push(json!({"run_id": run_id, "skipped": "below_min_mb", "bytes": meta.len()}));
            continue;
        }
        if dry_run {
            summary.push(json!({"run_id": run_id, "would_compact": true, "bytes": meta.len()}));
            continue;
        }
        let run_name = run_id.clone();
        match crate::runs::compact_events_file(&run_id, &path) {
            Ok(result) => {
                let _ = store.put(COMPACT_RECORD_COLLECTION, &run_name, &result);
                summary.push(result);
            }
            Err(error) => summary.push(json!({"run_id": run_id, "error": error})),
        }
    }
    println!("{}", serde_json::to_string_pretty(&json!(summary))?);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn terminal_runs_cover_every_finished_status() {
        for status in ["completed", "failed", "stopped", "cancelled", "finished", "solved"] {
            assert!(terminal_run(&json!({"status": status})), "{status}");
        }
        assert!(terminal_run(&json!({"status": "running", "finished": true})));
        assert!(!terminal_run(&json!({"status": "running"})));
        assert!(!terminal_run(&json!({})));
    }
}
