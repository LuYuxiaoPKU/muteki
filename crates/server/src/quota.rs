//! Subscription limit reads that never start a model turn.
//!
//! The kernel engine `pi` publishes no subscription-quota endpoint, so this
//! build lists its accounts but answers `provider_not_supported` for every one
//! of them. The surface stays because it is part of the usage contract: a
//! caller gets a typed row naming its account instead of a 404, and Cost and
//! Tokens totals keep coming from `usage_history`, which counts what pi did.
//!
//! Successful snapshots are cached. A failed refresh keeps the previous windows
//! only while that credential's revision is unchanged.

use crate::{
    AppState,
    agent_runtime::host_login,
    native_chat,
};
use axum::{
    Json, Router,
    extract::{Path, Query, State},
    http::StatusCode,
    routing::{get, post},
};
use futures_util::{StreamExt, stream};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    collections::HashMap,
    path::{Path as FsPath, PathBuf},
    sync::Arc,
    time::Instant,
};

/// Engines whose subscription limits this build can read. `pi` publishes no
/// usage endpoint, so the list is empty and every account answers
/// `provider_not_supported`.
pub const SUPPORTED: [&str; 0] = [];

/// Engines this build knows about and cannot read limits for.
const UNSUPPORTED: [&str; 1] = ["pi"];

const CACHE_SECONDS: f64 = 60.0;

/// A typed, client-safe failure; never carries token values or HTTP bodies.
#[derive(Debug, Clone)]
pub(crate) struct Fail {
    pub status: &'static str,
    pub code: &'static str,
    pub message: String,
    /// The account a failed request authenticated as, when known, so a stale
    /// snapshot is only retained for the same login.
    identity: Option<String>,
}

fn unsupported(code: &'static str, message: impl Into<String>) -> Fail {
    Fail { status: "unsupported", code, message: message.into(), identity: None }
}

fn sha(text: &str) -> String {
    let mut hasher = Sha256::new();
    hasher.update(text.as_bytes());
    format!("{:x}", hasher.finalize())
}

/// The windows a probe returned, plus the provider account they belong to.
type Probe = (Vec<Value>, Option<String>);

#[derive(Clone)]
struct Account {
    id: String,
    engine: String,
    label: String,
    revision: String,
}

/// Whether a stored account has login material, and whether that material is
/// only an API key (which carries no subscription windows).
pub(crate) fn stored_material(state_dir: &FsPath, id: &str, row: &Value) -> (bool, bool) {
    let base = crate::account_material::base(state_dir, id, row)
        .unwrap_or_else(|_| state_dir.join("imported-credentials/accounts").join(id));
    let text = |key: &str| row[key].as_str().is_some_and(|s| !s.trim().is_empty());
    let login = ["codex-home", "grok-home", "kimi-home"].iter().any(|d| base.join(d).is_dir())
        || base.join("CLAUDE_CODE_OAUTH_TOKEN").is_file()
        || text("codex_auth_json")
        || text("imported_home");
    let key = text("secret") || base.join("API_KEY").is_file() || base.join("CURSOR_API_KEY").is_file();
    (login || key, key && !login)
}

fn stat_entry(path: &FsPath) -> std::io::Result<Value> {
    match std::fs::metadata(path) {
        Ok(meta) => {
            let modified = meta
                .modified()
                .ok()
                .and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok())
                .map(|d| d.as_nanos() as u64);
            Ok(json!([path.to_string_lossy(), modified, meta.len()]))
        }
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(json!([path.to_string_lossy(), null, null])),
        Err(e) => Err(e),
    }
}

/// Invalidates a stale host row when the host switches its own login material.
fn system_revision(engine: &str) -> std::io::Result<String> {
    if !host_login::discovery_enabled() {
        return Ok("host_discovery_disabled".into());
    }
    let files: Vec<PathBuf> = host_login::login_root(engine)
        .map(|root| ["auth.json", "models.json", "settings.json"].iter().map(|name| root.join(name)).collect())
        .unwrap_or_default();
    let stats = files.iter().map(|path| stat_entry(path)).collect::<std::io::Result<Vec<_>>>()?;
    Ok(sha(&json!([engine, stats]).to_string()))
}

fn accounts(s: &AppState) -> Vec<Account> {
    let state_dir = native_chat::state_dir(s);
    let mut rows = Vec::new();
    for row in s.store.list("credential_accounts").unwrap_or_default() {
        let engine = ["worker_engine", "engine"]
            .iter()
            .filter_map(|key| row[*key].as_str())
            .chain(row["details"]["target_engine"].as_str())
            .map(|e| e.trim().to_ascii_lowercase())
            .find(|e| SUPPORTED.contains(&e.as_str()) || UNSUPPORTED.contains(&e.as_str()));
        let Some(engine) = engine else { continue };
        let Some(id) = row["account_id"].as_str().or_else(|| row["id"].as_str()).map(str::to_owned) else {
            continue;
        };
        let base = state_dir.join("imported-credentials/accounts").join(&id);
        let material = stat_entry(&base).unwrap_or(Value::Null);
        rows.push(Account {
            id: format!("account:{id}"),
            engine,
            label: id,
            revision: sha(&json!([row, material]).to_string()),
        });
    }
    for engine in SUPPORTED.iter().chain(UNSUPPORTED.iter()) {
        let revision =
            system_revision(engine).unwrap_or_else(|e| format!("unreadable:{:?}", e.kind()));
        rows.push(Account {
            id: format!("system:{engine}"),
            engine: (*engine).into(),
            label: format!("{engine} · 本机登录"),
            revision,
        });
    }
    rows
}

fn now() -> f64 {
    chrono::Utc::now().timestamp_millis() as f64 / 1000.0
}

async fn probe(_s: &AppState, _account: &Account) -> Result<Probe, Fail> {
    // The kernel engine is the only engine this build has, and it publishes no
    // subscription-quota endpoint. Cost and token totals come from
    // `usage_history`, not from here.
    Err(unsupported("provider_not_supported", "暂未支持额度查询；Cost 和 Tokens 仍统计此引擎。"))
}

#[derive(Clone)]
struct Snapshot {
    at: Instant,
    row: Value,
    fingerprint: Option<String>,
    revision: String,
}

#[derive(Default)]
struct Inner {
    cached: Option<Value>,
    cached_at: Option<Instant>,
    completed_at: Option<Instant>,
    signature: Vec<(String, String)>,
    results: HashMap<String, Snapshot>,
    last_ok: HashMap<String, Snapshot>,
}

#[derive(Default)]
pub struct Limits {
    inner: tokio::sync::Mutex<Inner>,
}

#[derive(Debug)]
pub struct UnknownCredential;

fn fresh(at: Instant, requested: Instant, refresh: bool) -> bool {
    at >= requested || (!refresh && at.elapsed().as_secs_f64() < CACHE_SECONDS)
}

impl Limits {
    async fn read_one(&self, s: &AppState, account: &Account, inner_last: Option<Snapshot>) -> Snapshot {
        let mut row = json!({
            "id": account.id, "engine": account.engine, "label": account.label,
            "status": "ok", "windows": [], "updated_at": null, "error": null,
            "error_code": null, "stale": false, "checked_at": now(),
        });
        let mut fp = None;
        match probe(s, account).await {
            Ok((windows, fingerprint)) => {
                row["windows"] = json!(windows);
                row["updated_at"] = json!(now());
                fp = fingerprint;
            }
            Err(failure) => {
                row["status"] = json!(failure.status);
                row["error_code"] = json!(failure.code);
                row["error"] = json!(failure.message);
                if let Some(previous) = inner_last
                    && failure.status == "error"
                    && previous.revision == account.revision
                    && failure.identity.as_ref().is_none_or(|id| Some(id) == previous.fingerprint.as_ref())
                {
                    row["windows"] = previous.row["windows"].clone();
                    row["updated_at"] = previous.row["updated_at"].clone();
                    row["stale"] = json!(true);
                    fp = previous.fingerprint.clone();
                }
            }
        }
        Snapshot { at: Instant::now(), row, fingerprint: fp, revision: account.revision.clone() }
    }

    /// Read every credential's windows, or one credential's with `credential_id`.
    pub async fn read(&self, s: &AppState, refresh: bool, credential_id: Option<&str>) -> Result<Value, UnknownCredential> {
        let requested = Instant::now();
        let mut inner = self.inner.lock().await;
        let accounts = accounts(s);
        let signature: Vec<(String, String)> = accounts.iter().map(|a| (a.id.clone(), a.revision.clone())).collect();
        if signature != inner.signature {
            inner.cached = None;
            inner.signature = signature;
        }
        if let Some(id) = credential_id
            && !accounts.iter().any(|a| a.id == id)
        {
            return Err(UnknownCredential);
        }
        if let (Some(cached), Some(cached_at)) = (&inner.cached, inner.cached_at)
            && (inner.completed_at.is_some_and(|done| done >= requested)
                || (!refresh && cached_at.elapsed().as_secs_f64() < CACHE_SECONDS))
        {
            let mut result = cached.clone();
            if let Some(id) = credential_id {
                let rows: Vec<Value> = result["accounts"]
                    .as_array()
                    .into_iter()
                    .flatten()
                    .filter(|row| row["credential_ids"].as_array().is_some_and(|ids| ids.iter().any(|v| v == id)))
                    .cloned()
                    .collect();
                result["accounts"] = json!(rows);
            }
            return Ok(result);
        }
        let selected: Vec<Account> = accounts
            .into_iter()
            .filter(|a| credential_id.is_none_or(|id| a.id == id))
            .collect();
        let mut pending = Vec::new();
        let mut snapshots: Vec<Option<Snapshot>> = vec![None; selected.len()];
        for (index, account) in selected.iter().enumerate() {
            match inner.results.get(&account.id) {
                Some(cached) if cached.revision == account.revision && fresh(cached.at, requested, refresh) => {
                    snapshots[index] = Some(cached.clone());
                }
                _ => pending.push((index, inner.last_ok.get(&account.id).cloned())),
            }
        }
        let probed: Vec<(usize, Snapshot)> = stream::iter(pending)
            .map(|(index, last)| {
                let account = &selected[index];
                async move { (index, self.read_one(s, account, last).await) }
            })
            .buffer_unordered(5)
            .collect()
            .await;
        for (index, snapshot) in probed {
            let id = selected[index].id.clone();
            if snapshot.row["status"] == "ok" {
                inner.last_ok.insert(id.clone(), snapshot.clone());
            }
            inner.results.insert(id, snapshot.clone());
            snapshots[index] = Some(snapshot);
        }
        let result = json!({
            "as_of": now(),
            "accounts": merge(snapshots.into_iter().flatten().collect()),
            "supported_engines": SUPPORTED,
            "cache_seconds": CACHE_SECONDS,
        });
        if credential_id.is_none() {
            inner.cached_at = selected.iter().filter_map(|a| inner.results.get(&a.id).map(|r| r.at)).min();
            inner.cached = Some(result.clone());
            inner.completed_at = Some(Instant::now());
        } else {
            inner.cached = None;
        }
        Ok(result)
    }
}

/// Pool credentials that authenticate as the same provider account.
fn merge(snapshots: Vec<Snapshot>) -> Vec<Value> {
    let mut order: Vec<String> = Vec::new();
    let mut groups: HashMap<String, Value> = HashMap::new();
    for snapshot in snapshots {
        let mut row = snapshot.row;
        let id = row["id"].as_str().unwrap_or("").to_owned();
        let group = match &snapshot.fingerprint {
            Some(fp) => format!("{}:{fp}", row["engine"].as_str().unwrap_or("")),
            None => id.clone(),
        };
        match groups.get_mut(&group) {
            None => {
                row["credential_ids"] = json!([id]);
                order.push(group.clone());
                groups.insert(group, row);
            }
            Some(previous) => {
                let mut ids = previous["credential_ids"].as_array().cloned().unwrap_or_default();
                ids.push(json!(id));
                let newer = row["updated_at"].as_f64().unwrap_or(0.0) > previous["updated_at"].as_f64().unwrap_or(0.0);
                if row["status"] == "ok" && (previous["status"] != "ok" || newer) {
                    row["id"] = previous["id"].clone();
                    row["label"] = previous["label"].clone();
                    *previous = row;
                }
                previous["credential_ids"] = json!(ids);
            }
        }
    }
    order.into_iter().filter_map(|group| groups.remove(&group)).collect()
}

fn legacy_entry(account: &Value, credential_id: &str) -> Value {
    let windows = account["windows"].as_array().cloned().unwrap_or_default();
    let tightest = windows
        .iter()
        .max_by(|a, b| {
            let a = a["used_percent"].as_f64().unwrap_or(0.0);
            let b = b["used_percent"].as_f64().unwrap_or(0.0);
            a.partial_cmp(&b).unwrap_or(std::cmp::Ordering::Equal)
        });
    let status = account["status"].as_str().unwrap_or("");
    json!({
        "credential_id": credential_id,
        "account_id": credential_id.strip_prefix("account:").unwrap_or(""),
        "engine": account["engine"], "label": account["label"],
        "quota_type": if account["error_code"] == "api_key" { "api_key" } else { "subscription" },
        "status": if status == "ok" && tightest.is_some() { "ok" } else if status == "unsupported" { "not_supported" } else { "unknown" },
        "remaining": tightest.and_then(|w| w["used_percent"].as_f64()).map(|used| 100.0 - used),
        "total": tightest.map(|_| 100),
        "window_seconds": tightest.map_or(Value::Null, |w| w["window_seconds"].clone()),
        "reset_at": tightest.map_or(Value::Null, |w| w["reset_at"].clone()),
        "updated_at": account["updated_at"], "unknown_reason": account["error"],
        "windows": windows, "stale": account["stale"].as_bool().unwrap_or(false),
    })
}

fn credential_ids(account: &Value) -> Vec<String> {
    let ids: Vec<String> = account["credential_ids"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|v| v.as_str().map(str::to_owned))
        .collect();
    if ids.is_empty() { vec![account["id"].as_str().unwrap_or("").to_owned()] } else { ids }
}

fn canonical_id(value: &str) -> Option<String> {
    let text = value.trim();
    let text = text.strip_prefix("secret://credential-accounts/").unwrap_or(text);
    if let Some(engine) = text.strip_prefix("system:") {
        let engine = engine.trim().to_ascii_lowercase();
        return (SUPPORTED.contains(&engine.as_str()) || UNSUPPORTED.contains(&engine.as_str()))
            .then(|| format!("system:{engine}"));
    }
    let id = text.strip_prefix("account:").unwrap_or(text).trim();
    let valid = id.chars().next().is_some_and(|c| c.is_ascii_alphanumeric())
        && id.len() <= 64
        && id.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '_' | '.' | '-'));
    valid.then(|| format!("account:{id}"))
}

type ApiResult = Result<Json<Value>, (StatusCode, Json<Value>)>;

fn not_found() -> (StatusCode, Json<Value>) {
    (StatusCode::NOT_FOUND, Json(json!({"detail":"额度账户不存在"})))
}

pub(crate) async fn limits(State(s): State<Arc<AppState>>, Query(query): Query<HashMap<String, String>>) -> ApiResult {
    let refresh = query.get("refresh").is_some_and(|v| v == "true" || v == "1");
    s.limits.read(&s, refresh, None).await.map(Json).map_err(|_| not_found())
}

pub(crate) async fn quota(State(s): State<Arc<AppState>>) -> ApiResult {
    let result = s.limits.read(&s, false, None).await.map_err(|_| not_found())?;
    let rows: Vec<Value> = result["accounts"]
        .as_array()
        .into_iter()
        .flatten()
        .flat_map(|account| credential_ids(account).into_iter().map(move |id| legacy_entry(account, &id)))
        .collect();
    Ok(Json(json!({"as_of": result["as_of"], "quota": rows})))
}

pub(crate) async fn refresh_quota(State(s): State<Arc<AppState>>, Path(id): Path<String>) -> ApiResult {
    let id = canonical_id(&id)
        .ok_or_else(|| (StatusCode::BAD_REQUEST, Json(json!({"detail":"凭据标识无效"}))))?;
    let result = s.limits.read(&s, true, Some(&id)).await.map_err(|_| not_found())?;
    let account = result["accounts"]
        .as_array()
        .into_iter()
        .flatten()
        .find(|account| credential_ids(account).iter().any(|c| *c == id))
        .ok_or_else(not_found)?;
    Ok(Json(json!({"ok": account["status"] == "ok", "credential_id": id, "entry": legacy_entry(account, &id)})))
}

pub fn router() -> Router<Arc<AppState>> {
    Router::new()
        .route("/api/usage/limits", get(limits))
        .route("/api/usage/quota", get(quota))
        .route("/api/usage/quota/{id}/refresh", post(refresh_quota))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn snapshot(id: &str, engine: &str, status: &str, updated: f64, fp: Option<&str>) -> Snapshot {
        Snapshot {
            at: Instant::now(),
            row: json!({"id": id, "engine": engine, "label": id, "status": status, "updated_at": updated, "windows": []}),
            fingerprint: fp.map(str::to_owned),
            revision: String::new(),
        }
    }

    #[test]
    fn credentials_for_one_provider_account_are_pooled() {
        let rows = merge(vec![
            snapshot("account:a", "pi", "error", 0.0, Some("f1")),
            snapshot("system:pi", "pi", "ok", 5.0, Some("f1")),
            snapshot("system:other", "other", "ok", 1.0, None),
        ]);
        assert_eq!(rows.len(), 2);
        assert_eq!(rows[0]["id"], "account:a");
        assert_eq!(rows[0]["status"], "ok");
        assert_eq!(rows[0]["credential_ids"], json!(["account:a", "system:pi"]));
        let entry = legacy_entry(&json!({"engine": "pi", "label": "x", "status": "ok",
            "windows": [{"used_percent": 20.0, "window_seconds": 1, "reset_at": 9}, {"used_percent": 70.0, "window_seconds": 2, "reset_at": 8}]}), "account:a");
        assert_eq!(entry["remaining"], 30.0);
        assert_eq!(entry["account_id"], "a");
        assert_eq!(entry["reset_at"], 8);
        assert_eq!(canonical_id("system:Pi").as_deref(), Some("system:pi"));
        assert_eq!(canonical_id("system:codex"), None);
        assert_eq!(canonical_id("abc").as_deref(), Some("account:abc"));
        assert_eq!(canonical_id("../x"), None);
    }

    #[tokio::test]
    async fn every_account_reports_a_typed_not_supported_row() {
        let dir = tempfile::tempdir().unwrap();
        let store = crate::store::Store::open(&dir.path().join("muteki.db")).unwrap();
        store.put("credential_accounts", "k1", &json!({"account_id": "k1", "engine": "pi", "secret": "sk-test"})).unwrap();
        store.put("credential_accounts", "k2", &json!({"account_id": "k2", "engine": "codex", "secret": "sk-old"})).unwrap();
        let s = AppState::new(store);
        let result = s.limits.read(&s, false, None).await.unwrap();
        let rows = result["accounts"].as_array().unwrap();
        let by_id = |id: &str| rows.iter().find(|r| r["id"] == id).cloned();
        assert_eq!(by_id("account:k1").unwrap()["error_code"], "provider_not_supported");
        assert_eq!(by_id("account:k1").unwrap()["status"], "unsupported");
        assert_eq!(by_id("system:pi").unwrap()["error_code"], "provider_not_supported");
        // A stored account for an engine this build no longer has is not listed.
        assert!(by_id("account:k2").is_none());
        assert_eq!(result["supported_engines"], json!(SUPPORTED));
        assert!(s.limits.read(&s, false, Some("account:nope")).await.is_err());
    }
}
