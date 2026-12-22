import Foundation
import Sparkle

// Updates come in two parts. Sparkle replaces the app itself. The app carries the Mac drivers for
// Android (engine/kit); when they are newer than the ones in the installed Android, the engine
// writes them ("inqnative update"): no download, no Recovery, Android's apps and data stay.

struct Kit: Equatable {
    let id: String, build: Int

    init?(_ j: Any?) {
        guard let j = j as? [String: Any], let id = j["id"] as? String, let b = j["build"] as? NSNumber else { return nil }
        self.id = id; build = b.intValue
    }

    private static func json(_ url: URL) -> [String: Any]? {
        (try? Data(contentsOf: url)).flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] }
    }

    /// The drivers inside this app.
    static let bundled = Kit(json(Engine.root.appendingPathComponent("kit/version.json")))

    /// Whether this app has newer drivers than the installed Android. An Android without a record was
    /// installed before updates existed. A record from a newer app (an old copy was opened) or for
    /// another Android version is left alone.
    static var updateReady: Bool {
        guard let mine = bundled else { return false }
        guard let r = json(URL(fileURLWithPath: "/Library/Application Support/Inquiline Native/installed.json")) else { return true }
        guard let theirs = Kit(r["kit"]) else { return true }
        if let a = r["android"] as? String, a != GoogleImage.sha256 { return false }
        return theirs.id != mine.id && mine.build >= theirs.build
    }
}

/// Sparkle: checks once a day and on "Check"; its own windows show what is new and install it.
@MainActor
final class AppUpdates: NSObject, ObservableObject, SPUUpdaterDelegate {
    @Published var available: String?
    private var controller: SPUStandardUpdaterController!

    override init() {
        super.init()
        controller = SPUStandardUpdaterController(startingUpdater: true, updaterDelegate: self, userDriverDelegate: nil)
    }

    func check() { controller.checkForUpdates(nil) }

    nonisolated func updater(_ updater: SPUUpdater, didFindValidUpdate item: SUAppcastItem) {
        let v = item.displayVersionString
        Task { @MainActor in self.available = v }
    }

    nonisolated func updaterDidNotFindUpdate(_ updater: SPUUpdater) {
        Task { @MainActor in self.available = nil }
    }

    /// The engine runs from inside the app: never replace the app while it changes the disk.
    nonisolated func updater(_ updater: SPUUpdater, shouldPostponeRelaunchForUpdate item: SUAppcastItem,
                             untilInvokingBlock installHandler: @escaping () -> Void) -> Bool {
        guard Engine.isRunning else { return false }
        Task.detached {
            while Engine.isRunning { try? await Task.sleep(for: .seconds(1)) }
            await MainActor.run { installHandler() }
        }
        return true
    }
}
