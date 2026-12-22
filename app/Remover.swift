import Foundation

// Finds everything Inquiline Native put on the Mac's internal disk and removes it.
// Kept, always: the iBoot system container, Recovery, and every APFS container except our own
// startup stub ("InquilineOS"). Removed: that stub plus every non-Apple partition on the disk
// (the boot partition, Android's partitions, the log partition). Then macOS's container grows
// into the freed space. Nothing is touched unless the stub exists, so a Mac without Inquiline
// is never changed.

struct DiskPart {
    let id: String        // e.g. disk0s9, for display only
    let uuid: String      // partition UUID: what we act on, since identifiers renumber after a change
    let content: String
    let size: Int64
}

struct RemovalPlan {
    let wholeDisk: String
    let macContainerUUID: String
    let stubContainerUUID: String
    let stubSize: Int64
    let partitions: [DiskPart]
    var totalBytes: Int64 { stubSize + partitions.reduce(0) { $0 + $1.size } }

    var script: String {
        var s = "set -e\n"
        s += "diskutil apfs deleteContainer \(stubContainerUUID)\n"
        for p in partitions {
            s += "if diskutil info \(p.uuid) >/dev/null 2>&1; then diskutil eraseVolume free free \(p.uuid); fi\n"
        }
        s += "diskutil apfs resizeContainer \(macContainerUUID) 0\n"
        s += "rm -rf '/Library/Application Support/Inquiline Native' /var/db/inqnative.state.json /var/db/inqnative.state.vendorfw /var/tmp/inquiline-install.jsonl /var/tmp/inquiline-install.log /var/tmp/inquiline-update.jsonl /var/tmp/inquiline-update.log\n"
        return s
    }

    var description: String {
        var s = "disk \(wholeDisk)\nkeep macOS container \(macContainerUUID)\n"
        s += "delete stub container \(stubContainerUUID) (\(Remover.gb(stubSize)))\n"
        for p in partitions { s += "delete \(p.id) \(p.content) \(Remover.gb(p.size)) \(p.uuid)\n" }
        s += "total \(Remover.gb(totalBytes))\n"
        return s
    }
}

enum Remover {
    static let stubName = "InquilineOS"
    static let keepContents: Set<String> = ["Apple_APFS_ISC", "Apple_APFS_Recovery", "Apple_APFS"]

    static func gb(_ b: Int64) -> String { "\(Int((Double(b) / 1e9).rounded())) GB" }

    static func plist(_ args: [String]) -> [String: Any]? {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/sbin/diskutil")
        p.arguments = args
        let out = Pipe(); p.standardOutput = out; p.standardError = Pipe()
        guard (try? p.run()) != nil else { return nil }
        let data = out.fileHandleForReading.readDataToEndOfFile()
        p.waitUntilExit()
        return try? PropertyListSerialization.propertyList(from: data, format: nil) as? [String: Any]
    }

    /// nil when Inquiline Native is not installed (no stub found).
    static func plan() -> RemovalPlan? {
        guard let root = plist(["info", "-plist", "/"]),
              let macRef = root["APFSContainerReference"] as? String,
              let macStore = (root["APFSPhysicalStores"] as? [[String: Any]])?.first?["APFSPhysicalStore"] as? String,
              let storeInfo = plist(["info", "-plist", macStore]),
              let whole = storeInfo["ParentWholeDisk"] as? String,
              let apfs = plist(["apfs", "list", "-plist"])?["Containers"] as? [[String: Any]],
              let list = plist(["list", "-plist", whole]),
              let parts = (list["AllDisksAndPartitions"] as? [[String: Any]])?.first?["Partitions"] as? [[String: Any]]
        else { return nil }

        func stores(_ c: [String: Any]) -> [String] {
            (c["PhysicalStores"] as? [[String: Any]] ?? []).compactMap { $0["DeviceIdentifier"] as? String }
        }
        guard let mac = apfs.first(where: { ($0["ContainerReference"] as? String) == macRef }),
              let macUUID = mac["APFSContainerUUID"] as? String,
              let stub = apfs.first(where: { c in
                  (c["Volumes"] as? [[String: Any]] ?? []).contains { ($0["Name"] as? String) == stubName }
                  && stores(c).allSatisfy { $0.hasPrefix(whole + "s") }
              }),
              let stubUUID = stub["APFSContainerUUID"] as? String,
              stubUUID != macUUID
        else { return nil }

        let stubSize = (stub["CapacityCeiling"] as? NSNumber)?.int64Value ?? 0
        let removable = parts.compactMap { p -> DiskPart? in
            let content = p["Content"] as? String ?? ""
            guard !keepContents.contains(content),
                  let id = p["DeviceIdentifier"] as? String,
                  let uuid = p["DiskUUID"] as? String else { return nil }
            return DiskPart(id: id, uuid: uuid, content: content,
                            size: (p["Size"] as? NSNumber)?.int64Value ?? 0)
        }
        return RemovalPlan(wholeDisk: whole, macContainerUUID: macUUID, stubContainerUUID: stubUUID,
                           stubSize: stubSize, partitions: removable)
    }

    /// Android's startup volume (e.g. disk2s2). Looked up when needed: identifiers change between starts.
    static func startupVolume() -> String? {
        let containers = plist(["apfs", "list", "-plist"])?["Containers"] as? [[String: Any]] ?? []
        return containers.flatMap { $0["Volumes"] as? [[String: Any]] ?? [] }
            .first { ($0["Name"] as? String) == stubName }?["DeviceIdentifier"] as? String
    }

    /// True once the owner has approved Android in Startup Options (step2.sh). Before that Android cannot
    /// start: any other way of starting it ends in Recovery with an error. As its last work on the startup
    /// volume, step2.sh renames the marker that makes the volume open Recovery, so we look for that marker.
    static func approvedInStartupOptions() -> Bool {
        guard let device = startupVolume(), let info = plist(["info", "-plist", device]) else { return false }
        if let mount = info["MountPoint"] as? String, !mount.isEmpty { return approved(mount: mount) }
        // Not mounted: step2.sh also makes macOS the default again, and the install made Android the default.
        guard let group = info["APFSVolumeGroupID"] as? String, let boot = defaultStartup() else { return false }
        return !boot.uppercased().contains(group.uppercased())
    }

    static func approved(mount: String) -> Bool {
        let fm = FileManager.default
        return !fm.fileExists(atPath: mount + "/.IAPhysicalMedia")
            && fm.fileExists(atPath: mount + "/System/Library/CoreServices/SystemVersion.plist")
    }

    private static func defaultStartup() -> String? {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/sbin/nvram"); p.arguments = ["-p"]
        let out = Pipe(); p.standardOutput = out; p.standardError = Pipe()
        guard (try? p.run()) != nil else { return nil }
        let text = String(decoding: out.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
        p.waitUntilExit()
        return text.split(separator: "\n").first { $0.hasPrefix("boot-volume") }.map(String.init)
    }

    /// Runs the plan with the standard macOS administrator prompt. Returns diskutil's output.
    static func run(_ plan: RemovalPlan) throws -> String {
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("inquiline-remove.sh")
        try plan.script.write(to: url, atomically: true, encoding: .utf8)
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/osascript")
        p.arguments = ["-e", "do shell script \"/bin/bash '\(url.path)' 2>&1\" with administrator privileges"]
        let out = Pipe(); p.standardOutput = out; p.standardError = out
        try p.run()
        let text = String(decoding: out.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
        p.waitUntilExit()
        try? FileManager.default.removeItem(at: url)
        if p.terminationStatus != 0 {
            throw NSError(domain: "Inquiline", code: Int(p.terminationStatus),
                          userInfo: [NSLocalizedDescriptionKey: text])
        }
        return text
    }
}
