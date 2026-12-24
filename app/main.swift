import SwiftUI

// Inquiline Native (prototype).

enum StartupOS: String, CaseIterable, Identifiable {
    case macOS = "macOS", android = "Android"
    var id: String { rawValue }
}

@main
struct InquilinePrototypeApp: App {
    init() { PlanCLI.runIfAsked() }
    var body: some Scene {
        WindowGroup("Inquiline Native", id: "main") {
            ContentView().frame(width: 540).onAppear { PlanCLI.runIfAsked() }
        }
        .windowResizability(.contentSize)
    }
}

/// Download progress for the window: a new value only when the shown percent changes. Data arrives in
/// thousands of small pieces, and redrawing the window for each one kept a processor core busy.
final class PercentSteps: @unchecked Sendable {
    private let lock = NSLock()
    private var last = -1
    func next(_ done: Int64, of total: Int64) -> Double? {
        let p = total > 0 ? Int(min(done, total) * 100 / total) : 0
        lock.lock(); defer { lock.unlock() }
        guard p != last else { return nil }
        last = p
        return Double(p) / 100
    }
}

@MainActor
final class Model: ObservableObject {
    @Published var plan: RemovalPlan?
    @Published var removing = false
    @Published var result: String?
    @Published var mac: MacSpace?
    enum Step: Equatable { case waiting, running(Double), done, failed(String) }
    @Published var installing = false
    @Published var google: Step = .waiting
    @Published var apple: Step = .waiting
    @Published var sizeChosen = false
    @Published var write: Step = .waiting
    @Published var writeDetail: String?
    @Published var driversReady = false
    /// The question that completes an update. Asked once by itself when the app opens with newer drivers.
    @Published var askDrivers = false
    private var askedDrivers = false
    @Published var driverUpdate: Step = .waiting
    @Published var driverDetail: String?
    @Published var restarting = false
    /// Android can start: the step in Startup Options is finished.
    @Published var ready = false
    /// The install itself did not reach its end (so the step in Startup Options cannot work either).
    @Published var incomplete = false
    private var poll: Timer?
    var downloadsDone: Bool { google == .done && apple == .done }
    private let download = ImageDownload()

    func refresh() {
        plan = Remover.plan()
        mac = MacSpace.read()
        guard plan != nil else { driversReady = false; ready = false; incomplete = false; return }
        ready = Remover.approvedInStartupOptions()
        switch Engine.status() {
        case .running?, .failed?: incomplete = !ready
        default: incomplete = false
        }
        driversReady = ready && Kit.updateReady
        if driversReady && !askedDrivers && driverUpdate == .waiting && !Engine.isRunning { askedDrivers = true; askDrivers = true }
        // Started by an earlier run of the app and still going: show it.
        if driverUpdate == .waiting, case .running? = Engine.updateStatus() { watchDriverUpdate() }
        // Android is on the disk: Google's image and Apple's files (8 GB) are not needed any more.
        // Also covers an app that was closed before the install finished; a failed install keeps them.
        if case .done? = Engine.status() {
            try? FileManager.default.removeItem(at: GoogleImage.file.deletingLastPathComponent())
        }
    }

    /// Starts both downloads at once; the disk-size step opens when both are done.
    func install() {
        installing = true
        startGoogle()
        startApple()
    }

    func cancelInstall() {
        download.cancel(); appleTask?.cancel()
        installing = false; google = .waiting; apple = .waiting; sizeChosen = false
    }

    func startGoogle() {
        if FileManager.default.fileExists(atPath: GoogleImage.file.path) { verifyGoogle(); return }
        google = .running(0)
        let steps = PercentSteps()
        download.onProgress = { n in
            guard let f = steps.next(n, of: GoogleImage.size) else { return }
            Task { @MainActor in self.google = .running(f) }
        }
        download.onFinish = { r in
            Task { @MainActor in
                switch r {
                case .success: self.verifyGoogle()
                case .failure(let e): self.google = .failed(e.localizedDescription)
                }
            }
        }
        download.start()
    }

    private func verifyGoogle() {
        google = .running(1)
        Task.detached {
            let ok = GoogleImage.verify(GoogleImage.file)
            if !ok { try? FileManager.default.removeItem(at: GoogleImage.file) }
            await MainActor.run { self.google = ok ? .done : .failed("The file could not be verified; it will download again.") }
        }
    }

    private var appleTask: Task<Void, Never>?
    func startApple() {
        apple = .running(0)
        let steps = PercentSteps()
        appleTask = Task.detached {
            do {
                try await AppleFiles.fetch { done, total in
                    guard let f = steps.next(done, of: total) else { return }
                    Task { @MainActor in self.apple = .running(f) }
                }
                await MainActor.run { self.apple = .done }
            } catch {
                await MainActor.run { self.apple = .failed(error.localizedDescription) }
            }
        }
    }

    /// Partitions the disk and writes Android (the engine, as root). androidBytes: the slider's choice.
    func startWrite(androidBytes: Int64, password: String) {
        write = .running(0); writeDetail = "Starting"
        Task.detached {
            do {
                try Engine.start(androidBytes: androidBytes, password: password)
                await MainActor.run { self.watchWrite() }
            } catch {
                // Nothing on the disk has changed yet: show why, and offer the size step again.
                await MainActor.run {
                    self.write = .waiting; self.writeDetail = nil; self.sizeChosen = false
                    self.result = error.localizedDescription
                }
            }
        }
    }

    private func watchWrite() {
        poll?.invalidate()
        poll = Timer.scheduledTimer(withTimeInterval: 0.5, repeats: true) { _ in
            Task { @MainActor in
                switch Engine.status() {
                case .running(let f, let what)?: self.write = .running(f); self.writeDetail = what
                case .done?: self.write = .done; self.writeDetail = nil; self.poll?.invalidate(); self.refresh()
                case .failed(let why)?: self.write = .failed(why); self.writeDetail = nil; self.poll?.invalidate()
                case nil: break
                }
            }
        }
    }

    func updateDrivers() {
        driverUpdate = .running(0); driverDetail = "Starting"
        Task.detached {
            do {
                try Engine.startUpdate()
                await MainActor.run { self.watchDriverUpdate() }
            } catch {
                await MainActor.run {
                    self.driverUpdate = .waiting; self.driverDetail = nil
                    if !error.localizedDescription.isEmpty { self.result = error.localizedDescription }
                }
            }
        }
    }

    private func watchDriverUpdate() {
        poll?.invalidate()
        driverUpdate = .running(0)
        poll = Timer.scheduledTimer(withTimeInterval: 0.5, repeats: true) { _ in
            Task { @MainActor in
                switch Engine.updateStatus() {
                case .running(let f, let what)?: self.driverUpdate = .running(f); self.driverDetail = what
                case .done?:
                    guard self.driverUpdate != .waiting else { return }
                    self.poll?.invalidate(); self.driverUpdate = .waiting; self.driverDetail = nil
                    self.refresh()
                    self.result = "Android is updated. The new drivers are used the next time it starts."
                case .failed(let why)?:
                    guard self.driverUpdate != .waiting else { return }
                    self.poll?.invalidate(); self.driverUpdate = .waiting; self.driverDetail = nil
                    self.result = "Android was not updated.\n\n" + why
                case nil: break
                }
            }
        }
    }

    /// Apple's own Startup Disk settings: choosing a startup volume needs the owner's approval there.
    static func openStartupDisk() {
        NSWorkspace.shared.open(URL(string: "x-apple.systempreferences:com.apple.Startup-Disk-Settings.extension")!)
    }

    /// macOS's standard "shut down?" dialog.
    static func shutDown() {
        NSAppleScript(source: "tell application \"loginwindow\" to «event aevtrsdn»")?.executeAndReturnError(nil)
    }

    /// Restarts into Android once; the start after that is macOS again.
    func restartToAndroid() {
        restarting = true
        Task.detached {
            var problem: String?, accepted = false
            do {
                guard Remover.approvedInStartupOptions() else { throw Failure("Android has to be finished in Startup Options first.") }
                guard let device = Remover.startupVolume() else { throw Failure("Android's startup volume was not found.") }
                accepted = try Engine.startAndroidNext(device: device)
            } catch { problem = error.localizedDescription }
            await MainActor.run { [problem, accepted] in
                self.restarting = false
                if let problem { self.result = problem; return }
                guard accepted else { return }
                // macOS's normal restart: apps are asked to quit, unsaved work can stop it.
                var e: NSDictionary?
                NSAppleScript(source: "tell application \"loginwindow\" to «event aevtrest»")?.executeAndReturnError(&e)
                if e != nil { self.result = "Android is ready. Choose Restart from the Apple menu to start it." }
            }
        }
    }

    func remove() {
        guard let plan else { return }
        removing = true
        Task.detached {
            let outcome: String
            do {
                _ = try Remover.run(plan)
                outcome = "\(Remover.gb(plan.totalBytes)) returned to macOS. Choose Macintosh HD in Startup Disk settings."
                // The startup disk still names the deleted Android volume, and only the Mac's owner can
                // change it (Apple asks for their password itself), so open that setting for them.
                await MainActor.run {
                    NSWorkspace.shared.open(URL(string: "x-apple.systempreferences:com.apple.Startup-Disk-Settings.extension")!)
                }
            } catch {
                outcome = "Removal did not finish.\n\n\(error.localizedDescription)"
            }
            await MainActor.run {
                self.removing = false
                self.result = outcome
                self.refresh()
            }
        }
    }
}

struct ContentView: View {
    @StateObject private var model = Model()
    @StateObject private var updates = AppUpdates()
    @State private var startup: StartupOS = .macOS
    @State private var macSizeGB: Double = 0
    @State private var confirmRemove = false
    @State private var confirmInstall = false
    @State private var confirmWrite = false
    @State private var password = ""

    private var installed: Bool { model.plan != nil }

    var body: some View {
        Form {
            Section {
                header
            }
            if !installed { requirement }
            if model.installing { steps }

            if installed && !model.ready && !model.installing { Section { unfinished } }
            if installed { installedSections }
            updateSection
        }
        .formStyle(.grouped)
        .scrollDisabled(true)
        .fixedSize(horizontal: false, vertical: true)
        .onAppear { model.refresh() }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
            if !model.removing { model.refresh() }
        }
        .alert("Install Android?", isPresented: $confirmInstall) {
            Button("Install") { model.install() }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("Google's official Android image (\(String(format: "%.1f", Double(GoogleImage.size) / 1e9)) GB) downloads from Google, and this Mac's startup files (0.7 GB) from Apple. You choose how much space Android gets when the downloads finish; nothing on the disk changes until then.\n\nBack up your Mac first. Android's screen lock is not backed by a security chip here, so it protects less than macOS does. After you have used Android, the Mac may restart once more on its next start.")
        }
        .alert("Install Android on this disk?", isPresented: $confirmWrite) {
            SecureField("Password for \(NSFullUserName())", text: $password)
            Button("Install") {
                model.sizeChosen = true
                model.startWrite(androidBytes: androidBytes, password: password)
                password = ""
            }
            .disabled(password.isEmpty)
            Button("Cancel", role: .cancel) { password = "" }
        } message: {
            Text("macOS gets \(Int(macSizeGB.rounded())) GB and Android \(Int((androidBytes / 1_000_000_000))) GB. Your files and apps stay as they are. This takes a few minutes; keep the Mac on and plugged in.\n\nEnter your Mac password to allow this.")
        }
        .alert("Update Android?", isPresented: $model.askDrivers) {
            Button("Update") { model.updateDrivers() }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("Android gets the newer Mac drivers that came with this version of Inquiline Native. Your Android apps and data stay. It takes about a minute, and macOS asks for your password.")
        }
        .alert("Remove Android?", isPresented: $confirmRemove) {
            Button("Remove", role: .destructive) { model.remove() }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("Android and all its data are deleted, along with its startup volume. \(Remover.gb(model.plan?.totalBytes ?? 0)) goes back to macOS. This cannot be undone.")
        }
        .alert(model.result ?? "", isPresented: Binding(get: { model.result != nil }, set: { if !$0 { model.result = nil } })) {
            Button("OK") {}
        }
    }

    /// Why Android cannot be installed here, when it cannot.
    @ViewBuilder private var requirement: some View {
        if !Device.isSupported {
            Section {
                Text("This Mac (\(Device.model)) is not supported yet. For now Android installs only on: \(Device.supportedNames).")
                    .foregroundStyle(.secondary)
            }
        } else if let mac = model.mac, !mac.canInstall, !model.installing {
            Section {
                Text("Not enough free space. Android needs at least \(Remover.gb(MacSpace.minAndroid + MacSpace.macHeadroom)) free; \(Remover.gb(mac.free)) is free now.")
                    .foregroundStyle(.secondary)
            }
        }
    }

    @ViewBuilder private var installedSections: some View {
            Section {
                driverRow
                LabeledContent {
                    if model.removing {
                        ProgressView().controlSize(.small)
                    } else {
                        Button("Remove…", role: .destructive) { confirmRemove = true }
                            .disabled(model.driverUpdate != .waiting)
                    }
                } label: {
                    Text("Remove Android")
                    Text(model.removing ? "Removing…" : "Its space goes back to macOS.")
                }
            }
            }

    /// Android's drivers, only while there is something to do.
    @ViewBuilder private var driverRow: some View {
        if case .running(let f) = model.driverUpdate {
            LabeledContent {
                HStack(spacing: 8) {
                    Text("\(Int(f * 100))%").monospacedDigit().foregroundStyle(.secondary)
                    ProgressView(value: f).frame(width: 120)
                }
            } label: {
                Text("Updating Android")
                if let d = model.driverDetail { Text(d) }
            }
        } else if model.driversReady && !model.installing && updates.available == nil { // a newer app comes first
            LabeledContent {
                Button("Update…") { model.askDrivers = true }.buttonStyle(.borderedProminent).disabled(model.removing)
            } label: {
                Text("Finish the update")
                Text("Android gets the new Mac drivers. Your apps and data stay.")
            }
        }
    }

    private var updateSection: some View {
        Section {
            LabeledContent {
                Button(updates.available == nil ? "Check for Updates…" : "Update…") { updates.check() }
            } label: {
                Text("Inquiline Native \(Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "")")
                if let v = updates.available { Text("Version \(v) is available") }
            }
            // The author's GitHub Sponsors page, in the browser (the same one Inquiline opens).
            LabeledContent("Support development") {
                Button("Sponsor…") { NSWorkspace.shared.open(URL(string: "https://github.com/sponsors/mehmedian")!) }
            }
        }
    }

    @ViewBuilder private var steps: some View {
        Section("Installation") {
            stepRow("Download Android", "From Google", model.google, retry: model.startGoogle)
            stepRow("Download startup files", "From Apple", model.apple, retry: model.startApple)
            if model.downloadsDone && !model.sizeChosen, let mac = model.mac {
                VStack(alignment: .leading, spacing: 10) {
                    Text("Share disk space")
                    let cap = Double(mac.capacity) / 1e9
                    let lo = Double(mac.used + MacSpace.macHeadroom) / 1e9
                    let hi = cap - Double(MacSpace.minAndroid) / 1e9
                    HStack(spacing: 14) {
                        side("macOS", macSizeGB)
                        Slider(value: $macSizeGB, in: lo...hi).labelsHidden()
                        side("Android", cap - macSizeGB)
                    }
                    .onAppear { macSizeGB = min(max(cap - 64, lo), hi) }
                    Text("macOS uses \(Remover.gb(mac.used)); at least 20 GB stays free for it. Your files and apps stay as they are.")
                        .font(.footnote).foregroundStyle(.secondary)
                    HStack { Spacer(); Button("Install…") { confirmWrite = true }.buttonStyle(.borderedProminent) }
                }
                .padding(.vertical, 4)
            } else {
                stepRow("Share disk space", model.sizeChosen ? "Android \(Int((Double(model.mac?.capacity ?? 0) / 1e9 - macSizeGB).rounded())) GB" : nil,
                        model.sizeChosen ? .done : .waiting)
            }
            stepRow("Install Android", model.writeDetail, model.write)
            if model.write == .done {
                finishStep
            } else {
                stepRow("Finish in Startup Options", "Once, with the power button", .waiting)
            }
        }
    }

    /// Android is on the disk but cannot start yet.
    @ViewBuilder private var unfinished: some View {
        if model.incomplete {
            Text("The installation did not finish. Remove Android, then install it again.")
                .foregroundStyle(.secondary)
        } else {
            finishStep
        }
    }

    private var finishStep: some View {
                VStack(alignment: .leading, spacing: 8) {
                    Text("Finish in Startup Options")
                    Text("1. Shut down the Mac and wait 10 seconds. A restart does not work for this step.\n2. Press and hold the power button until “Loading startup options” appears.\n3. Choose “InquilineOS” and follow the steps on screen. Your Mac password is asked again there: Apple requires the owner to approve a new system in Recovery.\n\nDo this now: until it is finished, the Mac does not start macOS by itself. Afterwards macOS is the startup disk again, and Android starts only when you choose it.")
                        .font(.footnote).foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                    HStack { Spacer(); Button("Shut Down…") { Model.shutDown() }.buttonStyle(.borderedProminent) }
                }
                .padding(.vertical, 4)
    }

    private var androidBytes: Int64 {
        Int64(max(0, Double(model.mac?.capacity ?? 0) - macSizeGB * 1e9))
    }

    private func stepRow(_ title: String, _ detail: String?, _ step: Model.Step, retry: (() -> Void)? = nil) -> some View {
        LabeledContent {
            switch step {
            case .waiting:
                Text("Waiting").foregroundStyle(.tertiary)
            case .running(let f):
                HStack(spacing: 8) {
                    Text("\(Int(f * 100))%").monospacedDigit().foregroundStyle(.secondary)
                    ProgressView(value: f).frame(width: 120)
                }
            case .done:
                Image(systemName: "checkmark.circle.fill").foregroundStyle(.tint)
            case .failed(let why):
                Text(why).foregroundStyle(.secondary).lineLimit(2)
                if let retry { Button("Try Again", action: retry) }
            }
        } label: {
            Text(title)
            if let detail { Text(detail) }
        }
    }

    private func side(_ name: String, _ gb: Double) -> some View {
        VStack(spacing: 1) {
            Text(name)
            Text("\(Int(gb.rounded())) GB").foregroundStyle(.secondary).monospacedDigit()
        }
        .font(.callout)
        .frame(minWidth: 64)
    }

    private var header: some View {
        HStack(spacing: 14) {
            Image(nsImage: NSApplication.shared.applicationIconImage)
                .resizable()
                .frame(width: 56, height: 56)
            VStack(alignment: .leading, spacing: 2) {
                Text(installed ? "Android 17" : "Android is not installed")
                    .font(.title3.weight(.semibold))
                Text(!installed ? "Installs next to macOS. Both stay."
                     : model.ready ? "You can also hold the power button while the Mac starts and choose InquilineOS."
                     : "Not ready to start yet.")
                    .foregroundStyle(.secondary)
            }
            Spacer()
            if installed && model.ready {
                if model.restarting {
                    ProgressView().controlSize(.small)
                } else {
                    Button("Restart to Android…") { model.restartToAndroid() }
                        .buttonStyle(.borderedProminent)
                        .controlSize(.large)
                        .disabled(model.removing || model.driverUpdate != .waiting)
                }
            } else if !installed || model.installing {
                if model.installing {
                    Button("Cancel") { model.cancelInstall() }
                        .disabled(model.write != .waiting)   // the disk is being changed: let it finish
                } else {
                    Button("Install") { confirmInstall = true }
                        .buttonStyle(.borderedProminent)
                        .disabled(!Device.isSupported || !(model.mac?.canInstall ?? false))
                        .controlSize(.large)
                }
            }
        }
        .padding(.vertical, 4)
    }
}
