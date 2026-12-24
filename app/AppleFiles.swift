import Foundation
import Compression

// Apple's files for the small startup volume ("stub") that lets this Mac start Android, the way the
// Asahi Linux installer does it (stub.py, MIT): only the pieces of Apple's official macOS restore
// image (IPSW) that the stub needs are downloaded, with HTTP range requests, straight from Apple.
// Nothing of Apple's is shipped in the app.

enum AppleFiles {
    /// The macOS restore image each supported Mac's stub is built from (Asahi's choice for M1 and M2).
    static let ipsw: [String: URL] = ["MacBookAir10,1": ventura, "Mac14,15": ventura]
    private static let ventura = URL(string: "https://updates.cdn-apple.com/2023SummerFCS/fullrestores/032-69606/D3E05CDF-E105-434C-A4A1-4E3DC7668DD0/UniversalMac_13.5_22G74_Restore.ipsw")!

    static var dir: URL {
        let d = FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("Inquiline Native/apple", isDirectory: true)
        try? FileManager.default.createDirectory(at: d, withIntermediateDirectories: true)
        return d
    }

    static var deviceClass: String {
        var size = 0
        sysctlbyname("hw.target", nil, &size, nil, 0)
        var buf = [CChar](repeating: 0, count: size)
        sysctlbyname("hw.target", &buf, &size, nil, 0)
        return String(cString: buf).lowercased()   // e.g. j415ap
    }

    /// Downloads everything the stub needs into `dir`. Files already there are kept (resume).
    /// `progress(done, total)` reports compressed bytes.
    static func fetch(model: String = Device.model, deviceClass: String = deviceClass, into dir: URL = dir,
                      progress: @escaping (Int64, Int64) -> Void) async throws {
        guard let url = ipsw[model] else { throw Failure("No Apple files are defined for this Mac.") }
        let zip = try await RemoteZip.open(url)
        let entries = try await select(zip, deviceClass: deviceClass)
        let total = entries.reduce(0) { $0 + $1.compressedSize }
        var done: Int64 = 0
        for e in entries {
            let dest = dir.appendingPathComponent(e.name)
            if let a = try? FileManager.default.attributesOfItem(atPath: dest.path),
               (a[.size] as? NSNumber)?.int64Value == e.size {
                done += e.compressedSize; progress(done, total); continue
            }
            try await zip.extract(e, to: dest) { n in progress(done + n, total) }
            done += e.compressedSize
            progress(done, total)
        }
        // The installer engine reads these files like the zip itself: sizes, CRCs, symlink bits.
        let index = entries.map { ["name": $0.name, "size": $0.size, "crc": $0.crc, "attr": $0.attr] as [String: Any] }
        try JSONSerialization.data(withJSONObject: index, options: [.sortedKeys]).write(to: dir.appendingPathComponent("index.json"))
    }

    static func select(_ zip: RemoteZip, deviceClass: String) async throws -> [RemoteZip.Entry] {

        // BuildManifest picks which firmware files belong to this Mac.
        let manifestData = try await zip.data(of: "BuildManifest.plist")
        guard let manifest = try PropertyListSerialization.propertyList(from: manifestData, format: nil) as? [String: Any],
              let identities = manifest["BuildIdentities"] as? [[String: Any]] else { throw Failure("Could not read BuildManifest.") }
        let mine = identities.filter { (($0["Info"] as? [String: Any])?["DeviceClass"] as? String) == deviceClass }
        guard let erase = mine.first(where: {
            let info = $0["Info"] as? [String: Any]
            return info?["RestoreBehavior"] as? String == "Erase" && info?["Variant"] as? String == "macOS Customer"
        }) else { throw Failure("No Apple build identity for this Mac.") }

        var wanted: Set<String> = ["BuildManifest.plist", "usr/standalone/bootcaches.plist", "SystemVersion.plist",
                                   "PlatformSupport.plist", "RestoreVersion.plist",
                                   "BootabilityBundle/Restore/Firmware/Bootability.dmg.trustcache"]
        for name in zip.names where name.hasPrefix("BootabilityBundle/Restore/Bootability/")
            || name.hasPrefix("Firmware/Manifests/restore/macOS Customer/") { wanted.insert(name) }
        // Firmware for this Mac (all its identities: the stub and the Asahi firmware collection use them).
        for identity in mine {
            for (key, v) in identity["Manifest"] as? [String: Any] ?? [:] {
                if ["OS", "Ap,SystemVolumeCanonicalMetadata", "RestoreRamDisk", "RestoreTrustCache"].contains(key)
                    || key.hasPrefix("Cryptex") { continue }
                if key == "BaseSystem" && identity as NSDictionary != erase as NSDictionary { continue }
                if let p = ((v as? [String: Any])?["Info"] as? [String: Any])?["Path"] as? String { wanted.insert(p) }
            }
        }
        return zip.entries.filter { wanted.contains($0.name) && !$0.name.hasSuffix("/") }
    }
}

struct Failure: LocalizedError {
    let message: String
    init(_ m: String) { message = m }
    var errorDescription: String? { message }
}

/// Reads a zip file on a web server with range requests (zip64 aware).
struct RemoteZip {
    struct Entry { let name: String; let method: UInt16; let compressedSize: Int64; let size: Int64; let offset: Int64
        var crc: UInt32 = 0; var attr: UInt32 = 0 }
    let url: URL
    let entries: [Entry]
    var names: [String] { entries.map(\.name) }

    /// Waits for a network instead of failing when there is none.
    static let session: URLSession = {
        let c = URLSessionConfiguration.default
        c.waitsForConnectivity = true
        return URLSession(configuration: c)
    }()
    static let maxEmptyTries = 6

    /// Runs `work` again after a dropped connection (small requests only).
    private static func data(_ r: URLRequest) async throws -> (Data, URLResponse) {
        var tries = 0
        while true {
            do { return try await session.data(for: r) }
            catch let e as URLError where e.code != .cancelled && tries < maxEmptyTries {
                tries += 1
                try await Task.sleep(nanoseconds: UInt64(tries * tries) * 1_000_000_000)
            }
        }
    }

    static func range(_ url: URL, _ from: Int64, _ count: Int64) async throws -> Data {
        var r = URLRequest(url: url)
        r.setValue("bytes=\(from)-\(from + count - 1)", forHTTPHeaderField: "Range")
        let (d, resp) = try await data(r)
        guard (resp as? HTTPURLResponse)?.statusCode == 206 else { throw Failure("Apple's server refused a partial download.") }
        return d
    }

    static func open(_ url: URL) async throws -> RemoteZip {
        var head = URLRequest(url: url); head.httpMethod = "HEAD"
        let (_, r) = try await data(head)
        guard let len = (r as? HTTPURLResponse)?.expectedContentLength, len > 0 else { throw Failure("Could not get the size of Apple's file.") }
        let tailLen = min(len, 1 << 16)
        let tail = try await range(url, len - tailLen, tailLen)
        let b = [UInt8](tail)
        guard let eocd = stride(from: b.count - 22, through: 0, by: -1).first(where: { u32(b, $0) == 0x06054b50 })
        else { throw Failure("Could not read Apple's file.") }
        var cdOffset = Int64(u32(b, eocd + 16)), cdSize = Int64(u32(b, eocd + 12))
        if cdOffset == 0xFFFFFFFF || cdSize == 0xFFFFFFFF, eocd >= 20, u32(b, eocd - 20) == 0x07064b50 {
            let z64 = Int64(u64(b, eocd - 20 + 8))
            let rec = [UInt8](try await range(url, z64, 56))
            cdSize = Int64(u64(rec, 40)); cdOffset = Int64(u64(rec, 48))
        }
        let cd = [UInt8](try await range(url, cdOffset, cdSize))
        var entries: [Entry] = []
        var p = 0
        while p + 46 <= cd.count, u32(cd, p) == 0x02014b50 {
            let method = u16(cd, p + 10)
            var csize = Int64(u32(cd, p + 20)), size = Int64(u32(cd, p + 24))
            let nlen = Int(u16(cd, p + 28)), xlen = Int(u16(cd, p + 30)), clen = Int(u16(cd, p + 32))
            var off = Int64(u32(cd, p + 42))
            let name = String(decoding: cd[(p + 46)..<(p + 46 + nlen)], as: UTF8.self)
            var x = p + 46 + nlen
            let xend = x + xlen
            while x + 4 <= xend {
                let id = u16(cd, x), sz = Int(u16(cd, x + 2))
                if id == 1 {
                    var q = x + 4
                    if size == 0xFFFFFFFF { size = Int64(u64(cd, q)); q += 8 }
                    if csize == 0xFFFFFFFF { csize = Int64(u64(cd, q)); q += 8 }
                    if off == 0xFFFFFFFF { off = Int64(u64(cd, q)) }
                }
                x += 4 + sz
            }
            entries.append(Entry(name: name, method: method, compressedSize: csize, size: size, offset: off,
                                 crc: u32(cd, p + 16), attr: u32(cd, p + 38)))
            p = xend + clen
        }
        return RemoteZip(url: url, entries: entries)
    }

    private func dataStart(_ e: Entry) async throws -> Int64 {
        let h = [UInt8](try await Self.range(url, e.offset, 30))
        return e.offset + 30 + Int64(Self.u16(h, 26)) + Int64(Self.u16(h, 28))
    }

    func data(of name: String) async throws -> Data {
        guard let e = entries.first(where: { $0.name == name }) else { throw Failure("\(name) not found.") }
        let tmp = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try await extract(e, to: tmp) { _ in }
        defer { try? FileManager.default.removeItem(at: tmp) }
        return try Data(contentsOf: tmp)
    }

    /// Streams one entry to `dest` (stored or deflated), writing to a .part file first.
    func extract(_ e: Entry, to dest: URL, progress: @escaping (Int64) -> Void) async throws {
        try FileManager.default.createDirectory(at: dest.deletingLastPathComponent(), withIntermediateDirectories: true)
        let part = dest.appendingPathExtension("part")
        FileManager.default.createFile(atPath: part.path, contents: nil)
        let out = try FileHandle(forWritingTo: part)
        defer { try? out.close() }
        guard e.compressedSize > 0 else { try FileManager.default.moveItem(at: part, to: dest); return }

        let start = try await dataStart(e)
        let filter: OutputFilter? = e.method == 8
            ? try OutputFilter(.decompress, using: .zlib) { d in if let d { out.write(d) } }  // zlib here = raw deflate
            : nil
        var buf = Data(); buf.reserveCapacity(1 << 20)
        var got: Int64 = 0, emptyTries = 0
        func flush() throws {
            guard !buf.isEmpty else { return }
            if let filter { try filter.write(buf) } else { try out.write(contentsOf: buf) }
            got += Int64(buf.count); progress(got); buf.removeAll(keepingCapacity: true)
        }
        // A dropped connection continues from the last byte; several tries with nothing new end it.
        while got < e.compressedSize {
            let before = got
            var dropped: Error = URLError(.networkConnectionLost)
            do {
                var r = URLRequest(url: url)
                r.setValue("bytes=\(start + got)-\(start + e.compressedSize - 1)", forHTTPHeaderField: "Range")
                let (bytes, resp) = try await Self.session.bytes(for: r)
                guard (resp as? HTTPURLResponse)?.statusCode == 206 else { throw Failure("Apple's server refused a partial download.") }
                for try await byte in bytes {
                    buf.append(byte)
                    if buf.count == 1 << 20 { try flush() }
                }
            } catch let err as URLError where err.code != .cancelled { dropped = err }
            try flush()
            guard got < e.compressedSize else { break }
            emptyTries = got > before ? 0 : emptyTries + 1
            guard emptyTries < Self.maxEmptyTries else { throw dropped }
            try await Task.sleep(nanoseconds: UInt64(emptyTries * emptyTries) * 1_000_000_000)
        }
        try filter?.finalize()
        try out.close()
        try? FileManager.default.removeItem(at: dest)
        try FileManager.default.moveItem(at: part, to: dest)
    }

    static func u16(_ b: [UInt8], _ i: Int) -> UInt16 { UInt16(b[i]) | UInt16(b[i + 1]) << 8 }
    static func u32(_ b: [UInt8], _ i: Int) -> UInt32 { (0..<4).reduce(0) { $0 | UInt32(b[i + $1]) << (8 * $1) } }
    static func u64(_ b: [UInt8], _ i: Int) -> UInt64 { (0..<8).reduce(0) { $0 | UInt64(b[i + $1]) << (8 * $1) } }
}
