import Foundation
import CoreGraphics

struct ParseCommandResponse: Codable {
    let intent: String
    let target: String
}

struct StepsResponse: Codable {
    let steps: [String]
    let target_elements: [String]
}

class CommandHandler {
    private let overlay: OverlayWindow
    private let voiceOutput: VoiceOutputManager
    private let backendClient: BackendClient
    private let visionClient: VisionClient
    private let appDetector = ActiveAppDetector()
    private let fuzzyMatcher = FuzzyMatcher()

    private var currentSteps: [String] = []
    private var currentTargets: [String] = []
    private var currentStepIndex = 0

    init(overlay: OverlayWindow, voiceOutput: VoiceOutputManager, backendClient: BackendClient) {
        self.overlay = overlay
        self.voiceOutput = voiceOutput
        self.backendClient = backendClient
        self.visionClient = VisionClient(backendClient: backendClient)
    }

    func handleTranscript(_ transcript: String) {
        Task {
            await processCommand(transcript)
        }
    }

    private func processCommand(_ transcript: String) async {
        let activeApp = appDetector.getActiveApp()

        do {
            let parsed: ParseCommandResponse = try await backendClient.post(
                endpoint: "/api/parse-command",
                body: ["transcript": transcript, "active_app": activeApp.appName]
            )

            switch parsed.intent {
            case "stop":
                DispatchQueue.main.async { self.overlay.hideOverlay() }
                currentSteps = []
                currentStepIndex = 0
                voiceOutput.speak("Stopping guidance.")

            case "next":
                await advanceStep()

            case "retry":
                await executeCurrentStep()

            case "describe":
                let elements = try await visionClient.detectElements(activeApp: activeApp.appName)
                let labels = elements.prefix(10).map { $0.label }
                let desc = labels.isEmpty ? "I couldn't identify any elements." : "I can see: \(labels.joined(separator: ", "))"
                voiceOutput.speak(desc)

            case "guide":
                let result: StepsResponse = try await backendClient.post(
                    endpoint: "/api/steps",
                    body: ["app_name": activeApp.appName, "command": parsed.target]
                )
                currentSteps = result.steps
                currentTargets = result.target_elements
                currentStepIndex = 0
                if !currentSteps.isEmpty {
                    voiceOutput.speak("I'll guide you through \(currentSteps.count) steps.")
                    await executeCurrentStep()
                } else {
                    voiceOutput.speak("I couldn't figure out the steps for that.")
                }

            case "navigate":
                let elements = try await visionClient.detectElements(activeApp: activeApp.appName)
                if let matched = fuzzyMatcher.findElement(target: parsed.target, in: elements) {
                    let cx = CGFloat(matched.x + matched.width / 2)
                    let cy = CGFloat(matched.y + matched.height / 2)
                    DispatchQueue.main.async {
                        self.overlay.animateCursor(to: CGPoint(x: cx, y: cy), label: matched.label)
                    }
                    voiceOutput.speak("Here's \(matched.label).")
                } else {
                    DispatchQueue.main.async {
                        self.overlay.showError(message: "Couldn't find \(parsed.target). Try scrolling.")
                    }
                    voiceOutput.speak("I couldn't find \(parsed.target). Try scrolling or rephrasing.")
                }

            default:
                voiceOutput.speak("I didn't understand that command.")
            }
        } catch {
            print("[command] Error: \(error)")
            voiceOutput.speak("Something went wrong. Please try again.")
        }
    }

    private func advanceStep() async {
        currentStepIndex += 1
        if currentStepIndex >= currentSteps.count {
            DispatchQueue.main.async { self.overlay.hideOverlay() }
            voiceOutput.speak("All steps complete!")
            currentStepIndex = 0
            return
        }
        await executeCurrentStep()
    }

    private func executeCurrentStep() async {
        guard currentStepIndex < currentSteps.count else { return }

        let stepText = currentSteps[currentStepIndex]
        let targetName = currentStepIndex < currentTargets.count ? currentTargets[currentStepIndex] : ""
        let activeApp = appDetector.getActiveApp()

        voiceOutput.speak("Step \(currentStepIndex + 1): \(stepText)")

        if !targetName.isEmpty {
            do {
                let elements = try await visionClient.detectElements(activeApp: activeApp.appName)
                if let matched = fuzzyMatcher.findElement(target: targetName, in: elements) {
                    let cx = CGFloat(matched.x + matched.width / 2)
                    let cy = CGFloat(matched.y + matched.height / 2)
                    DispatchQueue.main.async {
                        self.overlay.animateCursor(to: CGPoint(x: cx, y: cy), label: stepText)
                    }
                    return
                }
            } catch {
                print("[command] Vision error during step: \(error)")
            }
        }

        DispatchQueue.main.async {
            self.overlay.showStep(text: stepText, near: CGPoint(x: 200, y: 200))
        }
    }
}
