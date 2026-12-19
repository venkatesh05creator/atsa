//! Shared protocol definitions, strict deserialization, and canonical SHA-256 digesting.

use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};
use sha2::{Digest, Sha256};

pub const SUPPORTED_PROTOCOL_VERSION: &str = "1.0.0";

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum MessageType {
    AuthHello,
    AuthAck,
    TaskSubmit,
    TaskStateUpdate,
    ActionPropose,
    ActionApproval,
    ActionResult,
    EmergencyStop,
    DeviceRegister,
    Heartbeat,
    Error,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum ActionType {
    InspectScreen,
    GetActiveWindow,
    ReadAccessibilityTree,
    ClickElement,
    ClickCoordinate,
    TypeText,
    Scroll,
    PressKey,
    OpenApplication,
    SwitchWindow,
    CaptureScreenRegion,
    WaitForState,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum RiskCategory {
    ReadOnly,
    LowImpact,
    HighImpact,
    MandatoryApproval,
    Forbidden,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum ApprovalStatus {
    Pending,
    NotRequired,
    Approved,
    Denied,
    Expired,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ExecutionMode {
    DryRun,
    Live,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct PermissionContext {
    pub granted_scopes: Vec<String>,
    pub screen_capture_authorized: bool,
    pub input_authorized: bool,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ActionRequest {
    pub action_id: String,
    pub session_id: String,
    pub device_id: String,
    pub protocol_version: String,
    pub action_type: ActionType,
    pub target_application: Option<String>,
    pub target_window: Option<String>,
    pub target_element: Option<String>,
    pub parameters: Map<String, Value>,
    pub permission_context: PermissionContext,
    pub risk_category: RiskCategory,
    pub approval_status: ApprovalStatus,
    pub expiry: String,
    pub correlation_id: String,
    pub execution_mode: ExecutionMode,
    pub action_digest: String,
    #[serde(default)]
    pub mandatory_approval_reason: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct MessageEnvelope {
    pub message_id: String,
    pub protocol_version: String,
    pub message_type: MessageType,
    pub session_id: String,
    pub device_id: String,
    pub correlation_id: String,
    pub timestamp: String,
    pub payload: Value,
}

fn sort_json_value(v: &Value) -> Value {
    match v {
        Value::Object(map) => {
            let mut keys: Vec<&String> = map.keys().collect();
            keys.sort();
            let mut sorted = Map::new();
            for k in keys {
                sorted.insert(k.clone(), sort_json_value(&map[k]));
            }
            Value::Object(sorted)
        }
        Value::Array(arr) => Value::Array(arr.iter().map(sort_json_value).collect()),
        other => other.clone(),
    }
}

/// Compute canonical SHA-256 action_digest matching Python `compute_action_digest`.
pub fn compute_action_digest(action: &ActionRequest) -> Result<String, serde_json::Error> {
    let expiry_norm = if let Some(stripped) = action.expiry.strip_suffix('Z') {
        format!("{stripped}+00:00")
    } else {
        action.expiry.clone()
    };

    let mut canonical = Map::new();
    canonical.insert("action_id".into(), Value::String(action.action_id.clone()));
    canonical.insert("action_type".into(), serde_json::to_value(&action.action_type)?);
    canonical.insert("device_id".into(), Value::String(action.device_id.clone()));
    canonical.insert("execution_mode".into(), serde_json::to_value(&action.execution_mode)?);
    canonical.insert("expiry".into(), Value::String(expiry_norm));
    canonical.insert(
        "mandatory_approval_reason".into(),
        match &action.mandatory_approval_reason {
            Some(r) => Value::String(r.clone()),
            None => Value::Null,
        },
    );
    canonical.insert(
        "parameters".into(),
        sort_json_value(&Value::Object(action.parameters.clone())),
    );
    canonical.insert(
        "protocol_version".into(),
        Value::String(action.protocol_version.clone()),
    );
    canonical.insert(
        "risk_category".into(),
        serde_json::to_value(&action.risk_category)?,
    );
    canonical.insert("session_id".into(), Value::String(action.session_id.clone()));
    canonical.insert(
        "target_application".into(),
        match &action.target_application {
            Some(s) => Value::String(s.clone()),
            None => Value::Null,
        },
    );
    canonical.insert(
        "target_element".into(),
        match &action.target_element {
            Some(s) => Value::String(s.clone()),
            None => Value::Null,
        },
    );
    canonical.insert(
        "target_window".into(),
        match &action.target_window {
            Some(s) => Value::String(s.clone()),
            None => Value::Null,
        },
    );

    let serialized = serde_json::to_string(&Value::Object(canonical))?;
    let mut hasher = Sha256::new();
    hasher.update(serialized.as_bytes());
    let digest = hasher.finalize();
    Ok(digest.iter().map(|b| format!("{b:02x}")).collect())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rejects_unknown_envelope_field() {
        let raw = r#"{
            "message_id": "11111111-1111-1111-1111-111111111111",
            "protocol_version": "1.0.0",
            "message_type": "HEARTBEAT",
            "session_id": "s-1",
            "device_id": "d-1",
            "correlation_id": "c-1",
            "timestamp": "2026-12-16T00:00:00Z",
            "payload": {},
            "bypass_policy": true
        }"#;
        let parsed: Result<MessageEnvelope, _> = serde_json::from_str(raw);
        assert!(parsed.is_err());
    }
}
