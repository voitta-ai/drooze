// Transcribe Russian speech on this Mac as it is heard: 16 kHz mono signed 16-bit little-endian PCM on stdin
// (the capture service's /audio), one JSON line per result on stdout:
//   {"start": 12.40, "end": 15.10, "final": false, "text": "..."}
// start and end are seconds of audio since the helper started. A result that is not final is replaced by the
// next one over the same stretch; a final one stands.
//
// It uses macOS 26's DictationTranscriber (SpeechAnalyzer), which runs on device: nothing leaves the Mac. Its
// ru_RU model is downloaded once, the first time (the helper does it and says so on stderr). Building needs the
// macOS 26 SDK: Command Line Tools for Xcode 26 or Xcode 26 (capturectl builds it).
import AVFoundation
import Foundation
import Speech

let rate = 16000.0

func say(_ line: String) {
    FileHandle.standardError.write(Data("transcribe: \(line)\n".utf8))
}

func emit(_ object: [String: Any]) {
    guard let data = try? JSONSerialization.data(withJSONObject: object), let line = String(data: data, encoding: .utf8)
    else { return }
    print(line)
    fflush(stdout)
}

@main struct Transcribe {
    static func main() async {
        let locale = Locale(identifier: CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "ru-RU")
        let transcriber = DictationTranscriber(locale: locale, contentHints: [], transcriptionOptions: [.punctuation],
                                               reportingOptions: [.volatileResults, .frequentFinalization],
                                               attributeOptions: [.audioTimeRange])
        do {
            if let request = try await AssetInventory.assetInstallationRequest(supporting: [transcriber]) {
                say("downloading the \(locale.identifier) model (once)")
                try await request.downloadAndInstall()
            }
        } catch {
            say("no \(locale.identifier) model: \(error)")
            exit(1)
        }
        guard let format = await SpeechAnalyzer.bestAvailableAudioFormat(compatibleWith: [transcriber]) else {
            say("no audio format")
            exit(1)
        }
        let input = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: rate, channels: 1, interleaved: true)!
        guard let converter = AVAudioConverter(from: input, to: format) else {
            say("cannot convert to \(format)")
            exit(1)
        }

        let (stream, feed) = AsyncStream<AnalyzerInput>.makeStream()
        let analyzer = SpeechAnalyzer(modules: [transcriber])
        let results = Task {
            for try await r in transcriber.results {
                emit(["start": r.range.start.seconds, "end": r.range.end.seconds, "final": r.isFinal,
                      "text": String(r.text.characters)])
            }
        }
        do {
            try await analyzer.start(inputSequence: stream)
        } catch {
            say("cannot start: \(error)")
            exit(1)
        }
        say("listening (\(locale.identifier), on device)")

        // stdin in a thread of its own: each chunk becomes a buffer in the transcriber's format
        Thread {
            while true {
                let data = FileHandle.standardInput.availableData
                if data.isEmpty { break }
                let frames = AVAudioFrameCount(data.count / 2)
                guard frames > 0, let pcm = AVAudioPCMBuffer(pcmFormat: input, frameCapacity: frames) else { continue }
                pcm.frameLength = frames
                data.withUnsafeBytes { raw in
                    memcpy(pcm.int16ChannelData![0], raw.baseAddress!, Int(frames) * 2)
                }
                let capacity = AVAudioFrameCount(Double(frames) * format.sampleRate / rate) + 1024
                guard let out = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: capacity) else { continue }
                var given = false
                var error: NSError?
                converter.convert(to: out, error: &error) { _, status in
                    if given {
                        status.pointee = .noDataNow
                        return nil
                    }
                    given = true
                    status.pointee = .haveData
                    return pcm
                }
                if let error { say("convert: \(error)") }
                if out.frameLength > 0 { feed.yield(AnalyzerInput(buffer: out)) }
            }
            feed.finish()
        }.start()

        try? await analyzer.finalizeAndFinishThroughEndOfInput()
        _ = try? await results.value
    }
}
