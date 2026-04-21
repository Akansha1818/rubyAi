import Foundation

struct UIElement: Codable {
    let label: String
    let x: Int
    let y: Int
    let width: Int
    let height: Int
}

struct VisionResponse: Codable {
    let elements: [UIElement]
}

class VisionClient {
    private let backendClient: BackendClient

    init(backendClient: BackendClient) {
        self.backendClient = backendClient
    }

    /// Capture screen and send to backend for UI element detection.
    func detectElements(activeApp: String) async throws -> [UIElement] {
        let screenshot = try await ScreenCapture.captureScreen()
        let response: VisionResponse = try await backendClient.post(
            endpoint: "/api/vision",
            body: ["screenshot_base64": screenshot, "active_app": activeApp]
        )
        return response.elements
    }
}
