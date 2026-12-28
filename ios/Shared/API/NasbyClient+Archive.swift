import Foundation

// Compressed files (Nasby 0.33.0 on): what's in one, one file out of it, and unpacking it beside itself.
// A password goes in the body of a request and nowhere else.

/// What's in a compressed file. Every name in it is the archive's own, and not to be trusted as a path.
struct ArchiveInside: Decodable, Sendable, Equatable {
    struct File: Decodable, Sendable, Equatable {
        /// As the archive has it: sent back to show or unpack it.
        var path: String
        var size: Int64?
        /// It needs a password.
        var locked: Bool

        /// Its name, without the folders inside the archive, and those.
        var name: String { String(path[start...]) }
        var folder: String { String(path[..<start]) }
        private var start: String.Index { path.lastIndex(of: "/").map { path.index(after: $0) } ?? path.startIndex }
    }

    /// At most 2,000 of them: `cut` says there are more.
    var files: [File]
    var count: Int
    var size: Int64?
    var locked: Bool
    /// Not even the names can be read without a password.
    var needsPassword: Bool
    var cut: Bool
}

/// An unpacking on the NAS.
struct UnpackJob: Decodable, Sendable, Equatable {
    var id: String
    var itemId: Int
    /// The archive's.
    var name: String
    /// "waiting", "running", "done", "failed" or "cancelled".
    var state: String
    var written: Int64
    var total: Int64?
    /// Where it is now, once done.
    var path: String?
    var isFolder: Bool
    /// Links in it, which aren't unpacked.
    var leftOut: Int
    var error: String?
    /// With "failed": it needs one, or the one given is wrong.
    var password: Bool

    var running: Bool { state == "waiting" || state == "running" }
}

extension NasbyClient {
    /// The NAS reads through the whole archive for these, which may take it a minute.
    private static let listing: TimeInterval = 90

    private static func secret(_ password: String?) -> [String: J] { password.map { ["password": .s($0)] } ?? [:] }

    func archiveInside(item id: Int, password: String? = nil) async throws -> ArchiveInside {
        try await ask("/api/items/\(id)/archive", .o(Self.secret(password)), within: Self.listing)
    }

    /// Asks for the bytes of one file in it, for `download`. Nothing is unpacked on the NAS.
    func archiveFileRequest(item id: Int, path: String, password: String? = nil) throws -> URLRequest {
        var req = request("/api/items/\(id)/archive/file", method: "POST")
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try JSONEncoder().encode(Self.secret(password).merging(["path": .s(path)]) { a, _ in a })
        req.timeoutInterval = 330       // a locked one is checked from end to end before its first byte comes
        return req
    }

    /// Starts unpacking it beside itself: everything, or the `paths` given.
    func unpack(item id: Int, password: String? = nil, paths: [String]? = nil) async throws -> UnpackJob {
        var body = Self.secret(password)
        if let paths { body["paths"] = .strings(paths) }
        return try await ask("/api/items/\(id)/unpack", .o(body), within: Self.listing)
    }

    func unpacking(_ job: String) async throws -> UnpackJob { try await get("/api/unpack/\(job)", within: 10) }

    func cancelUnpacking(_ job: String) async throws -> UnpackJob { try await ask("/api/unpack/\(job)/cancel") }
}
