import SwiftUI

// What the settings pages are built from, beside the pieces every page shares (Pieces.swift): the
// line under a page's name, rows with a quiet icon, and rows that say how something
// is at a glance.

/// The line under a page's name saying what the page holds, as the web app writes under each of
/// its Settings headings. A row of a CardList or CardForm, drawn on the page and not on a card.
struct SettingsNote: View {
    var text: String

    var body: some View {
        Text(text)
            .font(.subheadline)
            .foregroundStyle(Theme.muted)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            .listRowBackground(Color.clear)
            .listRowSeparator(.hidden)
    }
}

/// What a page of settings is for, under its cards: a section of its own.
struct SettingsIntro: View {
    var text: String
    /// It's to be read before anything on the page is done: it stays at the top.
    var isFirst = false

    var body: some View {
        // A header with nothing under it: a row of its own would stand as tall as every other row,
        // with one line of text lost in the middle of it.
        Section {} header: {
            Text(text)
                .font(.footnote)
                .foregroundStyle(Theme.muted)
                .textCase(nil)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityRemoveTraits(.isHeader)
        }
        // For a list that shares its sections out, and for one that takes them as they are
        .containerValue(\.gap, 14)
        .listSectionSpacing(14)
        .containerValue(\.isAside, !isFirst)
    }
}

/// A row's name with its icon, and a line under it when the row needs explaining.
/// It looks like a plain Label in a list wherever it sits: inside a button a Label would take the
/// button's color.
struct SettingsLabel: View {
    var title: String
    var icon: String
    var detail: String?

    var body: some View {
        Label {
            VStack(alignment: .leading, spacing: 2) {
                Text(title).foregroundStyle(Theme.ink)
                if let detail, !detail.isEmpty {
                    Text(detail).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
                        .underline(false)                   // in a button under Button Shapes only the name is underlined
                }
            }
            .multilineTextAlignment(.leading)               // in a button's label they'd stand in the middle
        } icon: {
            // Quiet: in a list of twenty the accent on each would say nothing
            Image(systemName: icon).foregroundStyle(Theme.ink.opacity(0.62))
        }
    }
}

/// A name and what it's set to on one row, the value quiet at the far side. `leads` adds the small
/// arrow, for a row that is a button.
struct SettingsValue: View {
    var title: String
    var icon: String
    var detail: String?
    var value: String
    var leads = false
    @Environment(\.dynamicTypeSize) private var type

    var body: some View {
        let label = SettingsLabel(title: title, icon: icon, detail: detail)
        if detail?.isEmpty == false, !type.isAccessibilitySize {
            // Left to itself, the value goes under a name whose line is longer than the row
            HStack(spacing: 0) {
                label
                Spacer(minLength: 12)
                itsValue.fixedSize()
            }
        } else {
            LabeledContent { itsValue } label: { label }
        }
    }

    private var itsValue: some View {
        HStack(spacing: 8) {
            Text(value).foregroundStyle(Theme.muted).multilineTextAlignment(.trailing).underline(false)
            if leads { Chevron() }
        }
    }
}

/// A warning on a row of its own, in the web app's warning color.
struct SettingsWarning: View {
    var text: String

    var body: some View {
        Label {
            Text(text).font(.footnote).foregroundStyle(Theme.warn).fixedSize(horizontal: false, vertical: true)
        } icon: {
            Image(systemName: "exclamationmark.triangle").font(.footnote).foregroundStyle(Theme.warn)
        }
    }
}

/// A row that says how something is at a glance, the web app's list row: a picture on a tile, the
/// name with a chip beside it, and a line of details under them. For accounts, links, phones,
/// signed-in browsers and add-ons.
struct GlanceRow<Chips: View, Accessory: View>: View {
    var icon: String
    /// A person's name: their initial stands where the icon would.
    var person: String?
    var title: String
    var detail: String
    /// What's wrong with it, under the details.
    var trouble: String?
    /// Ended or turned off: the row steps back.
    var quiet: Bool
    var chips: Chips
    var accessory: Accessory

    init(icon: String, person: String? = nil, title: String, detail: String = "", trouble: String? = nil, quiet: Bool = false,
         @ViewBuilder chips: () -> Chips, @ViewBuilder accessory: () -> Accessory) {
        self.icon = icon
        self.person = person
        self.title = title
        self.detail = detail
        self.trouble = trouble
        self.quiet = quiet
        self.chips = chips()
        self.accessory = accessory()
    }

    var body: some View {
        HStack(spacing: 12) {
            HStack(spacing: 12) {
                if let person {
                    AccountAvatar(name: person, size: 40, quiet: quiet)
                } else {
                    IconTile(icon: icon, size: 40, color: quiet ? Theme.muted : nil)
                }
                VStack(alignment: .leading, spacing: 3) {
                    // The chip sits beside a name that fits on one line, and under one that doesn't:
                    // a long file name keeps the row's whole width.
                    ViewThatFits(in: .horizontal) {
                        HStack(alignment: .firstTextBaseline, spacing: 6) {
                            name.lineLimit(1)
                            chips
                        }
                        VStack(alignment: .leading, spacing: 4) {
                            name.lineLimit(2)
                            chips
                        }
                    }
                    if !detail.isEmpty {
                        Text(detail).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
                    }
                    if let trouble, !trouble.isEmpty {
                        Text(trouble).font(.footnote).foregroundStyle(Theme.critical).fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityElement(children: .combine)
            accessory
        }
        .padding(.vertical, 2)
    }

    private var name: some View {
        Text(title).foregroundStyle(quiet ? Theme.muted : Theme.ink).multilineTextAlignment(.leading)
    }
}

extension GlanceRow where Accessory == EmptyView {
    init(icon: String, person: String? = nil, title: String, detail: String = "", trouble: String? = nil, quiet: Bool = false, @ViewBuilder chips: () -> Chips) {
        self.init(icon: icon, person: person, title: title, detail: detail, trouble: trouble, quiet: quiet, chips: chips, accessory: { EmptyView() })
    }
}

extension GlanceRow where Chips == EmptyView, Accessory == EmptyView {
    init(icon: String, person: String? = nil, title: String, detail: String = "", quiet: Bool = false) {
        self.init(icon: icon, person: person, title: title, detail: detail, quiet: quiet, chips: { EmptyView() }, accessory: { EmptyView() })
    }
}

/// Who an account is, as a small picture: the NAS's own mark for its owner, anyone else's initial
/// on the accent's tint, the same size and shape.
struct AccountAvatar: View {
    var name: String
    var owner = false
    var size: CGFloat = 48
    /// An account that's turned off.
    var quiet = false

    var body: some View {
        if owner {
            Mark(size: size)
        } else {
            Text(Self.initial(name))
                .font(.system(size: size * 0.44, weight: .semibold))
                .foregroundStyle(quiet ? Theme.muted : Theme.shared.accent)
                .frame(width: size, height: size)
                .background(quiet ? Theme.field : Theme.shared.soft, in: RoundedRectangle(cornerRadius: size * 15 / 56, style: .continuous))
                .accessibilityHidden(true)
        }
    }

    /// The first letter of a name, as a capital; a name with no letter in it gets a dot.
    nonisolated static func initial(_ name: String) -> String {
        guard let first = name.trimmingCharacters(in: .whitespaces).first(where: { $0.isLetter || $0.isNumber }) else { return "•" }
        return String(first).uppercased()
    }
}

/// What an account is, in the web app's words (app/web/src/accounts-page.ts, and security.ts for a NAS without switches).
enum AccountWords {
    /// "Can look", "Can look and file". Any role this app doesn't know is named as the NAS names it.
    static func role(_ role: String) -> String {
        switch role {
        case "owner": "The owner"
        case "editor": "Can look and file"
        case "viewer": "Can look"
        default: role.prefix(1).uppercased() + role.dropFirst()
        }
    }

    /// "The owner", "Can look", "Can look and file · only Photos, Taxes" for an account kept to folders.
    static func what(role: String, owner: Bool = false, folders: [String]) -> String {
        if owner { return Self.role("owner") }
        return folders.isEmpty ? Self.role(role) : "\(Self.role(role)) · only \(folders.joined(separator: ", "))"
    }

    /// "Editor". One this app doesn't know is named as the NAS names it.
    static func level(_ level: String) -> String { level.atStart }

    /// "Editor, changed" when its switches aren't as the level has them. An Admin may do everything, whatever theirs are.
    static func level(_ level: String, rights: [String]) -> String {
        guard let known = Level(rawValue: level), known != .admin, Set(rights.compactMap(Right.init)) != known.starts else { return Self.level(level) }
        return Self.level(level) + ", changed"
    }

    static func what(_ me: Me) -> String {
        me.hasSwitches ? level(me.level ?? me.role) : what(role: me.role, owner: me.owner, folders: me.folders ?? [])
    }

    /// What somebody may do on this NAS and what not, for their own page, and which folder is theirs alone.
    static func may(_ me: Me) -> (can: String, cannot: String?, home: String?) {
        let words = mayShown(me)
        return (String(words.can.characters), words.cannot, words.home.map { String($0.characters) })
    }

    /// The same, with the names of folders standing out.
    static func mayShown(_ me: Me) -> (can: AttributedString, cannot: String?, home: AttributedString?) {
        let home = me.home.map { bold($0) + AttributedString(" is your private folder. You can do everything there, and only you and whoever runs Nasby can open it.") }
        if me.runsIt { return ("You run this Nasby along with its owner.", nil, home) }
        // An add-on's pages show what's in every folder, so the NAS opens them to nobody who's kept to some
        let can = Right.allCases.filter { $0 == .addons ? me.mayEverywhere($0) : me.may($0) }, cannot = Right.allCases.filter { !can.contains($0) }
        let folders = me.folders ?? []
        var first = AttributedString("You can open and search ") + (folders.isEmpty ? AttributedString("every shared folder") : list(folders.map(bold), "and")) + AttributedString(".")
        if !can.isEmpty { first += AttributedString(" There you can also ") + list(can.map(doing), "and") + AttributedString(".") }
        let second = String(list(cannot.map(doing), "or").characters)
        return (first, cannot.isEmpty ? nil : "You can't \(second) there. Ask whoever runs Nasby if you need it.", home)
    }

    private static func doing(_ right: Right) -> AttributedString {
        switch right {
        case .add: "add files"
        case .organize: "organize and edit"
        case .delete: "delete"
        case .share: "share"
        case .ask: "use Ask"
        case .addons: "open add-on pages"
        }
    }

    /// "Photos, House and Taxes"
    private static func list(_ parts: [AttributedString], _ word: String) -> AttributedString {
        parts.indices.reduce(into: AttributedString()) { all, n in
            if n > 0 { all += AttributedString(n == parts.count - 1 ? " \(word) " : ", ") }
            all += parts[n]
        }
    }

    /// A name that stands out in a sentence. It's shown as it is, whatever is in it.
    static func bold(_ name: String) -> AttributedString {
        var out = AttributedString(name)
        out.inlinePresentationIntent = .stronglyEmphasized
        return out
    }

    /// A day inside a sentence: "today", "yesterday", "Dec 3".
    static func day(_ date: Date) -> String { Upkeep.day(date) ?? "" }
}

/// Something the web app's Settings has in this place that this app has no page of its own for: the
/// web app's page opens inside this one, signed in already.
struct WebPageRow: View {
    var title: String
    var icon: String
    var detail: String
    /// The page in the web app: "settings/cloud".
    var page: String
    /// The page's name over it, when the row says more than fits there.
    var heading: String?

    var body: some View {
        NavigationLink(value: Route.web(route: page, title: heading ?? title)) { SettingsLabel(title: title, icon: icon, detail: detail) }
    }
}

/// What only a browser can do: a passkey can't be made by a page inside an app. It keeps its place
/// and its name, so it's found where it's looked for, and opens Nasby in a browser there.
struct InBrowserRow: View {
    /// What it says where the page it opens says the rest.
    nonisolated static let opens = "Opens in your browser"

    @Environment(Session.self) private var session
    @Environment(\.dynamicTypeSize) private var type
    var title: String
    var icon: String
    var detail: String
    /// The page in the web app: "settings/cloud".
    var page = ""
    /// A page that isn't on the NAS.
    var elsewhere: URL?

    var body: some View {
        if let url = elsewhere ?? Self.url(base: session.address, page: page) {
            Link(destination: url) { label }
                // Once is enough, where the row says it itself
                .accessibilityHint(detail == Self.opens ? "" : elsewhere == nil ? "Opens Nasby in a browser" : Self.opens)
        } else {
            label
        }
    }

    private var label: some View {
        HStack(spacing: 8) {
            // A link centers the lines of what it holds
            SettingsLabel(title: title, icon: icon, detail: detail).multilineTextAlignment(.leading)
            Spacer(minLength: 0)
            // In the largest text the arrow's room is what keeps a long word whole
            if !type.isAccessibilitySize {
                Image(systemName: "arrow.up.right")
                    .font(.footnote.weight(.semibold))
                    .foregroundStyle(Theme.muted.opacity(0.7))
                    .padding(.leading, 8)
                    .accessibilityHidden(true)
            }
        }
        .contentShape(Rectangle())
    }

    /// The web app's address for one of its pages: it keeps the page after a #.
    nonisolated static func url(base: String, page: String) -> URL? {
        guard !base.isEmpty, var parts = URLComponents(string: base), parts.host?.isEmpty == false else { return nil }
        if !parts.path.hasSuffix("/") { parts.path += "/" }
        parts.query = nil
        parts.fragment = "/" + page
        // What's escaped in it already ("search?q=R%26D") isn't escaped twice
        if page.contains("%"), page.removingPercentEncoding != nil { parts.percentEncodedFragment = parts.percentEncodedFragment?.replacing("%25", with: "%") }
        return parts.url
    }
}

/// A row that leads to another page of this app that holds what the web app keeps here.
struct SettingsPageRow: View {
    var page: Page
    var detail: String

    var body: some View {
        NavigationLink(value: page.route) { SettingsLabel(title: page.title, icon: page.icon, detail: detail) }
    }
}

extension Session {
    /// `attempt`, for a change that nobody may be left in the dark about. When the NAS may have made it
    /// although its answer never came, `doubt` says so after what went wrong, and what to do about it.
    func attempt(inDoubt doubt: String, _ work: (NasbyClient) async throws -> Void) async -> String? {
        var unheard = false
        let why = await attempt {
            do {
                try await work($0)
            } catch where NasbyClient.mayHaveDone(error) {
                unheard = true
                throw error
            }
        }
        return unheard && !doubt.isEmpty ? why.map { "\($0) \(doubt)" } : why
    }
}
