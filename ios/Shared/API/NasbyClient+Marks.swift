import Foundation

// Favorites and the archive of Photos (app/nasby/marks.py): what each account says of a photo for itself.

extension ServerConfig {
    /// Whether this account has them. An older NAS has neither, and an account kept to some folders has no
    /// Photos page, so the NAS refuses it both.
    var marksPhotos: Bool { photoMarks == true && me.folders?.isEmpty != false }
}

extension NasbyClient {
    /// The most the NAS takes at once.
    static let mostMarked = 5000

    /// Marks photos on the NAS for this account. Gives those it was done to: one that's gone, or that the
    /// account can't see, isn't among them.
    func markPhotos(_ ids: [Int], favorite: Bool? = nil, archived: Bool? = nil) async throws -> [Int] {
        struct Marked: Decodable { var ids: [Int] }
        var body: [String: J] = ["ids": .ints(ids)]
        if let favorite { body["favorite"] = .b(favorite) }
        if let archived { body["archived"] = .b(archived) }
        let done: Marked = try await ask("/api/photos/marks", .o(body))
        return done.ids
    }
}
