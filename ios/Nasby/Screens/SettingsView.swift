import SwiftUI

/// The app's own settings: who is signed in, how the app looks and is laid out, photo backup,
/// sending from other apps, and the way to the NAS's own settings and upkeep.
struct SettingsView: View {
    @Environment(Session.self) private var session
    @Environment(\.dynamicTypeSize) private var type
    @State private var backup = PhotoBackup.shared
    @State private var readdressing = false
    @State private var signingOut = SigningOut()
    /// A Mac's Settings has the page in parts, and this is the one. Nil is all of it.
    var part: Part?
    enum Part { case personalize, account, signedOut }
    private func shows(_ one: Part) -> Bool { part == nil || part == one || (part == .signedOut && one == .personalize) }

    private var me: Me? { session.config?.me }
    private var runsIt: Bool { me?.runsIt == true }

    var body: some View {
        CardForm {
            if shows(.account) {
            Section {
                if me != nil {
                    PageLink { MyAccountView() } label: { profile }.accessibilityIdentifier("yourAccount")
                } else {
                    profile
                }
                Button {
                    signingOut.callOff()
                    readdressing = true
                } label: {
                    SettingsValue(title: "NAS address", icon: "network", value: session.shortAddress, leads: true)
                }
                .accessibilityIdentifier("nasAddress")
                if session.warnsAboutHTTP {
                    SettingsWarning(text: "This address isn't encrypted and isn't on your home network. Use Tailscale or https away from home.")
                }
                if NotificationsView.isOffered(by: session.config), part == nil {     // a Mac's list of parts has it
                    NavigationLink(value: Route.setting("notifications")) { SettingsLabel(title: "Notifications", icon: "bell.badge") }
                        .accessibilityIdentifier("notifications")
                }
                // For whoever runs Nasby it's the web app's Settings; anyone else's is its "Your account".
                if Self.hasNASRow(for: me), part == nil {     // a Mac's list of parts has the NAS's
                    PageLink { NASSettingsView() } label: {
                        SettingsLabel(title: runsIt ? "NAS settings" : "Your account", icon: runsIt ? "server.rack" : "person.crop.circle")
                    }
                }
            }
            }

            if shows(.personalize) {
            Section {
                PageLink { AppearanceView() } label: { SettingsLabel(title: "Appearance", icon: "paintpalette") }
                    .accessibilityIdentifier("appearance")
                if part != .signedOut {
                    PageLink { HomeCardsView() } label: { SettingsLabel(title: "Home", icon: "house") }
                        .accessibilityIdentifier("customizeHome")
                }
                #if os(iOS)
                // Backing up adds files, which not every account may. One that had it on when that was
                // taken from it keeps the row, so there is somewhere to turn it off.
                if session.placeToAdd(session.config?.inbox ?? "Inbox") != nil || backup.isOn {
                    PageLink { PhotoBackupView() } label: {
                        SettingsValue(title: "Photo backup", icon: "photo", value: BackupCard.word(PhotoBackupView.facts(backup, session)))
                    }
                    .accessibilityIdentifier("photoBackup")
                }
                #endif
                #if os(iOS)      // on a Mac the sidebar stands where both of these are
                PageLink { TabsView() } label: { SettingsLabel(title: "Tabs", icon: "dock.rectangle") }
                    .accessibilityIdentifier("customizeTabs")
                PageLink { ShortcutsView() } label: { SettingsLabel(title: "Shortcuts", icon: "bolt") }
                    .accessibilityIdentifier("customizeShortcuts")
                #endif
            } header: {
                Text("This \(ThisDevice.name)")
            } footer: {
                Text("Kept on this \(ThisDevice.name) only.")
            }
            }

            if shows(.personalize) {
            Section {
                NavigationLink(value: Route.options("menu")) { LinkFace { SettingsLabel(title: "Menu", icon: Page.menu.icon) } }
                    .accessibilityIdentifier("menuOptions")
                PageLink { OptionsView() } label: { SettingsLabel(title: "Page options", icon: "slider.horizontal.3") }
                    .accessibilityIdentifier("pageOptions")
                NavigationLink(value: Route.options("ui")) { LinkFace { SettingsLabel(title: "Spacing, dates and money", icon: "textformat") } }
                    .accessibilityIdentifier("everywhereOptions")
            } header: {
                Text("Your options")
            } footer: {
                Text("Kept with your account, so the web app follows them.")
            }
            }

            #if os(iOS)     // the share menu is the iPhone's
            Section {
                SettingsValue(title: "Lands in", icon: "tray.and.arrow.down", value: SharedStore().sending?.folder ?? session.config?.inbox ?? "Inbox")
            } header: {
                Text("Sharing from other apps")
            } footer: {
                Text("Send to your NAS with Share in any app.")
            }
            #endif

            if shows(.personalize) {
            Section("About") {
                SettingsValue(title: "App", icon: ThisDevice.isMac ? "desktopcomputer" : ThisDevice.isPad ? "ipad" : "iphone", value: Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "")
                // Whoever runs Nasby can see what's new and install it from there
                if runsIt {
                    NavigationLink(value: Route.setting("updates")) { version }
                } else if part != .signedOut {
                    version
                }
                // The one on the web, not the NAS's own
                InBrowserRow(title: "Privacy policy", icon: "hand.raised", detail: "", elsewhere: URL(string: "https://nasby.app/privacy"))
            }

            }

            // Last, on its own: it isn't something to hit on the way to anything else
            if shows(.account) {
            Section {
                SignOutRow(signingOut: signingOut)
            }
            }
        }
        #if os(macOS) && DEBUG
        .modifier(TryOutPage(sheet: "nas") { NASSettingsView() })
        .modifier(TryOutPage(sheet: "addons") { AddonsView() })
        .modifier(TryOutPage(sheet: "appearance") { AppearanceView() })
        .modifier(TryOutPage(sheet: "drives") { SettingGroupView(group: SettingGroup.all[0]) })
        .modifier(TryOutPage(sheet: "updates") { SettingGroupView(group: SettingGroup.all.first { $0.id == "updates" }!) })
        #endif
        .navigationTitle("Settings")
        .navigationBarTitleDisplayMode(.inline)
        .bareSheet(isPresented: $readdressing) { AddressEditor() }
    }

    /// Whether the top card has a row for the NAS. Somebody else reaches "Your account" from the name at the top, so a second row would lead to the same page. Until the NAS has said who this is, the row stays.
    nonisolated static func hasNASRow(for me: Me?) -> Bool { me?.runsIt != false }

    /// The version on the NAS, and the one there is to install.
    private var version: some View {
        let config = session.config
        let newer = runsIt && config?.updateAvailable == true ? config?.updateLatest : nil
        return SettingsValue(title: "Nasby on the NAS", icon: "externaldrive",
                             value: newer.map { "\($0) is out" } ?? config?.version ?? "")
    }

    /// Who is signed in, as the web app's "Your account" says it: the name, and what the account is.
    /// Everybody gets their initial. Until the NAS has said who this is, there's its own mark.
    private var profile: some View {
        let name = me?.name ?? "You"
        let what = me.map { AccountWords.what($0) }
        // In large text the words stand under it: beside it, and before the arrow of a row that leads on, "Contributor" doesn't fit on a line
        let isStacked = me != nil && type.isAccessibilitySize
        let across = isStacked ? AnyLayout(VStackLayout(alignment: .leading, spacing: 12)) : AnyLayout(HStackLayout(spacing: 14))
        let words = VStack(alignment: .leading, spacing: 3) {
            Text(name).font(.title3.weight(.semibold)).foregroundStyle(Theme.ink).lineLimit(isStacked ? nil : 2)
            if let what {
                Text(what).font(.subheadline).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
            }
        }
        return across {
            AccountAvatar(name: name, owner: me == nil, size: 52)
            // The line under a row starts at its name
            words.alignmentGuide(.listRowSeparatorLeading) { $0[.leading] }
            if !isStacked { Spacer(minLength: 0) }
        }
        .padding(.vertical, 6)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Signed in as \(name)" + (what.map { ", \($0)" } ?? ""))
    }
}
