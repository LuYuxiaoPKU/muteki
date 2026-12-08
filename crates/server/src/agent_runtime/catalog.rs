//! Native model catalogs: the models an engine CLI offers under one launch
//! environment.
//!
//! # pi-only build
//!
//! Upstream Muteki carries a catalog reader per engine: a REST client for the
//! Cursor SDK, a stdin RPC for Droid, parses for Kimi, OMP, OpenCode, Grok and
//! Devin, and a session-scoped ACP walk. This build has exactly one engine, and
//! its catalog comes from the tcode adapter (`agent::list_models`), so every one
//! of those readers is gone. See `pi-kernel/MANIFEST.md` (X1).

use super::{
    RuntimeError,
    descriptors::{EngineDescriptor, NativeTransport},
};
use agent::{CatalogRefresh, LaunchEnv, ModelSpec, OptionDescriptor, OptionSelection, ProviderKind};
use serde_json::{Value, json};
use std::{path::Path, time::Duration};

const CATALOG_TIMEOUT: Duration = Duration::from_secs(60);

/// `model[option=value,...]` selections are carried as `acp:cfg:<option>` ids.
const CONFIG_OPTION_PREFIX: &str = "acp:cfg:";

/// The stdin a descriptor's catalog command reads, when it reads one.
pub(crate) fn catalog_stdin(spec: &Value) -> Option<String> {
    spec["stdin"].as_str().filter(|text| !text.is_empty()).map(|text| format!("{}\n", text.trim_end()))
}

/// Parse a catalog command's stdout with the descriptor's named parser.
///
/// # pi-only build
///
/// Upstream Muteki had one parser per engine CLI (`kimi_models`, `omp_models`,
/// `droid_rpc_models`, `cursor_models`, …). This build has one engine, and its
/// catalog never goes through this path: the tcode adapter reads it over
/// `pi --mode rpc` (see [`list`]). A parser name reaching here is therefore a
/// descriptor this build does not have, and saying so is more useful than a
/// half-guessed parse.
pub(crate) fn parse_cli_output(parser: &str, _stdout: &str, command: &str) -> Result<Vec<Value>, RuntimeError> {
    Err(RuntimeError::unsupported(format!(
        "模型目录解析器 {parser} 不在 pi-only 构建中（{command}）"
    )))
}

fn level_name(value: &Value) -> Option<String> {
    let text = match value {
        Value::String(text) => text.clone(),
        Value::Object(row) => row
            .get("effort")
            .or_else(|| row.get("reasoningEffort"))
            .or_else(|| row.get("value"))
            .or_else(|| row.get("id"))?
            .as_str()?
            .to_owned(),
        _ => return None,
    };
    let text = text.trim().to_owned();
    (!text.is_empty() && text != "default").then_some(text)
}

/// The reasoning shape the conversation picker reads.
pub fn reasoning(levels: &Value, default: &Value, source: &str) -> Value {
    let mut out: Vec<String> = Vec::new();
    for level in levels.as_array().into_iter().flatten().filter_map(level_name) {
        if !out.contains(&level) {
            out.push(level);
        }
    }
    let default = default.as_str().map(str::trim).filter(|d| out.iter().any(|l| l == d)).unwrap_or("");
    json!({"supported": !out.is_empty(), "levels": out, "default": default, "kind": "effort", "source": source})
}

fn from_spec(spec: &ModelSpec, source: &str) -> Value {
    let effort = spec.options.iter().find_map(|option| match option {
        OptionDescriptor::Select { id, options, default_value, .. }
            if { let id = id.to_ascii_lowercase(); id.contains("effort") || id.contains("reasoning") } =>
        {
            Some((
                json!(options.iter().map(|o| o.value.clone()).collect::<Vec<_>>()),
                json!(default_value),
            ))
        }
        _ => None,
    });
    let (levels, default) = effort.unwrap_or((json!([]), Value::Null));
    let mut row = json!({
        "id": spec.id,
        "label": if spec.display_name.trim().is_empty() { spec.id.clone() } else { spec.display_name.clone() },
        "is_default": spec.is_default,
        "reasoning": reasoning(&levels, &default, source),
    });
    if let Some((options, default)) = spec.options.iter().find_map(|option| match option {
        OptionDescriptor::Select { id, options, default_value, .. } if id == "serviceTier" => {
            Some((options, default_value))
        }
        _ => None,
    }) {
        let tiers: Vec<Value> = options.iter()
            .filter(|option| option.value != "default" && option.unavailable.is_none())
            .map(|option| json!({"id":option.value,"name":option.label,"description":option.description}))
            .collect();
        row["default_service_tier"] = json!(default.as_deref()
            .filter(|value| tiers.iter().any(|tier| tier["id"] == *value)).unwrap_or(""));
        row["service_tiers"] = json!(tiers);
    }
    row
}

fn selection_key(text: &str) -> bool {
    let mut chars = text.chars();
    chars.next().is_some_and(|c| c.is_ascii_alphabetic())
        && chars.all(|c| c.is_ascii_alphanumeric() || matches!(c, '_' | '-'))
}

fn selection_value(text: &str) -> bool {
    !text.is_empty() && text.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '_' | '.' | '-'))
}

/// A catalog id as the native model and selections a session start restores.
pub fn configured_model_selection(model: &str) -> Result<(String, Vec<OptionSelection>), RuntimeError> {
    if !model.contains(['[', ']']) {
        return Ok((model.to_owned(), Vec::new()));
    }
    let invalid = || RuntimeError::new("model.invalid_configuration", format!("无法识别的模型参数：{model}"));
    let (base, rest) = model.split_once('[').ok_or_else(invalid)?;
    let pairs = rest.strip_suffix(']').ok_or_else(invalid)?;
    if base.is_empty() || base.chars().any(char::is_whitespace) || pairs.contains(['[', ']']) {
        return Err(invalid());
    }
    let mut selections: Vec<OptionSelection> = Vec::new();
    for pair in pairs.split(',') {
        let (key, value) = pair.split_once('=').ok_or_else(invalid)?;
        let id = format!("{CONFIG_OPTION_PREFIX}{key}");
        if !selection_key(key) || !selection_value(value) || selections.iter().any(|known| known.id == id) {
            return Err(invalid());
        }
        selections.push(OptionSelection { id, value: json!(value) });
    }
    Ok((base.to_owned(), selections))
}

/// Every model `engine` offers under `env`, in the engine's own order.
///
/// The only engine this build can name is pi, whose catalog the tcode adapter
/// reads (`pi --mode rpc` → `get_available_models`). A transport this build does
/// not have is refused rather than silently answered by a different one.
pub async fn list(
    engine: &EngineDescriptor,
    native: NativeTransport,
    binary: &Path,
    mut env: LaunchEnv,
    cache_dir: &Path,
) -> Result<Vec<Value>, RuntimeError> {
    let NativeTransport::Provider(provider) = native;
    if provider != ProviderKind::Pi {
        return Err(RuntimeError::unsupported(
            "this build runs the pi engine only",
        ));
    }
    if !env.env.iter().any(|(key, _)| key == "PATH") {
        env.env.push(("PATH".into(), super::binaries::launch_path(binary)?));
    }
    let source = format!("{}.model_list", engine.engine());
    let refresh = CatalogRefresh { cache_dir: Some(cache_dir.to_path_buf()), network: true };
    let listed = tokio::time::timeout(
        CATALOG_TIMEOUT,
        agent::list_models(provider, Some(binary.to_path_buf()), env, refresh),
    )
    .await
    .map_err(|_| {
        RuntimeError::retryable(
            "model_catalog.timeout",
            format!("模型目录查询超过 {} 秒", CATALOG_TIMEOUT.as_secs()),
        )
    })?
    .map_err(|e| RuntimeError::retryable("model_catalog.request_failed", e.to_string()))?;

    let models: Vec<Value> = listed.iter().map(|spec| from_spec(spec, &source)).collect();
    if models.is_empty() {
        return Err(RuntimeError::new(
            "model_catalog.empty",
            format!("{} 没有返回任何模型", engine.identity.display_name),
        ));
    }
    Ok(models)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reasoning_levels_drop_the_default_keyword_and_deduplicate() {
        let shape = reasoning(&json!(["low", "default", "low", "high"]), &json!("high"), "test");
        assert_eq!(shape["supported"], true);
        assert_eq!(shape["levels"], json!(["low", "high"]));
        assert_eq!(shape["default"], "high");
        assert_eq!(shape["kind"], "effort");
    }

    #[test]
    fn an_empty_level_set_reports_no_reasoning_support() {
        let shape = reasoning(&Value::Null, &Value::Null, "test");
        assert_eq!(shape["supported"], false);
        assert_eq!(shape["levels"], json!([]));
        assert_eq!(shape["default"], "");
    }

    #[test]
    fn a_configured_model_id_splits_into_base_and_selections() {
        let (base, selections) = configured_model_selection("pi/glm-5[effort=high,thinking=true]")
            .expect("a well-formed id decodes");
        assert_eq!(base, "pi/glm-5");
        assert_eq!(selections.len(), 2);
        assert_eq!(selections[0].id, format!("{CONFIG_OPTION_PREFIX}effort"));
        assert_eq!(selections[0].value, json!("high"));
        assert_eq!(configured_model_selection("pi/glm-5").unwrap().1.len(), 0);
    }

    #[test]
    fn malformed_configured_model_ids_are_refused() {
        for bad in ["a[b", "a[]", "[x=1]", "a[b=1,]", "a[b=1,b=2]", "a[b c=1]", "a[b=c d]"] {
            assert!(
                configured_model_selection(bad).is_err(),
                "{bad} must not decode"
            );
        }
    }
}
