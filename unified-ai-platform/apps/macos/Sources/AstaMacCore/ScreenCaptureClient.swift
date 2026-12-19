import Foundation
#if canImport(ScreenCaptureKit)
import ScreenCaptureKit
#endif

public final class ScreenCaptureClient {
    private let permissions: PermissionChecking

    public init(permissions: PermissionChecking) {
        self.permissions = permissions
    }

    public func ensureAuthorized() throws {
        guard permissions.hasScreenCapturePermission() else {
            throw MacClientError.permissionDenied("Screen Recording permission not granted (SEC_007).")
        }
    }

    @available(macOS 13.0, *)
    public func listShareableDisplayCount() async throws -> Int {
        try ensureAuthorized()
        #if canImport(ScreenCaptureKit)
        let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)
        return content.displays.count
        #else
        return 0
        #endif
    }
}
