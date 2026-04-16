import Foundation
import AVFoundation

class VoiceOutputManager {
    private let synthesizer = AVSpeechSynthesizer()
    private let speechQueue = DispatchQueue(label: "com.halo.tts", qos: .userInitiated)

    func speak(_ text: String) {
        speechQueue.async { [weak self] in
            guard let self = self else { return }

            let utterance = AVSpeechUtterance(string: text)
            utterance.rate = AVSpeechUtteranceDefaultSpeechRate
            utterance.pitchMultiplier = 1.0
            utterance.volume = 1.0

            // Use best available English voice
            if let voice = AVSpeechSynthesisVoice(identifier: "com.apple.ttsbundle.siri_female_en-US_compact") {
                utterance.voice = voice
            } else if let voice = AVSpeechSynthesisVoice(language: "en-US") {
                utterance.voice = voice
            }

            self.synthesizer.speak(utterance)
        }
    }

    func stopSpeaking() {
        synthesizer.stopSpeaking(at: .immediate)
    }
}
