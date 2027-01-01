import AppKit
import QuickLook
import SwiftUI

// Open, Quick Look, Rename and Move to Trash in the menu bar, on the pages with files that aren't Browse (which
// has its own, MacBrowse). Each does what the file's menu there does, and is gray where that has no such row.

/// Which of the four there are for what a page has chosen.
struct MacFileOffer: Equatable {
    var open = false, quickLook = false, rename = false, trash = false

    /// Files picked in a list. All but Move to Trash are about one file.
    static func chosen(_ files: [Item], me: Me?, busy: Bool = false) -> MacFileOffer {
        guard let first = files.first, !busy else { return MacFileOffer() }
        let can = FilesExtra.FilePowers(files, me: me), one = files.count == 1
        return MacFileOffer(open: one && mayGet(first, me), quickLook: one, rename: one && can.organizes, trash: can.deletes)
    }

    /// Photos picked on a page. One that's only in Immich is no file to open or rename.
    static func picked(_ shots: [Shot], can: ShotPowers, me: Me?, busy: Bool = false) -> MacFileOffer {
        guard let first = shots.first, !busy else { return MacFileOffer() }
        let file = shots.count == 1 ? first.file : nil
        return MacFileOffer(open: file.map { mayGet($0, me) } ?? false, quickLook: file != nil, rename: file != nil && can.organizes, trash: can.deletes)
    }

    /// The one file a page is about: what its menu has is what there is.
    static func menu(_ rows: [FileMenuRow], of file: Item?, me: Me?) -> MacFileOffer {
        MacFileOffer(open: file.map { mayGet($0, me) } ?? false, quickLook: file != nil, rename: rows.contains(.rename), trash: rows.contains(.trash))
    }

    /// Handing a copy to another app is getting the file.
    private static func mayGet(_ file: Item, _ me: Me?) -> Bool { me?.mayGetFiles(in: file.folder) ?? true }
}

/// A copy of a file for this Mac to show or open, as the file's own page brings one.
enum MacCopy {
    /// Not of a picture this account has veiled: that one is seen only where its page says so.
    @MainActor static func fetch(_ item: Item, _ session: Session, problem: Binding<String?>, then: @escaping @MainActor (URL) -> Void) {
        guard !(session.config?.sensitiveMode ?? .blur).veils(item.sensitive), let client = session.client else { return }
        Task {
            var file: URL?
            problem.wrappedValue = await session.attempt { _ in file = try await Opened.shared.file(for: item, from: client) { _ in } }
            if let file { then(file) }
        }
    }
}

/// Puts a page's four into the menu bar.
struct MacFileCommands: ViewModifier {
    var offer: MacFileOffer
    var file: Item?
    /// The picture is blurred where it's chosen: it isn't opened from here.
    var veiled = false
    var rename: @MainActor () -> Void
    var trash: @MainActor () -> Void
    @Environment(Session.self) private var session
    @State private var peek: URL?
    @State private var problem: String?

    func body(content: Content) -> some View {
        content
            .quickLookPreview($peek)
            .problem($problem)
            .focusedSceneValue(\.macOpen, action(offer.open && !veiled) { fetch { NSWorkspace.shared.open($0) } })
            .focusedSceneValue(\.macQuickLook, action(offer.quickLook && !veiled) { fetch { peek = $0 } })
            .focusedSceneValue(\.macRename, action(offer.rename, rename))
            .focusedSceneValue(\.macTrash, action(offer.trash, trash))
    }

    private func action(_ isOn: Bool, _ run: @escaping @MainActor () -> Void) -> MacAction? { isOn ? MacAction(run) : nil }

    private func fetch(_ then: @escaping @MainActor (URL) -> Void) {
        if let file { MacCopy.fetch(file, session, problem: $problem, then: then) }
    }
}

/// The same for a page that may stand beside a list, where it says nothing: the list speaks for the file.
struct MacPageCommands: ViewModifier {
    var isOn: Bool
    var offer: MacFileOffer
    var file: Item
    var rename: @MainActor () -> Void
    var trash: @MainActor () -> Void

    func body(content: Content) -> some View {
        if isOn {
            content.modifier(MacFileCommands(offer: offer, file: file, rename: rename, trash: trash))
        } else {
            content
        }
    }
}
