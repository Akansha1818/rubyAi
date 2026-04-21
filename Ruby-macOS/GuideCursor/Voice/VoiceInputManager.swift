import Foundation
import Speech
import AVFoundation

class VoiceInputManager {
    private let speechRecognizer = SFSpeechRecognizer(locale: Locale(identifier: "en-US"))!
    private let audioEngine = AVAudioEngine()
    private var recognitionRequest: SFSpeechAudioBufferRecognitionRequest?
    private var recognitionTask: SFSpeechRecognitionTask?
    private var onCommand: ((String) -> Void)?

    private let wakePhrases = ["halo", "hey halo"]
    private var isListeningForCommand = false
    private var silenceTimer: Timer?
    private var commandBuffer = ""

    init(onCommand: @escaping (String) -> Void) {
        self.onCommand = onCommand

        SFSpeechRecognizer.requestAuthorization { status in
            if status != .authorized {
                print("[voice] Speech recognition not authorized: \(status.rawValue)")
            }
        }
    }

    func start() {
        guard !audioEngine.isRunning else { return }
        startRecognition()
        print("[voice] Listening started")
    }

    func stop() {
        audioEngine.stop()
        audioEngine.inputNode.removeTap(onBus: 0)
        recognitionRequest?.endAudio()
        recognitionTask?.cancel()
        recognitionRequest = nil
        recognitionTask = nil
        silenceTimer?.invalidate()
        print("[voice] Listening stopped")
    }

    private func startRecognition() {
        recognitionTask?.cancel()
        recognitionTask = nil

        let request = SFSpeechAudioBufferRecognitionRequest()
        request.shouldReportPartialResults = true

        if #available(macOS 13, *) {
            request.requiresOnDeviceRecognition = true
        }

        recognitionRequest = request

        let inputNode = audioEngine.inputNode
        let recordingFormat = inputNode.outputFormat(forBus: 0)

        inputNode.installTap(onBus: 0, bufferSize: 1024, format: recordingFormat) { buffer, _ in
            request.append(buffer)
        }

        audioEngine.prepare()
        do {
            try audioEngine.start()
        } catch {
            print("[voice] Audio engine failed to start: \(error)")
            return
        }

        recognitionTask = speechRecognizer.recognitionTask(with: request) { [weak self] result, error in
            guard let self = self else { return }

            if let result = result {
                let transcript = result.bestTranscription.formattedString.lowercased()

                if self.isListeningForCommand {
                    self.commandBuffer = transcript
                    self.resetSilenceTimer()
                } else {
                    // Check for wake word
                    for phrase in self.wakePhrases {
                        if transcript.contains(phrase) {
                            print("[voice] Wake word detected")
                            self.isListeningForCommand = true
                            self.commandBuffer = ""
                            // Restart recognition for clean command capture
                            self.restartForCommand()
                            break
                        }
                    }
                }
            }

            if error != nil || (result?.isFinal ?? false) {
                // Restart recognition loop
                self.stop()
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { [weak self] in
                    self?.start()
                }
            }
        }
    }

    private func restartForCommand() {
        stop()
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { [weak self] in
            self?.startRecognition()
            self?.resetSilenceTimer()
        }
    }

    private func resetSilenceTimer() {
        silenceTimer?.invalidate()
        silenceTimer = Timer.scheduledTimer(withTimeInterval: 1.5, repeats: false) { [weak self] _ in
            guard let self = self else { return }
            let command = self.commandBuffer.trimmingCharacters(in: .whitespacesAndNewlines)
            self.isListeningForCommand = false
            self.commandBuffer = ""

            if !command.isEmpty {
                print("[voice] Command: \(command)")
                self.onCommand?(command)
            }

            // Restart for next wake word
            self.stop()
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { [weak self] in
                self?.start()
            }
        }
    }
}
