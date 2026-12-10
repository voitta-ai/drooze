// Write this Mac's system audio to stdout as 16 kHz mono signed 16-bit little-endian PCM, until killed.
//
// It uses ScreenCaptureKit, so it needs Screen & System Audio Recording permission. capture.py starts
// it, so it runs under the permission capture.py already has. capturectl builds it with swiftc.
import AVFoundation
import ScreenCaptureKit

let sampleRate = 16000

func fail(_ message: String) -> Never {
    FileHandle.standardError.write(Data("sysaudio: \(message)\n".utf8))
    exit(1)
}

final class Writer: NSObject, SCStreamOutput, SCStreamDelegate {
    func stream(_ stream: SCStream, didOutputSampleBuffer sample: CMSampleBuffer, of type: SCStreamOutputType) {
        guard type == .audio, sample.isValid, let format = sample.formatDescription?.audioStreamBasicDescription
        else { return }
        guard format.mSampleRate == Double(sampleRate), format.mChannelsPerFrame == 1,
              format.mFormatFlags & kAudioFormatFlagIsFloat != 0
        else { fail("unexpected audio format: \(format)") }
        try? sample.withAudioBufferList { buffers, _ in
            guard let samples = buffers.first, let data = samples.mData else { return }
            let floats = data.assumingMemoryBound(to: Float32.self)
            let count = Int(samples.mDataByteSize) / MemoryLayout<Float32>.size
            var pcm = Data(count: count * 2)
            pcm.withUnsafeMutableBytes { raw in
                let ints = raw.bindMemory(to: Int16.self)
                for i in 0..<count {
                    ints[i] = Int16(max(-1, min(1, floats[i])) * 32767).littleEndian
                }
            }
            FileHandle.standardOutput.write(pcm)
        }
    }

    func stream(_ stream: SCStream, didStopWithError error: Error) {
        fail("capture stopped: \(error.localizedDescription)")
    }
}

let writer = Writer()
let stream: SCStream
do {
    let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)
    guard let display = content.displays.first else { fail("no display to capture audio from") }
    let config = SCStreamConfiguration()
    config.capturesAudio = true
    config.sampleRate = sampleRate
    config.channelCount = 1
    config.width = 2  // a stream always captures video too; keep it tiny and slow
    config.height = 2
    config.minimumFrameInterval = CMTime(value: 1, timescale: 1)
    stream = SCStream(filter: SCContentFilter(display: display, excludingWindows: []), configuration: config, delegate: writer)
    let queue = DispatchQueue(label: "sysaudio")
    try stream.addStreamOutput(writer, type: .audio, sampleHandlerQueue: queue)
    try stream.addStreamOutput(writer, type: .screen, sampleHandlerQueue: queue)  // unused; without it every frame is logged as dropped
} catch {
    fail(error.localizedDescription)
}
stream.startCapture { error in
    if let error { fail("cannot start capture: \(error.localizedDescription)") }
}
while true {
    try? await Task.sleep(nanoseconds: 3_600_000_000_000)
}
