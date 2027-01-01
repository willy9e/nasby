import SwiftUI

// One menu for a file, wherever it's met, and one order for what can be done with several. What's offered is
// worked out by plain functions that say which rows there are, so that it can be checked without a screen;
// the views below only draw them.

// MARK: - A file's or a folder's menu

/// A row of the menu. The order they're declared in is the order they stand in.
enum FileMenuRow: Hashable {
    case select, favorite(loved: Bool)
    case shareLink, shareWithPeople, share, addToAlbum, keepOffline, openImmich
    case rename, move, editDetails, showInFolder, lockFolder, ask
    case remind, archive(archived: Bool), cover, sensitive(on: Bool), takeOut
    case editPages, fillForm, editor(String), readAI(again: Bool), searchable, errand(ItemPieces.Errand)
    case trash

    /// Where it stands among all of them.
    var rank: Int {
        switch self {
        case .select: 0
        case .favorite: 1
        case .shareLink: 2
        case .shareWithPeople: 3
        case .share: 4
        case .addToAlbum: 5
        case .keepOffline: 6
        case .openImmich: 7
        case .rename: 8
        case .move: 9
        case .editDetails: 10
        case .showInFolder: 11
        case .lockFolder: 12
        case .ask: 13
        case .remind: 14
        case .archive: 15
        case .cover: 16
        case .sensitive: 17
        case .takeOut: 18
        case .editPages: 19
        case .fillForm: 20
        case .editor: 21
        case .readAI: 22
        case .searchable: 23
        case .errand(let one): 24 + (ItemPieces.Errand.allCases.firstIndex(of: one) ?? 0)
        case .trash: 100
        }
    }

    /// A line is drawn between one group and the next.
    var group: Int {
        switch rank {
        case ...1: 0
        case ...7: 1
        case 100: 3
        default: 2
        }
    }

    var title: String {
        switch self {
        case .select: "Select"
        case .favorite(let loved): loved ? "Not a favorite" : "Favorite"
        case .shareLink: "Share a link…"
        case .shareWithPeople: "Share with people…"
        case .share: "Share or save a copy"
        case .addToAlbum: "Add to album"
        case .keepOffline: "Keep offline"
        case .openImmich: "Open in Immich"
        case .rename: "Rename…"
        case .move: "Move to…"
        case .editDetails: "Edit details…"
        case .showInFolder: "Show in folder"
        case .lockFolder: "Lock folder…"
        case .ask: "Ask about it"
        case .remind: "Remind me…"
        case .archive(let archived): archived ? "Put back in Photos" : "Archive"
        case .cover: "Use as the album's cover"
        case .sensitive(let on): on ? "Mark as sensitive" : "Not sensitive"
        case .takeOut: "Take out of the album"
        case .editPages: "Edit pages"
        case .fillForm: "Fill in form"
        case .editor(let title): title
        case .readAI(let again): again ? "Re-read with AI" : "Read with AI vision"
        case .searchable: "Make searchable"
        case .errand(let one): one.title
        case .trash: "Move to Trash"
        }
    }

    var icon: String {
        switch self {
        case .select: "checkmark.circle"
        case .favorite(let loved): loved ? "heart.fill" : "heart"
        case .shareLink: "link"
        case .shareWithPeople: "person.badge.plus"
        case .share: "square.and.arrow.up"
        case .addToAlbum: "rectangle.stack.badge.plus"
        case .keepOffline: "arrow.down.circle"
        case .openImmich: "arrow.up.forward.square"
        case .rename: "pencil"
        case .move: "folder"
        case .editDetails: "square.and.pencil"
        case .showInFolder: "arrow.turn.down.right"
        case .lockFolder: "lock"
        case .ask: "sparkles"
        case .remind: "bell.badge"
        case .archive(let archived): archived ? "tray.and.arrow.up" : "archivebox"
        case .cover: "photo.on.rectangle"
        case .sensitive(let on): on ? "eye.slash" : "eye"
        case .takeOut: "minus.circle"
        case .editPages: "doc.on.doc"
        case .fillForm: "checklist"
        case .editor: "pencil.and.scribble"
        case .readAI: "text.viewfinder"
        case .searchable: "doc.text.magnifyingglass"
        case .errand(let one): one.icon
        case .trash: "trash"
        }
    }

    static func ordered(_ rows: [FileMenuRow]) -> [FileMenuRow] { rows.sorted { $0.rank < $1.rank } }

    /// The rows by group, without the empty ones.
    static func groups(_ rows: [FileMenuRow]) -> [[FileMenuRow]] {
        (0...3).map { group in ordered(rows).filter { $0.group == group } }.filter { !$0.isEmpty }
    }
}

/// Which rows a file, a folder or a picture has. Every one is asked what this account may do; before the NAS
/// has said who this is, nothing is held back.
enum FileMenus {
    /// Where the file is met.
    enum Place: Equatable {
        case browse, search, home
        /// Its own page. Reached from its folder, "Show in folder" would only lead back.
        case page(inFolder: Bool)
    }

    /// `busy`: the NAS is still at a change to it, so nothing else can be done with it. `kept`: there's a copy here.
    /// `extras`: what only a page has for it.
    static func file(_ item: Item, me: Me?, in place: Place, busy: Bool = false, kept: Bool = false,
                     extras: [FileMenuRow] = []) -> [FileMenuRow] {
        var rows: [FileMenuRow] = []
        let isPage = if case .page = place { true } else { false }
        if place == .browse || place == .search { rows.append(.select) }
        if place == .search || place == .home || place == .page(inFolder: false) { rows.append(.showInFolder) }
        guard !busy else { return FileMenuRow.ordered(rows) }
        let media = item.kind == "image" || item.kind == "video"
        let organizes = me?.may(.organize, at: [item.path]) ?? true
        if me?.mayLink(to: item.path) ?? true { rows.append(.shareLink) }
        rows.append(.share)
        // The page had it for any file before the lists had it for pictures and videos
        if media || isPage { rows.append(.addToAlbum) }
        if !kept { rows.append(.keepOffline) }
        if organizes {
            rows += [.rename, .move, .editDetails]
            if isPage {
                rows.append(.remind)
                if media { rows.append(.sensitive(on: item.sensitive != true)) }
            }
        }
        if me?.may(.delete, at: [item.path]) ?? true { rows.append(.trash) }
        return FileMenuRow.ordered(rows + extras)
    }

    static func folder(_ can: FilesExtra.FolderPowers, asks: Bool) -> [FileMenuRow] {
        var rows: [FileMenuRow] = []
        if can.links { rows.append(.shareLink) }
        if can.gives { rows.append(.shareWithPeople) }
        if can.renames { rows.append(.rename) }
        // At the top too, as on the web: a drive of its own stays where it is, and the NAS says so
        if can.moves { rows.append(.move) }
        if can.locks { rows.append(.lockFolder) }
        if asks { rows.append(.ask) }
        if can.trashes { rows.append(.trash) }
        return FileMenuRow.ordered(rows)
    }

    /// A picture on a page of Photos, or in the viewer. `picking`: it's on a page, where several can be picked and
    /// there's no heart beside the menu. `shows`: there's a way to its folder from here.
    static func shot(_ shot: Shot, me: Me?, album: AlbumPage.Info?, markable: Bool, picking: Bool, shows: Bool, kept: Bool) -> [FileMenuRow] {
        let can = ShotPowers([shot], me: me, album: album)
        var rows: [FileMenuRow] = [.share]
        if picking {
            rows.append(.select)
            if markable { rows.append(.favorite(loved: shot.has(.favorite))) }
        }
        if can.files, let file = shot.file {
            rows.append(.addToAlbum)
            if !kept { rows.append(.keepOffline) }
            if can.links { rows.append(.shareLink) }
            // One that comes without its folder is in none this account can open
            if shows, !file.path.isEmpty { rows.append(.showInFolder) }
        }
        if shot.link != nil { rows.append(.openImmich) }
        if can.organizes { rows += [.rename, .move, .editDetails] }
        if markable { rows.append(.archive(archived: shot.has(.archived))) }
        // The NAS takes no cover that this account can't open, which comes without its folder
        if let album, shot.isPicture, album.mine || can.takesOut, album.cover != shot.file?.id, shot.file?.path != "" {
            rows.append(.cover)
        }
        if can.marks { rows.append(.sensitive(on: !shot.sensitive)) }
        if can.takesOut, album != nil { rows.append(.takeOut) }
        if can.deletes { rows.append(.trash) }
        return FileMenuRow.ordered(rows)
    }
}

/// The rows as a menu has them.
struct FileMenuView: View {
    var rows: [FileMenuRow]
    var disabled: Set<FileMenuRow> = []
    /// Where "Open in Immich" goes.
    var link: URL?
    /// Without lines, as VoiceOver's list of a row's actions has them.
    var isFlat = false
    var perform: @MainActor (FileMenuRow) -> Void

    var body: some View {
        if isFlat {
            ForEach(rows, id: \.self) { row($0) }
        } else {
            // Select stands in a section of its own too: at the top of the menu itself VoiceOver is told it's "selected"
            ForEach(FileMenuRow.groups(rows), id: \.self) { group in
                Section { ForEach(group, id: \.self) { row($0) } }
            }
        }
    }

    @ViewBuilder private func row(_ row: FileMenuRow) -> some View {
        switch row {
        case .openImmich:
            if let link { Link(destination: link) { Label(row.title, systemImage: row.icon) } }
        case .trash:
            Button(row.title, systemImage: row.icon, role: .destructive) { perform(row) }.tint(.red)
        default:
            Button(row.title, systemImage: row.icon) { perform(row) }.disabled(disabled.contains(row))
        }
    }
}

// MARK: - The bar over several

/// What stands on the bar, from the left.
enum BarSlot: Hashable {
    case favorite, takeOut, move, album, keep, share, trash, more, sensitive, notSensitive

    static func files(_ page: FilesExtra.FilePowers) -> [BarSlot] {
        var slots: [BarSlot] = []
        if page.organizes { slots.append(.move) }
        slots += [.album, .keep, .share]
        if page.deletes { slots.append(.trash) }
        if page.hasMore { slots.append(.more) }
        return slots
    }

    /// The same order over photos. A heart, and "Take out" in an album, stand in front while the bar has five or
    /// fewer with them; else they're in More.
    static func photos(_ page: ShotPowers, hearts: Bool, edits: Bool) -> [BarSlot] {
        var slots: [BarSlot] = []
        if page.organizes { slots.append(.move) }
        if page.files { slots += [.album, .keep] }
        slots.append(.share)
        if page.deletes { slots.append(.trash) }
        var more = page.organizes || page.makes || hearts || edits
        var front: [BarSlot] = []
        for one in [hearts ? BarSlot.favorite : nil, page.takesOut ? .takeOut : nil].compactMap(\.self) {
            if slots.count + front.count + (more ? 1 : 0) < 5 { front.append(one) } else { more = true }
        }
        if more {
            slots.append(.more)
        } else if page.marks {
            // Immich's own, of which there's nothing else to do
            slots += [.sensitive, .notSensitive]
        }
        return front + slots
    }
}

/// A row of the bar's More, over files and over photos alike, in the order they stand in.
enum MoreRow: Hashable {
    case favorite(loved: Bool)
    case addTag, removeTag, category
    case editDetails, date, place, rating
    case rename, combine
    case archive(archived: Bool), sensitive(on: Bool), takeOut, searchable, vision

    var rank: Int {
        switch self {
        case .favorite: 0
        case .addTag: 1
        case .removeTag: 2
        case .category: 3
        case .editDetails: 4
        case .date: 5
        case .place: 6
        case .rating: 7
        case .rename: 8
        case .combine: 9
        case .archive: 10
        case .sensitive(let on): on ? 11 : 12
        case .takeOut: 13
        case .searchable: 14
        case .vision: 15
        }
    }

    static func groups(_ rows: [MoreRow]) -> [[MoreRow]] {
        let sorted = rows.sorted { $0.rank < $1.rank }
        return [0...0, 1...3, 4...7, 8...9, 10...15].map { ranks in sorted.filter { ranks.contains($0.rank) } }.filter { !$0.isEmpty }
    }

    /// Over selected files. `ai`: the NAS has the add-on that reads with it.
    static func files(_ files: [Item], can: FilesExtra.FilePowers, runsIt: Bool, ai: Bool) -> [MoreRow] {
        var rows: [MoreRow] = []
        if can.organizes {
            rows += [.addTag, .removeTag, .category, .editDetails, .rename]
            let pictures = files.filter { $0.kind == "image" || $0.kind == "video" }
            if !pictures.isEmpty { rows.append(.sensitive(on: !pictures.allSatisfy { $0.sensitive == true })) }
        }
        if can.makes { rows.append(.combine) }
        if runsIt, files.contains(where: { $0.type == "pdf" }) { rows.append(.searchable) }
        if runsIt, ai, files.contains(where: { $0.kind == "pdf" || $0.kind == "image" }) { rows.append(.vision) }
        return rows.sorted { $0.rank < $1.rank }
    }

    /// Over selected photos. `bar` is what stands on the bar, which isn't said twice.
    static func photos(_ chosen: [Shot], can: ShotPowers, bar: [BarSlot], hearts: Bool, markable: Bool, edits: Bool) -> [MoreRow] {
        var rows: [MoreRow] = []
        if hearts, markable, !bar.contains(.favorite) { rows.append(.favorite(loved: chosen.allSatisfy { $0.has(.favorite) })) }
        if edits { rows += [.date, .place, .rating] }
        if can.takesOut, !bar.contains(.takeOut) { rows.append(.takeOut) }
        if markable { rows.append(.archive(archived: chosen.allSatisfy { $0.has(.archived) })) }
        if can.marks {
            if chosen.contains(where: { !$0.sensitive }) { rows.append(.sensitive(on: true)) }
            if chosen.contains(where: \.sensitive) { rows.append(.sensitive(on: false)) }
        }
        if can.organizes { rows += [.addTag, .removeTag, .category, .rename] }
        if can.makes { rows.append(.combine) }
        return rows.sorted { $0.rank < $1.rank }
    }
}

// MARK: - The words before the Trash

extension FilesExtra {
    static func trashQuestion(_ name: String) -> String { "Move “\(name)” to the Trash?" }

    static func trashNote(_ n: Int) -> String {
        n == 1 ? "It stays in Nasby's Trash for a while, where it can be put back." : "They stay in Nasby's Trash for a while, where they can be put back."
    }
}

// MARK: - What a menu asks about one file

extension View {
    /// The box a new name is typed in.
    func renames(_ asked: Binding<Item?>, _ rename: @escaping (Item, String) -> Void) -> some View {
        modifier(RenamesFile(asked: asked, rename: rename))
    }

    /// The form for a file's details, for a page that only has a list's few facts about it.
    func editsDetails(_ asked: Binding<Item?>, problem: Binding<String?>, saved: @escaping (Item) -> Void) -> some View {
        modifier(EditsDetails(asked: asked, problem: problem, saved: saved))
    }
}

private struct RenamesFile: ViewModifier {
    @Binding var asked: Item?
    var rename: (Item, String) -> Void
    /// What's been typed; nil while the box still holds the name as it is.
    @State private var typed: String?

    func body(content: Content) -> some View {
        content
            .onChange(of: asked?.id) { if asked != nil { typed = nil } }
            .alert("Rename", isPresented: Binding(get: { asked != nil }, set: { if !$0 { asked = nil } }), presenting: asked) { item in
                TextField("Name", text: Binding(get: { typed ?? item.name }, set: { typed = $0 }))
                Button("Cancel", role: .cancel) {}
                Button("Rename") { if let new = FilesExtra.newName(typed ?? item.name, was: item.name) { rename(item, new) } }
                    .disabled((typed ?? item.name).trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            }
    }
}

private struct EditsDetails: ViewModifier {
    @Environment(Session.self) private var session
    @Binding var asked: Item?
    @Binding var problem: String?
    var saved: (Item) -> Void
    @State private var full: Item?

    func body(content: Content) -> some View {
        content
            // The form is filled from all the NAS knows: filled from a list's facts, saving would wipe the rest
            .task(id: asked?.id) {
                guard let item = asked else { return }
                let failed = await session.attempt { full = try await $0.itemPage(item.id).item }
                guard !Task.isCancelled else { return }
                problem = failed
                asked = nil
            }
            .bareSheet(item: $full) { DetailsEditor(item: $0) { saved($0) } }
    }
}

// MARK: - The bar over selected files

extension FilesExtra {
    /// The bar over selected files, in Browse and in what a search found. The buttons are the list's, and stay where
    /// they are; which of them do something is up to what's picked.
    struct SelectionBar: View {
        var page: FilePowers
        var can: FilePowers
        var chosen: [Item]
        /// What the buttons' identifiers begin with.
        var id: String
        @Binding var trashing: Bool
        var ask: (BulkAsk.What) -> Void
        var keep: () -> Void
        var trash: () -> Void
        var wish: (BulkWish) -> Void

        var body: some View {
            BulkBar {
                ForEach(BarSlot.files(page), id: \.self) { slot in button(slot) }
            }
        }

        @ViewBuilder private func button(_ slot: BarSlot) -> some View {
            switch slot {
            case .move:
                BulkButton(title: "Move", icon: "folder") { ask(.move) }.disabled(!can.organizes)
                    .accessibilityIdentifier("\(id)Move")
            case .album:
                BulkButton(title: "Album", icon: "rectangle.stack.badge.plus", says: "Add to album") { ask(.album) }
                    .accessibilityIdentifier("\(id)Album")
            case .keep:
                BulkButton(title: "Offline", icon: "arrow.down.circle", says: "Keep offline", action: keep)
                    .accessibilityIdentifier("\(id)Keep")
            case .share:
                BulkButton(title: "Share", icon: "square.and.arrow.up", says: "Share or save copies") { ask(.copies) }
                    .accessibilityIdentifier("\(id)Share")
            case .trash:
                BulkButton(title: "Trash", icon: "trash", says: "Move to Trash", warns: true) { trashing = true }
                    .disabled(!can.deletes)
                    .accessibilityIdentifier("\(id)Trash")
                    .confirmationDialog(FilesExtra.trashQuestion(chosen.count), isPresented: $trashing, titleVisibility: .visible) {
                        Button("Move to Trash", role: .destructive, action: trash)
                    } message: {
                        Text(FilesExtra.trashNote(chosen.count))
                    }
            case .more:
                BulkMore(files: chosen, can: can, wish: wish).accessibilityIdentifier("\(id)More")
            case .favorite, .takeOut, .sensitive, .notSensitive:
                EmptyView()
            }
        }
    }
}

// MARK: - The rows of a bar's More

/// The rows of More, drawn the same over files and photos.
struct MoreRowsView: View {
    var rows: [MoreRow]
    var categories: [String]
    var title: (MoreRow) -> String
    var disabled: (MoreRow) -> Bool = { _ in false }
    var perform: @MainActor (MoreRow) -> Void
    /// A category was chosen; "" takes it off.
    var category: @MainActor (String) -> Void

    var body: some View {
        ForEach(MoreRow.groups(rows), id: \.self) { group in
            Section {
                ForEach(group, id: \.self) { row in
                    if row == .category {
                        Menu("Set category", systemImage: "square.grid.2x2") {
                            Button("(none)") { category("") }
                            ForEach(categories, id: \.self) { name in Button(name) { category(name) } }
                        }
                        .disabled(disabled(row))
                    } else {
                        Button(title(row), systemImage: icon(row)) { perform(row) }.disabled(disabled(row))
                    }
                }
            }
        }
    }

    private func icon(_ row: MoreRow) -> String {
        switch row {
        case .favorite(let loved): loved ? "heart.fill" : "heart"
        case .addTag: "tag"
        case .removeTag: "tag.slash"
        case .category: "square.grid.2x2"
        case .editDetails: "square.and.pencil"
        case .date: "calendar"
        case .place: "mappin.and.ellipse"
        case .rating: "star"
        case .rename: "pencil"
        case .combine: "doc.on.doc"
        case .archive(let archived): archived ? "tray.and.arrow.up" : "archivebox"
        case .sensitive(let on): on ? "eye.slash" : "eye"
        case .takeOut: "minus.circle"
        case .searchable: "doc.text.magnifyingglass"
        case .vision: "text.viewfinder"
        }
    }
}

extension MoreRow {
    /// The words, when how many files it's for doesn't come into them. `files` is how many are selected.
    func words(files: Int) -> String {
        switch self {
        case .favorite(let loved): loved ? "Not a favorite" : "Favorite"
        case .addTag: "Add tag"
        case .removeTag: "Remove tag"
        case .category: "Set category"
        case .editDetails: "Edit details…"
        case .date: "Date and time…"
        case .place: "Place…"
        case .rating: "Rating…"
        case .rename: "Rename…"
        case .combine: files > 1 ? "Combine into a PDF" : "Edit pages"
        case .archive(let archived): archived ? "Put back in Photos" : "Archive"
        case .sensitive(let on): on ? "Mark as sensitive" : "Not sensitive"
        case .takeOut: "Take out of the album"
        case .searchable: "Make searchable"
        case .vision: "Read with AI vision"
        }
    }
}
