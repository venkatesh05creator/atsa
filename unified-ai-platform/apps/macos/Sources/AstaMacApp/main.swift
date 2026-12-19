import Foundation
import AstaMacCore

@main
struct AstaMacApp {
    static func main() {
        let perms = MacPermissionManager()
        print("ASTA macOS Client (Protocol \(supportedProtocolVersion))")
        print("ScreenRecording=\(perms.hasScreenCapturePermission()) Accessibility=\(perms.hasAccessibilityPermission())")
    }
}
