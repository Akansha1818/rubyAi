import Foundation
import Combine

class CursorAnimator: ObservableObject {
    @Published var currentX: CGFloat = -100
    @Published var currentY: CGFloat = -100
    @Published var isVisible: Bool = false
    @Published var stepText: String = ""
    @Published var pulseScale: CGFloat = 0
    @Published var isError: Bool = false

    private var pulseTimer: Timer?
    private var errorTimer: Timer?

    init() {
        startPulse()
    }

    func animateTo(point: CGPoint, label: String = "") {
        DispatchQueue.main.async { [weak self] in
            guard let self = self else { return }
            self.isVisible = true
            self.isError = false
            self.currentX = point.x
            self.currentY = point.y
            if !label.isEmpty {
                self.stepText = label
            }
        }
    }

    func showStep(text: String, near point: CGPoint) {
        DispatchQueue.main.async { [weak self] in
            guard let self = self else { return }
            self.isVisible = true
            self.stepText = text
            self.currentX = point.x
            self.currentY = point.y
        }
    }

    func showError(message: String) {
        DispatchQueue.main.async { [weak self] in
            guard let self = self else { return }
            self.isError = true
            self.stepText = message

            self.errorTimer?.invalidate()
            self.errorTimer = Timer.scheduledTimer(withTimeInterval: 3.0, repeats: false) { [weak self] _ in
                self?.isError = false
            }
        }
    }

    func hide() {
        DispatchQueue.main.async { [weak self] in
            guard let self = self else { return }
            self.isVisible = false
            self.stepText = ""
        }
    }

    private func startPulse() {
        pulseTimer = Timer.scheduledTimer(withTimeInterval: 1.0 / 30.0, repeats: true) { [weak self] _ in
            guard let self = self else { return }
            let time = Date().timeIntervalSince1970
            DispatchQueue.main.async {
                self.pulseScale = CGFloat((sin(time * 3.0) + 1.0) / 2.0)
            }
        }
    }

    deinit {
        pulseTimer?.invalidate()
        errorTimer?.invalidate()
    }
}
