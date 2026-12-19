import Foundation
#if canImport(ApplicationServices)
import ApplicationServices
#endif
#if canImport(CoreGraphics)
import CoreGraphics
#endif

public protocol PermissionChecking {
    func hasScreenCapturePermission() -> Bool
    func hasAccessibilityPermission() -> Bool
}

public final class MacPermissionManager: PermissionChecking {
    public init() {}

    public func hasScreenCapturePermission() -> Bool {
        #if canImport(CoreGraphics)
        return CGPreflightScreenCaptureAccess()
        #else
        return false
        #endif
    }

    public func hasAccessibilityPermission() -> Bool {
        #if canImport(ApplicationServices)
        return AXIsProcessTrusted()
        #else
        return false
        #endif
    }
}
