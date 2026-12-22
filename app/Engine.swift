import Foundation

// The install engine bundled in the app (Contents/Resources/engine): a standalone open-source
// Python, our open-source tool builds (erofs-utils, e2fsprogs, lz4, secilc) and the installer
// core + vendor kit. It partitions the disk, writes Google's Android image from the downloaded
// file and rebuilds the vendor partition with this Mac's own firmware. It needs root, so it runs
// through macOS's own administrator prompt and reports progress as JSON lines in a log file.

enum Engine {
    static var root: URL { Bundle.main.resourceURL!.appendingPathComponent("engine") }
    static let events = URL(fileURLWithPath: "/var/tmp/inquiline-install.jsonl")
    static let log = "/var/tmp/inquiline-install.log"
    static let state = "/var/db/inqnative.state.json"
    static let updateEvents = URL(fileURLWithPath: "/var/tmp/inquiline-update.jsonl")
    static let updateLog = "/var/tmp/inquiline-update.log"

    /// Whether the engine is changing the disk right now (also when an earlier run of the app started it).
    static var isRunning: Bool {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/pgrep")
        p.arguments = ["-f", "m inqnative --json"]
        p.standardOutput = Pipe()
        guard (try? p.run()) != nil else { return false }
        p.waitUntilExit()
        return p.terminationStatus == 0
    }

    /// Writes this app's drivers into the installed Android, in the background. macOS asks for the password.
    static func startUpdate() throws {
        let core = root.appendingPathComponent("core").path
        let py = root.appendingPathComponent("python/bin/python3").path
        let cmd = "rm -f \(q(updateEvents.path)) \(q(updateLog)); cd \(q(core)) && " +
            "trap '' HUP; INQ_ALLOW_REAL_DISK=1 \(q(py)) -B -m inqnative --json update --internal " +
            "> \(q(updateEvents.path)) 2> \(q(updateLog)) < /dev/null &"
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/osascript")
        p.arguments = ["-e", "do shell script \(quoted(cmd)) with administrator privileges"]
        let err = Pipe(); p.standardError = err
        try p.run()
        let msg = String(decoding: err.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
        p.waitUntilExit()
        if p.terminationStatus != 0 {
            throw Failure(msg.contains("-128") ? "" : "Could not start the update.")
        }
    }

    private static func quoted(_ s: String) -> String {
        "\"" + s.replacingOccurrences(of: "\\", with: "\\\\").replacingOccurrences(of: "\"", with: "\\\"") + "\""
    }

    static func updateStatus() -> Status? {
        let alive = isRunning       // asked first: it may finish while its events are being read
        let r = status(events: updateEvents, log: updateLog, steps: [
            ("firmware", 0.00, "Preparing"), ("policy", 0.05, "Building the security policy"),
            ("vendor", 0.35, "Adding Mac drivers"), ("initrd", 0.70, "Preparing startup"),
            ("write-vendor", 0.75, "Writing drivers"), ("esp", 0.95, "Finishing")])
        // The Mac may have been switched off in the middle: then nothing runs any more.
        if case .running? = r, !alive { return .failed("The update was interrupted. Android still works; update again.") }
        return r
    }

    private static func q(_ s: String) -> String { "'" + s.replacingOccurrences(of: "'", with: "'\\''") + "'" }

    /// Starts the install in the background (returns once macOS accepted the password).
    /// The owner's password is needed twice: to become root, and by `bless` to make the new volume the
    /// startup disk until the Recovery step is done. It is never written to disk or put on a command
    /// line: osascript gets it on stdin, the engine through a private named pipe.
    static func start(androidBytes: Int64, password: String) throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("inq-" + UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
        defer { try? FileManager.default.removeItem(at: dir) }
        let fifo = dir.appendingPathComponent("owner").path
        guard mkfifo(fifo, 0o600) == 0 else { throw Failure("Could not start the installation.") }
        let core = root.appendingPathComponent("core").path
        let py = root.appendingPathComponent("python/bin/python3").path
        // No nohup: under "do shell script" it fails ("can't detach from console") and runs nothing.
        let cmd = "rm -f \(q(events.path)) \(q(log)); cd \(q(core)) && " +
            "trap '' HUP; INQ_ALLOW_REAL_DISK=1 \(q(py)) -B -m inqnative --json install --internal " +
            "--android-bytes \(androidBytes) --zip \(q(GoogleImage.file.path)) --apple \(q(AppleFiles.dir.path)) " +
            "--state \(q(state)) --owner \(q(NSUserName())) --owner-pipe \(q(fifo)) > \(q(events.path)) 2> \(q(log)) < /dev/null &"
        let script = "do shell script \(quoted(cmd)) user name \(quoted(NSUserName())) password \(quoted(password)) with administrator privileges"
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/osascript")
        p.arguments = ["-"]
        let err = Pipe(), input = Pipe(); p.standardError = err; p.standardInput = input
        try p.run()
        input.fileHandleForWriting.write(Data(script.utf8))
        try? input.fileHandleForWriting.close()
        p.waitUntilExit()
        if p.terminationStatus != 0 {
            let msg = String(data: err.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8) ?? ""
            throw Failure(msg.contains("-60005") || msg.contains("-60007") ? "The password is not correct." : msg.contains("-128") ? "No password was entered." : "Could not start the installation.")
        }
        // The engine opens the pipe as its first action; without a reader the open fails and is retried.
        for _ in 0..<150 {
            let fd = open(fifo, O_WRONLY | O_NONBLOCK)
            if fd >= 0 {
                let h = FileHandle(fileDescriptor: fd, closeOnDealloc: true)
                try? h.write(contentsOf: Data(password.utf8))
                try? h.close()
                return
            }
            usleep(100_000)
        }
        throw Failure("The installation stopped unexpectedly.")
    }

    /// Selects Android for the next start only, with Apple's own `bless`; macOS stays the default.
    /// Android's startup volume got its boot policy during the install, so root is enough here and
    /// macOS's own password prompt does the job: the app never sees the password.
    /// If the default changed all the same, it is put back and nothing restarts.
    static func nextStartScript(device: String) -> String {
        "PATH=/usr/bin:/bin:/usr/sbin:/sbin; " +
        // Read from the list: asking nvram for this variable by name fails.
        "default() { nvram -p | grep '^boot-volume'; }; before=$(default); [ -n \"$before\" ] || exit 5; " +
        "bless --device /dev/\(q(device)) --setBoot --nextonly < /dev/null 2>&1 || exit 3; " +
        "[ \"$(default)\" = \"$before\" ] && exit 0; " +
        "bless --mount / --setBoot < /dev/null 2>&1; [ \"$(default)\" = \"$before\" ] && exit 4; exit 6"
    }

    /// Returns false when the user cancelled macOS's password prompt.
    static func startAndroidNext(device: String) throws -> Bool {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/osascript")
        p.arguments = ["-e", "do shell script \(quoted(nextStartScript(device: device))) with prompt " +
            "\"Inquiline Native restarts this Mac into Android once. The start after that opens macOS again.\" with administrator privileges"]
        let err = Pipe(); p.standardError = err
        try p.run()
        let msg = String(decoding: err.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
        p.waitUntilExit()
        if p.terminationStatus == 0 { return true }
        if msg.contains("(-128)") { return false }
        if msg.contains("(4)") { throw Failure("macOS could not select Android for one start only, so nothing was changed.") }
        if msg.contains("(5)") { throw Failure("The default startup system could not be read, so nothing was changed.") }
        if msg.contains("(6)") { throw Failure("Android became the default startup system. To change it back, choose macOS in System Settings > General > Startup Disk.") }
        throw Failure("macOS did not accept Android as the next startup system. Nothing was changed.\n\n" + msg)
    }

    enum Status { case running(Double, String), done, failed(String) }

    /// Reads the engine's events so far. Steps in order, with the share of the bar each takes.
    static func status() -> Status? {
        status(events: events, log: log, steps: [
            ("resize", 0.00, "Making room next to macOS"), ("partitions", 0.03, "Creating partitions"),
            ("download", 0.05, "Writing Android"), ("firmware", 0.85, "Collecting this Mac's firmware"),
            ("policy", 0.89, "Building the security policy"), ("vendor", 0.92, "Adding Mac drivers"),
            ("write-vendor", 0.94, "Writing drivers"), ("initrd", 0.95, "Preparing startup"),
            ("esp", 0.96, "Preparing startup"), ("stub", 0.97, "Creating the startup volume"),
            ("bless", 0.99, "Setting the startup disk")])
    }

    private static func status(events: URL, log: String, steps order: [(String, Double, String)]) -> Status? {
        guard let text = try? String(contentsOf: events, encoding: .utf8) else { return nil }
        var result: Status = .running(0, "Starting")
        for line in text.split(separator: "\n") {
            guard let d = line.data(using: .utf8),
                  let j = try? JSONSerialization.jsonObject(with: d) as? [String: Any],
                  let kind = j["event"] as? String else { continue }
            switch kind {
            case "step":
                if let n = j["name"] as? String, let s = order.first(where: { $0.0 == n }) {
                    result = .running(s.1, s.2)
                }
            case "progress":
                if let done = (j["done"] as? NSNumber)?.doubleValue, let total = (j["total"] as? NSNumber)?.doubleValue, total > 0 {
                    result = .running(0.05 + 0.8 * done / total, "Writing Android")
                }
            case "done": result = .done
            case "error": result = .failed((j["message"] as? String) ?? "Error")
            default: break
            }
        }
        if case .running = result, let err = try? String(contentsOfFile: log, encoding: .utf8) {
            // Died with a Python error, or never started (nothing on stdout, something on stderr).
            let age = (try? FileManager.default.attributesOfItem(atPath: events.path)[.modificationDate] as? Date)
                .map { -$0.timeIntervalSinceNow } ?? 0
            if err.contains("Traceback") || (text.isEmpty && !err.isEmpty && age > 15) {
                result = .failed("It stopped unexpectedly.")
            }
        }
        return result
    }
}
