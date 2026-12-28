import Foundation

// Saving over a file, which a Nasby after 0.29.1 does: what was there is kept as an earlier version or in its
// Trash. Here and not with the Files extension, where no test can look.

/// What saving a changed file came to.
enum SavedOver: Equatable {
    /// It's the file on the NAS now, which has this state.
    case saved(state: String)
    /// It couldn't go over the original, which stays as it is: it's under this path, as a file of its own.
    case copied(path: String)
}

private let saving = Locked<[URL: (yes: Bool, at: ContinuousClock.Instant)]>([:])

extension NasbyClient {
    /// Whether the NAS can save over a file. It's asked without saying which one, so nothing can be written: a NAS
    /// that can says what's missing, and an older one has no such address. Any other answer, or none, is thrown: taken
    /// for a no, it would leave what an app wrote on this iPhone for good.
    func savesOver() async throws -> Bool {
        if let known = saving.value[base], ContinuousClock.now - known.at < .seconds(600) { return known.yes }
        let (body, reply) = try await send(request("/api/fs/replace", method: "POST"), upload: .data(Data()))
        var yes = false
        do {
            try Self.check(reply, body)
        } catch APIError.server(status: 422, _) {
            yes = true
        } catch APIError.notFound, APIError.notAllowed, APIError.server(status: 405, _) {}
        saving.value[base] = (yes, .now)
        return yes
    }

    /// Saves a changed file over the original, of which `state` is what the app had (the X-OneNAS-State of the
    /// download; nil where there's no telling). When that one has changed since, or can't be kept, the changed file
    /// goes beside it instead, so both are there. `key` is for that one (`UploadKey`). Any other no is thrown.
    func saveOver(item id: Int, state: String?, with file: URL, named name: String, in folder: String, key: String,
                  gone: (@Sendable (Double) -> Void)? = nil) async throws -> SavedOver {
        struct Replaced: Decodable { var state: String }
        if let state {
            var req = request("/api/fs/replace", ["item_id": String(id), "state": state], method: "POST")
            req.setValue("application/octet-stream", forHTTPHeaderField: "Content-Type")
            let (body, http) = try await send(req, upload: .file(file), gone: gone)
            do {
                try Self.check(http, body)
                let reply: Replaced = try Self.decode(body)
                return .saved(state: reply.state)
            } catch APIError.server(status: 409, _) {}
        }
        let (body, http) = try await send(uploadRequest(name: name, to: folder, key: key), upload: .file(file), gone: gone)
        try Self.check(http, body)
        let landed: PathReply = try Self.decode(body)
        let size = try file.resourceValues(forKeys: [.fileSizeKey]).fileSize.map(Int64.init)
        guard landed.bytes ?? size == size else { throw APIError.server(status: 500, message: "It didn't arrive whole.") }
        return .copied(path: landed.path)
    }
}

/// The state of each file the Files app has fetched, by the version iOS has of it: by that the NAS tells whether
/// what's saved over it is still what was opened.
struct FilesOpened: Sendable {
    var file = SharedStore.container.appendingPathComponent("files-states.json")
    private static let lock = NSLock()

    private struct Note: Codable {
        var state: String
        var at: Date
    }

    private func read() -> [String: Note] {
        (try? Data(contentsOf: file)).flatMap { try? JSONDecoder().decode([String: Note].self, from: $0) } ?? [:]
    }

    private func name(_ id: Int, _ version: Data) -> String { "\(id) \(version.base64EncodedString())" }

    func keep(_ state: String, for id: Int, as version: Data) {
        Self.lock.withLock {
            var all = read()
            all[name(id, version)] = Note(state: state, at: .now)
            // The ones fetched longest ago go: saved over after that, such a file goes beside the original
            for old in all.sorted(by: { $0.value.at > $1.value.at }).dropFirst(3000) { all[old.key] = nil }
            try? JSONEncoder().encode(all).write(to: file, options: .atomic)
        }
    }

    func state(for id: Int, as version: Data) -> String? { Self.lock.withLock { read()[name(id, version)]?.state } }
}
