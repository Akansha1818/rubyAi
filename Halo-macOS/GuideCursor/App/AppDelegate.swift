import Cocoa
import SwiftUI

class AppDelegate: NSObject, NSApplicationDelegate {
    private var statusItem: NSStatusItem!
    private var overlayWindow: OverlayWindow?
    private var voiceInput: VoiceInputManager?
    private var voiceOutput: VoiceOutputManager?
    private var commandHandler: CommandHandler?
    private var onboardingWindow: NSWindow?
    private var hasCompletedOnboarding = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        // Hide dock icon — app lives in menu bar
        NSApp.setActivationPolicy(.accessory)

        setupStatusBar()
        checkPermissionsAndStart()
    }

    // MARK: - Status Bar

    private func setupStatusBar() {
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)

        if let button = statusItem.button {
            button.image = NSImage(systemSymbolName: "cursorarrow.rays", accessibilityDescription: "Halo")
            button.image?.size = NSSize(width: 18, height: 18)
        }

        let menu = NSMenu()
        menu.addItem(NSMenuItem(title: "Halo", action: nil, keyEquivalent: ""))
        menu.addItem(NSMenuItem.separator())
        menu.addItem(NSMenuItem(title: "Start Listening", action: #selector(startListening), keyEquivalent: "l"))
        menu.addItem(NSMenuItem(title: "Stop Listening", action: #selector(stopListening), keyEquivalent: "s"))
        menu.addItem(NSMenuItem.separator())
        menu.addItem(NSMenuItem(title: "Quit", action: #selector(quitApp), keyEquivalent: "q"))
        statusItem.menu = menu
    }

    // MARK: - Permissions & Onboarding

    private func checkPermissionsAndStart() {
        let accessibilityGranted = AXIsProcessTrusted()

        if !accessibilityGranted || !hasCompletedOnboarding {
            showOnboarding()
        } else {
            initializeApp()
        }
    }

    private func showOnboarding() {
        let onboardingView = OnboardingView(onComplete: { [weak self] in
            self?.onboardingWindow?.close()
            self?.onboardingWindow = nil
            self?.hasCompletedOnboarding = true
            self?.initializeApp()
        })

        let window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 500, height: 400),
            styleMask: [.titled, .closable],
            backing: .buffered,
            defer: false
        )
        window.contentView = NSHostingView(rootView: onboardingView)
        window.center()
        window.title = "Welcome to Halo"
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        onboardingWindow = window
    }

    // MARK: - App Initialization

    private func initializeApp() {
        voiceOutput = VoiceOutputManager()
        let backendClient = BackendClient()

        overlayWindow = OverlayWindow()

        commandHandler = CommandHandler(
            overlay: overlayWindow!,
            voiceOutput: voiceOutput!,
            backendClient: backendClient
        )

        voiceInput = VoiceInputManager { [weak self] transcript in
            self?.commandHandler?.handleTranscript(transcript)
        }

        startListening()
    }

    // MARK: - Actions

    @objc private func startListening() {
        voiceInput?.start()
    }

    @objc private func stopListening() {
        voiceInput?.stop()
        overlayWindow?.hideOverlay()
    }

    @objc private func quitApp() {
        voiceInput?.stop()
        NSApp.terminate(nil)
    }
}
