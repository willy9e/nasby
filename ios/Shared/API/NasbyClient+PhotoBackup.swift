import Foundation

// The photo backup's own addresses (app/nasby/photo_backup.py on the NAS): the phone says what it has, and the NAS what's missing.

/// What a file is of a photo. One photo has a `photo` or a `video`, and at most one of each of the others.
enum PhotoPart: String, Codable, Sendable, CaseIterable {
    case photo, video
    /// The clip of a Live Photo.
    case motion
    case raw
    case edit
    case editMotion = "edit_motion"
}

struct BackupQuestion: Encodable, Sendable {
    struct Photo: Encodable, Sendable {
        /// The iPhone's own.
        var id: String
        /// When it was taken, by the iPhone's clock and with its zone: the folder goes by the day in it.
        var taken: String?
        var parts: [Part]
    }

    struct Part: Codable, Sendable, Equatable {
        var kind: PhotoPart
        /// As the iPhone calls it. What it's called on the NAS is for the NAS to say.
        var name: String
        var size: Int64
        /// `FileHash`
        var hash: String
        /// Of every byte.
        var sha256: String
    }

    var folder: String
    var pattern: String
    var device: String
    /// Somebody has said that all of it may be sent again, though the folder that photos were sent to is gone.
    var again = false
    var photos: [Photo]
}

struct BackupAnswer: Decodable, Sendable {
    struct Photo: Decodable, Sendable {
        struct Part: Decodable, Sendable {
            var kind: PhotoPart
            /// Which pieces, from 0.
            var missing: [Int]
        }

        var id: String
        /// "there", "send", "later" (the NAS is still comparing or checking it) or "no" (and `why`).
        var state: String
        var why: String?
        /// Where its pieces go.
        var send: String?
        var parts: [Part]?
    }

    /// How many bytes a piece has. The last one of a file has what's left.
    var piece: Int64
    var photos: [Photo]
}

extension NasbyClient {
    private static let backup = "/api/photos/backup"

    /// Whether this NAS takes whole photos, in pieces. Asked for no folder, one that does says that it wants one. An older one has
    /// no such address, and says that to its owner; anybody else hears that they can't do that.
    func takesWholePhotos() async throws -> Bool {
        do {
            _ = try await ask(BackupQuestion(folder: "", pattern: "", device: "", photos: []))
        } catch APIError.server(status: 400, _) {
        } catch APIError.notFound, APIError.notAllowed, APIError.server(status: 405, _) {
            return false
        }
        return true
    }

    /// Which of these photos it has, and what's missing of the others. It looks at each on its drives, which may have to start turning.
    func ask(_ question: BackupQuestion) async throws -> BackupAnswer {
        try await call(Self.backup, method: "POST", json: question, within: 120)
    }

    /// The request for one piece, for a background session to carry.
    func pieceRequest(_ n: Int, of kind: PhotoPart, send: String) -> URLRequest {
        var req = request("\(Self.backup)/\(send)/\(kind.rawValue)/\(n)", method: "PUT")
        req.setValue("application/octet-stream", forHTTPHeaderField: "Content-Type")
        return req
    }

    /// It isn't sent any more: the NAS lets go of what it has of it. One that never hears of it does so after a week.
    func giveUp(send: String) async throws {
        let (data, http) = try await self.send(request("\(Self.backup)/\(send)", method: "DELETE"))
        try Self.check(http, data)
    }
}
