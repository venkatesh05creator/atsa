import XCTest
@testable import AstaMacCore

private struct MockPermissions: PermissionChecking {
    let screen: Bool
    let ax: Bool
    func hasScreenCapturePermission() -> Bool { screen }
    func hasAccessibilityPermission() -> Bool { ax }
}

final class AstaMacCoreTests: XCTestCase {
    func testPermissionRevocationFailsClosed() {
        let capture = ScreenCaptureClient(permissions: MockPermissions(screen: false, ax: true))
        XCTAssertThrowsError(try capture.ensureAuthorized())

        let input = MacInputController(permissions: MockPermissions(screen: true, ax: false))
        XCTAssertThrowsError(try input.validateAndExecute(actionType: "CLICK_ELEMENT"))
    }

    func testSecureTextFieldIsRedacted() {
        let node = MacUiNode(title: "my-secret", role: "AXTextField", isSecureTextField: true)
        XCTAssertEqual(node.title, "[REDACTED_PASSWORD_FIELD]")
        XCTAssertTrue(node.children.isEmpty)
    }

    func testUnsupportedActionRejected() {
        let input = MacInputController(permissions: MockPermissions(screen: true, ax: true))
        XCTAssertThrowsError(try input.validateAndExecute(actionType: "UNSUPPORTED_OP"))
    }
}
