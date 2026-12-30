import AppKit
import QuickLook
import SwiftUI

/// What a Mac's keys and clicks do to a folder's files: ⌘-click and ⇧-click pick several, the arrows go along the
/// list, Space looks, Return renames, ⌘⌫ asks and moves to the Trash, and two clicks open the file in its own app.
struct MacBrowse: ViewModifier {
    var files: [Item]
    var folder: String
    @Binding var beside: Item?
    @Binding var selecting: Bool
    @Binding var picked: Set<Int>
    var rename: (Item) -> Void
    /// Puts the question up; nothing goes without a yes.
    var trash: (Item) -> Void
    var trashPicked: () -> Void
    /// Nil where this account may not add to the folder.
    var newFolder: (() -> Void)?
    var upload: (() -> Void)?
    @Environment(Session.self) private var session
    @State private var peek: URL?
    @State private var problem: String?
    @FocusState private var hasKeys: Bool

    func body(content: Content) -> some View {
        content
            .environment(\.fileClicks, FileClicks(click: click, open: open, drag: { MacDrop.provider(for: $0, in: folder, session: session) }))
            .focusable()
            .focusEffectDisabled()
            .focused($hasKeys)
            .onKeyPress(.upArrow) { step(-1) }
            .onKeyPress(.downArrow) { step(1) }
            .onKeyPress(.space) { look() }
            .onKeyPress(.return) { renameBeside() }
            .onKeyPress(.escape) {
                if selecting { (selecting, picked) = (false, []) } else if beside != nil { beside = nil } else { return .ignored }
                return .handled
            }
            // A Mac's delete key sends another character than the one SwiftUI calls delete
            .onKeyPress(keys: [.delete, KeyEquivalent("\u{7F}"), .deleteForward]) { press in
                guard press.modifiers.contains(.command) else { return .ignored }
                trashMarked()
                return .handled
            }
            .quickLookPreview($peek)
            .problem($problem)
            .focusedSceneValue(\.macNewFolder, newFolder.map { make in MacAction { make() } })
            .focusedSceneValue(\.macUpload, upload.map { send in MacAction { send() } })
            // The file's own commands only while the list has the keys: in a field ⌘⌫ takes away words
            .focusedSceneValue(\.macOpen, chosen == nil ? nil : MacAction { if let item = chosen { open(item) } })
            .focusedSceneValue(\.macQuickLook, chosen == nil ? nil : MacAction { _ = look() })
            .focusedSceneValue(\.macRename, mayRename ? MacAction { _ = renameBeside() } : nil)
            .focusedSceneValue(\.macTrash, mayTrash ? MacAction { trashMarked() } : nil)
            #if DEBUG
            .onChange(of: files.map(\.id), initial: true) {
                if let name = TryOut.file, let file = files.first(where: { $0.name == name }) { (beside, hasKeys) = (file, true) }
            }
            #endif
    }

    /// The one file a command is about.
    private var chosen: Item? { hasKeys && !selecting ? beside : nil }
    private var mayRename: Bool { chosen.map { FilesExtra.FilePowers([$0], me: session.config?.me).organizes } ?? false }
    private var marked: [Item] { !hasKeys ? [] : selecting ? files.filter { picked.contains($0.id) } : beside.map { [$0] } ?? [] }
    private var mayTrash: Bool { !marked.isEmpty && FilesExtra.FilePowers(marked, me: session.config?.me).deletes }

    private func click(_ item: Item) {
        hasKeys = true
        let held = NSEvent.modifierFlags
        guard held.contains(.command) || held.contains(.shift) else {
            if selecting { toggle(item.id) } else { beside = item }
            return
        }
        // The first of several takes along the file that's open beside the list
        if !selecting {
            picked = beside.map { [$0.id] } ?? []
            (selecting, beside) = (true, nil)
        }
        if held.contains(.shift), let from = files.firstIndex(where: { picked.contains($0.id) }),
           let to = files.firstIndex(where: { $0.id == item.id }) {
            picked.formUnion(files[min(from, to)...max(from, to)].map(\.id))
        } else {
            toggle(item.id)
        }
    }

    private func toggle(_ id: Int) {
        if picked.contains(id) { picked.remove(id) } else { picked.insert(id) }
    }

    private func step(_ by: Int) -> KeyPress.Result {
        guard !selecting, !files.isEmpty else { return .ignored }
        let at = beside.flatMap { now in files.firstIndex { $0.id == now.id } }
        beside = files[min(max(at.map { $0 + by } ?? 0, 0), files.count - 1)]
        return .handled
    }

    private func renameBeside() -> KeyPress.Result {
        guard !selecting, let item = beside, FilesExtra.FilePowers([item], me: session.config?.me).organizes else { return .ignored }
        rename(item)
        return .handled
    }

    private func trashMarked() {
        let marked = selecting ? files.filter { picked.contains($0.id) } : beside.map { [$0] } ?? []
        guard !marked.isEmpty, FilesExtra.FilePowers(marked, me: session.config?.me).deletes else { return }
        if selecting { trashPicked() } else { trash(marked[0]) }
    }

    private func look() -> KeyPress.Result {
        guard !selecting, let item = beside else { return .ignored }
        fetch(item) { peek = $0 }
        return .handled
    }

    private func open(_ item: Item) {
        // Handing a copy to another app is getting the file
        guard !selecting, session.mayGetFiles(in: folder) else { return }
        fetch(item) { NSWorkspace.shared.open($0) }
    }

    /// Brings a copy here, as the file's own page does. Not of a picture this account has veiled: that one is seen
    /// only where its page says so.
    private func fetch(_ item: Item, then: @escaping @MainActor (URL) -> Void) {
        guard !(session.config?.sensitiveMode ?? .blur).veils(item.sensitive), let client = session.client else { return }
        Task {
            var file: URL?
            problem = await session.attempt { _ in file = try await Opened.shared.file(for: item, from: client) { _ in } }
            if let file { then(file) }
        }
    }
}

/// What a click on a file's row does here.
struct FileClicks {
    var click: @MainActor (Item) -> Void
    var open: @MainActor (Item) -> Void
    var drag: @MainActor (Item) -> NSItemProvider
}

extension EnvironmentValues {
    @Entry var fileClicks: FileClicks?
}

/// A file's row beside whose list the file opens.
struct MacFileRow<Face: View>: View {
    var item: Item
    var isOpen: Bool
    @ViewBuilder var face: Face
    @Environment(\.fileClicks) private var clicks

    var body: some View {
        Button { clicks?.click(item) } label: {
            HStack(spacing: 0) {
                face
                Spacer(minLength: 0)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .simultaneousGesture(TapGesture(count: 2).onEnded { clicks?.open(item) })
        .accessibilityAddTraits(isOpen ? .isSelected : [])
    }
}
