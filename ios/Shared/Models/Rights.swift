import Foundation

// What an account may do, as the NAS decides it (accounts.why_not) and the web app shows it (can, canAll
// and runsIt in router.ts). The NAS has the last word.

/// The switches an account has.
enum Right: String, CaseIterable, Codable, Sendable { case add, organize, delete, share, ask, addons }

/// Where an account's switches started (rights.py).
enum Level: String, CaseIterable, Codable, Sendable {
    case viewer, contributor, editor, admin

    var starts: Set<Right> {
        switch self {
        case .viewer: [.ask]
        case .contributor: [.add, .ask]
        case .editor, .admin: Set(Right.allCases)
        }
    }
}

extension Me {
    /// A NAS from before there were switches sends none, and goes by two roles.
    var hasSwitches: Bool { rights != nil }
    /// The owner, and an Admin.
    var runsIt: Bool { admin ?? owner }
    /// Kept to some folders: the NAS answers such an account only about its files, albums and the library.
    var isLimited: Bool { !runsIt && !(folders ?? []).isEmpty }

    /// Whether the account may do this: to these files or folders, or without any, at all. In its own private
    /// folder everything goes, and what somebody shared from theirs is for looking at. For something that's to
    /// be put into a folder, give the folder. Without switches the paths make no difference.
    func may(_ right: Right, at paths: [String] = []) -> Bool {
        if runsIt { return true }
        guard let rights else { return !isLimited && (role == "editor" || right == .ask || right == .addons) }
        let on = rights.contains(right.rawValue)
        if paths.isEmpty { return on }
        let homes = homes
        return paths.allSatisfy { Self.path($0, isIn: home) || (on && !Self.path($0, isIn: homes)) }
    }

    /// Where everybody's private folders are: beside one's own.
    var homes: String? { home.flatMap { own in own.lastIndex(of: "/").map { String(own[..<$0]) } } }

    /// For what isn't about one file but about everybody's: people's names, saved searches, playlists.
    func mayEverywhere(_ right: Right) -> Bool { may(right) && !isLimited }

    /// Where this account puts what it adds: the usual folder, or else its private one, or nil for nowhere.
    func placeToAdd(_ usual: String) -> String? {
        if mayAdd(to: usual) { return usual }
        if let home, may(.add, at: [home]) { return home }
        return nil
    }

    /// Whether what it adds can go into this folder, as far as the app knows: one that was only shared with an account
    /// that's kept to some folders isn't among them.
    func mayAdd(to folder: String) -> Bool { isAmongItsFolders(folder) && may(.add, at: [folder]) }

    /// The folders of an account that's kept to some, its private one among them. None for any other: that one has it all.
    var itsFolders: [String] { isLimited ? (folders ?? []) + [home].compactMap(\.self) : [] }

    /// Whether an account that's kept to some folders has this in one of them. Any other has it all.
    func isAmongItsFolders(_ path: String) -> Bool { !isLimited || itsFolders.contains { Self.path(path, isIn: $0) } }

    /// Who can do what this account can't, for a sentence that sends somebody there. With switches there may be Admins
    /// too. What an Admin can't do is the owner's.
    static func whoRuns(for me: Me?) -> String { me.map { $0.hasSwitches && !$0.runsIt } == true ? "whoever runs Nasby" : "the owner" }

    // ---------------------------------------------------------------- what takes more than one switch, or another

    /// Whether it may do this somewhere at all: with the switch anywhere, and without it in its private folder.
    func maySomewhere(_ right: Right) -> Bool { may(right) || home.map { may(right, at: [$0]) } == true }

    /// Renaming or moving a folder (`organize`), or putting it in the Trash (`delete`). One's own private folder stays
    /// where it is, whoever asks. A NAS without switches says that itself.
    func mayTakeFolder(_ path: String, _ right: Right) -> Bool {
        may(right, at: [path]) && !(hasSwitches && path.onDisk == home?.onDisk) && !hasTheHomes(path)
    }

    /// Whether everybody's private folders are in this folder. They'd go along with it, so what's done with all that's in one is for
    /// whoever runs Nasby then (accounts.check_whole): its name and place, the Trash, a link to it and sharing it. Things are put into
    /// it as into any other. A NAS without switches says this itself too.
    private func hasTheHomes(_ path: String) -> Bool { hasSwitches && !runsIt && homes.map { Self.path($0, isIn: path) } == true }

    /// Whether a folder has to go on being called what it is: one that an account is kept to, or that was shared with such an account.
    /// Under another name it wouldn't be the account's any more, so the NAS says no (files._not_ours). It lists those as it does the
    /// way down to them, without saying whether they're locked. They may be moved into another of its folders, or deleted.
    func keepsItsName(locked: Bool?) -> Bool { isLimited && locked == nil }

    /// A link for somebody without an account takes the switch, for what's in the private folder too. What was only
    /// shared with an account kept to some folders isn't its own to pass on (accounts.check_own).
    func mayLink(to path: String) -> Bool { may(.share) && may(.share, at: [path]) && isAmongItsFolders(path) && !hasTheHomes(path) }

    /// A link that others put files in by: they're added there on this account's say. That passes nothing on, so it goes
    /// for a folder that was shared with it too.
    func mayGetFiles(in folder: String) -> Bool { may(.share) && may(.share, at: [folder]) && may(.add, at: [folder]) }

    /// Sharing files or folders with other accounts. Again not what was only shared with this one.
    /// On a NAS without switches every account may.
    func mayGive(_ paths: [String]) -> Bool {
        !hasSwitches || (may(.share, at: paths) && paths.allSatisfy { isAmongItsFolders($0) && !hasTheHomes($0) })
    }

    /// Sharing an album that these files are in, or putting them in one that's shared. What was only shared with this
    /// account stands in nobody's way: the others don't see it there. Nil when the files aren't known, and for a smart
    /// album, which has none of its own: that goes by the switch.
    func mayGiveAlbum(of paths: [String]?) -> Bool {
        guard let paths else { return mayGive([]) }
        let homes = homes
        let own = paths.filter { Self.path($0, isIn: home) || (!Self.path($0, isIn: homes) && isAmongItsFolders($0)) }
        return own.isEmpty || mayGive(own)
    }

    /// Taking back a move (accounts.undoing): one into the Trash or out of it is about deleting, where it's outside the
    /// Trash. Any other is about both places.
    func mayUndo(from was: String, to now: String) -> Bool {
        let live = [was, now].filter { !$0.onDisk.starts(with: "_to_delete/".onDisk) }
        return live.count == 2 ? may(.organize, at: live) : may(.delete, at: live.isEmpty ? [was, now] : live)
    }

    /// Changing files by asking for it, everywhere ("") or in one folder.
    func mayChangeByAsking(in folder: String) -> Bool { may(.ask) && may(.organize, at: folder.isEmpty ? [] : [folder]) }

    /// The folder itself or something in it, by whole parts and as the NAS compares: byte for byte.
    static func path(_ path: String, isIn folder: String?) -> Bool {
        guard let folder else { return false }
        return path.onDisk == folder.onDisk || path.onDisk.starts(with: "\(folder)/".onDisk)
    }
}

extension String {
    /// The same words at the start of a sentence.
    var atStart: String { prefix(1).uppercased() + dropFirst() }
}
