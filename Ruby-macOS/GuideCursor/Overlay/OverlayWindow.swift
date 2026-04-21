import Cocoa
import SwiftUI

class OverlayWindow: NSWindow {
    private var cursorAnimator: CursorAnimator
    private var hostingView: NSHostingView<HaloOverlayView>?

    init() {
        self.cursorAnimator = CursorAnimator()

        let screen = NSScreen.main ?? NSScreen.screens.first!
        super.init(
            contentRect: screen.frame,
            styleMask: .borderless,
            backing: .buffered,
            defer: false
        )

        self.level = .screenSaver
        self.isOpaque = false
        self.backgroundColor = .clear
        self.ignoresMouseEvents = true
        self.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        self.hasShadow = false

        let overlayView = HaloOverlayView(animator: cursorAnimator)
        let hosting = NSHostingView(rootView: overlayView)
        hosting.frame = screen.frame
        self.contentView = hosting
        self.hostingView = hosting
    }

    func showOverlay() {
        self.orderFront(nil)
    }

    func hideOverlay() {
        cursorAnimator.hide()
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { [weak self] in
            self?.orderOut(nil)
        }
    }

    func animateCursor(to point: CGPoint, label: String = "") {
        showOverlay()
        cursorAnimator.animateTo(point: point, label: label)
    }

    func showStep(text: String, near point: CGPoint) {
        showOverlay()
        cursorAnimator.showStep(text: text, near: point)
    }

    func showError(message: String) {
        cursorAnimator.showError(message: message)
    }
}
