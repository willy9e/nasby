#if DEBUG
import SwiftUI

/// Opens the app somewhere without a hand on it, to see how it looks or to try something. Only in a debug build,
/// and everything is given as `-name value`: a bare word is taken for a file to open, and then no window comes.
///
///     -try 1                 a sign-in of its own, apart from the app's, forgotten when it quits (another word keeps it)
///     -address http://…      connects and signs in, with NASBY_TRY_PASSWORD and NASBY_TRY_NAME from the environment
///     -page browse           a page's name, "home" or "search"
///     -folder House          and that folder opened over it
///     -file "Roof.jpg"       and that file of it chosen
///     -keys down,trash       keys sent to the window (up, down, left, right, space, return, escape, trash) a question's buttons
///                            "wait" is eight seconds, "music" plays every song muted, "cmd+r" goes to the menu bar, "do:Refresh" chooses that item, "text:abc" is typed, "menus" prints the menus
///     -sheet filters         that sheet of the page opened
///     -settings account      the Settings window at that tab, and its picture
///     -comeback 1            goes to Home and back again, to see that a page is as it was left
///     -look dark             light or dark
///     -contrast 1            as with Increase Contrast
///     -size 1180x760         the window's size
///     -picture 6             after so many seconds, writes the window into window.png, says where, and quits
@MainActor
enum TryOut {
    private static func word(_ name: String) -> String? { UserDefaults.standard.string(forKey: name) }
    private static let name = word("try")
    static var place: SidePlace? { name == nil ? nil : word("page").flatMap(SidePlace.init(named:)) }
    static var folder: String? { word("folder") }
    static var sheet: String? { name == nil ? nil : word("sheet") }
    static var settings: MacSettingsWindow.Page? { name == nil ? nil : word("settings").flatMap(MacSettingsWindow.Page.init(rawValue:)) }
    static var file: String? { name == nil ? nil : word("file") }
    static var comesBack: Bool { name != nil && word("comeback") != nil }
    /// The sign-in's own places: settings, and Keychain entries. Never the app's.
    private static var service: String { "app.nasby.try.\(name == "1" ? String(getpid()) : name ?? "")" }

    static func session() -> Session? {
        guard name != nil else { return nil }
        guard let own = UserDefaults(suiteName: service) else { return nil }
        return Session(defaults: own, keychain: Keychain(service: service), store: SharedStore(name: service + ".shared"))
    }

    static func run(_ session: Session) async {
        guard name != nil else { return }
        dropping = session
        let look = Theme.shared.mode
        if let mode = word("look").flatMap(Theme.Mode.init(rawValue:)) { Theme.shared.mode = mode }
        // As with Increase Contrast, for this app alone
        if word("contrast") != nil { NSApplication.shared.appearance = NSAppearance(named: Theme.shared.mode == .dark ? .accessibilityHighContrastDarkAqua : .accessibilityHighContrastAqua) }
        let window = NSApplication.shared.windows.first { $0.isVisible }
        let sides = word("size")?.split(separator: "x").compactMap { Double($0) } ?? []
        if sides.count == 2 { window?.setContentSize(NSSize(width: sides[0], height: sides[1])) }
        if let address = word("address"), session.phase != .signedIn {
            do {
                try await session.connect(to: address)
                let environment = ProcessInfo.processInfo.environment
                if let password = environment["NASBY_TRY_PASSWORD"] {
                    try await session.signIn(password: password, name: environment["NASBY_TRY_NAME"], code: nil)
                }
            } catch {
                print("TryOut: \(error.localizedDescription)")
            }
        }
        say("TryOut: \(session.phase), \(session.config?.me.owner == true ? "owner" : "not the owner")")
        if let keys = word("keys") { await press(keys.split(separator: ",").map(String.init), in: window) }
        guard let seconds = word("picture").flatMap(Double.init) else { return }
        try? await Task.sleep(for: .seconds(seconds))
        if let song = MusicPlayer.shared.current { say("TryOut: playing \(song.name), \(MusicPlayer.shared.isPlaying ? "going" : "paused") \(MusicPlayer.shared.problem ?? "")") }
        picture(of: window)
        Theme.shared.mode = look
        forget()
        // Not asked to quit: with a sheet up a Mac app says no, and stays behind
        exit(0)
    }

    /// Keys as if they were pressed, and buttons of a question by their words. The app sends them to itself.
    private static func press(_ keys: [String], in window: NSWindow?) async {
        let codes: [String: (UInt16, String, NSEvent.ModifierFlags)] = [
            "up": (126, "\u{F700}", [.numericPad, .function]), "left": (123, "\u{F702}", [.numericPad, .function]),
            "right": (124, "\u{F703}", [.numericPad, .function]), "down": (125, "\u{F701}", [.numericPad, .function]), "space": (49, " ", []),
            "return": (36, "\r", []), "escape": (53, "\u{1B}", []), "trash": (51, "\u{7F}", .command),
        ]
        try? await Task.sleep(for: .seconds(3))
        NSApplication.shared.activate()
        window?.makeKey()
        for key in keys {
            guard let window else { return }
            let sheet = window.attachedSheet
            if key == "music", let client = dropping?.client {
                // Muted, and every song five times over: long enough to watch the memory
                MusicPlayer.shared.hush()
                let songs = (try? await client.songs()) ?? []
                MusicPlayer.shared.play(Array(Array(repeating: songs, count: 5).joined()), at: 0, from: client)
                say("TryOut: music, \(songs.count) songs")
                continue
            } else if key == "wait" {
                try? await Task.sleep(for: .seconds(8))
                continue
            } else if key.hasPrefix("drop:") {
                await drop(String(key.dropFirst(5)))
                try? await Task.sleep(for: .seconds(2))
                say("TryOut: dropped, \(MacDrop.shared.problem ?? "no problem")")
                continue
            } else if key == "menus" {
                say("TryOut: menus: \(menus())")
                continue
            } else if key.hasPrefix("do:") {
                choose(String(key.dropFirst(3)))
            } else if key.hasPrefix("text:") {
                for character in key.dropFirst(5) { send(0, String(character), [], to: sheet ?? window) }
            } else if key.contains("+") {
                menuKey(key, in: sheet ?? window)
            } else if let (code, text, held) = codes[key] {
                send(code, text, held, to: sheet ?? window)
            } else if let button = sheet?.contentView.flatMap({ button(key, in: $0) }) {
                button.performClick(nil)
            } else {
                say("TryOut: no button \(key)")
            }
            try? await Task.sleep(for: .seconds(1.5))
            var words: [String] = []
            if let view = window.attachedSheet?.contentView { read(view, into: &words) }
            let others = NSApplication.shared.windows.filter { $0.isVisible && $0 != window && $0 != window.attachedSheet }.map { String(describing: type(of: $0)) }
            say("TryOut: after \(key): \(words.isEmpty ? "no sheet" : words.joined(separator: " | "))\(others.isEmpty ? "" : ", also up: \(others.joined(separator: ", "))")")
        }
    }

    private static func event(_ kind: NSEvent.EventType, _ code: UInt16, _ text: String, _ held: NSEvent.ModifierFlags, _ window: NSWindow) -> NSEvent? {
        NSEvent.keyEvent(with: kind, location: .zero, modifierFlags: held, timestamp: ProcessInfo.processInfo.systemUptime,
                         windowNumber: window.windowNumber, context: nil, characters: text, charactersIgnoringModifiers: text, isARepeat: false, keyCode: code)
    }

    /// To the window itself: it needn't be the one in front.
    private static func send(_ code: UInt16, _ text: String, _ held: NSEvent.ModifierFlags, to window: NSWindow) {
        for kind in [NSEvent.EventType.keyDown, .keyUp] {
            if let event = event(kind, code, text, held, window) { window.sendEvent(event) }
        }
    }

    private static func menuKey(_ key: String, in window: NSWindow) {
        let parts = key.split(separator: "+").map(String.init), last = parts.last ?? ""
        var held = NSEvent.ModifierFlags()
        if parts.contains("cmd") { held.insert(.command) }
        if parts.contains("shift") { held.insert(.shift) }
        if parts.contains("opt") { held.insert(.option) }
        let special: [String: (UInt16, String)] = ["delete": (51, "\u{8}"), "right": (124, "\u{F703}"), "left": (123, "\u{F702}"), "comma": (43, ",")]
        // The keys' own numbers: AppKit looks at them to tell ⇧⌘F from ⌘F
        let numbers: [String: UInt16] = ["n": 45, "f": 3, "o": 31, "u": 32, "r": 15, "p": 35, "[": 33, "1": 18, "2": 19, "3": 20, "4": 21, "7": 26]
        let (code, text) = special[last] ?? (numbers[last] ?? 0, held.contains(.shift) ? last.uppercased() : last)
        for menu in (NSApplication.shared.mainMenu?.items ?? []).compactMap(\.submenu) {
            menu.delegate?.menuNeedsUpdate?(menu)
            menu.update()
        }
        let taken = event(.keyDown, code, text, held, window).map { NSApplication.shared.mainMenu?.performKeyEquivalent(with: $0) == true } ?? false
        say("TryOut: \(key) \(taken ? "taken by a menu" : "not taken")")
    }

    private static func menus() -> String {
        (NSApplication.shared.mainMenu?.items ?? []).compactMap { top -> String? in
            guard let menu = top.submenu else { return nil }
            menu.delegate?.menuNeedsUpdate?(menu)
            menu.update()
            let items = menu.items.filter { !$0.isSeparatorItem }.map { $0.title + keys($0) + ($0.isEnabled ? "" : " (off)") }
            return "\(menu.title): \(items.joined(separator: ", "))"
        }.joined(separator: " // ")
    }

    private static func keys(_ item: NSMenuItem) -> String {
        guard !item.keyEquivalent.isEmpty else { return "" }
        let marks: [(NSEvent.ModifierFlags, String)] = [(.control, "⌃"), (.option, "⌥"), (.shift, "⇧"), (.command, "⌘")]
        let key = ["\u{8}": "⌫", "\u{F703}": "→", "\u{F702}": "←"][item.keyEquivalent] ?? item.keyEquivalent
        return " [" + marks.filter { item.keyEquivalentModifierMask.contains($0.0) }.map(\.1).joined() + key + "]"
    }

    /// A menu's item, chosen by its words.
    private static func choose(_ title: String) {
        for menu in (NSApplication.shared.mainMenu?.items ?? []).compactMap(\.submenu) {
            menu.delegate?.menuNeedsUpdate?(menu)
            menu.update()
            guard let at = menu.items.firstIndex(where: { $0.title == title }) else { continue }
            guard menu.items[at].isEnabled else { return say("TryOut: \(title) is off") }
            return menu.performActionForItem(at: at)
        }
        say("TryOut: no menu item \(title)")
    }

    /// A file or folder from the app's own temporary folder, dropped on the folder of `-folder` as one from the Finder is.
    private static func drop(_ name: String) async {
        guard let session = dropping else { return }
        let url = FileManager.default.temporaryDirectory.appendingPathComponent(name)
        MacDrop.send(await MacDrop.urls(in: [NSItemProvider(object: url as NSURL)]), to: folder, with: session)
    }
    private static var dropping: Session?

    private static func button(_ title: String, in view: NSView) -> NSButton? {
        if let button = view as? NSButton, button.title == title { return button }
        return view.subviews.lazy.compactMap { button(title, in: $0) }.first
    }

    private static func read(_ view: NSView, into words: inout [String]) {
        if let button = view as? NSButton, !button.title.isEmpty { words.append("[\(button.title)]") }
        else if let field = view as? NSTextField, !field.stringValue.isEmpty { words.append(field.stringValue) }
        for one in view.subviews { read(one, into: &words) }
    }

    private static func say(_ words: String) {
        print(words)
        fflush(stdout)
    }

    /// The app draws its own window: what's behind glass, and video, stay blank in it.
    private static func picture(of window: NSWindow?) {
        // A sheet is a window of its own, and is what there is to look at while it's up
        let settings = word("settings") == nil ? nil : NSApplication.shared.windows.first { $0.isVisible && $0.identifier?.rawValue.contains("Settings") == true }
        let window = settings?.attachedSheet ?? settings ?? window?.attachedSheet ?? window
        guard let view = window?.contentView?.superview ?? window?.contentView,
              let drawn = view.bitmapImageRepForCachingDisplay(in: view.bounds) else { return say("TryOut: no window") }
        view.cacheDisplay(in: view.bounds, to: drawn)
        side(view)
        let file = FileManager.default.temporaryDirectory.appendingPathComponent("window.png")
        do {
            try drawn.representation(using: .png, properties: [:])?.write(to: file)
            say("TryOut: picture at \(file.path)")
        } catch {
            say("TryOut: \(error.localizedDescription)")
        }
    }

    /// The sidebar's rows don't come with the window's picture. Each is drawn by itself, one under the other, into side.png.
    private static func side(_ view: NSView) {
        guard let table = table(in: view) else { return }
        let rows = (0..<table.numberOfRows).compactMap { table.view(atColumn: 0, row: $0, makeIfNecessary: true) }
        let shots = rows.compactMap { row -> NSImage? in
            row.layoutSubtreeIfNeeded()
            guard row.bounds.height > 0, let drawn = row.bitmapImageRepForCachingDisplay(in: row.bounds) else { return nil }
            row.cacheDisplay(in: row.bounds, to: drawn)
            let image = NSImage(size: row.bounds.size)
            image.addRepresentation(drawn)
            return image
        }
        let tall = shots.reduce(0) { $0 + $1.size.height }
        let all = NSImage(size: NSSize(width: 220, height: tall), flipped: true) { _ in
            NSColor.windowBackgroundColor.setFill()
            NSRect(x: 0, y: 0, width: 220, height: tall).fill()
            var y: CGFloat = 0
            for shot in shots {
                shot.draw(in: NSRect(x: 8, y: y, width: shot.size.width, height: shot.size.height), from: .zero, operation: .sourceOver, fraction: 1, respectFlipped: true, hints: nil)
                y += shot.size.height
            }
            return true
        }
        let file = FileManager.default.temporaryDirectory.appendingPathComponent("side.png")
        try? all.tiffRepresentation.flatMap { NSBitmapImageRep(data: $0) }?.representation(using: .png, properties: [:])?.write(to: file)
    }

    private static func table(in view: NSView) -> NSTableView? {
        if let table = view as? NSTableView, table.bounds.width < 320 { return table }
        return view.subviews.lazy.compactMap { table(in: $0) }.first
    }

    /// The one-time sign-in leaves nothing behind.
    private static func forget() {
        guard name == "1" else { return }
        let keys = Keychain(service: service), shared = Keychain(service: service + ".shared")
        keys.set(nil, for: Session.tokenKey)
        for key in ["account.token", "send.key"] { shared.set(nil, for: key) }
        for suite in [service, service + ".shared"] { UserDefaults.standard.removePersistentDomain(forName: suite) }
    }
}
#endif
