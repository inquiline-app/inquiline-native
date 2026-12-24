import Foundation

/// Which Mac this is, and whether Inquiline Native can be installed on it. Only models whose
/// kernel, device tree and hardware support have been tested are listed.
enum Device {
    static let supported: [String: String] = [
        "MacBookAir10,1": "MacBook Air (M1, 2020)",
        "Mac14,15": "MacBook Air (15-inch, M2, 2023)",
    ]

    static var model: String {
        var size = 0
        sysctlbyname("hw.model", nil, &size, nil, 0)
        var buf = [CChar](repeating: 0, count: size)
        sysctlbyname("hw.model", &buf, &size, nil, 0)
        return String(cString: buf)
    }

    static var isSupported: Bool { supported[model] != nil }
    static var supportedNames: String { supported.values.sorted().joined(separator: ", ") }
}
