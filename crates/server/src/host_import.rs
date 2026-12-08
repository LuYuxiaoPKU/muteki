//! Copy a host CLI login into a stored credential account.
//!
//! Only the files an engine needs to authenticate are copied (never caches,
//! sessions or binaries), so a session started with the account sees a
//! login that no longer depends on the operator's home directory. A staged
//! directory replaces the account material only after the account row saved.

use crate::{
    AppState,
    agent_runtime::{descriptors, host_login},
    native_chat,
};
use axum::{
    Json, Router,
    extract::{Path, State},
    http::StatusCode,
    routing::post,
};
use serde_json::{Value, json};
use std::{
    path::{Path as FsPath, PathBuf},
    sync::Arc,
};

type ApiResult = Result<Json<Value>, (StatusCode, Json<Value>)>;

#[derive(Debug)]
pub(crate) struct ImportError {
    status: StatusCode,
    detail: String,
}

fn bad(detail: impl Into<String>) -> ImportError {
    ImportError { status: StatusCode::BAD_REQUEST, detail: detail.into() }
}

pub(crate) fn reply(e: ImportError) -> (StatusCode, Json<Value>) {
    (e.status, Json(json!({"ok": false, "detail": e.detail})))
}

pub(crate) fn valid_account_id(id: &str) -> bool {
    id.chars().next().is_some_and(|c| c.is_ascii_alphanumeric())
        && id.len() <= 64
        && id.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '_' | '.' | '-'))
}

/// Engines whose descriptor declares a copyable host login besides Codex.
fn login_engines() -> Vec<&'static str> {
    descriptors::all()
        .iter()
        .filter(|d| matches!(d.login.host_login_import.as_str(), "claude_settings_env" | "kimi_home_copy" | "grok_home_copy"))
        .map(|d| d.engine())
        .collect()
}

/// Import `engine`'s host login into account `id`.
///
/// # pi-only build
///
/// This is the one choke point for host-login import: the dedicated
/// `import-host-codex` route, the generic `import-host-login` route and the
/// `credential_account.import_host` settings command all land here. Upstream
/// Muteki wrote one per-engine plan here (codex `auth.json`, Claude's settings
/// env, a Kimi/Grok home copy); this build has one engine and pi needs none of
/// them, so the answer is a typed refusal instead of engine-shaped code.
pub(crate) fn import(
    _s: &AppState,
    _state_dir: &FsPath,
    id: &str,
    engine: &str,
    _root: &FsPath,
) -> Result<Value, ImportError> {
    if !valid_account_id(id) {
        return Err(bad("凭据 ID 需为 1-64 位字母、数字、_、.、-，且以字母或数字开头"));
    }
    Err(unsupported(engine))
}

fn unsupported(engine: &str) -> ImportError {
    bad(format!(
        "本构建只运行 pi，且 pi 无需导入宿主登录（请求引擎：{engine}）"
    ))
}

/// The host directories a login would be imported from, if this build had such
/// an engine. Kept because the settings UI asks for the list.
pub(crate) fn host_root(engine: &str) -> Result<PathBuf, ImportError> {
    if !host_login::discovery_enabled() {
        return Err(ImportError {
            status: StatusCode::CONFLICT,
            detail: "此服务未启用本机登录发现，无法导入宿主登录；请粘贴凭据".into(),
        });
    }
    host_login::login_root(engine).ok_or_else(|| bad("无法确定宿主登录目录（HOME 未设置）"))
}

/// Legacy route kept so the frontend contract still resolves; it answers with
/// the same typed refusal as every other import path.
async fn import_codex(Path(id): Path<String>) -> ApiResult {
    Err(reply(import_refusal_only(&id, "codex")))
}

fn import_refusal_only(id: &str, engine: &str) -> ImportError {
    if !valid_account_id(id) {
        return bad("凭据 ID 需为 1-64 位字母、数字、_、.、-，且以字母或数字开头");
    }
    unsupported(engine)
}

async fn import_login(
    State(s): State<Arc<AppState>>,
    Path(id): Path<String>,
    Json(body): Json<Value>,
) -> ApiResult {
    let engine = body["engine"].as_str().unwrap_or("").trim().to_ascii_lowercase();
    let engines = login_engines();
    if !engines.contains(&engine.as_str()) {
        return Err(reply(bad(if engines.is_empty() {
            format!("本构建只运行 pi，且 pi 无需导入宿主登录（请求引擎：{engine}）")
        } else {
            format!("engine 必须是以下之一：{}", engines.join(", "))
        })));
    }
    let root = host_root(&engine).map_err(reply)?;
    let state_dir = native_chat::state_dir(&s);
    let account = import(&s, &state_dir, &id, &engine, &root).map_err(reply)?;
    Ok(Json(json!({"ok": true, "account": account})))
}

pub fn router() -> Router<Arc<AppState>> {
    Router::new()
        .route("/api/settings/credential-accounts/{id}/import-host-codex", post(import_codex))
        .route("/api/settings/credential-accounts/{id}/import-host-login", post(import_login))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn account_ids_are_validated_before_anything_else() {
        for ok in ["work", "a", "team.1", "x_y-z"] {
            assert!(valid_account_id(ok), "{ok} is a valid account id");
        }
        for bad_id in ["", "../a", "-a", "a b", "a/b", &"x".repeat(65)] {
            assert!(!valid_account_id(bad_id), "{bad_id:?} must be rejected");
        }
    }

    #[test]
    fn host_login_import_is_refused_for_every_engine() {
        // pi-only: `login_engines()` is empty because the one engine this build
        // runs has no host-login import. Every engine name must be refused with
        // the same typed error, so a route or command that still names a removed
        // engine cannot re-enter it.
        assert!(login_engines().is_empty(), "pi needs no host-login import");
        let dir = tempfile::tempdir().unwrap();
        let store = crate::store::Store::open(dir.path().join("muteki.db")).unwrap();
        store.put("system", "state_dir", &json!(dir.path().join("state"))).unwrap();
        let s = AppState::new(store);
        let state_dir = dir.path().join("state");
        let host = dir.path().join("host");
        for engine in [
            "codex", "claude", "cursor", "grok", "opencode", "kimi", "omp", "devin", "droid", "agy", "pi",
        ] {
            let error = import(&s, &state_dir, "acct", engine, &host)
                .expect_err("host-login import is unsupported");
            assert_eq!(error.status, StatusCode::BAD_REQUEST);
            assert!(
                error.detail.contains("只运行 pi"),
                "{} must report the pi-only refusal, got {:?}",
                engine,
                error.detail
            );
        }
    }

    #[test]
    fn an_invalid_account_id_is_reported_before_the_engine() {
        let dir = tempfile::tempdir().unwrap();
        let store = crate::store::Store::open(dir.path().join("muteki.db")).unwrap();
        let s = AppState::new(store);
        let error = import(&s, dir.path(), "../a", "codex", dir.path())
            .expect_err("an invalid id is rejected");
        assert!(error.detail.contains("凭据 ID"));
    }
}
