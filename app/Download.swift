import Foundation
import CryptoKit

/// Google's official recovery image for the Googlebook (the Android we build on). The app never
/// ships Google's files: each Mac downloads it from Google and checks it against this hash.
enum GoogleImage {
    static let url = URL(string: "https://dl.google.com/device/recovery/mica-user/16471258/recovery.zip")!
    static let sha256 = "cb68dd6dbd73e568cfeecca0cbd4ceb23338640814dc3ee52aba5507e5a645d7"
    static let size: Int64 = 7_601_764_157

    /// Kept in the user's caches while installing; deleted once Android is written.
    static var file: URL {
        let dir = FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("Inquiline Native", isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir.appendingPathComponent("recovery.zip")
    }

    static func verify(_ file: URL) -> Bool {
        guard let h = try? FileHandle(forReadingFrom: file) else { return false }
        defer { try? h.close() }
        var hasher = SHA256()
        while let chunk = try? h.read(upToCount: 8 << 20), !chunk.isEmpty { hasher.update(data: chunk) }
        return hasher.finalize().map { String(format: "%02x", $0) }.joined() == sha256
    }
}

/// Downloads the image with progress; can be cancelled and resumed. A dropped connection continues
/// from the last byte by itself (no network: the system waits until there is one); it gives up only
/// when several tries in a row bring nothing new.
final class ImageDownload: NSObject, URLSessionDownloadDelegate {
    var onProgress: (Int64) -> Void = { _ in }
    var onFinish: (Result<URL, Error>) -> Void = { _ in }
    private var session: URLSession!
    private var task: URLSessionDownloadTask?
    private var resumeData: Data?
    private var received: Int64 = 0, lastTry: Int64 = 0, emptyTries = 0
    private static let maxEmptyTries = 6

    override init() {
        super.init()
        let c = URLSessionConfiguration.default
        c.waitsForConnectivity = true
        session = URLSession(configuration: c, delegate: self, delegateQueue: nil)
    }

    func start() { emptyTries = 0; resume() }

    private func resume() {
        lastTry = received
        task = resumeData.map { session.downloadTask(withResumeData: $0) } ?? session.downloadTask(with: GoogleImage.url)
        resumeData = nil
        task?.resume()
    }

    func cancel() { task?.cancel { [weak self] in self?.resumeData = $0 }; task = nil }   // nil: no retry pending either

    func urlSession(_ s: URLSession, downloadTask: URLSessionDownloadTask, didWriteData _: Int64,
                    totalBytesWritten: Int64, totalBytesExpectedToWrite _: Int64) {
        received = totalBytesWritten
        onProgress(totalBytesWritten)
    }

    func urlSession(_ s: URLSession, downloadTask: URLSessionDownloadTask, didFinishDownloadingTo location: URL) {
        let dest = GoogleImage.file
        try? FileManager.default.removeItem(at: dest)
        do { try FileManager.default.moveItem(at: location, to: dest); onFinish(.success(dest)) }
        catch { onFinish(.failure(error)) }
    }

    func urlSession(_ s: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        guard let error = error as NSError?, error.code != NSURLErrorCancelled else { return }
        resumeData = error.userInfo[NSURLSessionDownloadTaskResumeData] as? Data
        emptyTries = received > lastTry && resumeData != nil ? 0 : emptyTries + 1
        if resumeData == nil { received = 0 }
        guard error.domain == NSURLErrorDomain, emptyTries < Self.maxEmptyTries else { onFinish(.failure(error)); return }
        DispatchQueue.global().asyncAfter(deadline: .now() + Double(emptyTries * emptyTries)) { [weak self] in
            guard let self, self.task === task else { return }
            self.resume()
        }
    }
}
