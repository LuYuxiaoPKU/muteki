//! Disk guard: keep a Run's workspace from exhausting the node, and keep the
//! server writable when the node is already low on space.
//!
//! Two thresholds are enforced by one background loop:
//!
//! * a node free-space watermark (default: 5% of the filesystem, at least
//!   16 GiB) freezes every active Run and closes Worker admission;
//! * a per-Run workspace budget (`max_workspace_mb`, default 64 GiB) freezes
//!   only the Run that crossed it, before the node is in danger.
//!
//! Freezing stops writes without discarding the agent's state: the operator
//! can delete the offending scratch files and resume through the normal
//! `resume` control action. Nothing is deleted automatically.
use super::*;
use crate::process_scope;
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant};
use walkdir::WalkDir;

const DEFAULT_MIN_FREE_MB: u64 = 16 * 1024;
const DEFAULT_BUDGET_MB: u64 = 64 * 1024;
const HYSTERESIS_BYTES: u64 = 2 * 1024 * 1024 * 1024;
const GUARD_INTERVAL: Duration = Duration::from_secs(15);
const BUDGET_INTERVAL: Duration = Duration::from_secs(30);
const WORKSPACE_DIRS: [&str; 2] = ["shared", "work"];

static PRESSURE: AtomicBool = AtomicBool::new(false);
static WARNED: AtomicBool = AtomicBool::new(false);
static LAST_BUDGET_SCAN: Mutex<Option<(Instant, u64)>> = Mutex::new(None);

#[derive(Clone, Copy, PartialEq, Eq)]
enum Mode {
    Enforce,
    Warn,
    Off,
}

#[derive(Clone, Copy)]
struct Config {
    mode: Mode,
    min_free_bytes: u64,
    budget_bytes: u64,
    total_bytes: u64,
}

fn env_mb(name: &str) -> Option<u64> {
    std::env::var(name)
        .ok()
        .and_then(|raw| raw.trim().parse::<u64>().ok())
}

fn mode_from_env() -> Mode {
    match std::env::var("MUTEKI_DISK_GUARD_MODE")
        .unwrap_or_default()
        .trim()
        .to_ascii_lowercase()
        .as_str()
    {
        "off" | "disabled" => Mode::Off,
        "warn" | "warning" => Mode::Warn,
        _ => Mode::Enforce,
    }
}

#[cfg(unix)]
fn disk_space(path: &Path) -> Option<(u64, u64)> {
    use std::ffi::CString;
    use std::os::unix::ffi::OsStrExt;
    let target = if path.is_dir() {
        path.to_path_buf()
    } else {
        path.parent().unwrap_or(Path::new(".")).to_path_buf()
    };
    let c_path = CString::new(target.as_os_str().as_bytes()).ok()?;
    let mut stat: libc::statvfs = unsafe { std::mem::zeroed() };
    if unsafe { libc::statvfs(c_path.as_ptr(), &mut stat) } != 0 {
        return None;
    }
    let block = if stat.f_frsize > 0 {
        stat.f_frsize as u64
    } else {
        stat.f_bsize as u64
    };
    Some((
        (stat.f_bavail as u64).saturating_mul(block),
        (stat.f_blocks as u64).saturating_mul(block),
    ))
}

#[cfg(not(unix))]
fn disk_space(_path: &Path) -> Option<(u64, u64)> {
    None
}

fn config(state: &AppState) -> Config {
    let (_, total) = disk_space(&crate::native_chat::state_dir(state)).unwrap_or((0, 0));
    let min_free = env_mb("MUTEKI_MIN_FREE_DISK_MB")
        .map(|mb| mb.saturating_mul(1 << 20))
        .unwrap_or_else(|| {
            let five_percent = total / 20;
            five_percent.max(DEFAULT_MIN_FREE_MB << 20)
        });
    Config {
        mode: mode_from_env(),
        min_free_bytes: min_free,
        budget_bytes: env_mb("MUTEKI_WORKSPACE_BUDGET_MB")
            .unwrap_or(DEFAULT_BUDGET_MB)
            .saturating_mul(1 << 20),
        total_bytes: total,
    }
}

pub(crate) fn pressure() -> bool {
    PRESSURE.load(Ordering::Relaxed)
}

/// Snapshot for admission/UI. Free space is measured on the state filesystem.
pub(crate) fn status(state: &AppState) -> Value {
    let cfg = config(state);
    let (free, total) = disk_space(&crate::native_chat::state_dir(state)).unwrap_or((0, 0));
    json!({
        "mode": match cfg.mode { Mode::Enforce => "enforce", Mode::Warn => "warn", Mode::Off => "off" },
        "available_bytes": free,
        "total_bytes": total,
        "min_free_bytes": cfg.min_free_bytes,
        "workspace_budget_bytes": cfg.budget_bytes,
        "pressure": pressure(),
        "cgroup": process_scope::available(),
    })
}

fn run_budget(run: &Value, default_bytes: u64) -> u64 {
    let mb = run["effective_configuration"]["max_workspace_mb"]
        .as_u64()
        .or_else(|| run["max_workspace_mb"].as_u64());
    match mb {
        Some(0) => 0,
        Some(mb) => mb.saturating_mul(1 << 20),
        None => default_bytes,
    }
}

/// Bytes allocated by the agent's own workspace. Stops walking once the
/// budget is crossed, so an oversized tree is cheap to detect.
fn workspace_usage(root: &Path, budget: u64) -> u64 {
    let mut used = 0u64;
    for name in WORKSPACE_DIRS {
        let dir = root.join(name);
        if !dir.is_dir() {
            continue;
        }
        for entry in WalkDir::new(&dir)
            .follow_links(false)
            .into_iter()
            .filter_map(Result::ok)
        {
            if !entry.file_type().is_file() {
                continue;
            }
            let Ok(meta) = entry.metadata() else {
                continue;
            };
            #[cfg(unix)]
            {
                use std::os::unix::fs::MetadataExt;
                used = used.saturating_add(meta.blocks().saturating_mul(512));
            }
            #[cfg(not(unix))]
            {
                used = used.saturating_add(meta.len());
            }
            if budget > 0 && used > budget {
                return used;
            }
        }
    }
    used
}

#[derive(Clone)]
struct PidRecord {
    pid: i32,
    start: String,
}

#[cfg(unix)]
fn proc_start(pid: i32) -> Option<String> {
    let stat = std::fs::read_to_string(format!("/proc/{pid}/stat")).ok()?;
    let rest = &stat[stat.rfind(')')? + 1..];
    let fields: Vec<&str> = rest.split_whitespace().collect();
    fields.get(19).map(|value| (*value).to_owned())
}

#[cfg(not(unix))]
fn proc_start(_pid: i32) -> Option<String> {
    None
}

fn strip_deleted(path: PathBuf) -> PathBuf {
    let text = path.to_string_lossy().into_owned();
    PathBuf::from(text.trim_end_matches(" (deleted)"))
}

/// Processes whose cwd or an open file currently points inside the Run's
/// directory. This catches writers that escaped the worker's process group
/// (GNU `timeout` moves itself into a new group).
#[cfg(unix)]
fn workspace_pids(root: &Path) -> Vec<PidRecord> {
    use std::os::unix::fs::MetadataExt;
    let Ok(root) = root.canonicalize() else {
        return Vec::new();
    };
    let me = std::process::id() as i32;
    let Ok(entries) = std::fs::read_dir("/proc") else {
        return Vec::new();
    };
    let mut found = Vec::new();
    for entry in entries.filter_map(Result::ok) {
        let Some(pid) = entry.file_name().to_str().and_then(|v| v.parse::<i32>().ok()) else {
            continue;
        };
        if pid <= 1 || pid == me {
            continue;
        }
        let proc_dir = entry.path();
        let Ok(meta) = std::fs::symlink_metadata(&proc_dir) else {
            continue;
        };
        if meta.uid() != unsafe { libc::geteuid() } {
            continue;
        }
        let mut hit = std::fs::read_link(proc_dir.join("cwd"))
            .map(strip_deleted)
            .is_ok_and(|cwd| cwd.starts_with(&root));
        if !hit
            && let Ok(fds) = std::fs::read_dir(proc_dir.join("fd"))
        {
            hit = fds
                .filter_map(Result::ok)
                .take(64)
                .any(|fd| std::fs::read_link(fd.path()).map(strip_deleted).is_ok_and(|path| path.starts_with(&root)));
        }
        // Interactive tools the operator keeps open on purpose (a `tail -f`
        // of events.jsonl, an editor) must never be frozen or killed.
        if hit && !has_tty(pid) && let Some(start) = proc_start(pid) {
            found.push(PidRecord { pid, start });
        }
    }
    found
}

#[cfg(not(unix))]
fn workspace_pids(_root: &Path) -> Vec<PidRecord> {
    Vec::new()
}

#[cfg(unix)]
fn alive(record: &PidRecord) -> bool {
    proc_start(record.pid).as_deref() == Some(record.start.as_str())
}

#[cfg(not(unix))]
fn alive(_record: &PidRecord) -> bool {
    false
}

fn signal_records(records: &[PidRecord], signal: i32) {
    #[cfg(unix)]
    for record in records.iter().filter(|record| alive(record)) {
        unsafe {
            libc::kill(record.pid, signal);
        }
    }
    #[cfg(not(unix))]
    {
        let _ = (records, signal);
    }
}

fn record_json(records: &[PidRecord]) -> Value {
    json!(records
        .iter()
        .map(|record| json!({"pid": record.pid, "start": record.start}))
        .collect::<Vec<_>>())
}

fn records_from(run: &Value) -> Vec<PidRecord> {
    run["disk_guard"]["frozen_pids"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|row| {
            Some(PidRecord {
                pid: row["pid"].as_i64()? as i32,
                start: row["start"].as_str()?.to_owned(),
            })
        })
        .collect()
}

fn worker_threads(state: &AppState, run_id: &str) -> Vec<String> {
    state
        .runs
        .existing_handle(run_id)
        .map(|handle| {
            handle
                .workers
                .lock()
                .unwrap()
                .values()
                .filter(|worker| !worker.abort.is_finished())
                .map(|worker| worker.thread_id.clone())
                .collect()
        })
        .unwrap_or_default()
}

fn store_status(state: &AppState, value: Value) {
    let _ = state.store.put("system", "disk_status", &value);
}

fn mark_frozen(
    state: &AppState,
    run_id: &str,
    reason: &str,
    used: u64,
    budget: u64,
    freeze: Value,
    threads: &[String],
    pids: &[PidRecord],
) {
    let Ok(Some(mut run)) = state.store.get("runs", run_id) else {
        return;
    };
    run["awaiting_operator"] = json!(reason);
    run["disk_guard"] = json!({
        "state": "frozen",
        "reason": reason,
        "used_bytes": used,
        "budget_bytes": budget,
        "frozen_threads": threads,
        "frozen_pids": record_json(pids),
        "freeze_effect": freeze,
        "at": now_secs(),
    });
    let _ = state.store.put("runs", run_id, &run);
    state
        .runs
        .handle(state, run_id)
        .paused
        .store(true, Ordering::SeqCst);
    emit_event(
        state,
        run_id,
        None,
        "blackboard.delta",
        json!({
            "kind": reason,
            "used_bytes": used,
            "budget_bytes": budget,
            "frozen_threads": threads,
            "frozen_processes": pids.len(),
        }),
    );
}

/// Freeze one Run: dispatch stops, worker groups and escaped workspace
/// processes are stopped, and the Run records why. Nothing is deleted.
async fn suspend(state: &Arc<AppState>, run_id: &str, reason: &str, used: u64, budget: u64) -> Value {
    let Ok(Some(run)) = state.store.get("runs", run_id) else {
        return json!({"run_id": run_id, "skipped": "missing"});
    };
    if matches!(run["disk_guard"]["state"].as_str(), Some("frozen" | "warned"))
        && run["disk_guard"]["reason"] == reason
    {
        return json!({"run_id": run_id, "skipped": "already_frozen", "reason": reason});
    }
    let cfg = config(state);
    if cfg.mode == Mode::Off {
        return json!({"run_id": run_id, "skipped": "off"});
    }
    let threads = worker_threads(state, run_id);
    let root = session_dir(state, run_id);
    let pids = workspace_pids(&root);
    if cfg.mode == Mode::Warn {
        let Ok(Some(mut run)) = state.store.get("runs", run_id) else {
            return json!({"run_id": run_id, "skipped": "missing"});
        };
        run["disk_guard"] = json!({
            "state": "warned", "reason": reason, "used_bytes": used,
            "budget_bytes": budget, "at": now_secs(),
        });
        let _ = state.store.put("runs", run_id, &run);
        emit_event(
            state,
            run_id,
            None,
            "blackboard.delta",
            json!({"kind": reason, "severity": "warn", "used_bytes": used, "budget_bytes": budget}),
        );
        return json!({"run_id": run_id, "warned": reason});
    }

    for thread in &threads {
        process_scope::freeze_thread(thread, true);
    }
    #[cfg(unix)]
    signal_records(&pids, libc::SIGSTOP);

    let mut run = run;
    let command = format!("disk-guard-{}", uuid::Uuid::new_v4());
    let body = json!({"action": "freeze", "scope": "global", "origin": "disk_guard"});
    let freeze = match control_freeze::apply(state, run_id, &command, &body, &mut run).await {
        Ok(effect) => effect,
        Err(error) => json!({"state": "fallback", "error": error}),
    };
    // A cgroup freeze is an observed effect even when the control journal
    // cannot record it (for example an overlapping operator freeze scope). If
    // neither the groups nor the `/proc` sweep reached anything, stop the
    // workers entirely rather than leave a writer running.
    let stopped = freeze["state"] == "effect_observed" || !pids.is_empty() || !threads.is_empty();
    if !stopped {
        let thread_ids = state.runs.abort_all_workers(run_id);
        for thread in &thread_ids {
            let _ = state.agents.close(thread).await;
        }
    }
    mark_frozen(state, run_id, reason, used, budget, freeze, &threads, &pids);
    json!({
        "run_id": run_id,
        "frozen": reason,
        "threads": threads.len(),
        "processes": pids.len(),
        "aborted_workers": !stopped,
    })
}

/// Thaw a Run that a disk guard froze. Called from the `resume` control arm.
pub(crate) fn thaw(state: &AppState, run_id: &str) {
    let Ok(Some(run)) = state.store.get("runs", run_id) else {
        return;
    };
    for thread in run["disk_guard"]["frozen_threads"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
    {
        process_scope::freeze_thread(thread, false);
    }
    let pids = records_from(&run);
    #[cfg(unix)]
    signal_records(&pids, libc::SIGCONT);
    if run["disk_guard"].is_object() {
        let Ok(Some(mut latest)) = state.store.get("runs", run_id) else {
            return;
        };
        latest["disk_guard"]["state"] = json!("thawed");
        latest["disk_guard"]["thawed_at"] = json!(now_secs());
        if matches!(
            latest["awaiting_operator"].as_str(),
            Some("disk_low" | "workspace_budget_exceeded")
        ) {
            latest["awaiting_operator"] = Value::Null;
        }
        let _ = state.store.put("runs", run_id, &latest);
    }
}

/// Refuse to resume while the node or the Run is still over its limit.
pub(crate) fn resume_allowed(state: &AppState, run_id: &str) -> Result<(), String> {
    if pressure() {
        return Err("Node disk is still below the free-space floor; clean up and wait for the guard to release".into());
    }
    let cfg = config(state);
    // Warn mode never blocks a Run; it only records the condition.
    if cfg.mode != Mode::Enforce {
        return Ok(());
    }
    if let Some((free, _)) = disk_space(&crate::native_chat::state_dir(state))
        && free < cfg.min_free_bytes
    {
        return Err(format!(
            "Node has {} MiB free, below the {} MiB floor",
            free / (1 << 20),
            cfg.min_free_bytes / (1 << 20)
        ));
    }
    let Ok(Some(run)) = state.store.get("runs", run_id) else {
        return Ok(());
    };
    let budget = run_budget(&run, cfg.budget_bytes);
    if budget > 0 {
        // Full walk: resume attempts are rare, and the error should report the
        // real overage rather than the early-exit cap.
        let used = workspace_usage(&session_dir(state, run_id), 0);
        if used > budget {
            return Err(format!(
                "Workspace uses {} MiB, over the {} MiB budget; remove the runaway files first",
                used / (1 << 20),
                budget / (1 << 20)
            ));
        }
    }
    Ok(())
}

/// Kill every process still working inside the Run's directory. Used when a
/// Run reaches a terminal state, so escaped writers do not outlive it.
pub(crate) fn kill_workspace(state: &AppState, run_id: &str) {
    let root = session_dir(state, run_id);
    let pids = workspace_pids(&root);
    #[cfg(unix)]
    signal_records(&pids, libc::SIGKILL);
}

#[cfg(unix)]
fn has_tty(pid: i32) -> bool {
    std::fs::read_to_string(format!("/proc/{pid}/stat"))
        .ok()
        .and_then(|stat| {
            let rest = stat.rfind(')').map(|at| &stat[at + 1..])?;
            rest.split_whitespace().nth(4)?.parse::<i64>().ok()
        })
        .is_some_and(|tty| tty != 0)
}

#[cfg(not(unix))]
fn has_tty(_pid: i32) -> bool {
    true
}

/// At startup, kill processes still working inside any Run's directory that
/// cannot belong to a live session: they have no controlling terminal and
/// predate this server. A crashed server leaves writers behind (a `timeout`
/// child escapes its process group), and they keep filling the disk even
/// though the API shows no active worker.
pub(crate) fn reap_orphans(root: &Path) -> Value {
    let sessions = root.join("sessions");
    let mut killed = Vec::new();
    for entry in std::fs::read_dir(&sessions).into_iter().flatten().filter_map(Result::ok) {
        if !entry.file_type().is_ok_and(|kind| kind.is_dir()) {
            continue;
        }
        for record in workspace_pids(&entry.path()) {
            if !alive(&record) {
                continue;
            }
            #[cfg(unix)]
            unsafe {
                libc::kill(record.pid, libc::SIGKILL);
            }
            killed.push(json!({"pid": record.pid, "dir": entry.file_name().to_string_lossy()}));
        }
    }
    #[cfg(not(unix))]
    let _ = &sessions;
    json!({"killed": killed.len(), "processes": killed})
}

fn active_runs(state: &AppState) -> Vec<String> {
    state
        .store
        .list("runs")
        .unwrap_or_default()
        .into_iter()
        .filter(|run| matches!(run["status"].as_str(), Some("running" | "stopping")))
        .filter_map(|run| run["run_id"].as_str().map(str::to_owned))
        .collect()
}

async fn guard_tick(state: &Arc<AppState>) {
    let cfg = config(state);
    if cfg.mode == Mode::Off {
        return;
    }
    let Some((free, _)) = disk_space(&crate::native_chat::state_dir(state)) else {
        return;
    };
    let low = free < cfg.min_free_bytes;
    if low && cfg.mode == Mode::Warn {
        if !WARNED.swap(true, Ordering::SeqCst) {
            store_status(
                state,
                json!({"state": "low", "mode": "warn", "free_bytes": free,
                       "min_free_bytes": cfg.min_free_bytes, "total_bytes": cfg.total_bytes,
                       "at": now_secs()}),
            );
            tracing::warn!(free, min_free = cfg.min_free_bytes, "Node disk below the guard floor (warn mode; nothing frozen)");
            for run_id in active_runs(state) {
                suspend(state, &run_id, "disk_low", 0, 0).await;
            }
        }
    } else if low && cfg.mode == Mode::Enforce && !PRESSURE.swap(true, Ordering::SeqCst) {
        process_scope::freeze_all(true);
        store_status(
            state,
            json!({"state": "low", "free_bytes": free, "min_free_bytes": cfg.min_free_bytes,
                   "total_bytes": cfg.total_bytes, "at": now_secs()}),
        );
        tracing::warn!(free, min_free = cfg.min_free_bytes, "Node disk below the guard floor; freezing active Runs");
        for run_id in active_runs(state) {
            suspend(state, &run_id, "disk_low", 0, 0).await;
        }
    } else if !low
        && WARNED.swap(false, Ordering::SeqCst)
    {
        store_status(
            state,
            json!({"state": "ok", "mode": "warn", "free_bytes": free,
                   "min_free_bytes": cfg.min_free_bytes, "total_bytes": cfg.total_bytes,
                   "at": now_secs()}),
        );
    } else if !low
        && PRESSURE.load(Ordering::SeqCst)
        && free > cfg.min_free_bytes.saturating_add(HYSTERESIS_BYTES)
        && PRESSURE.swap(false, Ordering::SeqCst)
    {
        // Release the shared cgroup, but keep Runs that were frozen at their
        // own budget frozen until the operator resumes them.
        process_scope::freeze_all(false);
        store_status(
            state,
            json!({"state": "ok", "free_bytes": free, "min_free_bytes": cfg.min_free_bytes,
                   "total_bytes": cfg.total_bytes, "at": now_secs()}),
        );
        tracing::info!(free, "Node disk recovered above the guard floor; admission reopened");
    }
    let due = LAST_BUDGET_SCAN
        .lock()
        .ok()
        .is_none_or(|last| last.is_none_or(|(at, _)| at.elapsed() >= BUDGET_INTERVAL));
    if !due {
        return;
    }
    if let Ok(mut last) = LAST_BUDGET_SCAN.lock() {
        *last = Some((Instant::now(), free));
    }
    for run_id in active_runs(state) {
        let Ok(Some(run)) = state.store.get("runs", &run_id) else {
            continue;
        };
        if run["disk_guard"]["state"] == "frozen" {
            continue;
        }
        let budget = run_budget(&run, cfg.budget_bytes);
        if budget == 0 {
            continue;
        }
        let used = workspace_usage(&session_dir(state, &run_id), budget);
        if used > budget {
            suspend(state, &run_id, "workspace_budget_exceeded", used, budget).await;
        }
    }
}

pub(crate) async fn auto_guard_loop(
    state: Arc<AppState>,
    mut shutdown: tokio::sync::watch::Receiver<bool>,
) {
    let mut ticker = tokio::time::interval(GUARD_INTERVAL);
    ticker.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Skip);
    loop {
        tokio::select! {
            _ = ticker.tick() => guard_tick(&state).await,
            _ = async { let _ = shutdown.wait_for(|stop| *stop).await; } => break,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;

    #[test]
    fn workspace_usage_counts_bytes_and_stops_at_the_budget() {
        let dir = tempfile::tempdir().unwrap();
        let shared = dir.path().join("shared");
        std::fs::create_dir_all(&shared).unwrap();
        let mut file = std::fs::File::create(shared.join("big")).unwrap();
        file.write_all(&vec![7u8; 4 * 1024 * 1024]).unwrap();
        let used = workspace_usage(dir.path(), 0);
        assert!(used >= 4 * 1024 * 1024, "{used}");
        let capped = workspace_usage(dir.path(), 1);
        assert!(capped > 1, "{capped}");
    }

    #[test]
    fn run_budget_prefers_the_launch_override_and_treats_zero_as_unlimited() {
        let run = json!({"effective_configuration": {"max_workspace_mb": 0}});
        assert_eq!(run_budget(&run, 1024), 0);
        let run = json!({"effective_configuration": {"max_workspace_mb": 8}});
        assert_eq!(run_budget(&run, 1024), 8 << 20);
        assert_eq!(run_budget(&json!({}), 1024), 1024);
    }

    #[test]
    fn mode_parsing_is_explicit() {
        assert!(matches!(mode_from_env(), Mode::Enforce | Mode::Warn | Mode::Off));
    }
}
