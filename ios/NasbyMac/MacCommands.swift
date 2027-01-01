import SwiftUI

// The menu bar. A page says what it can do by putting an action in the window's scene; what nothing has put
// there is gray. Space, Return and the arrows aren't here: a menu's key would take them away from a field
// that's typed in, so the list that has the keys hears them itself.

/// Something the open page can do now.
struct MacAction {
    var run: @MainActor () -> Void
    init(_ run: @escaping @MainActor () -> Void) { self.run = run }
}

/// A page of the sidebar, for the Go menu.
struct MacPlaceAction: Identifiable {
    var id: String
    var title: String
    var go: MacAction
}

/// All that the menus ask for.
struct MacActions {
    var newFolder, upload, open, quickLook, rename, trash, find, searchNAS, refresh, back, playPause, next, previous: MacAction?
}

enum MacCommand: CaseIterable {
    case newFolder, upload, open, quickLook, rename, trash, find, searchNAS, refresh, back, playPause, next, previous

    var title: String {
        switch self {
        case .newFolder: "New Folder"
        case .upload: "Upload Files…"
        case .open: "Open"
        case .quickLook: "Quick Look"
        case .rename: "Rename…"
        case .trash: "Move to Trash"
        case .find: "Find on This Page"
        case .searchNAS: "Search the NAS"
        case .refresh: "Refresh"
        case .back: "Back"
        case .playPause: "Play or Pause"
        case .next: "Next"
        case .previous: "Previous"
        }
    }

    var keys: KeyboardShortcut? {
        switch self {
        case .newFolder: KeyboardShortcut("n", modifiers: [.command, .shift])
        case .upload: KeyboardShortcut("u")
        case .open: KeyboardShortcut("o")
        case .quickLook, .rename: nil
        case .trash: KeyboardShortcut(.delete)
        case .find: KeyboardShortcut("f")
        case .searchNAS: KeyboardShortcut("f", modifiers: [.command, .shift])
        case .refresh: KeyboardShortcut("r")
        case .back: KeyboardShortcut("[")
        case .playPause: KeyboardShortcut("p", modifiers: [.command, .option])
        case .next: KeyboardShortcut(.rightArrow, modifiers: [.command, .option])
        case .previous: KeyboardShortcut(.leftArrow, modifiers: [.command, .option])
        }
    }

    func action(in all: MacActions) -> MacAction? {
        switch self {
        case .newFolder: all.newFolder
        case .upload: all.upload
        case .open: all.open
        case .quickLook: all.quickLook
        case .rename: all.rename
        case .trash: all.trash
        case .find: all.find
        case .searchNAS: all.searchNAS
        case .refresh: all.refresh
        case .back: all.back
        case .playPause: all.playPause
        case .next: all.next
        case .previous: all.previous
        }
    }
}

extension FocusedValues {
    @Entry var macNewFolder: MacAction?
    @Entry var macUpload: MacAction?
    @Entry var macOpen: MacAction?
    @Entry var macQuickLook: MacAction?
    @Entry var macRename: MacAction?
    @Entry var macTrash: MacAction?
    @Entry var macFind: MacAction?
    @Entry var macSearchNAS: MacAction?
    @Entry var macRefresh: MacAction?
    @Entry var macBack: MacAction?
    @Entry var macSettings: MacAction?
    @Entry var macPlayPause: MacAction?
    @Entry var macNext: MacAction?
    @Entry var macPrevious: MacAction?
    @Entry var macPlaces: [MacPlaceAction]?
}

struct MacCommands: Commands {
    @FocusedValue(\.macNewFolder) private var newFolder
    @FocusedValue(\.macUpload) private var upload
    @FocusedValue(\.macOpen) private var open
    @FocusedValue(\.macQuickLook) private var quickLook
    @FocusedValue(\.macRename) private var rename
    @FocusedValue(\.macTrash) private var trash
    @FocusedValue(\.macFind) private var find
    @FocusedValue(\.macSearchNAS) private var searchNAS
    @FocusedValue(\.macRefresh) private var refresh
    @FocusedValue(\.macBack) private var back
    @FocusedValue(\.macSettings) private var settings
    @FocusedValue(\.macPlayPause) private var playPause
    @FocusedValue(\.macNext) private var next
    @FocusedValue(\.macPrevious) private var previous
    @FocusedValue(\.macPlaces) private var places

    private var all: MacActions {
        MacActions(newFolder: newFolder, upload: upload, open: open, quickLook: quickLook, rename: rename, trash: trash, find: find,
                   searchNAS: searchNAS, refresh: refresh, back: back, playPause: playPause, next: next, previous: previous)
    }

    var body: some Commands {
        SidebarCommands()
        // Settings are a page of the window; signed out there's a sheet
        CommandGroup(replacing: .appSettings) {
            Button("Settings…") { if let open = settings { open.run() } else { MacSettingsPlace.shared.isOut = true } }
                .keyboardShortcut(",")
        }
        CommandGroup(replacing: .newItem) {
            item(.newFolder)
            item(.upload)
            Divider()
            item(.open)
            item(.quickLook)
            item(.rename)
            item(.trash)
        }
        CommandGroup(after: .textEditing) {
            item(.find)
            item(.searchNAS)
        }
        CommandGroup(before: .toolbar) { item(.refresh) }
        CommandMenu("Go") {
            item(.back)
            Divider()
            ForEach(Array((places ?? []).prefix(9).enumerated()), id: \.element.id) { n, place in
                Button(place.title) { place.go.run() }.keyboardShortcut(KeyEquivalent(Character("\(n + 1)")))
            }
        }
        CommandMenu("Playback") {
            item(.playPause)
            item(.next)
            item(.previous)
        }
    }

    private func item(_ command: MacCommand) -> some View {
        let action = command.action(in: all)
        return Button(command.title) {
            // ⌘⌫ in a field takes away words, as everywhere on a Mac, whatever is chosen on the page
            if command == .trash, NSApp.currentEvent?.type == .keyDown, let field = NSApp.keyWindow?.firstResponder as? NSTextView, field.isEditable {
                field.deleteToBeginningOfLine(nil)
            } else {
                action?.run()
            }
        }
            .keyboardShortcut(command.keys)
            .disabled(action == nil)
    }
}

/// "Search the NAS" was asked for: the search page's field takes the keys as soon as it's there.
@MainActor @Observable
final class MacFind {
    static let shared = MacFind()
    var isWanted = false
    /// Goes up each time "Find on This Page" is chosen.
    var finds = 0
    /// What was typed in the field at the top of another page, for the search page to look for.
    var words: String?
}
