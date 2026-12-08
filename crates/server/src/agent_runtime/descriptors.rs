//! One descriptor per Agent engine.
//!
//! `descriptors.json` contains the supported engines from the original backend's
//! `public_descriptor()` dump, preserving the shapes the settings and picker UI
//! were written against. [`overlay`] holds capability differences: places where
//! the runtime in this build cannot honor what the source declared. Everything
//! runtime code needs is parsed into the typed view below; the public JSON is
//! served as-is.
//!
//! Probe results remain the runtime truth for a concrete installation;
//! [`AdapterDescriptor::capabilities`] is only the declared baseline.

use agent::ProviderKind;
use serde::Deserialize;
use serde_json::Value;
use std::collections::BTreeMap;
use std::sync::OnceLock;

const SOURCE: &str = include_str!("descriptors.json");

pub const DESCRIPTOR_SCHEMA_VERSION: u32 = 1;

/// Conversation-facing autonomy contract. Adapters own the translation to their
/// engine's native permission and sandbox controls.
pub const ACCESS_SUPERVISED: &str = "supervised";
pub const ACCESS_AUTO_ACCEPT_EDITS: &str = "auto-accept-edits";
pub const ACCESS_AUTO: &str = "auto";
pub const ACCESS_FULL: &str = "full-access";

pub const SOURCE_STATIC: &str = "static";
pub const SOURCE_PROBE: &str = "probe";
pub const SOURCE_REPORTED: &str = "adapter_reported";

/// Boolean capability fields, in the order the source contract lists them.
pub const BOOL_CAPABILITY_FIELDS: &[&str] = &[
    "streaming",
    "resume",
    "steer",
    "interrupt",
    "approval",
    "user_input",
    "fork",
    "structured_output",
    "subagents",
    "skills",
    "mcp",
    "native_tool_binding",
    "acp_mcp_config",
    "agent_plugin",
    "structured_http_rpc",
    "tool_events",
    "usage_events",
    "session_persistence",
    "plan",
    "plan_mode",
    "image_input",
    "compaction",
    "context_usage",
];

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum CustomTransport {
    DroidRpc,
    KimiLocalServer,
    OmpRpcV2,
    OpenCodeV2,
    CursorSdk,
}

/// How a live session for one adapter is actually run. `None` on an adapter
/// means this build has no transport for it: callers must refuse the session
/// with a typed `capability.unsupported` rather than silently use another one.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum NativeTransport {
    /// A tcode-maintained adapter (`agent::start_session`).
    Provider(ProviderKind),
    /// The Agent Client Protocol over the engine binary's own ACP subcommand.
    Acp {
        /// Registry-style agent id reported to the UI and persisted with the session.
        agent_id: &'static str,
        /// Arguments after the binary that put it into ACP stdio mode.
        args: &'static [&'static str],
    },
    /// Muteki-owned native transport driver (`droid.rpc`, `kimi.local_server`, `omp.rpc_v2`).
    Custom(CustomTransport),
}

/// Where the engine binary comes from, highest precedence first.
#[derive(Clone, Copy, Debug, Default)]
pub struct BinarySpec {
    /// On-disk basename. Cursor's headless CLI ships as `cursor-agent`; the
    /// bare `cursor` launcher is a different tool.
    pub basename: &'static str,
    /// Operator override variable, trusted as given.
    pub env_override: &'static str,
    /// First-party install locations, highest first. `~` is expanded at
    /// resolve time. A GUI process inherits a short PATH, so these are
    /// searched before the PATH scan.
    pub known_good: &'static [&'static str],
}

#[derive(Clone, Debug, Default, Deserialize)]
#[serde(default)]
pub struct AgentCapabilities {
    pub streaming: bool,
    pub resume: bool,
    pub resume_continues_turn: bool,
    pub steer: bool,
    pub interrupt: bool,
    pub approval: bool,
    pub user_input: bool,
    pub fork: bool,
    pub structured_output: bool,
    pub subagents: bool,
    pub skills: bool,
    pub mcp: bool,
    pub native_tool_binding: bool,
    pub acp_mcp_config: bool,
    pub agent_plugin: bool,
    pub runtime_plugin_binding: bool,
    pub structured_http_rpc: bool,
    pub tool_events: bool,
    pub usage_events: bool,
    pub session_persistence: bool,
    pub plan: bool,
    pub plan_mode: bool,
    pub plan_mode_per_turn: bool,
    pub model_options_per_turn: bool,
    pub image_input: bool,
    pub supported_models: Vec<String>,
    pub supported_efforts: Vec<String>,
    pub access_modes: Vec<String>,
    pub permission_modes: Vec<String>,
    pub sandbox_modes: Vec<String>,
    pub compaction: bool,
    pub context_usage: bool,
    pub transport_kind: String,
    pub protocol_version: String,
    pub runtime_version: String,
    pub capability_source: String,
}

#[derive(Clone, Debug, Deserialize)]
pub struct AdapterDescriptor {
    pub adapter_id: String,
    pub role: String,
    pub transport_kind: String,
    #[serde(default)]
    pub legacy_aliases: Vec<String>,
    pub capabilities: AgentCapabilities,
    #[serde(default)]
    pub native_rewind: bool,
    #[serde(default)]
    pub capability_gateway: bool,
    #[serde(default)]
    pub access_mode_notes: BTreeMap<String, String>,
    #[serde(default)]
    pub scoped_model_catalog_probe: bool,
    #[serde(default)]
    pub accepts_adapter_endpoint: bool,
    #[serde(default)]
    pub accepts_launch_args: bool,
    #[serde(default)]
    pub transport_settings: Vec<Value>,
    #[serde(default)]
    pub notes: String,
    /// The session transport this build runs the adapter on, if any.
    #[serde(skip)]
    pub native: Option<NativeTransport>,
}

#[derive(Clone, Debug, Deserialize)]
pub struct ProviderIdentity {
    pub engine: String,
    pub display_name: String,
    pub support_status: String,
    pub default_adapter_id: String,
    pub cli_adapter_id: String,
    pub transport_label: String,
    /// Listed and enabled for chat without the user adding it first.
    #[serde(default)]
    pub default_enabled: bool,
}

#[derive(Clone, Debug, Default, Deserialize)]
#[serde(default)]
pub struct LoginSpec {
    pub guidance_command: String,
    pub guidance_note: String,
    pub login_argv: Vec<String>,
    pub status_probe: String,
    pub status_argv: Vec<String>,
    pub host_login_import: String,
    pub system_login_only: bool,
}

#[derive(Clone, Debug, Deserialize)]
pub struct EngineDescriptor {
    pub identity: ProviderIdentity,
    pub adapters: Vec<AdapterDescriptor>,
    #[serde(default)]
    pub login: LoginSpec,
    #[serde(skip)]
    pub binary: BinarySpec,
    /// The public descriptor, overlays applied.
    #[serde(skip)]
    public: Value,
}

impl EngineDescriptor {
    pub fn engine(&self) -> &str {
        &self.identity.engine
    }

    /// An adapter by id or legacy alias; an empty id selects the default.
    pub fn adapter(&self, adapter_id: &str) -> Option<&AdapterDescriptor> {
        let wanted = if adapter_id.is_empty() {
            self.identity.default_adapter_id.as_str()
        } else {
            adapter_id
        };
        self.adapters.iter().find(|item| {
            item.adapter_id == wanted || item.legacy_aliases.iter().any(|alias| alias == wanted)
        })
    }

    pub fn default_adapter(&self) -> &AdapterDescriptor {
        self.adapter("").expect("validated when the table is loaded")
    }

    /// The descriptor exactly as the descriptor API publishes it.
    pub fn public(&self) -> &Value {
        &self.public
    }
}

fn overlay(_descriptor: &mut Value) {}

/// The single allowed engine, and the only adapter id this build can resolve.
///
/// `pi-kernel/MANIFEST.md` records why this table is one line long: the pi-only
/// build keeps the descriptor surface minimal so that `git merge upstream/main`
/// stays cheap and `scripts/verify-single-engine.sh` has something to assert.
pub const KERNEL_ENGINE: &str = "pi";
pub const KERNEL_ADAPTER: &str = "pi.rpc";

fn native(adapter_id: &str) -> Option<NativeTransport> {
    use NativeTransport::Provider;
    Some(match adapter_id {
        "pi.rpc" => Provider(ProviderKind::Pi),
        _ => return None,
    })
}

fn binary(engine: &str) -> BinarySpec {
    // One engine, one binary. `agent_runtime::binaries::resolve` prepends the
    // kernel-owned runtime (`pi-kernel/pi-home/bin/pi`) before these fallbacks,
    // so a provisioned checkout never depends on a global `pi` install.
    match engine {
        KERNEL_ENGINE => BinarySpec {
            basename: "pi",
            env_override: "MUTEKI_PI_BIN",
            known_good: &["~/.local/bin/pi", "/opt/homebrew/bin/pi", "/usr/local/bin/pi"],
        },
        other => panic!("engine {other} has no binary resolution: this build runs pi only"),
    }
}

fn load() -> Vec<EngineDescriptor> {
    let source: Vec<Value> = serde_json::from_str(SOURCE).expect("descriptors.json is valid JSON");
    let mut seen = std::collections::BTreeSet::new();
    source
        .into_iter()
        .map(|mut public| {
            overlay(&mut public);
            let mut descriptor: EngineDescriptor =
                serde_json::from_value(public.clone()).expect("descriptor matches the typed view");
            descriptor.binary = binary(descriptor.engine());
            for adapter in &mut descriptor.adapters {
                adapter.native = native(&adapter.adapter_id);
                for key in std::iter::once(&adapter.adapter_id).chain(adapter.legacy_aliases.iter()) {
                    assert!(seen.insert(key.clone()), "duplicate adapter id {key}");
                }
            }
            assert!(
                descriptor.adapter("").is_some(),
                "engine {} declares a missing default adapter",
                descriptor.engine()
            );
            descriptor.public = public;
            descriptor
        })
        .collect()
}

/// Every declared engine, in the order provider lists present them.
pub fn all() -> &'static [EngineDescriptor] {
    static TABLE: OnceLock<Vec<EngineDescriptor>> = OnceLock::new();
    TABLE.get_or_init(load)
}

pub fn engine_ids() -> Vec<&'static str> {
    all().iter().map(EngineDescriptor::engine).collect()
}

pub fn find(engine: &str) -> Option<&'static EngineDescriptor> {
    let engine = engine.trim().to_ascii_lowercase();
    all().iter().find(|item| item.identity.engine == engine)
}

/// Resolve an adapter id (or a bare engine id) to its engine and adapter.
pub fn for_adapter(adapter_id: &str) -> Option<(&'static EngineDescriptor, &'static AdapterDescriptor)> {
    let wanted = adapter_id.trim();
    if !wanted.is_empty() {
        for descriptor in all() {
            if let Some(adapter) = descriptor.adapter(wanted) {
                return Some((descriptor, adapter));
            }
        }
    }
    let descriptor = find(wanted)?;
    Some((descriptor, descriptor.default_adapter()))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn differences(path: String, source: &Value, public: &Value, out: &mut Vec<String>) {
        match (source, public) {
            (Value::Object(a), Value::Object(b)) => {
                for key in a.keys().chain(b.keys().filter(|key| !a.contains_key(*key))) {
                    let next = format!("{path}.{key}");
                    match (a.get(key), b.get(key)) {
                        (Some(x), Some(y)) => differences(next, x, y, out),
                        _ => out.push(next),
                    }
                }
            }
            (Value::Array(a), Value::Array(b)) if a.len() == b.len() => {
                for (x, y) in a.iter().zip(b) {
                    let label = x["adapter_id"].as_str().map(str::to_owned).unwrap_or_default();
                    differences(format!("{path}[{label}]"), x, y, out);
                }
            }
            _ if source != public => out.push(path),
            _ => {}
        }
    }

    #[test]
    fn public_descriptors_are_the_source_except_for_declared_overlays() {
        let source: Vec<Value> = serde_json::from_str(SOURCE).unwrap();
        assert_eq!(source.len(), all().len());
        let mut found = Vec::new();
        for (raw, descriptor) in source.iter().zip(all()) {
            differences(descriptor.engine().to_owned(), raw, descriptor.public(), &mut found);
        }
        assert!(found.is_empty(), "unexpected descriptor overlays: {found:?}");
    }

    /// The pi-only guard.
    ///
    /// This is the tripwire for `git merge upstream/main`: if an upstream merge
    /// ever reintroduces another engine into the catalog, this test fails loudly
    /// instead of the build silently regaining a second entry point. See
    /// `pi-kernel/MANIFEST.md` (G1) and `pi-kernel/scripts/verify-single-engine.sh`.
    #[test]
    fn the_catalog_declares_exactly_one_engine() {
        assert_eq!(engine_ids(), vec![KERNEL_ENGINE], "this build runs pi only");
    }

    #[test]
    fn every_engine_resolves_its_default_adapter() {
        let descriptor = find(KERNEL_ENGINE).expect("pi is declared");
        let default = descriptor.default_adapter();
        assert_eq!(default.adapter_id, descriptor.identity.default_adapter_id);
        assert_eq!(default.adapter_id, KERNEL_ADAPTER);
        assert_eq!(default.role, "default");
    }

    #[test]
    fn a_bare_engine_id_selects_the_default_adapter() {
        let (engine, adapter) = for_adapter(KERNEL_ENGINE).expect("engine resolves");
        assert_eq!(engine.engine(), KERNEL_ENGINE);
        assert_eq!(adapter.adapter_id, KERNEL_ADAPTER);
        assert!(for_adapter("").is_none());
    }

    #[test]
    fn the_only_adapter_declares_the_internal_pi_transport() {
        let descriptor = find(KERNEL_ENGINE).expect("pi is declared");
        assert_eq!(
            descriptor.default_adapter().native,
            Some(NativeTransport::Provider(ProviderKind::Pi))
        );
    }

    #[test]
    fn removed_engines_no_longer_resolve() {
        for engine in [
            "codex", "claude", "cursor", "grok", "opencode", "kimi", "omp", "devin", "droid", "agy",
        ] {
            assert!(find(engine).is_none(), "{engine} must not be declared");
            assert!(!engine_ids().contains(&engine));
        }
        for adapter_id in [
            "codex.app_server",
            "claude.sdk",
            "cursor.sdk",
            "cursor.acp",
            "grok.acp",
            "opencode.server",
            "kimi.acp",
            "kimi.local_server",
            "omp.acp",
            "omp.rpc_v2",
            "devin.acp",
            "droid.rpc",
            "droid.acp",
            "agy.acp",
        ] {
            assert!(for_adapter(adapter_id).is_none(), "{adapter_id} must not resolve");
            assert!(native(adapter_id).is_none(), "{adapter_id} must have no transport");
        }
        assert!(find("zcode").is_none());
        assert!(for_adapter("cli.zcode").is_none());
    }

    #[test]
    fn every_runnable_adapter_is_declared() {
        let declared: Vec<_> = all()
            .iter()
            .flat_map(|descriptor| descriptor.adapters.iter())
            .filter(|adapter| adapter.native.is_some())
            .map(|adapter| adapter.adapter_id.as_str())
            .collect();
        assert_eq!(declared, vec![KERNEL_ADAPTER], "{declared:?}");
    }

    #[test]
    fn the_kernel_engine_resolves_the_pi_binary() {
        let spec = binary(KERNEL_ENGINE);
        assert_eq!(spec.basename, "pi");
        assert_eq!(spec.env_override, "MUTEKI_PI_BIN");
    }
}
