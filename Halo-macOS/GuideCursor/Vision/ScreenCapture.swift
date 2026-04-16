import Foundation
import ScreenCaptureKit
import CoreGraphics
import AppKit

class ScreenCapture {
    /// Capture the main display, resize to max 1280px wide, return as base64 JPEG.
    static func captureScreen() async throws -> String {
        let content = try await SCShareableContent.current
        guard let display = content.displays.first else {
            throw ScreenCaptureError.noDisplay
        }

        let filter = SCContentFilter(display: display, excludingWindows: [])
        let config = SCStreamConfiguration()
        config.width = min(Int(display.width), 1280)
        let ratio = CGFloat(config.width) / CGFloat(display.width)
        config.height = Int(CGFloat(display.height) * ratio)
        config.pixelFormat = kCVPixelFormatType_32BGRA
        config.showsCursor = false

        let image = try await SCScreenshotManager.captureImage(
            contentFilter: filter,
            configuration: config
        )

        // Convert CGImage to JPEG base64
        let bitmapRep = NSBitmapImageRep(cgImage: image)
        guard let jpegData = bitmapRep.representation(using: .jpeg, properties: [.compressionFactor: 0.8]) else {
            throw ScreenCaptureError.encodingFailed
        }

        return jpegData.base64EncodedString()
    }
}

enum ScreenCaptureError: Error {
    case noDisplay
    case captureFailed
    case encodingFailed
}
