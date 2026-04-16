import SwiftUI
import AVFoundation
import Speech

struct OnboardingView: View {
    let onComplete: () -> Void

    @State private var currentStep = 0
    @State private var micGranted = false
    @State private var speechGranted = false
    @State private var screenGranted = false
    @State private var accessibilityGranted = false

    private let steps = [
        PermissionStep(
            title: "Microphone Access",
            description: "Halo needs your microphone to hear voice commands.",
            icon: "mic.fill"
        ),
        PermissionStep(
            title: "Speech Recognition",
            description: "Halo uses on-device speech recognition to understand your commands.",
            icon: "waveform"
        ),
        PermissionStep(
            title: "Screen Recording",
            description: "Halo captures your screen to identify UI elements and guide you.",
            icon: "rectangle.dashed.badge.record"
        ),
        PermissionStep(
            title: "Accessibility",
            description: "Halo needs accessibility access to detect active windows.",
            icon: "accessibility"
        ),
    ]

    var body: some View {
        VStack(spacing: 24) {
            Text("Welcome to Halo")
                .font(.system(size: 28, weight: .bold))
                .padding(.top, 24)

            Text("Your AI cursor guide needs a few permissions to work.")
                .font(.body)
                .foregroundColor(.secondary)

            if currentStep < steps.count {
                let step = steps[currentStep]
                VStack(spacing: 16) {
                    Image(systemName: step.icon)
                        .font(.system(size: 48))
                        .foregroundColor(.cyan)

                    Text(step.title)
                        .font(.title2.bold())

                    Text(step.description)
                        .font(.body)
                        .foregroundColor(.secondary)
                        .multilineTextAlignment(.center)
                        .padding(.horizontal, 32)
                }
                .frame(height: 180)

                Button(action: requestCurrentPermission) {
                    Text("Grant \(step.title)")
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(.borderedProminent)
                .tint(.cyan)
                .padding(.horizontal, 48)
            } else {
                VStack(spacing: 16) {
                    Image(systemName: "checkmark.circle.fill")
                        .font(.system(size: 48))
                        .foregroundColor(.green)

                    Text("All set!")
                        .font(.title2.bold())

                    Text("Say \"Halo\" followed by your command to get started.")
                        .font(.body)
                        .foregroundColor(.secondary)
                }
                .frame(height: 180)

                Button("Get Started") {
                    onComplete()
                }
                .buttonStyle(.borderedProminent)
                .tint(.cyan)
                .padding(.horizontal, 48)
            }

            // Progress dots
            HStack(spacing: 8) {
                ForEach(0..<steps.count + 1, id: \.self) { i in
                    Circle()
                        .fill(i <= currentStep ? Color.cyan : Color.gray.opacity(0.3))
                        .frame(width: 8, height: 8)
                }
            }
            .padding(.bottom, 24)
        }
        .frame(width: 500, height: 400)
        .onAppear {
            accessibilityGranted = AXIsProcessTrusted()
        }
    }

    private func requestCurrentPermission() {
        switch currentStep {
        case 0:
            AVCaptureDevice.requestAccess(for: .audio) { granted in
                DispatchQueue.main.async {
                    micGranted = granted
                    currentStep += 1
                }
            }
        case 1:
            SFSpeechRecognizer.requestAuthorization { status in
                DispatchQueue.main.async {
                    speechGranted = status == .authorized
                    currentStep += 1
                }
            }
        case 2:
            // Screen recording permission is requested when first capture happens
            // Just move forward
            screenGranted = true
            currentStep += 1
        case 3:
            if !AXIsProcessTrusted() {
                // Open System Settings > Privacy > Accessibility
                let url = URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility")!
                NSWorkspace.shared.open(url)
            }
            accessibilityGranted = true
            currentStep += 1
        default:
            break
        }
    }
}

struct PermissionStep {
    let title: String
    let description: String
    let icon: String
}
