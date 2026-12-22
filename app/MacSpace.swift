import Foundation

/// The macOS APFS container that holds the running system: how big it is and how full.
/// Android's space for a new install is taken from this container.
struct MacSpace {
    let capacity: Int64
    let free: Int64
    var used: Int64 { capacity - free }

    static let minAndroid: Int64 = 32_000_000_000     // Android's system partitions plus a usable /data
    // macOS keeps at least what it uses now plus this: 10 GB to work in, and room for Google's
    // download during install (deleted right after).
    static let macHeadroom: Int64 = 20_000_000_000

    /// Largest Android size that still leaves macOS its current use plus the headroom.
    var maxAndroid: Int64 { max(0, capacity - used - Self.macHeadroom) }
    var canInstall: Bool { maxAndroid >= Self.minAndroid }

    static func read() -> MacSpace? {
        guard let root = Remover.plist(["info", "-plist", "/"]),
              let ref = root["APFSContainerReference"] as? String,
              let containers = Remover.plist(["apfs", "list", "-plist"])?["Containers"] as? [[String: Any]],
              let c = containers.first(where: { ($0["ContainerReference"] as? String) == ref }),
              let cap = (c["CapacityCeiling"] as? NSNumber)?.int64Value,
              let free = (c["CapacityFree"] as? NSNumber)?.int64Value
        else { return nil }
        // Count space macOS can free on its own (caches, local snapshots: "purgeable") as free, the
        // way System Settings > Storage does, so "used" here matches what the user sees there.
        // Install has to purge that space before it shrinks the container.
        let important = (try? URL(fileURLWithPath: "/")
            .resourceValues(forKeys: [.volumeAvailableCapacityForImportantUsageKey])
            .volumeAvailableCapacityForImportantUsage) ?? nil
        return MacSpace(capacity: cap, free: max(free, important ?? 0))
    }
}
