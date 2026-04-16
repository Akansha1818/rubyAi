import SwiftUI

struct HaloOverlayView: View {
    @ObservedObject var animator: CursorAnimator

    var body: some View {
        ZStack {
            // Transparent background
            Color.clear

            if animator.isVisible {
                // Guide cursor triangle
                HaloCursorShape(isError: animator.isError)
                    .position(x: animator.currentX, y: animator.currentY)
                    .scaleEffect(1.0 + animator.pulseScale * 0.15)
                    .opacity(0.7 + animator.pulseScale * 0.3)
                    .animation(.interpolatingSpring(stiffness: 80, damping: 12), value: animator.currentX)
                    .animation(.interpolatingSpring(stiffness: 80, damping: 12), value: animator.currentY)

                // Step label
                if !animator.stepText.isEmpty {
                    StepLabelView(text: animator.stepText)
                        .position(
                            x: min(max(animator.currentX + 40, 160), NSScreen.main?.frame.width ?? 1920 - 160),
                            y: animator.currentY + 40
                        )
                        .transition(.opacity.combined(with: .offset(y: 5)))
                        .animation(.easeInOut(duration: 0.3), value: animator.stepText)
                }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

struct HaloCursorShape: View {
    let isError: Bool

    var cursorColor: Color {
        isError ? Color(red: 1.0, green: 0.24, blue: 0.24) : Color(red: 0, green: 1.0, blue: 1.0)
    }

    var body: some View {
        Canvas { context, size in
            let cx = size.width / 2
            let cy = size.height / 2
            let s: CGFloat = 20

            var path = Path()
            path.move(to: CGPoint(x: cx, y: cy - s))
            path.addLine(to: CGPoint(x: cx + s * 0.7, y: cy + s * 0.5))
            path.addLine(to: CGPoint(x: cx - s * 0.1, y: cy + s * 0.2))
            path.closeSubpath()

            // Glow
            context.addFilter(.shadow(color: cursorColor.opacity(0.8), radius: 12))
            context.fill(path, with: .color(cursorColor))

            // Inner dot
            let dotRect = CGRect(x: cx + s * 0.1, y: cy - s * 0.15, width: 5, height: 5)
            context.fill(Path(ellipseIn: dotRect), with: .color(.white))
        }
        .frame(width: 60, height: 60)
    }
}
