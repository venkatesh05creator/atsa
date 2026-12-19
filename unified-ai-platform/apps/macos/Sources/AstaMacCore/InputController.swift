import Foundation

public final class MacInputController {
    private let permissions: PermissionChecking
    public private(set) var emergencyStopped: Bool = false

    public init(permissions: PermissionChecking) {
        self.permissions = permissions
    }

    public func triggerEmergencyStop() {
        emergencyStopped = true
    }

    public func validateAndExecute(actionType: String, dryRun: Bool = true) throws -> String {
        if emergencyStopped {
            throw MacClientError.emergencyStopped
        }
        guard macOSSupportedActions.contains(actionType) else {
            throw MacClientError.unsupportedAction(actionType)
        }
        guard permissions.hasAccessibilityPermission() else {
            throw MacClientError.permissionDenied("Accessibility permission required for input.")
        }
        return dryRun ? "SIMULATED_OK:\(actionType)" : "EXECUTED:\(actionType)"
    }
}
