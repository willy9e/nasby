import QuickLook
import SwiftUI

/// The web app's Recycle bin page, which Analytics leads to: the NAS's own recycle folders as last measured, each with its
/// size and its largest and oldest files. For whoever runs Nasby, and only to look: nothing in there can be put back or emptied
/// from here.
struct RecycleBinView: View {
    @Environment(Session.self) private var session
    @State private var page: Loaded<Recycle.Page> = .waiting
    @State private var problem: String?
    /// What was just asked for, until the measuring it started is over.
    @State private var said: String?
    /// The folders that are unfolded. Nil until one was tapped: the first is, then.
    @State private var unfolded: Set<String>?
    @State private var look = RecycleLook()

    var body: some View {
        LoadedView(state: page, retry: load) { page in
            if let bin = page.bin {
                CardList {
                    Section {
                        VStack(alignment: .leading, spacing: 6) {
                            Text(Self.total(bin)).font(.headline).foregroundStyle(Theme.ink)
                            Insight.Note(Self.measured(bin))
                        }
                        .padding(.vertical, 2)
                        .accessibilityElement(children: .combine)
                        measureButton(page.running == true)
                        NavigationLink(value: Page.trash.route) { SettingsLabel(title: "Things deleted in Nasby", icon: "trash", detail: "They're in its own Trash") }
                    }
                    if bin.folders.isEmpty {
                        Section { EmptyNote(icon: "trash", title: "No files in any recycle folder here") }
                    }
                    ForEach(bin.folders) { folder in section(folder, first: folder.id == bin.folders.first?.id) }
                    if bin.count > bin.folders.count {
                        SettingsIntro(text: "Showing the \(bin.folders.count.formatted()) largest of \(bin.count.formatted()) recycle folders.")
                    }
                    SettingsIntro(text: Self.intro)
                }
                .pulledDown { await load() }
            } else {
                // Not a list: the note stands as high as on the other pages with nothing on them
                Upkeep.Scroll {
                    EmptyNote(icon: "trash", title: page.running == true ? "Measuring your NAS" : "Nothing measured yet",
                              text: page.running == true ? "This can take a while on a big one. The page updates by itself."
                                                         : "Measure the NAS to look through its recycle folders.") {
                        measureButton(page.running == true, isAlone: true)
                    }
                    PageWords(Self.intro)
                }
                .pulledDown { await load() }
            }
        }
        .navigationTitle("Recycle bin")
        .navigationBarTitleDisplayMode(.inline)
        .problem($problem)
        .looksAt(look, problem: $problem)
        .task { await load() }
        // While the NAS measures, look again every 15 seconds, as the web page does
        .keepsCurrent(every: 15, while: page.value?.running == true, load)
    }

    /// A row of the page, or the one thing to do on a page with nothing else on it.
    private func measureButton(_ running: Bool, isAlone: Bool = false) -> some View {
        let button = Button(running ? "Measuring…" : page.value?.bin == nil ? "Measure now" : "Measure again") { measure() }
            .disabled(running)
            .accessibilityIdentifier("recycleMeasure")
        return VStack(alignment: isAlone ? .center : .leading, spacing: 6) {
            if !isAlone { button } else if !running { button.buttonStyle(.primary) }
            if let said { Insight.Note(said) }
        }
    }

    // ---------------------------------------------------------------- one recycle folder

    private func section(_ folder: Recycle.Folder, first: Bool) -> some View {
        Section {
            DisclosureGroup(isExpanded: Binding(get: { unfolded?.contains(folder.id) ?? first }, set: { on in
                var now = unfolded ?? Set([self.page.value?.bin?.folders.first?.id].compactMap { $0 })
                if on { now.insert(folder.id) } else { now.remove(folder.id) }
                unfolded = now
            })) {
                if folder.opens == true {
                    PageLink { RecycledFolderView(top: folder.path) } label: { SettingsLabel(title: "Look through all of it", icon: "folder") }
                        .accessibilityIdentifier("recycleInside")
                } else {
                    Insight.Note("Nasby can't open these files: it can only open what's in your main folder and the drives added under Drives & folders.")
                }
                files("Largest files", folder.largest, in: folder)
                files("Oldest files", folder.oldest, in: folder)
            } label: {
                VStack(alignment: .leading, spacing: 3) {
                    Text(folder.path).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink).fixedSize(horizontal: false, vertical: true)
                    Insight.Note(Self.size(folder.files, folder.bytes))
                }
                .padding(.vertical, 2)
                .accessibilityElement(children: .combine)
            }
        }
    }

    @ViewBuilder private func files(_ title: String, _ files: [Recycle.File], in folder: Recycle.Folder) -> some View {
        Text(title).font(.footnote.weight(.semibold)).foregroundStyle(Theme.muted)
            .listRowSeparator(.hidden, edges: .bottom)
            .accessibilityAddTraits(.isHeader)
        if files.isEmpty { Insight.Note("Nothing to list.") }
        ForEach(files) { file in
            RecycledFileRow(file: file, detail: file.folder.isEmpty ? "Top of the recycle folder" : file.folder, opens: folder.opens == true, top: folder.path, look: look)
        }
    }

    // ---------------------------------------------------------------- in words

    nonisolated static let intro = "Files deleted outside Nasby, over the network or in your NAS's own file app, can wait in a recycle folder and still take space. "
        + "Nothing can be changed here: to put files back or empty a recycle folder, use your NAS's file app."

    /// "5.2 MB in 1,204 files"
    nonisolated static func total(_ bin: Recycle.Bin) -> String { "\(Words.size(bin.bytes) ?? "0 bytes") in \(Upkeep.count(bin.files, "file", "files"))" }

    /// "24 files · 5.2 MB"
    nonisolated static func size(_ files: Int, _ bytes: Int64) -> String { [Upkeep.count(files, "file", "files"), Words.size(bytes)].compactMap { $0 }.joined(separator: " · ") }

    /// When and where that was measured, and what isn't in it, in the web's words.
    nonisolated static func measured(_ bin: Recycle.Bin, now: Date = .now) -> String {
        let place = bin.root.flatMap { $0.isEmpty ? nil : $0 } ?? "your Nasby folder"
        return "Measured \(bin.at.map { Upkeep.ago($0, now: now) } ?? "earlier"), in \(place). Other volumes and drives aren't included. "
            + "Dates are when a file was last changed, not when it was deleted."
            + (bin.truncated == true ? " The measurement stopped early because there is so much to go through, so some files may be missing." : "")
    }

    // ---------------------------------------------------------------- asking and loading

    private func measure() {
        Task {
            let failed = await session.attempt { try await $0.measureStorage() }
            problem = failed
            if failed == nil { said = "Measuring the NAS in the background. This page updates when it's done." }
            await load()
        }
    }

    private func load() async {
        await session.load($page) { try await $0.recycleBin() }
        if page.value?.running != true { said = nil }
    }
}

/// A folder inside a recycle folder, as it is on the disk now.
struct RecycledFolderView: View {
    @Environment(Session.self) private var session
    /// The recycle folder, by its place on the NAS.
    var top: String
    /// The folder in it; "" is its top.
    var path = ""
    @State private var inside: Loaded<Recycle.Listing> = .waiting
    @State private var problem: String?
    @State private var look = RecycleLook()

    var body: some View {
        LoadedView(state: inside, retry: load) { listing in
            CardList {
                SettingsIntro(text: path.isEmpty ? top : "\(top) › \(path.replacingOccurrences(of: "/", with: " › "))", isFirst: true)
                if listing.folders.isEmpty, listing.files.isEmpty {
                    Section { EmptyNote(icon: "folder", title: "Nothing to show in this folder") }
                }
                if !listing.folders.isEmpty {
                    Section {
                        ForEach(listing.folders) { folder in
                            if folder.opens == false {
                                SettingsLabel(title: folder.name, icon: "folder", detail: "Its name can't be read")
                            } else {
                                PageLink { RecycledFolderView(top: top, path: folder.path) } label: { SettingsLabel(title: folder.name, icon: "folder") }
                            }
                        }
                    }
                }
                if !listing.files.isEmpty {
                    Section {
                        ForEach(listing.files) { RecycledFileRow(file: $0, opens: true, top: top, look: look) }
                    } footer: {
                        Text(listing.more.map { $0 > 0 ? "\($0.formatted()) more aren't shown. " : "" } ?? "") + Text("The largest first. Nothing here changes them.")
                    }
                }
            }
            .pulledDown { await load() }
        }
        .navigationTitle(path.isEmpty ? "Recycle bin" : Upkeep.name(path))
        .navigationBarTitleDisplayMode(.inline)
        .problem($problem)
        .looksAt(look, problem: $problem)
        .task { await load() }
    }

    private func load() async {
        await session.load($inside) { try await $0.recycled(in: top, at: path) }
    }
}

/// One file: its name, where it was, its size and the day it last changed. A tap fetches it and shows it.
private struct RecycledFileRow: View {
    var file: Recycle.File
    var detail = ""
    var opens: Bool
    var top: String
    var look: RecycleLook

    private var fetching: Bool { look.wanted == .init(top: top, file: file) }

    var body: some View {
        if opens, !file.isUnreadable {
            // A big file takes a while: a second tap on it stops it coming
            Button { look.wanted = fetching ? nil : .init(top: top, file: file) } label: { row.contentShape(Rectangle()) }
                .buttonStyle(.plain)
                .accessibilityHint(fetching ? "Stops fetching it" : "Fetches the file and shows it")
        } else {
            row
        }
    }

    private var row: some View {
        HStack(spacing: 10) {
            VStack(alignment: .leading, spacing: 2) {
                Text(file.name).font(.subheadline).foregroundStyle(Theme.ink).lineLimit(2).truncationMode(.middle)
                if !detail.isEmpty { Text(detail).font(.footnote).foregroundStyle(Theme.muted).lineLimit(1).truncationMode(.middle) }
            }
            .multilineTextAlignment(.leading)
            .frame(maxWidth: .infinity, alignment: .leading)
            if fetching {
                HStack(spacing: 8) {
                    if let progress = look.progress {
                        Text("\(Int((progress * 100).rounded()))%").font(.footnote).monospacedDigit().foregroundStyle(Theme.muted)
                    } else {
                        ProgressView().controlSize(.small)
                    }
                    Image(systemName: "xmark.circle.fill").foregroundStyle(Theme.muted)
                }
                .accessibilityElement(children: .ignore)
                .accessibilityLabel("Fetching the file")
            } else {
                VStack(alignment: .trailing, spacing: 2) {
                    Text(Words.size(file.bytes) ?? "").font(.subheadline.weight(.medium)).monospacedDigit().foregroundStyle(Theme.ink)
                    Text(file.changedOn.flatMap { Words.day($0) } ?? "no date").font(.footnote).foregroundStyle(Theme.muted)
                }
                .lineLimit(1)
                .fixedSize()
            }
        }
        .accessibilityElement(children: .combine)
    }
}

/// The file from a recycle folder that's being fetched, or looked at. It lies on this iPhone only while it's looked at: what's
/// in a recycle folder is what somebody meant to be rid of.
@MainActor @Observable
final class RecycleLook {
    struct Wanted: Hashable {
        var top: String
        var file: Recycle.File
    }

    var wanted: Wanted?
    fileprivate(set) var progress: Double?
    var preview: URL?
}

private struct LooksAt: ViewModifier {
    @Environment(Session.self) private var session
    @Bindable var look: RecycleLook
    @Binding var problem: String?

    func body(content: Content) -> some View {
        content
            .quickLookPreview($look.preview)
            .onChange(of: look.preview) { was, now in
                // The preview closed: its file goes with it
                if now == nil, let was { FilesExtra.forgetLockedCopy(was) }
            }
            .task(id: look.wanted) { await fetch() }
            // Left while a file was on its way: it isn't fetched again when the page comes back
            .onDisappear { look.wanted = nil }
    }

    private func fetch() async {
        guard let wanted = look.wanted else { return }
        look.progress = nil
        let failed = await session.attempt { client in
            let fetched = try await client.download(client.recycledFileURL(wanted.file.path, in: wanted.top), expecting: wanted.file.bytes,
                                                    into: FilesExtra.roomForLockedLooks()) { look.progress = $0 }
            // Another file was tapped, or the page left, just as it finished: it isn't shown then
            guard !Task.isCancelled, look.wanted == wanted else {
                try? FileManager.default.removeItem(at: fetched)
                throw CancellationError()
            }
            look.preview = try FilesExtra.lockedCopy(of: fetched, named: wanted.file.name)
        }
        // `wanted` is somebody else's to set by now
        if Task.isCancelled || look.wanted != wanted { return }
        problem = failed
        // The last thing done: it ends this very task
        look.wanted = nil
    }
}

private extension View {
    func looksAt(_ look: RecycleLook, problem: Binding<String?>) -> some View { modifier(LooksAt(look: look, problem: problem)) }
}
