import Foundation

/// What the device in the hand is called, for the words the app says: "iPad", "iPhone" or "Mac". It can be asked from any thread,
/// and it isn't for laying anything out: that goes by how wide a page is.
enum ThisDevice {
    #if os(macOS)
    static let name = "Mac"
    #else
    static let name = name(of: model)
    #endif
    static var isPad: Bool { name == "iPad" }
    static var isMac: Bool { name == "Mac" }

    /// By the model's name, as in "iPad16,3".
    static func name(of model: String) -> String { model.hasPrefix("iPad") ? "iPad" : "iPhone" }

    private static var model: String {
        #if targetEnvironment(simulator)
        // The hardware there is the Mac's
        return ProcessInfo.processInfo.environment["SIMULATOR_MODEL_IDENTIFIER"] ?? ""
        #else
        var size = 0
        sysctlbyname("hw.machine", nil, &size, nil, 0)
        var bytes = [UInt8](repeating: 0, count: size)
        sysctlbyname("hw.machine", &bytes, &size, nil, 0)
        return String(decoding: bytes.prefix { $0 != 0 }, as: UTF8.self)
        #endif
    }
}
