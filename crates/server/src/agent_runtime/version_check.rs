//! Read-only release checks for installed engine CLIs.
//!
//! Only release metadata is read, or the vendor's own `update --check`
//! command run. Nothing here installs, upgrades or rewrites configuration, and
//! a failed check never changes an engine's health.

use serde_json::{Value, json};
use std::{
    collections::HashMap,
    path::Path,
    sync::{Arc, Mutex, OnceLock},
    time::{Duration, Instant},
};

/// Release metadata changes slowly; one lookup per install per five minutes.
const TTL: Duration = Duration::from_secs(300);

/// The registry an engine's releases are published to. The kernel engine is the
/// only one this build installs from npm.
fn npm_package(engine: &str) -> Option<&'static str> {
    (engine == "pi").then_some("@earendil-works/pi-coding-agent")
}

fn version_pattern() -> &'static regex::Regex {
    static RE: OnceLock<regex::Regex> = OnceLock::new();
    RE.get_or_init(|| {
        regex::Regex::new(r"(?i)\d+(?:\.\d+){1,3}(?:(?:a|b|alpha|beta|rc|dev)\d+)?(?:-[0-9a-z][0-9a-z._-]*)?").unwrap()
    })
}

/// The comparable version inside raw `--version` output.
pub fn installed_version(raw: &str) -> String {
    version_pattern()
        .find(raw.trim())
        .map(|m| m.as_str().to_owned())
        .unwrap_or_default()
}

type Parsed = (Vec<u64>, Option<(u8, u64)>);

fn parse(value: &str) -> Option<Parsed> {
    let digits = value.find(|c: char| !(c.is_ascii_digit() || c == '.')).unwrap_or(value.len());
    let (core, suffix) = value.split_at(digits);
    let core = core.trim_end_matches('.');
    let mut parts: Vec<u64> = core.split('.').map(|p| p.parse().ok()).collect::<Option<_>>()?;
    if !(2..=4).contains(&parts.len()) {
        return None;
    }
    parts.resize(4, 0);
    let suffix = suffix.trim_start_matches(['-', '+', '.', '_']);
    if suffix.is_empty() {
        return Some((parts, Some((4, 0))));
    }
    let tag_end = suffix.find(|c: char| !c.is_ascii_alphabetic()).unwrap_or(suffix.len());
    let (tag, rest) = suffix.split_at(tag_end);
    let rank = match tag {
        "dev" => Some(0),
        "a" | "alpha" => Some(1),
        "b" | "beta" => Some(2),
        "rc" => Some(3),
        _ => None,
    };
    let rest = rest.trim_start_matches(['.', '-']);
    let number = if rest.is_empty() { Some(0) } else { rest.parse().ok() };
    Some((parts, rank.zip(number)))
}

/// -1/0/1, or `None` when the two versions cannot be compared reliably.
pub fn compare(installed: &str, latest: &str) -> Option<i8> {
    let left = installed.trim().to_ascii_lowercase();
    let right = latest.trim().to_ascii_lowercase();
    let (left, right) = (left.trim_start_matches('v'), right.trim_start_matches('v'));
    if left == right {
        return Some(0);
    }
    let (lc, lp) = parse(left)?;
    let (rc, rp) = parse(right)?;
    if lc != rc {
        return Some(if lc < rc { -1 } else { 1 });
    }
    let (lp, rp) = (lp?, rp?);
    Some(match lp.cmp(&rp) {
        std::cmp::Ordering::Less => -1,
        std::cmp::Ordering::Equal => 0,
        std::cmp::Ordering::Greater => 1,
    })
}

#[derive(Debug)]
struct Failure {
    code: &'static str,
    message: String,
}

fn request_failed(error: impl std::fmt::Display) -> Failure {
    Failure { code: "version_check.request_failed", message: error.to_string() }
}

fn metadata_invalid(message: impl Into<String>) -> Failure {
    Failure { code: "version_check.metadata_invalid", message: message.into() }
}

fn http_client() -> Result<&'static reqwest::Client, Failure> {
    static CLIENT: OnceLock<Result<reqwest::Client, String>> = OnceLock::new();
    CLIENT
        .get_or_init(|| {
            crate::network_proxy::http_client_builder()
                .timeout(Duration::from_secs(6))
                .connect_timeout(Duration::from_secs(4))
                .build()
                .map_err(|e| e.to_string())
        })
        .as_ref()
        .map_err(|e| Failure { code: "version_check.request_failed", message: e.clone() })
}

async fn http_text_with_accept(url: &str, accept: &str) -> Result<String, Failure> {
    let response = http_client()?
        .get(url)
        .header("Accept", accept)
        .send()
        .await
        .map_err(request_failed)?
        .error_for_status()
        .map_err(request_failed)?;
    response.text().await.map_err(request_failed)
}

async fn http_text(url: &str) -> Result<String, Failure> {
    http_text_with_accept(url, "application/json, text/plain;q=0.9, */*;q=0.8").await
}

/// The registry document for a package's newest release.
fn npm_url(package: &str) -> String {
    format!("https://registry.npmjs.org/{}/latest", package.replace('/', "%2F"))
}

async fn npm_latest(package: &str) -> Result<String, Failure> {
    let payload: Value = serde_json::from_str(&http_text(&npm_url(package)).await?)
        .map_err(|e| metadata_invalid(e.to_string()))?;
    Ok(payload["version"].as_str().unwrap_or("").trim().to_owned())
}

/// Where a release is published. `pi` is the only engine this build can reach,
/// and it is registered on npm; there is no other source to ask.
async fn latest_for(_engine: &str) -> Result<(String, String), Failure> {
    let package = npm_package("pi").ok_or_else(|| metadata_invalid("没有 pi 的版本元数据来源"))?;
    Ok((npm_latest(package).await?, format!("npm:{package}")))
}

/// One read-only version check; every failure becomes `unknown`.
pub async fn check(engine: &str, binary: &Path, runtime_version: &str) -> Value {
    let installed = installed_version(runtime_version);
    let mut result = json!({
        "installed_version": installed, "latest_version": "", "status": "unknown",
        "update_available": false, "checked_at": chrono::Utc::now().to_rfc3339(),
        "source": "", "detail": "最新版本未获取", "stale": false,
    });
    if installed.is_empty() {
        result["detail"] = json!("尚未取得已安装版本");
        return result;
    }
    if binary.as_os_str().is_empty() {
        result["detail"] = json!("尚未找到本机 CLI");
        return result;
    }
    match latest_for(engine).await {
        Ok((raw, source)) => {
            let latest = installed_version(&raw);
            if latest.is_empty() {
                result["error"] = json!("发布元数据中没有可识别的版本号");
                result["error_code"] = json!("version_check.metadata_invalid");
                return result;
            }
            result["latest_version"] = json!(latest);
            result["source"] = json!(source);
            match compare(&installed, &latest) {
                None => result["detail"] = json!(format!("已获取最新版本 {latest}，版本格式暂无法比较")),
                Some(-1) => {
                    result["status"] = json!("update_available");
                    result["update_available"] = json!(true);
                    result["detail"] = json!(format!("可更新至 {latest}"));
                }
                Some(_) => {
                    result["status"] = json!("current");
                    result["detail"] = json!("已是最新版本");
                }
            }
        }
        Err(failure) => {
            result["error"] = json!(failure.message);
            result["error_code"] = json!(failure.code);
        }
    }
    result
}

pub fn lookups_disabled(store: &crate::store::Store) -> Result<bool, String> {
    let ui = store.get("settings", "ui").map_err(|error| error.to_string())?;
    Ok(ui.is_some_and(|doc| doc["values"]["providerUpdateChecksDisabled"] == true))
}

/// The check result while lookups are off: the installed version is still read, nothing is requested.
pub fn disabled(_engine: &str, runtime_version: &str) -> Value {
    json!({
        "installed_version": installed_version(runtime_version), "latest_version": "", "status": "disabled",
        "update_available": false, "checked_at": chrono::Utc::now().to_rfc3339(),
        "source": "", "detail": "已在设置中关闭更新检查", "stale": false,
    })
}

type Key = (String, String, String);

fn flights() -> &'static Mutex<HashMap<Key, Arc<tokio::sync::OnceCell<(Instant, Value)>>>> {
    static CELLS: OnceLock<Mutex<HashMap<Key, Arc<tokio::sync::OnceCell<(Instant, Value)>>>>> = OnceLock::new();
    CELLS.get_or_init(Default::default)
}

/// [`check`] with a per-install TTL and single flight, keyed by engine,
/// binary and installed version so an upgrade is checked again at once.
pub async fn cached(engine: &str, binary: &Path, runtime_version: &str, force: bool) -> Value {
    let key = (engine.to_owned(), binary.to_string_lossy().into_owned(), runtime_version.to_owned());
    let cell = {
        let mut cells = flights().lock().unwrap();
        let fresh = cells
            .get(&key)
            .and_then(|cell| cell.get())
            .is_some_and(|(at, _)| at.elapsed() < TTL);
        if force || !fresh && cells.get(&key).is_some_and(|cell| cell.initialized()) {
            cells.remove(&key);
        }
        if !cells.contains_key(&key) && cells.len() >= 64 {
            cells.retain(|_, cell| {
                cell.get().is_none_or(|(at, _)| at.elapsed() < TTL)
            });
            while cells.len() >= 64 {
                let Some(evict) = cells
                    .iter()
                    .filter_map(|(k, cell)| cell.get().map(|(at, _)| (k.clone(), *at)))
                    .min_by_key(|(_, at)| *at)
                    .map(|(k, _)| k)
                else {
                    break;
                };
                cells.remove(&evict);
            }
        }
        cells.entry(key).or_default().clone()
    };
    cell.get_or_init(|| async { (Instant::now(), check(engine, binary, runtime_version).await) })
        .await
        .1
        .clone()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn installed_versions_are_extracted_from_raw_output() {
        assert_eq!(installed_version("pi 1.8.0"), "1.8.0");
        assert_eq!(installed_version("@earendil-works/pi-coding-agent 1.8.0"), "1.8.0");
        assert_eq!(installed_version("pi 1.9.0-beta.2"), "1.9.0-beta.2");
        assert_eq!(installed_version("no version"), "");
    }

    #[test]
    fn versions_compare_with_prereleases_and_refuse_unknown_suffixes() {
        assert_eq!(compare("1.2.3", "1.2.4"), Some(-1));
        assert_eq!(compare("v1.2.3", "1.2.3"), Some(0));
        assert_eq!(compare("1.3", "1.2.9"), Some(1));
        assert_eq!(compare("1.2.3-rc1", "1.2.3"), Some(-1));
        assert_eq!(compare("1.2.3-nightly", "1.2.3"), None);
    }

    #[tokio::test]
    async fn a_missing_install_is_reported_without_a_network_lookup() {
        let result = check("pi", Path::new("/bin/pi"), "").await;
        assert_eq!(result["status"], "unknown");
        assert_eq!(result["detail"], "尚未取得已安装版本");
    }
}
