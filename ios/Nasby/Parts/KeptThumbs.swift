import CryptoKit
import Foundation

/// The timeline's small pictures, kept on this device between starts. They're one account's, of one NAS: they go when
/// it signs out, is removed or may see less, and none is kept of a picture that's marked sensitive. A locked folder's
/// files are never here: the NAS doesn't list them in Photos, and only what Photos lists is kept.
///
/// They lie in the caches folder, which no backup takes and iOS may empty, are unreadable until the device has been
/// unlocked once, and go after a week, as the web app keeps its own.
final class KeptThumbs: @unchecked Sendable {
    static let limit: Int64 = 500 << 20
    static let shelfLife: TimeInterval = 7 * 24 * 3600

    let root: URL
    private let limit: Int64
    private let lock = NSLock()
    /// The folder of whoever is signed in. Nil: nothing is kept or read.
    private var owner: String?
    /// What's in it, once it has been added up.
    private var total: Int64?
    /// Goes up each time it's emptied: what was fetched before that isn't written after it.
    private var emptied = 0
    /// When what's too old was last looked for.
    private var swept = Date.distantPast

    init(root: URL? = nil, limit: Int64 = KeptThumbs.limit) {
        self.root = root ?? FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0].appendingPathComponent("Thumbs", isDirectory: true)
        self.limit = limit
    }

    private static func name(_ text: String) -> String { SHA256.hash(data: Data(text.utf8)).map { String(format: "%02x", $0) }.joined() }

    /// One picture's file. By the address without the NAS's name in it, which can change (http, then https).
    private func file(_ url: URL, in folder: String) -> URL {
        let asks = URLComponents(url: url, resolvingAgainstBaseURL: false)
        return root.appendingPathComponent(folder, isDirectory: true).appendingPathComponent(Self.name((asks?.percentEncodedPath ?? url.path) + "?" + (asks?.percentEncodedQuery ?? "")))
    }

    /// Who is signed in, and on which NAS. What anybody else left here goes at once.
    func belong(to account: String?) {
        lock.lock()
        defer { lock.unlock() }
        let next = account.map(Self.name)
        // Also what nobody looks at any more, as a locked folder's: reading alone would never come by it
        defer { if owner != nil, -swept.timeIntervalSinceNow > 3600 { swept = .now; Task.detached(priority: .utility) { self.sweep() } } }
        guard next != owner else { return }
        (owner, total, emptied) = (next, nil, emptied + 1)
        guard let next else { return }
        for other in (try? FileManager.default.contentsOfDirectory(atPath: root.path)) ?? [] where other != next {
            try? FileManager.default.removeItem(at: root.appendingPathComponent(other, isDirectory: true))
        }
    }

    /// What has been here for longer than it may be goes.
    func sweep(now: Date = .now) {
        lock.lock()
        defer { lock.unlock() }
        for entry in entries() {
            guard let made = try? entry.file.resourceValues(forKeys: [.creationDateKey]).creationDate, now.timeIntervalSince(made) >= Self.shelfLife else { continue }
            remove(entry.file)
        }
    }

    /// All of it goes, now.
    func removeAll() {
        lock.lock()
        defer { lock.unlock() }
        (total, emptied) = (nil, emptied + 1)
        try? FileManager.default.removeItem(at: root)
    }

    /// What to say when a picture that was asked for now is written later.
    var round: Int {
        lock.lock()
        defer { lock.unlock() }
        return emptied
    }

    func read(_ url: URL) -> Data? {
        lock.lock()
        defer { lock.unlock() }
        guard let owner else { return nil }
        var file = file(url, in: owner)
        guard let made = try? file.resourceValues(forKeys: [.creationDateKey]).creationDate else { return nil }
        guard -made.timeIntervalSinceNow < Self.shelfLife else {
            remove(file)
            return nil
        }
        guard let data = try? Data(contentsOf: file) else { return nil }
        // Looked at now: the last to go when there's no room
        var seen = URLResourceValues()
        seen.contentModificationDate = .now
        try? file.setResourceValues(seen)
        return data
    }

    func write(_ data: Data, for url: URL, round: Int) {
        lock.lock()
        defer { lock.unlock() }
        guard let owner, round == emptied, Int64(data.count) <= limit else { return }
        let file = file(url, in: owner), folder = file.deletingLastPathComponent()
        do {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            var top = root, out = URLResourceValues()
            out.isExcludedFromBackup = true
            try? top.setResourceValues(out)
            let had = size(of: file)
            if total == nil { total = entries().reduce(0) { $0 + $1.size } }
            try data.write(to: file, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
            total = (total ?? 0) + Int64(data.count) - had
        } catch {
            return
        }
        trim()
    }

    /// One that mustn't be here any more: it was marked sensitive.
    func forget(_ url: URL) {
        lock.lock()
        defer { lock.unlock() }
        guard let owner else { return }
        remove(file(url, in: owner))
    }

    private func size(of file: URL) -> Int64 {
        Int64((try? file.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0)
    }

    private func remove(_ file: URL) {
        let had = size(of: file)
        if (try? FileManager.default.removeItem(at: file)) != nil, total != nil { total! -= had }
    }

    private func entries() -> [(file: URL, size: Int64, seen: Date)] {
        guard let owner else { return [] }
        let keys: Set<URLResourceKey> = [.fileSizeKey, .contentModificationDateKey]
        let folder = root.appendingPathComponent(owner, isDirectory: true)
        return ((try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: Array(keys))) ?? []).compactMap {
            guard let v = try? $0.resourceValues(forKeys: keys) else { return nil }
            return ($0, Int64(v.fileSize ?? 0), v.contentModificationDate ?? .distantPast)
        }
    }

    /// Past the limit, those seen longest ago go, down to nine tenths of it, so it isn't done at every picture.
    private func trim() {
        guard let now = total, now > limit else { return }
        var left = now
        for entry in entries().sorted(by: { $0.seen < $1.seen }) {
            guard left > limit / 10 * 9 else { break }
            if (try? FileManager.default.removeItem(at: entry.file)) != nil { left -= entry.size }
        }
        total = left
    }
}
