//! Credential selection at the session launch boundary.
//!
//! A conversation names a stable credential id: `system:<engine>` for the
//! host's own CLI login, `account:<id>` for an account registered in Muteki.
//! The environment resolved here is handed to the child process only; it is
//! never persisted, and an explicit account never borrows the host's ambient
//! credentials.

use super::{RuntimeError, descriptors::EngineDescriptor, host_login};
use crate::store::Store;
use serde_json::{Value, json};
use sha2::{Digest, Sha512};
use std::{
    collections::HashMap,
    io::Write,
    path::Path,
    sync::{Mutex, OnceLock},
    time::{Duration, Instant, SystemTime, UNIX_EPOCH},
};

fn quota_cooldowns() -> &'static Mutex<HashMap<String, (Instant, u64)>> {
    static MAP: OnceLock<Mutex<HashMap<String, (Instant, u64)>>> = OnceLock::new();
    MAP.get_or_init(|| Mutex::new(HashMap::new()))
}

pub fn record_quota_cooldown(credential_id: &str, resets_at: u64) {
    if credential_id.trim().is_empty() {
        return;
    }
    let now_unix = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_or(0, |d| d.as_secs());
    let secs = resets_at.saturating_sub(now_unix).clamp(60, 3600);
    let until = Instant::now() + Duration::from_secs(secs);
    quota_cooldowns()
        .lock()
        .unwrap()
        .insert(credential_id.to_owned(), (until, resets_at));
}

pub fn quota_cooldown_snapshots() -> Vec<Value> {
    let now_i = Instant::now();
    quota_cooldowns()
        .lock()
        .unwrap()
        .iter()
        .filter(|(_, (until, _))| *until > now_i)
        .map(|(cred, (until, resets_at))| {
            json!({
                "credential_id": cred,
                "remaining_secs": until.duration_since(now_i).as_secs(),
                "resets_at": resets_at,
            })
        })
        .collect()
}

pub fn clear_quota_cooldowns(filter: Option<&str>) -> usize {
    let mut map = quota_cooldowns().lock().unwrap();
    let before = map.len();
    if let Some(f) = filter.map(str::trim).filter(|v| !v.is_empty()) {
        map.retain(|k, _| !k.contains(f));
    } else {
        map.clear();
    }
    before.saturating_sub(map.len())
}

pub fn failover_unpinned_credential(store: &Store, engine: &str, current_id: &str) -> Option<String> {
    let now_i = Instant::now();
    let cooled = {
        let mut map = quota_cooldowns().lock().unwrap();
        map.retain(|_, (until, _)| *until > now_i);
        map.contains_key(current_id)
    };
    if !cooled {
        return None;
    }
    let rows = store.list("credential_accounts").ok()?;
    let guard = quota_cooldowns().lock().unwrap();
    for row in rows {
        if row["disabled"] == true
            || row["enabled"] == false
            || !crate::compat::account_present(&row, None)
            || matches!(row["status"].as_str(), Some("failed" | "missing"))
        {
            continue;
        }
        let matches_engine = crate::compat::account_engine(&row) == engine.to_ascii_lowercase();
        if !matches_engine {
            continue;
        }
        let Some(acct_id) = row["id"]
            .as_str()
            .or_else(|| row["account_id"].as_str())
            .map(str::trim)
            .filter(|v| !v.is_empty())
        else {
            continue;
        };
        let cand = format!("account:{acct_id}");
        if cand != current_id && !guard.get(&cand).is_some_and(|(until, _)| *until > now_i) {
            return Some(cand);
        }
    }
    None
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum CredentialRef {
    System(String),
    Account(String),
}

impl CredentialRef {
    pub fn id(&self) -> String {
        match self {
            Self::System(engine) => format!("system:{engine}"),
            Self::Account(id) => format!("account:{id}"),
        }
    }
}

fn valid_account_id(value: &str) -> bool {
    let mut chars = value.chars();
    chars.next().is_some_and(|c| c.is_ascii_alphanumeric())
        && value.len() <= 64
        && chars.all(|c| c.is_ascii_alphanumeric() || matches!(c, '_' | '.' | '-'))
}

/// Normalize a credential reference; an empty one means the host login.
pub fn canonical(value: &str, engine: &str) -> Result<CredentialRef, RuntimeError> {
    let text = value.trim();
    let text = text.strip_prefix("secret://credential-accounts/").unwrap_or(text);
    if text.is_empty() {
        return Ok(CredentialRef::System(engine.to_owned()));
    }
    if let Some(selected) = text.strip_prefix("system:") {
        let selected = selected.trim().to_ascii_lowercase();
        if selected != engine {
            return Err(RuntimeError::new(
                "credential.engine_mismatch",
                format!("凭据 system:{selected} 不能用于 {engine}"),
            ));
        }
        return Ok(CredentialRef::System(selected));
    }
    let id = text.strip_prefix("account:").unwrap_or(text).trim();
    if !valid_account_id(id) {
        return Err(RuntimeError::new("credential.invalid", "凭据标识无效"));
    }
    Ok(CredentialRef::Account(id.to_owned()))
}

#[derive(Debug, Clone, Default)]
pub struct Resolved {
    pub credential_id: String,
    pub env: Vec<(String, String)>,
}

fn text(row: &Value, key: &str) -> Option<String> {
    row[key].as_str().map(str::trim).filter(|s| !s.is_empty()).map(str::to_owned)
}

fn file(base: Option<&Path>, name: &str) -> Option<String> {
    let value = std::fs::read_to_string(base?.join(name)).ok()?;
    let value = value.trim();
    (!value.is_empty()).then(|| value.to_owned())
}


pub(crate) fn private_dir(path: &Path) -> Result<(), RuntimeError> {
    std::fs::create_dir_all(path)
        .map_err(|e| RuntimeError::new("runtime.io_error", format!("无法创建凭据状态目录：{e}")))?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        std::fs::set_permissions(path, std::fs::Permissions::from_mode(0o700))
            .map_err(|e| RuntimeError::new("runtime.io_error", format!("无法保护凭据状态目录：{e}")))?;
    }
    Ok(())
}

pub(crate) fn private_file(path: &Path, contents: &[u8]) -> Result<(), RuntimeError> {
    let temporary = path.with_extension(format!("{}.tmp", uuid::Uuid::new_v4().simple()));
    let write = || -> std::io::Result<()> {
        let mut options = std::fs::OpenOptions::new();
        options.write(true).create_new(true);
        #[cfg(unix)]
        {
            use std::os::unix::fs::OpenOptionsExt;
            options.mode(0o600);
        }
        let mut handle = options.open(&temporary)?;
        handle.write_all(contents)?;
        handle.sync_all()?;
        std::fs::rename(&temporary, path)?;
        Ok(())
    };
    let result = write();
    if result.is_err() {
        let _ = std::fs::remove_file(&temporary);
    }
    result.map_err(|e| RuntimeError::new("runtime.io_error", format!("无法写入 Agent 凭据配置：{e}")))
}

fn capability_error(message: impl Into<String>) -> RuntimeError {
    RuntimeError::new("credential.model_capabilities_required", message)
}

fn optional_json(path: &Path, label: &str) -> Result<Option<Value>, RuntimeError> {
    let bytes = match std::fs::read(path) {
        Ok(bytes) => bytes,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(None),
        Err(error) => return Err(capability_error(format!("cannot read {label}: {error}"))),
    };
    serde_json::from_slice(&bytes)
        .map(Some)
        .map_err(|error| capability_error(format!("invalid {label}: {error}")))
}

fn capability_integer(value: &Value, model: &str, field: &str) -> Result<u64, RuntimeError> {
    let parsed = match value {
        Value::Bool(true) => Some(1i128),
        Value::Bool(false) => Some(0i128),
        Value::Number(number) => number.as_i64().map(i128::from)
            .or_else(|| number.as_u64().map(i128::from))
            .or_else(|| number.as_f64().filter(|number| number.is_finite()
                && *number > i128::MIN as f64 && *number < i128::MAX as f64)
                .map(|number| number.trunc() as i128)),
        Value::String(text) => text.trim().parse::<i128>().ok(),
        _ => None,
    }.ok_or_else(|| capability_error(format!("model_capabilities[{model}].{field} must be an integer")))?;
    if parsed <= 0 {
        return Err(capability_error(format!("model_capabilities[{model}].{field} must be positive")));
    }
    u64::try_from(parsed).map_err(|_| capability_error(format!(
        "model_capabilities[{model}].{field} must be an integer")))
}

fn falsey(value: &Value) -> bool {
    match value {
        Value::Null | Value::Bool(false) => true,
        Value::Number(number) => number.as_f64() == Some(0.0),
        Value::String(text) => text.is_empty(),
        Value::Array(values) => values.is_empty(),
        Value::Object(values) => values.is_empty(),
        _ => false,
    }
}

pub(crate) fn normalize_model_capabilities(value: &Value) -> Result<serde_json::Map<String, Value>, RuntimeError> {
    let rows = value.as_object().ok_or_else(|| capability_error(
        "model_capabilities must be an object keyed by model id"))?;
    let mut normalized = serde_json::Map::new();
    for (raw_model, raw_capability) in rows {
        let model = raw_model.trim();
        let fields = raw_capability.as_object().filter(|_| !model.is_empty()).ok_or_else(||
            capability_error("each model_capabilities entry must name a model and an object"))?;
        let mut entry = serde_json::Map::new();
        for (field, alias) in [("context_window", "contextWindow"), ("max_output_tokens", "maxTokens")] {
            if let Some(raw) = fields.get(field).or_else(|| fields.get(alias)).filter(|raw| !raw.is_null()) {
                entry.insert(field.to_owned(), json!(capability_integer(raw, model, field)?));
            }
        }
        let default_input = json!(["text"]);
        let raw_input = fields.get("input").filter(|value| !falsey(value)).unwrap_or(&default_input);
        let inputs = raw_input.as_array().filter(|inputs| !inputs.is_empty()).ok_or_else(||
            capability_error(format!("model_capabilities[{model}].input must be a non-empty string list")))?;
        let mut input = Vec::<String>::new();
        for raw in inputs {
            let value = raw.as_str().map(str::trim).filter(|value| !value.is_empty()).ok_or_else(||
                capability_error(format!("model_capabilities[{model}].input must be a non-empty string list")))?;
            if !input.iter().any(|known| known == value) { input.push(value.to_owned()); }
        }
        entry.insert("input".to_owned(), json!(input));
        if let Some(raw) = fields.get("reasoning") {
            let value = raw.as_bool().ok_or_else(|| capability_error(format!(
                "model_capabilities[{model}].reasoning must be boolean")))?;
            entry.insert("reasoning".to_owned(), json!(value));
        }
        let map = fields.get("thinkingLevelMap").or_else(|| fields.get("thinking_level_map"));
        if let Some(raw) = map.filter(|raw| !raw.is_null()) {
            let rows = raw.as_object().ok_or_else(|| capability_error(format!(
                "model_capabilities[{model}].thinkingLevelMap must be an object")))?;
            let mut levels = serde_json::Map::new();
            for (name, wire) in rows {
                let level = if name == "none" { "off" } else { name };
                if !["off", "minimal", "low", "medium", "high", "xhigh", "max"].contains(&level) {
                    return Err(capability_error(format!(
                        "model_capabilities[{model}].thinkingLevelMap has an invalid level")));
                }
                if !wire.is_null() && !wire.is_string() {
                    return Err(capability_error(format!(
                        "model_capabilities[{model}].thinkingLevelMap values must be strings or null")));
                }
                if levels.get(level).is_some_and(|existing| existing != wire) {
                    return Err(capability_error(format!(
                        "model_capabilities[{model}].thinkingLevelMap has conflicting off/none aliases")));
                }
                levels.insert(level.to_owned(), wire.clone());
            }
            entry.insert("thinkingLevelMap".to_owned(), Value::Object(levels));
        }
        normalized.insert(model.to_owned(), Value::Object(entry));
    }
    Ok(normalized)
}

pub(crate) fn pi_compaction_settings(context_window: Option<u64>) -> Value {
    let window = context_window.unwrap_or(128_000);
    let reserve = ((window as f64 * 0.15).round() as u64).clamp(16_384, 65_536);
    let keep_recent = ((window as f64 * 0.06).round() as u64).clamp(6_000, 20_000);
    json!({
        "enabled": true,
        "reserveTokens": reserve,
        "keepRecentTokens": keep_recent
    })
}

fn canonical_model_family(model: &str) -> String {
    let trimmed = model.trim();
    let without_provider = trimmed.rsplit('/').next().unwrap_or(trimmed);
    let without_tag = without_provider.split(':').next().unwrap_or(without_provider);
    without_tag.to_ascii_lowercase()
}

fn known_model_capabilities(model: &str) -> Option<Value> {
    let family = canonical_model_family(model);
    let known = match family.as_str() {
        "kimi-k3" => Some((1_024_000_u64, 65_536_u64, vec!["text", "image"])),
        "glm-5.3" => Some((1_024_000_u64, 65_536_u64, vec!["text"])),
        "deepseek-v4.1-flash" => Some((1_024_000_u64, 393_216_u64, vec!["text", "image"])),
        "deepseek-v4-flash" | "deepseek-v4-pro" => Some((1_024_000_u64, 393_216_u64, vec!["text"])),
        _ => None,
    };
    known.map(|(context_window, max_output_tokens, input)| {
        json!({
            "context_window": context_window,
            "max_output_tokens": max_output_tokens,
            "input": input
        })
    })
}

fn lookup_normalized_capability(raw: &Value, model: &str) -> Result<Option<Value>, RuntimeError> {
    let mut normalized = normalize_model_capabilities(raw)?;
    if let Some(exact) = normalized.remove(model) {
        return Ok(Some(exact));
    }
    let family = canonical_model_family(model);
    if !family.is_empty()
        && let Some(key) = normalized
            .keys()
            .find(|candidate| canonical_model_family(candidate) == family)
            .cloned()
    {
        return Ok(normalized.remove(&key));
    }
    Ok(None)
}

fn catalog_model_capabilities(store: &Store, account_id: &str, model_id: &str) -> Value {
    let cred_id = format!("account:{account_id}");
    let mut out = serde_json::Map::new();
    let family = canonical_model_family(model_id);
    let catalogs = store.list("model_catalogs").ok().unwrap_or_default();
    let mut matched: Option<&Value> = None;
    for catalog in &catalogs {
        if catalog["credential_id"] != cred_id {
            continue;
        }
        let entries = catalog["discovered_models"].as_array().into_iter().flatten();
        for entry in entries {
            let entry_id = entry["id"].as_str().unwrap_or("");
            if entry_id == model_id || entry_id.strip_prefix("muteki/") == Some(model_id) {
                matched = Some(entry);
                break;
            }
            if matched.is_none() && !family.is_empty() && canonical_model_family(entry_id) == family {
                matched = Some(entry);
            }
        }
        if matched.is_some() {
            break;
        }
    }
    let Some(entry) = matched else {
        return Value::Null;
    };
    if let Some(window) = entry["context_window"]
        .as_u64()
        .or_else(|| entry["contextWindow"].as_u64())
        .filter(|v| *v > 0)
    {
        out.insert("context_window".into(), json!(window));
    }
    if let Some(max_out) = entry["max_output_tokens"]
        .as_u64()
        .or_else(|| entry["maxTokens"].as_u64())
        .filter(|v| *v > 0)
    {
        out.insert("max_output_tokens".into(), json!(max_out));
    }
    if let Some(supported) = entry["reasoning"]["supported"]
        .as_bool()
        .or_else(|| entry["reasoning"].as_bool())
    {
        out.insert("reasoning".into(), json!(supported));
    }
    if let Some(inputs) = entry["input"].as_array().filter(|arr| !arr.is_empty()) {
        out.insert("input".into(), Value::Array(inputs.clone()));
    }
    if out.is_empty() {
        Value::Null
    } else {
        Value::Object(out)
    }
}

fn merge_capability_layers(layers: &[Value]) -> Value {
    let mut merged = serde_json::Map::new();
    for layer in layers {
        let Some(obj) = layer.as_object() else {
            continue;
        };
        for (k, v) in obj {
            if !merged.contains_key(k) && !v.is_null() {
                merged.insert(k.clone(), v.clone());
            }
        }
    }
    if merged.is_empty() {
        Value::Null
    } else {
        Value::Object(merged)
    }
}

pub(crate) fn pi_model_capabilities(base: Option<&Path>, row: &Value, model: &str) -> Result<Value, RuntimeError> {
    let imported = match base {
        Some(base) => optional_json(&base.join("MODEL_CAPABILITIES.json"), "MODEL_CAPABILITIES.json")?,
        None => None,
    };
    let explicit_row = match row.get("model_capabilities").filter(|value| !value.is_null()) {
        Some(value) => lookup_normalized_capability(value, model)?,
        None => None,
    };
    if let Some(capabilities) = explicit_row {
        return Ok(capabilities);
    }
    let explicit_imported = match imported.as_ref() {
        Some(value) => lookup_normalized_capability(value, model)?,
        None => None,
    };
    if let Some(capabilities) = explicit_imported {
        return Ok(capabilities);
    }
    if let Some(known) = known_model_capabilities(model) {
        return Ok(known);
    }
    let generated = match base {
        Some(base) => optional_json(&base.join("pi-agent/models.json"), "existing Pi model metadata")?,
        None => None,
    };
    for provider in generated.as_ref().and_then(|value| value["providers"].as_object()).into_iter().flatten().map(|(_, provider)| provider) {
        for candidate in provider["models"].as_array().into_iter().flatten() {
            if candidate["id"] != model { continue; }
            let mut one = serde_json::Map::new();
            one.insert(model.to_owned(), candidate.clone());
            if let Ok(mut normalized) = normalize_model_capabilities(&Value::Object(one)) {
                let capability = normalized.remove(model).unwrap_or(Value::Null);
                if capability["context_window"] == 128_000 && capability["max_output_tokens"] == 8_192 {
                    return Ok(Value::Null);
                }
                return Ok(capability);
            }
            return Ok(Value::Null);
        }
    }
    Ok(Value::Null)
}

pub fn pi_model_capabilities_with_catalog(
    store: &Store,
    account_id: &str,
    base: Option<&Path>,
    row: &Value,
    model: &str,
) -> Result<Value, RuntimeError> {
    let imported = match base {
        Some(base) => optional_json(&base.join("MODEL_CAPABILITIES.json"), "MODEL_CAPABILITIES.json")?,
        None => None,
    };
    let explicit_row = match row.get("model_capabilities").filter(|value| !value.is_null()) {
        Some(value) => lookup_normalized_capability(value, model)?,
        None => None,
    };
    let explicit_imported = match imported.as_ref() {
        Some(value) => lookup_normalized_capability(value, model)?,
        None => None,
    };
    let catalog = catalog_model_capabilities(store, account_id, model);
    let known = known_model_capabilities(model).unwrap_or(Value::Null);
    let fallback = if explicit_row.is_none() && explicit_imported.is_none() && catalog.is_null() && known.is_null() {
        pi_model_capabilities(base, row, model)?
    } else {
        Value::Null
    };
    Ok(merge_capability_layers(&[
        explicit_row.unwrap_or(Value::Null),
        explicit_imported.unwrap_or(Value::Null),
        catalog,
        known,
        fallback,
    ]))
}

pub(crate) fn runtime_model_image_input(
    store: &Store,
    state_dir: &Path,
    runtime: &Value,
) -> Option<bool> {
    let adapter_id = runtime["adapter_id"].as_str().map(str::trim).unwrap_or("");
    let (engine, _) = super::descriptors::for_adapter(adapter_id)?;
    let model = runtime["model"].as_str().map(str::trim).filter(|m| !m.is_empty())?;
    let model_id = model.strip_prefix("muteki/").unwrap_or(model);
    let credential_raw = runtime["credential_id"].as_str().map(str::trim).unwrap_or("");
    let credential = canonical(credential_raw, engine.engine()).ok()?;
    if let CredentialRef::Account(account_id) = &credential
        && let Some(row) = account(store, account_id)
    {
        let base = crate::account_material::base(state_dir,account_id,&row).ok()?;
        let base = base.is_dir().then_some(base);
        if let Ok(caps) = pi_model_capabilities_with_catalog(store, account_id, base.as_deref(), &row, model_id)
            && let Some(inputs) = caps["input"].as_array()
            && !inputs.is_empty()
        {
            return Some(inputs.iter().any(|v| v.as_str() == Some("image")));
        }
    }
    let cred_id = credential.id();
    for catalog in store.list("model_catalogs").ok().into_iter().flatten() {
        if catalog["credential_id"] != cred_id {
            continue;
        }
        for entry in catalog["discovered_models"].as_array().into_iter().flatten() {
            if (entry["id"] == model || entry["id"] == model_id)
                && let Some(inputs) = entry["input"].as_array()
                && !inputs.is_empty()
            {
                return Some(inputs.iter().any(|v| v.as_str() == Some("image")));
            }
        }
    }
    None
}

/// A single response from a model with no output ceiling can run for tens of
/// thousands of reasoning tokens. Nothing else can proceed until it answers, so
/// no timeout can rescue the turn: the request itself has to be bounded. This is
/// the ceiling a planner turn gets when the profile does not name one.
pub(crate) const PLANNER_OUTPUT_TOKENS: u64 = 32_768;

/// Environment a caller uses to bound one agent's per-response output. It travels
/// with `extra_env` into a Worker container, where the provider table is written
/// before the rest of the environment is applied.
pub(crate) const MAX_OUTPUT_TOKENS_ENV: &str = "MUTEKI_PI_MAX_OUTPUT_TOKENS";

/// The planner seat's per-turn output ceiling. `llm_profiles.planner.max_output_tokens`
/// overrides it, and an explicit `0` means no ceiling.
pub(crate) fn planner_output_cap(settings: &Value) -> Option<u64> {
    match settings["llm_profiles"]["planner"]["max_output_tokens"].as_u64() {
        Some(0) => None,
        Some(tokens) => Some(tokens),
        None => Some(PLANNER_OUTPUT_TOKENS),
    }
}

/// Clamp a model definition's `maxTokens`, never raising a provider's own limit.
pub(crate) fn cap_max_tokens(definition: &mut Value, cap: Option<u64>) {
    let Some(cap) = cap.filter(|tokens| *tokens > 0) else {
        return;
    };
    let current = definition["maxTokens"].as_u64();
    definition["maxTokens"] = json!(current.map_or(cap, |tokens| tokens.min(cap)));
}

fn pi_account_env(
    store: &Store,
    state_dir: &Path,
    account_id: &str,
    row: &Value,
    base: Option<&Path>,
    secret: Option<&str>,
    base_url: Option<&str>,
    model: Option<&str>,
    output_cap: Option<u64>,
) -> Result<Vec<(String, String)>, RuntimeError> {
    let mut env = Vec::new();
    if let Some(base_url) = base_url {
        let api_key = secret.filter(|s| !s.is_empty()).unwrap_or("muteki-keyless");
        let selected = model
            .map(str::trim)
            .filter(|value| !value.is_empty())
            .map(str::to_owned)
            .or_else(|| text(row, "default_model"))
            .or_else(|| {
                row["models"]
                    .as_array()
                    .and_then(|rows| rows.first())
                    .and_then(|v| v.as_str().or_else(|| v["id"].as_str()))
                    .map(str::trim)
                    .filter(|s| !s.is_empty())
                    .map(str::to_owned)
            })
            .or_else(|| file(base, "MODEL"))
            .ok_or_else(|| {
                RuntimeError::new("credential.model_required", "Pi 自定义端点必须指定模型 ID")
            })?;
        let model_id = selected.strip_prefix("muteki/").unwrap_or(&selected);
        let capabilities = pi_model_capabilities_with_catalog(store, account_id, base, row, model_id)?;
        let mut definition = json!({
            "id":model_id,
            "input":capabilities["input"].as_array().cloned().unwrap_or_else(||vec![json!("text")]),
            "reasoning":capabilities["reasoning"].as_bool().unwrap_or(false)
        });
        for (source, target) in [
            ("context_window", "contextWindow"),
            ("contextWindow", "contextWindow"),
            ("max_output_tokens", "maxTokens"),
            ("maxTokens", "maxTokens"),
            ("thinkingLevelMap", "thinkingLevelMap"),
        ] {
            if let Some(value) = capabilities.get(source) {
                definition[target] = value.clone();
            }
        }
        cap_max_tokens(&mut definition, output_cap);
        let compaction = pi_compaction_settings(definition["contextWindow"].as_u64());
        let models = json!({"providers":{"muteki":{
            "baseUrl":base_url,"api":"openai-completions","apiKey":api_key,
            "models":[definition]
        }}});
        let settings = json!({
            "httpIdleTimeoutMs":300_000,
            "compaction":compaction,
            "retry":{"provider":{"timeoutMs":300_000,"maxRetries":0}}
        });
        let root = state_dir.join("runtime-credentials").join(account_id);
        // The profile is keyed by what makes one agent directory different from
        // another: the model, and a ceiling that differs from the default. A run
        // without a ceiling keeps the key it has always had, so existing agent
        // directories (and the sessions inside them) are not orphaned.
        let identity = Sha512::digest(
            match output_cap {
                Some(cap) => format!("{model_id}\u{1f}{cap}"),
                None => model_id.to_owned(),
            }
            .as_bytes(),
        );
        let profile = root.join("pi-agent").join(
            format!("{:x}", identity)
                .chars()
                .take(32)
                .collect::<String>(),
        );
        for dir in [
            state_dir.join("runtime-credentials"),
            root,
            profile.parent().unwrap().to_owned(),
            profile.clone(),
        ] {
            private_dir(&dir)?;
        }
        private_file(
            &profile.join("models.json"),
            format!("{}\n", models).as_bytes(),
        )?;
        private_file(
            &profile.join("settings.json"),
            format!("{}\n", settings).as_bytes(),
        )?;
        env.push((
            "PI_CODING_AGENT_DIR".into(),
            profile.to_string_lossy().into_owned(),
        ));
        env.push(("MUTEKI_PI_PROVIDER".into(), "muteki".into()));
        env.push(("MUTEKI_PI_MODEL".into(), model_id.to_owned()));
    } else if let Some(secret) = secret {
        env.push(("OPENAI_API_KEY".into(), secret.to_owned()));
        // A key-only account still gets an agent directory of its own: pi keeps
        // sessions, skills and its debug log there, and the default would be the
        // machine's `~/.pi/agent`.
        let home = super::isolation::agent_home(state_dir, &format!("account-{account_id}"));
        super::isolation::ensure_private(&home)
            .map_err(|error| RuntimeError::new("credential.material_invalid", error))?;
        env.push((
            super::isolation::AGENT_DIR_ENV.into(),
            home.to_string_lossy().into_owned(),
        ));
    }
    Ok(env)
}





pub fn account(store: &Store, id: &str) -> Option<Value> {
    store.get("credential_accounts", id).ok().flatten().or_else(|| {
        store
            .list("credential_accounts")
            .ok()?
            .into_iter()
            .find(|row| row["account_id"] == id || row["id"] == id)
    })
}

fn check_host_login_status(
    engine: &EngineDescriptor,
    status: &str,
    env: Vec<(String, String)>,
) -> Result<Resolved, RuntimeError> {
    let id = engine.engine();
    let guidance = &engine.login.guidance_command;
    match status {
        host_login::DISABLED => Err(RuntimeError::new(
            "host_discovery_disabled",
            "此服务未提供宿主登录发现；请选择已登记凭据",
        )),
        host_login::ABSENT => Err(RuntimeError::new(
            "credential.host_login_missing",
            format!("宿主 {id} 登录态不可用；请先在本机执行 {guidance}"),
        )),
        _ => Ok(Resolved {
            credential_id: format!("system:{id}"),
            env,
        }),
    }
}

async fn system(engine: &EngineDescriptor, state_dir: &Path) -> Result<Resolved, RuntimeError> {
    let id = engine.engine();
    let mut env = Vec::new();
    for key in engine.public()["credentials"]["env_keys"].as_array().into_iter().flatten().filter_map(Value::as_str) {
        let Some(target) = key.strip_suffix("_FILE") else { continue; };
        if std::env::var(target).is_ok_and(|value| !value.trim().is_empty()) { continue; }
        if let Ok(path) = std::env::var(key) && !path.trim().is_empty() {
            let value = std::fs::read_to_string(&path)
                .map_err(|error| RuntimeError::new("credential.material_invalid", format!("cannot read {key}: {error}")))?;
            if value.trim().is_empty() {
                return Err(RuntimeError::new("credential.material_invalid", format!("{key} contains no credential")));
            }
            env.push((target.to_owned(), value.trim().to_owned()));
        }
    }
    let detected = host_login::detect(id, true).await;
    let status = if detected != host_login::DISABLED && !env.is_empty() { host_login::PRESENT } else { detected };
    let mut resolved = check_host_login_status(engine, status, env)?;
    // The host login is *copied* into the service's own agent directory instead
    // of being shared: pointing pi at `~/.pi/agent` would also point it at the
    // machine's sessions, skills, extensions, MCP servers and logs. Only
    // auth.json and models.json cross the boundary (see `isolation`).
    let home_var = engine.public()["environment"]["home_env_var"]
        .as_str()
        .filter(|value| !value.is_empty())
        .unwrap_or(super::isolation::AGENT_DIR_ENV);
    let home = super::isolation::agent_home(state_dir, "system");
    if let Some(source) = host_login::login_root(id) {
        super::isolation::seed_from_host(&source, &home)
            .map_err(|error| RuntimeError::new("credential.material_invalid", error))?;
    } else {
        super::isolation::ensure_private(&home)
            .map_err(|error| RuntimeError::new("credential.material_invalid", error))?;
    }
    resolved
        .env
        .push((home_var.to_owned(), home.to_string_lossy().into_owned()));
    Ok(resolved)
}

pub async fn resolve(
    store: &Store,
    state_dir: &Path,
    engine: &EngineDescriptor,
    credential_id: &str,
    model: Option<&str>,
) -> Result<Resolved, RuntimeError> {
    resolve_capped(store, state_dir, engine, credential_id, model, None).await
}

/// Resolve with a ceiling on one response's output tokens. Only the agents that
/// can block everything else — the planner — need one; a Worker may use the
/// model's own limit.
pub async fn resolve_capped(
    store: &Store,
    state_dir: &Path,
    engine: &EngineDescriptor,
    credential_id: &str,
    model: Option<&str>,
    output_cap: Option<u64>,
) -> Result<Resolved, RuntimeError> {
    let name = engine.engine();
    let id = match canonical(credential_id, name)? {
        CredentialRef::System(_) => return system(engine, state_dir).await,
        CredentialRef::Account(id) => id,
    };
    if engine.login.system_login_only {
        return Err(RuntimeError::new(
            "credential.system_login_only",
            format!("{} 仅支持本机系统登录凭据", engine.identity.display_name),
        ));
    }
    let row = account(store, &id)
        .ok_or_else(|| RuntimeError::new("credential.unavailable", format!("凭据账号不可用：{id}")))?;
    let owner = text(&row["details"], "target_engine")
        .or_else(|| text(&row, "worker_engine"))
        .or_else(|| text(&row, "engine"))
        .unwrap_or_default()
        .to_ascii_lowercase();
    if !["", "api", "unknown", name].contains(&owner.as_str()) {
        return Err(RuntimeError::new(
            "credential.engine_mismatch",
            format!("凭据 account:{id} 属于 {owner}，不能用于 {name}"),
        ));
    }
    let base = crate::account_material::base(state_dir,&id,&row)
        .map_err(|error|RuntimeError::new("credential.material_invalid",error.to_string()))?;
    let base = base.is_dir().then_some(base);
    let base = base.as_deref();
    let secret = text(&row, "secret").or_else(|| file(base, "API_KEY"));
    let base_url = text(&row, "base_url").or_else(|| file(base, "BASE_URL"));
    let mut env: Vec<(String, String)> = Vec::new();
    // The kernel engine is the only descriptor this build publishes, so the
    // account projection is pi's own.
    env.extend(pi_account_env(
        store,
        state_dir,
        &id,
        &row,
        base,
        secret.as_deref(),
        base_url.as_deref(),
        model,
        output_cap,
    )?);
    if env.is_empty() {
        return Err(RuntimeError::new(
            "credential.unavailable",
            format!("凭据账号 {id} 没有可用于 {} 的密钥或登录目录", engine.identity.display_name),
        ));
    }
    let mut out: Vec<(String, String)> = engine.public()["credentials"]["env_keys"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
        .filter(|key| !key.ends_with("_FILE"))
        .map(|key| (key.to_owned(), String::new()))
        .collect();
    out.extend(env);
    if let Some(revision) = row["revision"].as_str() {
        out.push(("MUTEKI_CREDENTIAL_CONFIGURATION_REVISION".into(),revision.into()));
    }
    Ok(Resolved {
        credential_id: format!("account:{id}"),
        env: out,
    })
}

/// Host variables a configured runtime instance references with `env:NAME`.
pub fn env_refs(refs: &Value) -> Result<Vec<(String, String)>, RuntimeError> {
    let mut out = Vec::new();
    for (name, reference) in refs.as_object().into_iter().flatten() {
        let reference = reference.as_str().unwrap_or("").trim();
        if reference.is_empty() {
            continue;
        }
        if let Some(host) = reference.strip_prefix("env:") {
            out.push((name.clone(), std::env::var(host.trim()).unwrap_or_default()));
        } else {
            return Err(RuntimeError::unsupported(format!(
                "环境引用 {name} 使用 {reference}；此版本只解析 env: 引用"
            )));
        }
    }
    Ok(out)
}

/// Resolve Runtime environment references only when launching a session.
/// Platform SecretStore handles remain opaque in stored Runtime settings.
pub fn env_refs_with_platform(state: &crate::AppState, refs: &Value) -> Result<Vec<(String, String)>, RuntimeError> {
    let mut out = Vec::new();
    for (name, reference) in refs.as_object().into_iter().flatten() {
        let reference = reference.as_str().unwrap_or("").trim();
        if reference.is_empty() { continue; }
        let value = if let Some(host) = reference.strip_prefix("env:") {
            std::env::var(host.trim()).map_err(|_|RuntimeError::new("runtime.env_ref_unresolved",format!("Runtime 环境引用无法解析：{name}")))?
        } else if reference.starts_with("secret://platform/") {
            crate::runs::competition_api::resolve_platform_secret(state,reference)
                .map_err(|_|RuntimeError::new("runtime.env_ref_unresolved",format!("Runtime 环境引用无法解析：{name}")))?
        } else {
            return Err(RuntimeError::new("runtime.env_ref_unresolved",format!("Runtime 环境引用无法解析：{name}")));
        };
        out.push((name.clone(),value));
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::agent_runtime::descriptors::find;
    use serde_json::json;

    #[test]
    fn references_normalize_and_refuse_a_foreign_engine() {
        assert_eq!(canonical("", "codex").unwrap(), CredentialRef::System("codex".into()));
        assert_eq!(canonical("system:codex", "codex").unwrap(), CredentialRef::System("codex".into()));
        assert_eq!(canonical("secret://credential-accounts/work", "codex").unwrap(), CredentialRef::Account("work".into()));
        assert_eq!(canonical("account:work", "codex").unwrap(), CredentialRef::Account("work".into()));
        assert_eq!(canonical("system:claude", "codex").unwrap_err().code, "credential.engine_mismatch");
        assert_eq!(canonical("account:../x", "codex").unwrap_err().code, "credential.invalid");
    }

    #[tokio::test]
    async fn an_account_resolves_to_engine_variables_over_a_reset_overlay() {
        // pi-only: the one engine reads its endpoint from a generated Pi home
        // (`PI_CODING_AGENT_DIR`) plus `MUTEKI_PI_PROVIDER` / `MUTEKI_PI_MODEL`.
        let store = Store::open(":memory:").unwrap();
        store.put("credential_accounts", "work", &json!({"id":"work","account_id":"work","engine":"pi","secret":"synthetic","base_url":"https://example.invalid","default_model":"work-model"})).unwrap();
        let state = std::env::temp_dir().join(format!("muteki-cred-{}", uuid::Uuid::new_v4()));
        let resolved = resolve(&store, &state, find("pi").unwrap(), "account:work", None).await.unwrap();
        assert_eq!(resolved.credential_id, "account:work");
        let last = |key: &str| resolved.env.iter().rev().find(|(k, _)| k == key).map(|(_, v)| v.as_str());
        let pi_home = last("PI_CODING_AGENT_DIR").expect("pi home is set");
        assert!(pi_home.starts_with(&state.to_string_lossy().into_owned()), "{pi_home}");
        assert!(std::path::Path::new(pi_home).join("models.json").is_file());
        assert_eq!(last("MUTEKI_PI_PROVIDER"), Some("muteki"));
        assert_eq!(last("MUTEKI_PI_MODEL"), Some("work-model"));
        // The generated home carries the endpoint and key pi will use.
        let models = std::fs::read_to_string(std::path::Path::new(pi_home).join("models.json")).unwrap();
        assert!(models.contains("https://example.invalid"), "{models}");
        assert!(models.contains("synthetic"), "{models}");
        // An account registered for another engine is refused, not reinterpreted.
        store.put("credential_accounts", "other", &json!({"id":"other","account_id":"other","engine":"codex","secret":"synthetic"})).unwrap();
        let error = resolve(&store, &state, find("pi").unwrap(), "account:other", None).await.unwrap_err();
        assert_eq!(error.code, "credential.engine_mismatch");
        let error = resolve(&store, &state, find("pi").unwrap(), "account:missing", None).await.unwrap_err();
        assert_eq!(error.code, "credential.unavailable");
    }

    #[tokio::test]
    async fn pi_account_projects_a_private_model_profile_for_the_selected_model() {
        let store = Store::open(":memory:").unwrap();
        store
            .put(
                "credential_accounts",
                "pi-ollama",
                &json!({
                    "account_id":"pi-ollama", "engine":"api", "details":{"target_engine":"pi"},
                    "secret":"synthetic-pi-key", "base_url":"https://example.invalid/v1",
                    "default_model":"older-model"
                }),
            )
            .unwrap();
        let state =
            std::env::temp_dir().join(format!("muteki-pi-credential-{}", uuid::Uuid::new_v4()));
        let result = resolve(
            &store,
            &state,
            find("pi").unwrap(),
            "account:pi-ollama",
            Some("glm-5.3-flash:cloud"),
        )
        .await
        .unwrap();
        let env = |key: &str| {
            result
                .env
                .iter()
                .rev()
                .find(|(name, _)| name == key)
                .map(|(_, value)| value.as_str())
        };
        assert_eq!(env("MUTEKI_PI_PROVIDER"), Some("muteki"));
        assert_eq!(env("MUTEKI_PI_MODEL"), Some("glm-5.3-flash:cloud"));
        assert_eq!(env("OPENAI_API_KEY"), Some(""));
        let profile = std::path::Path::new(env("PI_CODING_AGENT_DIR").unwrap());
        let models: Value =
            serde_json::from_slice(&std::fs::read(profile.join("models.json")).unwrap()).unwrap();
        let settings: Value =
            serde_json::from_slice(&std::fs::read(profile.join("settings.json")).unwrap()).unwrap();
        assert_eq!(models["providers"]["muteki"]["api"], "openai-completions");
        assert_eq!(
            models["providers"]["muteki"]["models"][0]["id"],
            "glm-5.3-flash:cloud"
        );
        assert_eq!(models["providers"]["muteki"]["apiKey"], "synthetic-pi-key");
        assert_eq!(settings["retry"]["provider"]["maxRetries"], 0);
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            assert_eq!(
                std::fs::metadata(profile).unwrap().permissions().mode() & 0o777,
                0o700
            );
            assert_eq!(
                std::fs::metadata(profile.join("models.json"))
                    .unwrap()
                    .permissions()
                    .mode()
                    & 0o777,
                0o600
            );
            assert_eq!(
                std::fs::metadata(profile.join("settings.json"))
                    .unwrap()
                    .permissions()
                    .mode()
                    & 0o777,
                0o600
            );
        }
        std::fs::remove_dir_all(&state).unwrap();
    }

    #[test]
    fn only_host_variable_references_are_resolved() {
        assert!(env_refs(&json!({"A":"env:PATH"})).unwrap()[0].1.len() > 0);
        assert_eq!(env_refs(&json!({"A":"secret://x"})).unwrap_err().code, "capability.unsupported");
    }

    #[test]
    fn host_login_status_allows_unknown_and_rejects_absent_or_disabled() {
        // No engine in this build is system-login-only: pi keeps its own home.
        let engine = find("pi").unwrap();
        assert!(!engine.login.system_login_only);
        assert_eq!(
            check_host_login_status(engine, host_login::ABSENT, Vec::new()).unwrap_err().code,
            "credential.host_login_missing"
        );
        assert_eq!(
            check_host_login_status(engine, host_login::DISABLED, Vec::new()).unwrap_err().code,
            "host_discovery_disabled"
        );
        assert_eq!(
            check_host_login_status(engine, host_login::UNKNOWN, Vec::new()).unwrap().credential_id,
            "system:pi"
        );
        assert_eq!(
            check_host_login_status(engine, host_login::PRESENT, Vec::new()).unwrap().credential_id,
            "system:pi"
        );
    }

    #[test]
    fn pi_compaction_settings_scales_reserve_and_keep_recent() {
        assert_eq!(
            pi_compaction_settings(None),
            json!({"enabled": true, "reserveTokens": 19_200, "keepRecentTokens": 7_680})
        );
        assert_eq!(
            pi_compaction_settings(Some(128_000)),
            json!({"enabled": true, "reserveTokens": 19_200, "keepRecentTokens": 7_680})
        );
        assert_eq!(
            pi_compaction_settings(Some(200_000)),
            json!({"enabled": true, "reserveTokens": 30_000, "keepRecentTokens": 12_000})
        );
        assert_eq!(
            pi_compaction_settings(Some(1_024_000)),
            json!({"enabled": true, "reserveTokens": 65_536, "keepRecentTokens": 20_000})
        );
    }

    #[tokio::test]
    async fn pi_account_capabilities_override_imported_and_populate_profile() {
        let state = std::env::temp_dir().join(format!("muteki-pi-cap-{}", uuid::Uuid::new_v4()));
        let imported = state.join("imported-credentials/accounts/pi-custom");
        std::fs::create_dir_all(&imported).unwrap();
        std::fs::write(
            imported.join("MODEL_CAPABILITIES.json"),
            serde_json::to_vec(&json!({
                "deepseek-flash": {"context_window": 128_000, "max_output_tokens": 16_384},
                "fallback-only": {"context_window": 256_000, "max_output_tokens": 32_768}
            }))
            .unwrap(),
        )
        .unwrap();
        let store = Store::open(":memory:").unwrap();
        store
            .put(
                "credential_accounts",
                "pi-custom",
                &json!({
                    "account_id": "pi-custom",
                    "engine": "api",
                    "worker_engine": "pi",
                    "connection": "custom_endpoint",
                    "secret": "synthetic-key",
                    "base_url": "https://example.invalid/v1",
                    "default_model": "deepseek-flash",
                    "model_capabilities": {
                        "deepseek-flash": {
                            "context_window": 1_024_000,
                            "max_output_tokens": 65_536,
                            "reasoning": true,
                            "input": ["text", "image"]
                        }
                    }
                }),
            )
            .unwrap();
        let row = store.get("credential_accounts", "pi-custom").unwrap().unwrap();
        let fallback_cap = pi_model_capabilities(Some(&imported), &row, "fallback-only").unwrap();
        assert_eq!(fallback_cap["context_window"], 256_000);
        let result = resolve(
            &store,
            &state,
            find("pi").unwrap(),
            "account:pi-custom",
            Some("deepseek-flash"),
        )
        .await
        .unwrap();
        let profile = std::path::Path::new(
            result
                .env
                .iter()
                .rev()
                .find(|(k, _)| k == "PI_CODING_AGENT_DIR")
                .map(|(_, v)| v.as_str())
                .unwrap(),
        );
        let models: Value =
            serde_json::from_slice(&std::fs::read(profile.join("models.json")).unwrap()).unwrap();
        let settings: Value =
            serde_json::from_slice(&std::fs::read(profile.join("settings.json")).unwrap()).unwrap();
        assert_eq!(models["providers"]["muteki"]["models"][0]["contextWindow"], 1_024_000);
        assert_eq!(models["providers"]["muteki"]["models"][0]["maxTokens"], 65_536);
        assert_eq!(models["providers"]["muteki"]["models"][0]["reasoning"], true);
        assert_eq!(models["providers"]["muteki"]["models"][0]["input"], json!(["text", "image"]));
        assert_eq!(settings["compaction"]["reserveTokens"], 65_536);
        assert_eq!(settings["compaction"]["keepRecentTokens"], 20_000);
        std::fs::remove_dir_all(&state).unwrap();
    }

    #[test]
    fn the_planner_ceiling_is_configurable_and_never_raises_a_provider_limit() {
        assert_eq!(planner_output_cap(&json!({})), Some(PLANNER_OUTPUT_TOKENS));
        assert_eq!(
            planner_output_cap(&json!({"llm_profiles":{"planner":{"max_output_tokens":4_000}}})),
            Some(4_000)
        );
        // An explicit zero is the escape hatch: the operator asked for no ceiling.
        assert_eq!(
            planner_output_cap(&json!({"llm_profiles":{"planner":{"max_output_tokens":0}}})),
            None
        );
        let mut definition = json!({"id": "m"});
        cap_max_tokens(&mut definition, Some(4_096));
        assert_eq!(definition["maxTokens"], 4_096);
        // A model that already publishes a tighter limit keeps it.
        let mut tighter = json!({"id": "m", "maxTokens": 2_048});
        cap_max_tokens(&mut tighter, Some(4_096));
        assert_eq!(tighter["maxTokens"], 2_048);
        let mut untouched = json!({"id": "m"});
        cap_max_tokens(&mut untouched, None);
        assert!(untouched.get("maxTokens").is_none());
    }

    #[tokio::test]
    async fn a_planner_ceiling_bounds_one_response_without_capping_a_worker() {
        // The planner holds up everything behind it, so its single response is
        // bounded. A Worker keeps the model's own limit — and the two must not
        // share an agent directory, or the uncapped one would be rewritten.
        let state = std::env::temp_dir().join(format!("muteki-cap-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(&state).unwrap();
        let store = Store::open(":memory:").unwrap();
        store
            .put(
                "credential_accounts",
                "pi-custom",
                &json!({
                    "account_id": "pi-custom",
                    "engine": "api",
                    "worker_engine": "pi",
                    "connection": "custom_endpoint",
                    "secret": "synthetic-key",
                    "base_url": "https://example.invalid/v1",
                    "default_model": "deepseek-flash",
                    "model_capabilities": {"deepseek-flash": {"max_output_tokens": 65_536}}
                }),
            )
            .unwrap();
        let profile = |env: &[(String, String)]| {
            std::path::PathBuf::from(
                env.iter()
                    .rev()
                    .find(|(key, _)| key == "PI_CODING_AGENT_DIR")
                    .unwrap()
                    .1
                    .clone(),
            )
        };
        let tokens = |env: &[(String, String)]| -> Value {
            let file = profile(env).join("models.json");
            let models: Value = serde_json::from_slice(&std::fs::read(file).unwrap()).unwrap();
            models["providers"]["muteki"]["models"][0]["maxTokens"].clone()
        };
        let engine = find("pi").unwrap();
        let planner = resolve_capped(
            &store,
            &state,
            engine,
            "account:pi-custom",
            Some("deepseek-flash"),
            planner_output_cap(&json!({})),
        )
        .await
        .unwrap();
        let worker = resolve(
            &store,
            &state,
            engine,
            "account:pi-custom",
            Some("deepseek-flash"),
        )
        .await
        .unwrap();
        assert_eq!(tokens(&planner.env), json!(PLANNER_OUTPUT_TOKENS));
        assert_eq!(tokens(&worker.env), json!(65_536));
        assert_ne!(profile(&planner.env), profile(&worker.env));
        std::fs::remove_dir_all(&state).unwrap();
    }

    #[tokio::test]
    async fn the_system_login_is_copied_into_a_kernel_owned_agent_directory() {
        // The host login is the credential *source*; the runtime must not be
        // pointed at the host agent directory itself, or it would write this
        // build's sessions, skills and logs into the machine's pi.
        let host = std::env::temp_dir().join(format!("muteki-host-pi-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(host.join("sessions")).unwrap();
        std::fs::write(host.join("auth.json"), "{\"openai\":{\"key\":\"synthetic\"}}").unwrap();
        std::fs::write(host.join("models.json"), "{\"providers\":{}}").unwrap();
        std::fs::write(host.join("sessions").join("s.jsonl"), "{}").unwrap();
        // SAFETY: test-only. `PI_CODING_AGENT_DIR` is not read by another test in
        // this crate, and the variable is removed before the test returns.
        unsafe { std::env::set_var("PI_CODING_AGENT_DIR", &host) };

        let store = Store::open(":memory:").unwrap();
        let state = std::env::temp_dir().join(format!("muteki-sysstate-{}", uuid::Uuid::new_v4()));
        let resolved = resolve(&store, &state, find("pi").unwrap(), "system:pi", None)
            .await
            .expect("the host login resolves");
        unsafe { std::env::remove_var("PI_CODING_AGENT_DIR") };

        assert_eq!(resolved.credential_id, "system:pi");
        let home = std::path::PathBuf::from(
            resolved
                .env
                .iter()
                .rev()
                .find(|(k, _)| k == "PI_CODING_AGENT_DIR")
                .map(|(_, v)| v.as_str())
                .expect("the agent directory is named"),
        );
        assert_eq!(home, state.join("pi-agent").join("system"));
        assert!(home.join("auth.json").is_file(), "the login is copied");
        assert!(home.join("models.json").is_file());
        assert!(!home.join("sessions").exists(), "nothing else crosses over");
        std::fs::remove_dir_all(&host).unwrap();
        std::fs::remove_dir_all(&state).unwrap();
    }
}
