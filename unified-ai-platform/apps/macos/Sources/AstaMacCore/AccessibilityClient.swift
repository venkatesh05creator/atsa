import Foundation

public struct MacUiNode: Equatable {
    public let title: String
    public let role: String
    public let isSecureTextField: Bool
    public let children: [MacUiNode]

    public init(title: String, role: String, isSecureTextField: Bool, children: [MacUiNode] = []) {
        self.title = isSecureTextField ? "[REDACTED_PASSWORD_FIELD]" : title
        self.role = role
        self.isSecureTextField = isSecureTextField
        self.children = isSecureTextField ? [] : children
    }
}

public final class AccessibilityClient {
    private let permissions: PermissionChecking

    public init(permissions: PermissionChecking) {
        self.permissions = permissions
    }

    public func ensureAuthorized() throws {
        guard permissions.hasAccessibilityPermission() else {
            throw MacClientError.permissionDenied("Accessibility permission not granted.")
        }
    }
}
