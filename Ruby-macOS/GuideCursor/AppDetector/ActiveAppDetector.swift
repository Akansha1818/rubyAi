import Cocoa
import ApplicationServices

struct ActiveApp {
    let appName: String
    let windowTitle: String
}

class ActiveAppDetector {
    func getActiveApp() -> ActiveApp {
        let frontApp = NSWorkspace.shared.frontmostApplication
        let appName = frontApp?.localizedName ?? "Unknown"
        let windowTitle = getWindowTitle() ?? appName

        return ActiveApp(appName: appName, windowTitle: windowTitle)
    }

    private func getWindowTitle() -> String? {
        let systemWide = AXUIElementCreateSystemWide()
        var focusedApp: AnyObject?

        guard AXUIElementCopyAttributeValue(systemWide, kAXFocusedApplicationAttribute as CFString, &focusedApp) == .success else {
            return nil
        }

        var focusedWindow: AnyObject?
        guard AXUIElementCopyAttributeValue(focusedApp as! AXUIElement, kAXFocusedWindowAttribute as CFString, &focusedWindow) == .success else {
            return nil
        }

        var title: AnyObject?
        guard AXUIElementCopyAttributeValue(focusedWindow as! AXUIElement, kAXTitleAttribute as CFString, &title) == .success else {
            return nil
        }

        return title as? String
    }
}
