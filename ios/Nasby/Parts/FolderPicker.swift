import SwiftUI

/// A sheet for choosing a folder on the NAS: walk down, or type a part of its name, then "Choose".
struct FolderPicker: View {
    var title = "Choose a folder"
    var action = "Choose"
    /// Folders that can't be picked or opened (when moving a folder: itself).
    var hidden: Set<String> = []
    /// What the account has to be allowed in a folder to pick it: something is to be put there.
    var needs: Right?
    var onPick: (String) -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var text = ""

    var body: some View {
        NavigationStack {
            FolderLevel(path: "", words: text.trimmingCharacters(in: .whitespaces), title: title, action: action, hidden: hidden, needs: needs,
                        pick: { _ in }, cancel: { dismiss() })
            .searchable(text: $text, placement: .navigationBarDrawer(displayMode: .always), prompt: "Find a folder")
            .navigationDestination(for: String.self) { path in
                FolderLevel(path: path, title: title, action: action, hidden: hidden, needs: needs, pick: { picked in
                    onPick(picked)
                    dismiss()
                }, cancel: { dismiss() })
            }
        }
        .sheetAcross()
        // A field behind that had the keyboard would get it again when the iPhone Duo folds, over the folders
        .onAppear { Keyboard.away() }
    }
}

extension FolderPicker {
    /// The folders with `words` in their path, as on the web: first those whose name begins with it, then those
    /// that have it in their name, then what's in such a folder. `hidden` ones aren't among them, nor what's in them.
    nonisolated static func found(by words: String, among all: [String], but hidden: Set<String> = []) -> [String] {
        func has(_ text: String, _ how: String.CompareOptions = []) -> Bool {
            text.range(of: words, options: [.caseInsensitive, .diacriticInsensitive, how]) != nil
        }
        let left = all.filter { path in !hidden.contains { path.onDisk == $0.onDisk || path.onDisk.starts(with: ($0 + "/").onDisk) } }
        let ranked = Dictionary(grouping: left) { path in
            let name = Upkeep.name(path)
            return has(name, .anchored) ? 0 : has(name) ? 1 : has(path) ? 2 : 3
        }
        return (0...2).flatMap { ranked[$0] ?? [] }
    }

    /// Where to look for one that isn't found. What's in the private folder of an account that's kept to some isn't in the NAS's list.
    nonisolated static func elsewhere(for me: Me?) -> String {
        me.map { $0.hasSwitches && $0.isLimited } == true ? "Not every folder is found this way. Walk down to one that isn't here."
            : "Nasby looks through folders up to four deep. Walk down to one that's deeper."
    }

    /// Why this one can't be picked, where something is to be put in it.
    nonisolated static func unfit(_ folder: String) -> String { "Your account can't put files in \(Upkeep.name(folder)). Choose another folder." }
}

/// One folder's folders, as rows like the ones in Files: the folder's icon on a tile, its name and
/// how much is in it.
private struct FolderLevel: View {
    @Environment(Session.self) private var session
    var path: String
    /// What's typed over it, to find a folder by.
    var words = ""
    var title: String
    var action: String
    var hidden: Set<String>
    var needs: Right?
    var pick: (String) -> Void
    var cancel: () -> Void = {}
    @State private var folders: Loaded<[BrowseFolder]> = .waiting
    /// All there are, by their paths. They're asked for once somebody types.
    @State private var all: Loaded<[String]> = .waiting
    @State private var naming = false
    @State private var newName = ""
    @State private var problem: String?

    private func child(_ name: String) -> String { path.isEmpty ? name : "\(path)/\(name)" }
    private var name: String { Upkeep.name(path) }
    /// The NAS puts nothing in a folder that's only shown as the way down to another.
    private func may(_ right: Right) -> Bool { FilesExtra.may(right, in: path, showing: folders.value ?? [], me: session.config?.me) }
    private var isFit: Bool { needs.map(may) ?? true }

    var body: some View {
        page
            .navigationTitle(path.isEmpty ? title : name)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                // Beside Back and what the page is for, a short bar has room for the folder's name or for this
                if path.isEmpty || PageBarRoom.holds(PageBarRoom.forAHeading) {
                    ToolbarItem(placement: .cancellationAction) { BarButton("Cancel") { cancel() } }
                }
                if !path.isEmpty {
                    ToolbarItem(placement: .confirmationAction) { BarButton(action) { pick(path) }.disabled(!isFit) }
                    if may(.add) {
                        ToolbarItem(placement: .bottomBar) {
                            Button("New folder", systemImage: "folder.badge.plus") { newName = ""; naming = true }
                                .labelStyle(.titleAndIcon)
                        }
                    }
                }
            }
            .alert("New folder", isPresented: $naming) {
                TextField("Name", text: $newName)
                Button("Cancel", role: .cancel) {}
                Button("Create") {
                    Task {
                        problem = await session.attempt { _ = try await $0.newFolder(in: path, name: newName, there: true) }
                        await load()
                    }
                }
                .disabled(newName.trimmingCharacters(in: .whitespaces).isEmpty)
            }
            .problem($problem)
            .task { await load() }
            .task(id: words.isEmpty) { if !words.isEmpty { await loadAll() } }
    }

    @ViewBuilder private var page: some View {
        if words.isEmpty {
            LoadedView(state: folders, retry: load, onItsOwn: true) { list($0) }
        } else {
            LoadedView(state: all, retry: loadAll, onItsOwn: true) { found(among: $0) }
        }
    }

    /// The folders with what's typed in their path, as on the web. A tap opens one, as in the list, so what's
    /// in it can be seen before it's chosen.
    private func found(among all: [String]) -> some View {
        let most = 100, hits = FolderPicker.found(by: words, among: all, but: hidden).prefix(most)
        return CardList {
            if hits.isEmpty {
                Section {
                    EmptyNote(icon: "magnifyingglass", title: "No folder found", text: FolderPicker.elsewhere(for: session.config?.me))
                }
            } else {
                Section {
                    ForEach(hits, id: \.onDisk) { path in
                        NavigationLink(value: path) { row(Upkeep.name(path), isTop: !path.contains("/"), detail: path.contains("/") ? "In \(Upkeep.folder(path))" : nil) }
                    }
                } footer: {
                    if hits.count == most { Text("The first \(most). Type more of the name to narrow it down.") }
                }
            }
        }
    }

    private func list(_ all: [BrowseFolder]) -> some View {
        let open = all.filter { !hidden.contains(child($0.name)) && $0.locked != true }
        return CardList {
            if open.isEmpty {
                Section {
                    EmptyNote(icon: "folder", title: "No folders in here",
                              text: path.isEmpty ? "Folders you make in Browse show up here."
                                  : isFit ? "\(ThisDevice.Tap) \(action) to use \(name)\(may(.add) ? ", or make a new folder inside it" : "")." : unfit)
                }
            } else {
                Section {
                    ForEach(open, id: \.name.onDisk) { folder in
                        NavigationLink(value: child(folder.name)) { row(folder.name, isTop: path.isEmpty, detail: Self.detail(folder)) }
                    }
                } footer: {
                    Text(path.isEmpty ? "Open the folder you want, then \(ThisDevice.tap) \(action)." : !isFit ? unfit : "\(ThisDevice.Tap) \(action) to use \(name), or open a folder inside it.")
                }
            }
        }
    }

    private var unfit: String { FolderPicker.unfit(path) }

    private func row(_ name: String, isTop: Bool, detail: String?) -> some View {
        HStack(spacing: 12) {
            // The NAS's own top folders get the icons Files gives them.
            IconTile(icon: isTop ? FolderTile.icon(for: name) : "folder.fill", size: 36)
            VStack(alignment: .leading, spacing: 2) {
                Text(name).foregroundStyle(Theme.ink).lineLimit(2)
                if let detail { Text(detail).font(.footnote).foregroundStyle(Theme.muted).lineLimit(1).truncationMode(.head) }
            }
        }
        .padding(.vertical, 2)
        .accessibilityElement(children: .combine)
        .accessibilityLabel([name, "folder", detail].compactMap(\.self).joined(separator: ", "))
    }

    /// "12 files · 3.4 MB", as Files says under a folder.
    nonisolated static func detail(_ folder: BrowseFolder) -> String {
        if folder.files == 0 { return "Empty" }
        return [Upkeep.count(folder.files, "file", "files"), Words.size(folder.bytes)].compactMap { $0 }.joined(separator: " · ")
    }

    private func load() async {
        await session.load($folders) { try await $0.browse(path).folders }
    }

    private func loadAll() async {
        await session.load($all) { try await $0.folders(for: session.config?.me, deep: 4) }
    }
}
