import Foundation

/// The NAS's own recycle folders: where what's deleted over the network, or in the NAS's file app, can wait and still
/// take space. Nasby finds and measures them as it measures the volume (Analytics), and shows them to whoever runs it,
/// from 0.26.0 on. It changes nothing in there.
enum Recycle {
    /// A file in a recycle folder, by its path inside that folder.
    struct File: Decodable, Sendable, Hashable, Identifiable {
        var path: String
        var bytes: Int64
        /// When it last changed, in seconds since 1970, as the disk has it: not when it was deleted. 0 for none.
        var changed: Double?
        /// Its name can be asked for: one that isn't text can only be shown. Nil in the measured lists, which don't say.
        var opens: Bool?

        var id: String { path }
        var name: String { path.split(separator: "/").last.map(String.init) ?? path }
        /// The folder inside the recycle folder that it's in; "" at its top.
        var folder: String { path.contains("/") ? String(path[..<path.lastIndex(of: "/")!]) : "" }
        var changedOn: Date? { changed.flatMap { $0 > 0 ? Date(timeIntervalSince1970: $0) : nil } }
        /// The disk wrote its name in a way that isn't text, and the NAS put a mark in its place.
        var isUnreadable: Bool { opens == false || path.contains("\u{FFFD}") }
    }

    /// One recycle folder, as last measured.
    struct Folder: Decodable, Sendable, Hashable, Identifiable {
        /// Where it is on the NAS: "/volume1/homes/ann/#recycle".
        var path: String
        var bytes: Int64
        var files: Int
        var largest: [File]
        var oldest: [File]
        /// Nasby can look into it and open what's there: it's in the main folder, or on a drive that was added.
        var opens: Bool?

        var id: String { path }
    }

    struct Bin: Decodable, Sendable {
        var at: Date?
        /// The volume that was measured; "" when that was Nasby's own folder.
        var root: String?
        /// There was so much that the measuring stopped early.
        var truncated: Bool?
        var bytes: Int64
        var files: Int
        /// How many recycle folders there are. The hundred largest are listed.
        var count: Int
        var folders: [Folder]
    }

    struct Page: Decodable, Sendable {
        /// Nil before the first measurement.
        var bin: Bin?
        /// The NAS is measuring, or about to.
        var running: Bool?
    }

    /// A folder inside a recycle folder.
    struct Inner: Decodable, Sendable, Hashable, Identifiable {
        var name: String
        var path: String
        var opens: Bool?
        var id: String { path }
    }

    /// What's in one, as it is on the disk now: folders by name, files largest first.
    struct Listing: Decodable, Sendable {
        var folders: [Inner]
        var files: [File]
        /// How many aren't listed: the NAS sends the first two thousand of each.
        var more: Int?
    }

    static func isThere(on nas: ServerConfig?) -> Bool { nas?.me.runsIt == true && nas?.isAtLeast("0.26.0") == true }
}

extension NasbyClient {
    func recycleBin() async throws -> Recycle.Page { try await get("/api/analytics/recycle") }

    /// One folder inside a recycle folder; "" is its top.
    func recycled(in folder: String, at path: String = "") async throws -> Recycle.Listing {
        try await get("/api/recycle/list", ["folder": folder, "path": path])
    }

    /// A file in a recycle folder, as bytes.
    func recycledFileURL(_ path: String, in folder: String) -> URL { url("/api/recycle/file", ["folder": folder, "path": path, "download": "true"]) }
}
