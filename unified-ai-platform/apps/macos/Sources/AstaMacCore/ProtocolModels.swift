import Foundation

public let supportedProtocolVersion = "1.0.0"

public let macOSSupportedActions: [String] = [
    "INSPECT_SCREEN",
    "GET_ACTIVE_WINDOW",
    "READ_ACCESSIBILITY_TREE",
    "CLICK_ELEMENT",
    "CLICK_COORDINATE",
    "TYPE_TEXT",
    "SCROLL",
    "PRESS_KEY",
    "CAPTURE_SCREEN_REGION",
    "WAIT_FOR_STATE",
]

public struct MessageEnvelope: Codable, Equatable {
    public let message_id: String
    public let protocol_version: String
    public let message_type: String
    public let session_id: String
    public let device_id: String
    public let correlation_id: String
    public let timestamp: String
    public let payload: [String: String]

    public init(
        message_id: String = UUID().uuidString,
        protocol_version: String = supportedProtocolVersion,
        message_type: String,
        session_id: String,
        device_id: String,
        correlation_id: String = UUID().uuidString,
        timestamp: String = ISO8601DateFormatter().string(from: Date()),
        payload: [String: String]
    ) {
        self.message_id = message_id
        self.protocol_version = protocol_version
        self.message_type = message_type
        self.session_id = session_id
        self.device_id = device_id
        self.correlation_id = correlation_id
        self.timestamp = timestamp
        self.payload = payload
    }
}

public enum MacClientError: Error, Equatable {
    case permissionDenied(String)
    case unsupportedAction(String)
    case emergencyStopped
    case insecureRemoteUrl
}
