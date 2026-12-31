import CryptoKit
import Foundation

/// A photo on its way to the NAS: what it's made of, and the copies of it that are still to be sent, each a piece of one of its files.
/// Written down beside them, so that an app that was closed goes on with it and needn't read it again. A film is gigabytes.
struct BackupParcel: Codable, Equatable, Sendable {
    /// The photo, and how it was when it was read.
    var id: String
    var state: BackupLibrary.State
    /// The folder of its copies.
    var place = UUID().uuidString
    /// The list it goes on once it's there.
    var list: String
    var name: String
    /// As it's said to the NAS, the same each time: with another zone, on a journey, it would be another day's.
    var taken: String?
    var parts: [BackupQuestion.Part] = []
    var piece: Int64
    /// Where its pieces go, once the NAS has said.
    var send: String?

    var size: Int64 { parts.reduce(0) { $0 + $1.size } }
    var asked: BackupQuestion.Photo { .init(id: id, taken: taken, parts: parts) }

    private static let note = "photo.json"

    static func file(_ kind: PhotoPart, _ n: Int) -> String { "\(kind.rawValue)-\(n)" }

    func folder(in copies: URL) -> URL { copies.appendingPathComponent(place, isDirectory: true) }

    /// Nil when there's none, or iOS stopped the app while it was being made.
    init?(in folder: URL) {
        guard let data = try? Data(contentsOf: folder.appendingPathComponent(Self.note)), let kept = try? JSONDecoder().decode(Self.self, from: data),
              kept.place == folder.lastPathComponent else { return nil }
        self = kept
    }

    init(id: String, state: BackupLibrary.State, list: String, name: String, taken: String?, piece: Int64) {
        (self.id, self.state, self.list, self.name, self.taken, self.piece) = (id, state, list, name, taken, piece)
    }

    func write(in copies: URL) throws { try JSONEncoder().encode(self).write(to: folder(in: copies).appendingPathComponent(Self.note), options: .atomic) }

    /// The copies there are, and how big each is.
    static func copies(in folder: URL) -> [String: Int64] {
        let all = (try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: [.fileSizeKey])) ?? []
        return Dictionary(all.filter { $0.lastPathComponent != note }.map { ($0.lastPathComponent, Int64((try? $0.resourceValues(forKeys: [.fileSizeKey]))?.fileSize ?? 0)) }) { a, _ in a }
    }

    /// How big a piece is, by its number. Nil when the file has no such piece.
    func size(of kind: PhotoPart, _ n: Int) -> Int64? {
        guard let part = parts.first(where: { $0.kind == kind }), n >= 0, piece > 0, Int64(n) < (part.size + piece - 1) / piece else { return nil }
        return min(piece, part.size - Int64(n) * piece)
    }

    /// Deletes every copy that isn't one of these.
    func keep(only wanted: Set<String>, in copies: URL) {
        let folder = folder(in: copies)
        for name in Self.copies(in: folder).keys where !wanted.contains(name) { try? FileManager.default.removeItem(at: folder.appendingPathComponent(name)) }
    }
}

/// Cuts a file into its pieces as it's read, and works out meanwhile what the NAS knows it by. It's read once, and is on this iPhone once:
/// some of these are as big as the room that's left.
final class BackupCutter: @unchecked Sendable {
    private let lock = NSLock()
    private let folder: URL, kind: PhotoPart, name: String, piece: Int64
    /// Only these pieces are kept: the NAS has the others. Nil: all of them.
    private let only: Set<Int>?
    private var sha = SHA256()
    private var size: Int64 = 0
    private var open: (n: Int, file: FileHandle?)?

    init(_ kind: PhotoPart, name: String, into folder: URL, piece: Int64, only: Set<Int>? = nil) {
        (self.kind, self.name, self.folder, self.piece, self.only) = (kind, name, folder, max(1, piece), only)
    }

    private func at(_ n: Int) -> URL { folder.appendingPathComponent(BackupParcel.file(kind, n)) }

    func take(_ data: Data) throws {
        try lock.withLock {
            sha.update(data: data)
            var rest = data[...]
            while !rest.isEmpty {
                let n = Int(size / piece), left = piece - size % piece
                if open?.n != n {
                    try open?.file?.close()
                    open = nil
                    var file: FileHandle?
                    if only?.contains(n) != false {
                        try Data().write(to: at(n))
                        file = try FileHandle(forWritingTo: at(n))
                    }
                    open = (n, file)
                }
                let some = rest.prefix(Int(min(left, Int64(rest.count))))
                try open?.file?.write(contentsOf: some)
                size += Int64(some.count)
                rest = rest.dropFirst(some.count)
            }
        }
    }

    /// What it is, now that all of it has come. `known` is what it was when it was read before: with the same content it's the same.
    func finish(known: BackupQuestion.Part? = nil) throws -> BackupQuestion.Part {
        try lock.withLock {
            try open?.file?.close()
            open = nil
            let sha256 = sha.finalize().map { String(format: "%02x", $0) }.joined()
            if let known, known.size == size, known.sha256 == sha256 { return known }
            // The size goes into it first, and nobody knows that before the end: it's read off the copy
            let hash = only == nil ? try FileHash.of(size: size, read: read) : ""
            return .init(kind: kind, name: name, size: size, hash: hash, sha256: sha256)
        }
    }

    private func read(at: Int64, count: Int) throws -> Data {
        var found = Data(), at = at
        while found.count < count, at < size {
            let file = try FileHandle(forReadingFrom: self.at(Int(at / piece)))
            defer { try? file.close() }
            try file.seek(toOffset: UInt64(at % piece))
            guard let some = try file.read(upToCount: count - found.count), !some.isEmpty else { break }
            found.append(some)
            at += Int64(some.count)
        }
        return found
    }
}

/// One line in the list of what's on the NAS: `<photo>`, or with how the photo was, `<photo> <changed> <e or -> <h or ->`, parted by tabs.
/// Lines are only ever added, and the last one of a photo counts: whatever stops the app in the middle of one costs that one at most.
struct BackupSent: Equatable, Sendable {
    /// Nil: sent as it was taken and nothing else of it, by an earlier version or to an earlier Nasby.
    var state: BackupLibrary.State?
    /// It went to the backup's folder. What the NAS had already can be anywhere on it, and says nothing about that folder.
    var isHere = true

    func line(_ id: String) -> String {
        guard let state else { return id + "\n" }
        return "\(id)\t\(state.changed)\t\(state.isEdited ? "e" : "-")\t\(isHere ? "h" : "-")\n"
    }

    static func read(_ data: Data) -> [String: BackupSent] {
        var all: [String: BackupSent] = [:]
        // By its bytes: one that got broken costs its line, and not the list
        for line in data.split(separator: UInt8(ascii: "\n")) {
            let parts = String(decoding: line, as: UTF8.self).split(separator: "\t", omittingEmptySubsequences: false).map(String.init)
            guard let id = parts.first, !id.isEmpty else { continue }
            if parts.count == 4, let changed = Int64(parts[1]) {
                all[id] = .init(state: .init(changed: changed, isEdited: parts[2] == "e"), isHere: parts[3] == "h")
            } else {
                all[id] = .init()
            }
        }
        return all
    }

    enum Todo: Equatable {
        case nothing
        /// The NAS is asked about it.
        case ask
        /// It's all there, and is to be noted as it is now.
        case note(BackupSent)
    }

    /// Whether there's more of this photo than what's been sent. `isWhole`: the NAS takes more than the photo as it was taken.
    static func todo(_ photo: BackupLibrary.Listed, _ sent: BackupSent?, isWhole: Bool) -> Todo {
        guard let sent else { return .ask }
        guard isWhole else { return .nothing }
        if let state = sent.state, state.changed == photo.changed { return .nothing }
        // From before: all else that it has was left out
        if photo.isEdited() || sent.state == nil && (photo.isLive || photo.hasRAW()) { return .ask }
        return .note(.init(state: .init(changed: photo.changed, isEdited: false), isHere: sent.isHere))
    }
}
