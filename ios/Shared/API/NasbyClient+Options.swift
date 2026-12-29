import Foundation

// An account's options: how it wants the menu and each page (app/nasby/prefs.py). They're kept on
// the NAS, so what's chosen in the web app holds here, and the other way round.

/// What the NAS answers when options are asked for or changed.
struct OptionsReply: Codable, Sendable {
    /// Every option as it holds now: the usual ones filled in, and what was fixed on top.
    var prefs: [String: PrefValue]
    var defaults: [String: PrefValue]?
    /// What whoever runs Nasby fixed for this account.
    var locked: [String: PrefValue]?
    /// Whose they are, when it's somebody else's that were asked for.
    var name: String?
}

extension NasbyClient {
    /// This account's options as they hold now.
    func options() async throws -> OptionsReply { heard(try await get("/api/prefs")) }

    /// Changes some of this account's options, and says how all of them hold now. The NAS takes all of
    /// them or none.
    func change(options: [String: PrefValue]) async throws -> OptionsReply { try await change("/api/prefs", asSent(options: options)) }

    /// An older NAS doesn't have all the options there are here. It turns one down by its own name for it,
    /// which is on no page: "Unknown option library.subs".
    private func change(_ path: String, _ json: some Encodable) async throws -> OptionsReply {
        do {
            return heard(try await call(path, method: "PUT", json: json))
        } catch APIError.server(status: 400, message: let words) where words.hasPrefix("Unknown option ") {
            throw APIError.server(status: 400, message: "Your Nasby doesn't have this option yet. It comes with an update.")
        }
    }

    // Whoever runs Nasby sees to the other accounts' as well. An Admin's are only the owner's to change.

    func options(of account: Int) async throws -> OptionsReply { heard(try await get("/api/accounts/\(account)/prefs")) }

    func change(options: [String: PrefValue], of account: Int) async throws -> OptionsReply {
        try await change("/api/accounts/\(account)/prefs", ["prefs": asSent(options: options)])
    }

    /// Locks pages off for another account, or lets go of them (with a no), and leaves the others as
    /// they are by then. Nil from an older NAS: it takes no notice, and wants the whole list (`fix`).
    func lock(pages: [String: Bool], for account: Int) async throws -> OptionsReply? {
        let on = pages.filter(\.value).keys.sorted(), off = pages.filter { !$0.value }.keys.sorted()
        let reply: OptionsReply = try await call("/api/accounts/\(account)/prefs", method: "PUT", json: ["lock_pages": on, "unlock_pages": off])
        let now = Set(reply.locked?["menu.hidden"]?.words ?? [])
        return now.isSuperset(of: on) && now.isDisjoint(with: off) ? heard(reply) : nil
    }

    /// Fixes options for another account, which then can't change them: `menu.hidden` and
    /// `photos.sensitive` are the two that the NAS lets be fixed. All that stays fixed is to be named: an older
    /// NAS lets go of what isn't.
    func fix(options: [String: PrefValue], for account: Int) async throws -> OptionsReply {
        heard(try await call("/api/accounts/\(account)/prefs", method: "PUT", json: ["locked": options]))
    }

    /// Options as the app calls them, whatever the NAS calls them. It notes which the NAS goes by.
    func heard(options: [String: PrefValue]) -> [String: PrefValue] {
        if let old = Before.isOld(options, Before.options) { hasOldOptions.value = old }
        return Before.renaming(options, Before.options)
    }

    private func heard(_ reply: OptionsReply) -> OptionsReply {
        var reply = reply
        reply.prefs = heard(options: reply.prefs)
        reply.defaults = reply.defaults.map(heard(options:))
        reply.locked = reply.locked.map(heard(options:))
        return reply
    }

    private func asSent(options: [String: PrefValue]) -> [String: PrefValue] {
        hasOldOptions.value ? Before.asOlder(options, Before.options) : options
    }
}
