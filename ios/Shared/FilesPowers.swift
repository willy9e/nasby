import CryptoKit
import FileProvider

// What Apple's Files app offers for what's on the NAS. It goes by what the account may do, as the app's own pages do. Those
// show the NAS's words when it won't do something, and in Files nobody gets to read why a name went back to what it was:
// so what the NAS is known to turn down isn't offered there. (Here and not with the extension, where no test can look.)

extension Me {
    /// Any file can be read. It's written to where the NAS keeps what was there (`savesOver`), by an account that may change it.
    func filesPowers(file path: String, savesOver: Bool = false) -> NSFileProviderItemCapabilities {
        var powers: NSFileProviderItemCapabilities = .allowsReading
        if may(.organize, at: [path]) {
            powers.insert(.allowsRenaming)
            if savesOver { powers.insert(.allowsWriting) }
            // iOS drops a file that may be moved in any folder that takes files, for it has one power for new ones and for those. An
            // account that adds files and moves none could put one from its private folder where the NAS won't have it, so nothing is
            // moved here by that one. (And one that moves files and adds none finds no folder for them but its private one.)
            if may(.organize) || !may(.add) { powers.insert(.allowsReparenting) }
        }
        if may(.delete, at: [path]) { powers.insert(.allowsDeleting) }
        return powers
    }

    /// `locked` is as the NAS lists the folder. It's nil in the lists above the folders that an account is kept to: they have
    /// only the way there, and don't say it. `shared` is what the NAS says somebody shared with such an account (`isUnsure`).
    func filesPowers(folder path: String, locked: Bool?, shared: [String] = []) -> NSFileProviderItemCapabilities {
        if locked == true { return [] }
        var powers: NSFileProviderItemCapabilities = .allowsContentEnumerating
        // Nothing goes into a folder on the way there
        if isUnsure(of: path, locked: locked), !shared.contains(where: { $0.onDisk == path.onDisk }) { return powers }
        if may(.add, at: [path]) { powers.insert(.allowsAddingSubItems) }
        // Nasby's top folders are its own: things go inside them, and they stay
        guard let slash = path.lastIndex(of: "/") else { return powers }
        // A private folder is called after its account, and nobody can change that here (files._not_a_home). The app can't tell which
        // those are: by the owner, who has none, all are offered another name, and by an Admin nothing that's beside their own.
        let isBesideTheirs = hasSwitches && String(path[..<slash]).onDisk == homes?.onDisk
        if !isBesideTheirs, !keepsItsName(locked: locked), mayTakeFolder(path, .organize) { powers.insert(.allowsRenaming) }
        if mayTakeFolder(path, .delete) { powers.insert(.allowsDeleting) }
        return powers
    }

    /// Whether the app can't tell what a folder is to an account that's kept to some: on the way to one of those, or shared with it
    /// by somebody. The NAS lists the two alike, and says which it is when it's asked (`FoldersShared`).
    func isUnsure(of path: String, locked: Bool?) -> Bool { hasSwitches && isLimited && locked == nil && !isAmongItsFolders(path) }

    /// Whether a new folder in this one has to have its name before the NAS makes it (`FoldersUnnamed`). Files makes "untitled folder"
    /// first and lets somebody type then: where it offers no other name for one, it would be called that for good.
    func mustNameFolderFirst(in place: String) -> Bool {
        may(.add, at: [place]) && !filesPowers(folder: "\(place)/new", locked: false).contains(.allowsRenaming)
    }
}

extension NSFileProviderItemCapabilities {
    /// For `metadataVersion`: where something is, and what's offered of it. While that stays the same, iOS goes on showing
    /// what it has. It takes 128 bytes, and a path can be longer.
    func version(at path: String) -> Data { Data(SHA256.hash(data: Data("\(rawValue) \(path)".utf8))) }
}
