import Foundation

/// Bringing somebody's library from Immich: GET /api/import/immich and what's sent to it. For the owner and Admins.
/// Whatever a NAS leaves out, or says in a way this app doesn't know, takes nothing else with it.
struct ImmichImport: Decodable, Sendable {
    /// The address in the NAS's Settings, whose saved key can be used. Nil for an Admin, and where there's none.
    var connected: String?
    /// Whom the photos can be for. An Admin gets only their own.
    var accounts: [Account]
    /// An import runs, this kind or from Google or iCloud, also somebody else's: nothing can be counted or started.
    var busy: Bool
    /// The last count or import this account started; the owner also an Admin's while it runs. Nil where there's none.
    var status: Status?

    struct Account: Decodable, Sendable, Hashable, Identifiable {
        /// "owner" or "user:3".
        var who: String
        var name: String
        /// The folder the photos go to unless another is typed.
        var into: String
        var id: String { who }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: Keys.self)
            who = try c.decode(String.self, forKey: .who)
            name = c.lax(.name, "")
            into = c.lax(.into, "")
        }

        private enum Keys: String, CodingKey { case who, name, into }
    }

    /// What's in the library and how much of it is to come. Nil where the key doesn't let Nasby see.
    struct Counts: Decodable, Sendable, Hashable {
        var photos = 0, videos = 0, archived = 0, favorites = 0, dates = 0, places = 0, stars = 0, descriptions = 0
        var albums: Int?, people: Int?, tags: Int?
        /// On the NAS already, came with an import before, came and was deleted here since, and still to come.
        var here = 0, came = 0, gone = 0, new = 0
        /// Of those to come: in a folder Immich only looks at, compared once they're copied.
        var compare = 0
        /// On the NAS in Immich's own storage, which goes when Immich does: copied all the same.
        var inImmich = 0
        /// Of those to come, folders whose photos look like Immich's own files: copied unless the person says they're theirs.
        var unsure: [Unsure] = []
        /// Bytes still to copy, and free on the drive they go to.
        var need: Int64 = 0, free: Int64 = 0

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: Keys.self)
            photos = c.lax(.photos, 0); videos = c.lax(.videos, 0); archived = c.lax(.archived, 0); favorites = c.lax(.favorites, 0)
            dates = c.lax(.dates, 0); places = c.lax(.places, 0); stars = c.lax(.stars, 0); descriptions = c.lax(.descriptions, 0)
            albums = c.lax(.albums, nil); people = c.lax(.people, nil); tags = c.lax(.tags, nil)
            here = c.lax(.here, 0); came = c.lax(.came, 0); gone = c.lax(.gone, 0); new = c.lax(.new, 0)
            compare = c.lax(.compare, 0); inImmich = c.lax(.inImmich, 0)
            need = c.lax(.need, 0); free = c.lax(.free, 0)
            unsure = c.lax(.unsure, [])
        }

        private enum Keys: String, CodingKey {
            case photos, videos, archived, favorites, dates, places, stars, descriptions, albums, people, tags, here, came, gone, new, compare, inImmich, need, free, unsure
        }
    }

    /// Photos in one folder that may be Immich's own: how many, and their bytes.
    struct Unsure: Decodable, Sendable, Hashable {
        var folder: String
        var n: Int
        var bytes: Int64

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: Keys.self)
            folder = try c.decode(String.self, forKey: .folder)
            n = c.lax(.n, 0); bytes = c.lax(.bytes, 0)
        }

        private enum Keys: String, CodingKey { case folder, n, bytes }
    }

    /// Something that doesn't come over, in the NAS's words, and how many where anybody can say.
    struct Left: Decodable, Sendable, Hashable {
        var what: String
        var n: Int?
        var why: String

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: Keys.self)
            what = c.lax(.what, ""); n = c.lax(.n, nil); why = c.lax(.why, "")
        }

        private enum Keys: String, CodingKey { case what, n, why }
    }

    /// What the key isn't allowed. With a `needed` one nothing comes at all.
    struct Missing: Decodable, Sendable, Hashable {
        var permission: String
        var why: String
        var needed: Bool

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: Keys.self)
            permission = c.lax(.permission, ""); why = c.lax(.why, ""); needed = c.lax(.needed, false)
        }

        private enum Keys: String, CodingKey { case permission, why, needed }
    }

    /// One that didn't come, or not all of it, and why.
    struct Problem: Decodable, Sendable, Hashable {
        var name: String
        var why: String

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: Keys.self)
            name = c.lax(.name, ""); why = c.lax(.why, "")
        }

        private enum Keys: String, CodingKey { case name, why }
    }

    struct Laid: Decodable, Sendable, Hashable {
        var favorites = 0, archived = 0, albums = 0

        init() {}

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: Keys.self)
            favorites = c.lax(.favorites, 0); archived = c.lax(.archived, 0); albums = c.lax(.albums, 0)
        }

        private enum Keys: String, CodingKey { case favorites, archived, albums }
    }

    struct Status: Decodable, Sendable, Hashable {
        /// "counting", "counted", "running", "stopped", "done" or "failed" (only a count fails).
        var state: String
        /// With stopped and failed: "you", "restart", "away", "refused", "immich", "full", "drive", "folder", "account", "nasby".
        var reason: String?
        var message: String
        var who: String
        var name: String
        var into: String
        var url: String
        /// Of this run: what was to come, how much of that has had its turn, the bytes copied, and how many were copied or found here.
        var done: Int, total: Int
        var bytes: Int64
        var copied: Int, found: Int
        var laid: Laid
        /// Photos whose date, stars, tags and names are still to be laid in the background.
        var waitingDetails: Int, waitingFaces: Int
        var facesOff: Bool
        /// People named in Immich whose name is on a photo here so far. Nil where an older NAS doesn't say.
        var peopleHere: Int?
        /// The folders of `counts.unsure` that were said to be the person's own.
        var mine: [String] = []
        var counts: Counts?
        var leftOut: [Left]
        var missing: [Missing]
        /// The first 50, and how many there were.
        var problems: [Problem]
        var problemTotal: Int
        /// The typed key is still with the NAS, and "go on" works without it.
        var keyKept: Bool, canGoOn: Bool
        var at: String?

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: Keys.self)
            state = try c.decode(String.self, forKey: .state)
            reason = c.lax(.reason, nil); message = c.lax(.message, ""); who = c.lax(.who, ""); name = c.lax(.name, "")
            into = c.lax(.into, ""); url = c.lax(.url, "")
            done = c.lax(.done, 0); total = c.lax(.total, 0); bytes = c.lax(.bytes, 0); copied = c.lax(.copied, 0); found = c.lax(.found, 0)
            laid = c.lax(.laid, Laid())
            waitingDetails = c.lax(.waitingDetails, 0); waitingFaces = c.lax(.waitingFaces, 0); facesOff = c.lax(.facesOff, false)
            peopleHere = c.lax(.peopleHere, nil)
            mine = c.lax(.mine, [])
            counts = c.lax(.counts, nil)
            leftOut = c.lax(.leftOut, []); missing = c.lax(.missing, []); problems = c.lax(.problems, [])
            problemTotal = c.lax(.problemTotal, problems.count)
            keyKept = c.lax(.keyKept, false); canGoOn = c.lax(.canGoOn, false)
            at = c.lax(.at, nil)
        }

        private enum Keys: String, CodingKey {
            case state, reason, message, who, name, into, url, done, total, bytes, copied, found, laid, waitingDetails, waitingFaces, facesOff, peopleHere, mine, counts,
                 leftOut, missing, problems, problemTotal, keyKept, canGoOn, at
        }

        var isAtWork: Bool { state == "counting" || state == "running" }
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: Keys.self)
        connected = c.lax(.connected, nil)
        // What every NAS that has this says: a reply without it is something else's
        accounts = try c.decode([Account].self, forKey: .accounts)
        busy = c.lax(.busy, false)
        status = c.lax(.status, nil)
    }

    private enum Keys: String, CodingKey { case connected, accounts, busy, status }
}

private extension KeyedDecodingContainer {
    /// The value, or `otherwise` where there's none or it isn't what was expected.
    func lax<T: Decodable>(_ key: Key, _ otherwise: T) -> T { (try? decodeIfPresent(T.self, forKey: key)) ?? otherwise }
}

extension NasbyClient {
    /// Nil where the NAS is too old to import from Immich: it doesn't know the address, and refuses it to an Admin.
    func immichImport() async throws -> ImmichImport? {
        do {
            return try await get("/api/import/immich")
        } catch APIError.notFound, APIError.notAllowed {
            return nil
        }
    }

    /// Looks at what would come over. Nothing is copied.
    func countImmich(_ asks: [String: J]) async throws { try await act("/api/import/immich/count", .o(asks)) }
    /// Copies what isn't here yet. With nothing said, what was counted, or goes on with what stopped.
    func startImmich(_ asks: [String: J] = [:]) async throws { try await act("/api/import/immich/start", .o(asks)) }
    func stopImmich() async throws { try await act("/api/import/immich/cancel") }
    /// The key goes, and the list of what hasn't come.
    func forgetImmichKey() async throws { try await act("/api/import/immich/forget") }
}
