import Foundation
enum PlanCLI {
    static func runIfAsked() {
        let a = CommandLine.arguments
        // Developer test: --fetch-apple MODEL DEVICECLASS DIR downloads another Mac's Apple files.
        if let i = a.firstIndex(of: "--fetch-apple"), a.count > i + 3 {
            let done = DispatchSemaphore(value: 0)
            Task.detached {
                do {
                    var last = 0
                    try await AppleFiles.fetch(model: a[i + 1], deviceClass: a[i + 2], into: URL(fileURLWithPath: a[i + 3])) { d, t in
                        let p = Int(100 * d / max(t, 1)); if p != last { last = p; print("\(p)%") }
                    }
                    print("done")
                } catch { print("error: \(error.localizedDescription)") }
                done.signal()
            }
            done.wait(); exit(0)
        }
        guard a.contains("--plan") else { return }
        if let p = Remover.plan() { print(p.description); print(p.script) } else { print("not installed") }
        exit(0)
    }
}
