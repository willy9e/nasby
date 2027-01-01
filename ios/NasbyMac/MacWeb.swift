import SwiftUI

// What the Mac takes from the web app's stylesheet (app.css), so that the window looks as the web app does.

enum MacWeb {
    /// The side menu is dark in light mode too: --nav, and the dark set of colors on it.
    static let nav = Color(light: 0x17161c, dark: 0x0f0e12)
    static let navInk = Color(hex: 0xf1eff4)
    static let navMuted = Color(hex: 0xa3a0ac)
    static let navLine = Color(hex: 0x322f39)
    static let navCard = Color(hex: 0x25232b)
    static let navSoft = Color(hex: 0x2b2832)
    static let navWarn = Color(hex: 0xf08a6c)
    static let online = Color(hex: 0x3fb950)
    static let aiOff = Color(hex: 0xd29922)

    /// --side.
    static let side: CGFloat = 248
    /// From the canvas's edge to what's on it (.content).
    static let edge: CGFloat = 32
    static let gap: CGFloat = 14
}

/// A picture of the web app's own icons (`WebIcons.xcassets`, made by dev/web_icons.py), or Apple's where it has none.
struct WebIcon: View {
    var name: String?
    var otherwise: String
    var size: CGFloat = 18

    var body: some View {
        Group {
            if let name, let picture = NSImage(named: "web-\(name)") {
                Image(nsImage: picture).renderingMode(.template).resizable().scaledToFit()
            } else {
                Image(systemName: otherwise).font(.system(size: size * 0.8))
            }
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }

    /// The web app's name for a page's icon (router.ts, NAV).
    static func name(of page: Page) -> String? {
        switch page {
        case .ask: "ask"
        case .due: "cal"
        case .review: "review"
        case .rules: "rules"
        case .automations: "wand"
        case .files: "folder"
        case .shared: "link"
        case .offline: "offline"
        case .dupes: "dupes"
        case .similar: "similar"
        case .cleanup: "drive"
        case .trash, .recycle: "trash"
        case .moves, .activity: "history"
        case .photos: "photo"
        case .map: "map"
        case .people: "users"
        case .albums: "album"
        case .music: "music"
        case .library: "shelf"
        case .addons: "puzzle"
        case .status: "status"
        case .tasks: "tasks"
        case .apps: "box"
        case .analytics: "chart"
        case .settings: "gear"
        case .menu, .pools, .importing: nil
        }
    }
}

/// A round button of the web app's top bar (.iconbtn).
struct RoundFace<Content: View>: View {
    var fill = Color.clear
    var edge = true
    @ViewBuilder var content: Content

    var body: some View {
        content
            .frame(width: 34, height: 34)
            .background(fill, in: Circle())
            .overlay(Circle().strokeBorder(edge ? Theme.line : .clear))
            .contentShape(Circle())
    }
}

/// The web app's grid of cards (.hgrid): columns of one width, as many as there's room for and no more than there are
/// cards, filled row by row, each card as high as it is by itself.
struct WebGrid: Layout {
    var least: CGFloat = 300
    var spacing: CGFloat = MacWeb.gap

    nonisolated static func columns(in width: CGFloat, least: CGFloat, spacing: CGFloat, cards: Int) -> Int {
        max(1, min(cards, Int((width + spacing) / (least + spacing))))
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let width = proposal.width ?? least
        return CGSize(width: width, height: frames(subviews, width: width).map(\.maxY).max() ?? 0)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        for (view, frame) in zip(subviews, frames(subviews, width: bounds.width)) {
            view.place(at: CGPoint(x: bounds.minX + frame.minX, y: bounds.minY + frame.minY), proposal: ProposedViewSize(width: frame.width, height: nil))
        }
    }

    private func frames(_ subviews: Subviews, width: CGFloat) -> [CGRect] {
        let count = Self.columns(in: width, least: least, spacing: spacing, cards: subviews.count)
        let each = (width - spacing * CGFloat(count - 1)) / CGFloat(count)
        var frames: [CGRect] = [], top: CGFloat = 0, tallest: CGFloat = 0
        for (at, view) in subviews.enumerated() {
            if at > 0, at % count == 0 { (top, tallest) = (top + tallest + spacing, 0) }
            let height = view.sizeThatFits(ProposedViewSize(width: each, height: nil)).height
            frames.append(CGRect(x: CGFloat(at % count) * (each + spacing), y: top, width: each, height: height))
            tallest = max(tallest, height)
        }
        return frames
    }
}

extension EnvironmentValues {
    /// Cards are drawn as the web app's Home draws them.
    @Entry var isWebCard = false
}

/// What a page's top bar asks of the window, which any page may: one that was opened from another is told
/// nothing its stack was.
@MainActor @Observable
final class MacTop {
    static let shared = MacTop()
    enum Ask: Equatable {
        /// The words typed in the field at the top, if any.
        case search(String)
        case appearance, signOut
    }
    var asked: Ask?
}

/// A row of the menu of the round button at the top right: the web app's (accounts-page.ts, meMenu), in its order.
enum MacAccountRow: Equatable {
    case settings, account, notifications, appearance, signOut

    var title: String {
        switch self {
        case .settings: "Settings"
        case .account: "Your account"
        case .notifications: "Notifications"
        case .appearance: "Appearance"
        case .signOut: "Sign out"
        }
    }

    var icon: String {
        switch self {
        case .settings: "gearshape"
        case .account: "person"
        case .notifications: "bell"
        case .appearance: "paintpalette"
        case .signOut: "rectangle.portrait.and.arrow.right"
        }
    }

    /// Whoever runs Nasby has Settings, where the alerts are too. Anybody else has Notifications of their own, on a
    /// NAS that sends to devices (`NotificationsView.isOffered`).
    static func rows(for me: Me?, sendsToDevices: Bool) -> [MacAccountRow] {
        let runsIt = me?.runsIt ?? true
        var rows: [MacAccountRow] = runsIt ? [.settings, .account] : [.account]
        if !runsIt, sendsToDevices { rows.append(.notifications) }
        return rows + [.appearance, .signOut]
    }

    @MainActor func perform() {
        switch self {
        case .settings: MacSettingsPlace.shared.ask()
        case .account: MacSettingsPlace.shared.ask(.account)
        case .notifications: MacSettingsPlace.shared.ask(.notifications)
        case .appearance: MacTop.shared.asked = .appearance
        case .signOut: MacTop.shared.asked = .signOut
        }
    }
}

/// The field to search everything and the account's button, at the right of a page's bar, as in the web app's.
struct MacTopActions: ToolbarContent {
    var config: ServerConfig?
    /// Not where the page has a field of its own: there's one field in the bar.
    var searches = true

    var body: some ToolbarContent {
        if searches {
            ToolbarItem(placement: .automatic) { MacSearchEverything() }.bare()
        }
        ToolbarItem(placement: .automatic) {
            let name = config?.me.firstName
            Menu {
                Section(config.map { "\($0.me.name) · \(AccountWords.what($0.me))" } ?? "") {
                    ForEach(MacAccountRow.rows(for: config?.me, sendsToDevices: config?.push == true), id: \.self) { row in
                        Button(row.title, systemImage: row.icon) { row.perform() }
                    }
                }
            } label: {
                RoundFace(fill: Theme.shared.soft, edge: false) {
                    if let name, !name.isEmpty {
                        Text(AccountAvatar.initial(name)).font(.system(size: 14, weight: .semibold)).foregroundStyle(Theme.shared.accent)
                    } else {
                        Image(systemName: "gearshape").foregroundStyle(Theme.shared.accent)
                    }
                }
            }
            .menuStyle(.button)
            .menuIndicator(.hidden)
            .buttonStyle(.plain)
            .help(name.map { "\($0): settings and your account" } ?? "Settings")
            .accessibilityLabel("Your account")
            .accessibilityIdentifier("topAccount")
        }
        .bare()
    }
}

/// The web app's field at the top: what's typed in it is looked for in everything.
private struct MacSearchEverything: View {
    @State private var words = ""

    var body: some View {
        HStack(spacing: 7) {
            Image(systemName: "magnifyingglass").font(.system(size: 13)).foregroundStyle(Theme.muted).accessibilityHidden(true)
            TextField("Search everything…", text: $words)
                .textFieldStyle(.plain)
                .autocorrectionDisabled()
                .onSubmit {
                    MacTop.shared.asked = .search(words.trimmingCharacters(in: .whitespaces))
                    words = ""
                }
                .accessibilityAddTraits(.isSearchField)
                .accessibilityIdentifier("topSearch")
        }
        .padding(.horizontal, 12)
        .frame(width: min(max((Space.shared.width - 300) * 0.4, 150), 300), height: 32)
        .background(Theme.field, in: Capsule())
        .overlay(Capsule().strokeBorder(Theme.line))
    }
}

/// A page says that it has a field of its own in the bar.
struct MacHasField: PreferenceKey {
    static let defaultValue = false
    static func reduce(value: inout Bool, nextValue: () -> Bool) { value = value || nextValue() }
}

/// The two on a page of the window, after what the page itself puts in its bar. `isOn` is off on Home, which places
/// them itself, and for a page in a sheet.
struct MacTopBar: ViewModifier {
    var isOn: Bool
    @Environment(Session.self) private var session: Session?

    func body(content: Content) -> some View {
        content.overlayPreferenceValue(MacHasField.self) { hasField in
            if isOn { Color.clear.allowsHitTesting(false).toolbar { MacTopActions(config: session?.config, searches: !hasField) } }
        }
    }
}
