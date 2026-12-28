import SwiftUI

/// The app's own settings: who is signed in, how the app looks and is laid out, photo backup,
/// sending from other apps, and the way to the NAS's own settings and upkeep.
struct SettingsView: View {
    @Environment(Session.self) private var session
    @Environment(\.openURL) private var openURL
    @Environment(\.dynamicTypeSize) private var type
    @State private var backup = PhotoBackup.shared
    @State private var choosing = false
    @State private var problem: String?
    @State private var readdressing = false
    @State private var signingOut = SigningOut()
    /// Whether it comes up at the photo backup: Home says that this needs somebody.
    var atBackup = false
    /// It does so once, not again on the way back from a page it opened.
    @State private var cameUp = false
    private static let backupID = "backup"

    private var me: Me? { session.config?.me }
    private var runsIt: Bool { me?.runsIt == true }
    private var hasSwitches: Bool { me?.hasSwitches == true }

    var body: some View {
        ScrollViewReader { page in
            form.task {
                guard atBackup, !cameUp else { return }
                cameUp = true
                // The rows have to be there first, and the page to have slid in
                try? await Task.sleep(for: .milliseconds(450))
                withAnimation(.snappy) { page.scrollTo(Self.backupID, anchor: .center) }
            }
        }
    }

    @ViewBuilder private var form: some View {
        @Bindable var backup = backup
        CardForm {
            Section {
                if hasSwitches {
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
                SignOutRow(signingOut: signingOut)
            }

            Section {
                PageLink { AppearanceView() } label: { SettingsLabel(title: "Appearance", icon: "paintpalette") }
                    .accessibilityIdentifier("appearance")
                PageLink { HomeCardsView() } label: { SettingsLabel(title: "Home", icon: "house") }
                    .accessibilityIdentifier("customizeHome")
                PageLink { TabsView() } label: { SettingsLabel(title: "Tabs", icon: "dock.rectangle") }
                    .accessibilityIdentifier("customizeTabs")
                PageLink { ShortcutsView() } label: { SettingsLabel(title: "Shortcuts", icon: "bolt") }
                    .accessibilityIdentifier("customizeShortcuts")
            } header: {
                Text("This iPhone")
            } footer: {
                Text("Kept on this iPhone. The web app's own look and layout aren't changed.")
            }

            Section {
                NavigationLink(value: Route.options("menu")) { SettingsLabel(title: "Menu", icon: Page.menu.icon) }
                    .accessibilityIdentifier("menuOptions")
                PageLink { OptionsView() } label: { SettingsLabel(title: "Page options", icon: "slider.horizontal.3") }
                    .accessibilityIdentifier("pageOptions")
                NavigationLink(value: Route.options("ui")) { SettingsLabel(title: "Spacing, dates and money", icon: "textformat") }
                    .accessibilityIdentifier("everywhereOptions")
            } header: {
                Text("Your options")
            } footer: {
                Text("How you like the menu and each page, kept with your account: the web app goes by them too.")
            }

            // Backing up adds files, which not every account may. One that had it on when that was
            // taken from it keeps the section, so there is somewhere to turn it off.
            if session.placeToAdd(session.config?.inbox ?? "Inbox") != nil || backup.isOn {
            Section {
                Toggle(isOn: Binding(get: { backup.isOn }, set: { on in
                    guard on else { return backup.isOn = false }
                    Task { if await backup.turnOn(), backup.folder.isEmpty { choosing = true } }
                })) {
                    SettingsLabel(title: "Back up photos", icon: "photo.on.rectangle.angled")
                }
                .disabled(backup.who == nil)        // whose it would be: the NAS hasn't said yet
                Button { choosing = true } label: {
                    SettingsValue(title: "Folder on the NAS", icon: "folder", value: backup.folder.isEmpty ? "Choose" : backup.folder, leads: true)
                }
                .disabled(asksFirst)
                if backup.isOn {
                    Toggle(isOn: $backup.videos) { SettingsLabel(title: "Include videos", icon: "video") }
                    Toggle(isOn: $backup.mobileData) { SettingsLabel(title: "Use mobile data", icon: "antenna.radiowaves.left.and.right") }
                    Label {
                        Text(backup.words).font(.footnote).foregroundStyle(Theme.muted)
                    } icon: {
                        backupMark
                    }
                    .accessibilityElement(children: .combine)
                    .accessibilityIdentifier("backupStatus")
                    .id(Self.backupID)
                    backupWay
                    // To compare is to forget what was sent, which is of use only where more can be sent
                    if !backup.folder.isEmpty, backup.settled != .stopped(PhotoBackup.mayNotAdd) { comparing }
                }
            } header: {
                Text("Photo backup")
            } footer: {
                Text(PhotoBackup.about(videos: backup.videos)
                     + (session.config?.immich == true ? " If you already back up with the Immich app, you don't need this as well." : ""))
            }
            }

            Section {
                SettingsValue(title: "Lands in", icon: "tray.and.arrow.down", value: SharedStore().sending?.folder ?? session.config?.inbox ?? "Inbox")
            } header: {
                Text("Sharing from other apps")
            } footer: {
                Text("In any app, tap Share and choose Nasby to send a file, photo, link or text to your NAS.")
            }

            Section {
                // For whoever runs Nasby it's the web app's Settings; anyone else's is its "Your account".
                if Self.hasNASRow(for: me) {
                    PageLink { NASSettingsView() } label: {
                        SettingsLabel(title: runsIt ? "NAS settings" : "Your account", icon: runsIt ? "server.rack" : "person.crop.circle")
                    }
                }
            } header: {
                Text("Your NAS")
            } footer: {
                Text(runsIt
                     ? Self.holds(for: me)
                     : "Your account holds \(hasSwitches ? "your name, your password and where you're signed in" : "your password"). The rest of the NAS's settings are \(hasSwitches ? "for \(session.whoRuns)" : "the owner's").")
            }

            Section("About") {
                SettingsValue(title: "App", icon: "iphone", value: Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "")
                // Whoever runs Nasby can see what's new and install it from there
                if runsIt {
                    NavigationLink(value: Route.setting("updates")) { version }
                } else {
                    version
                }
            }
        }
        .navigationTitle("Settings")
        .navigationBarTitleDisplayMode(.inline)
        .sheet(isPresented: $readdressing) { AddressEditor() }
        .sheet(isPresented: $choosing) {
            FolderPicker(title: "Where photos go", needs: .add) { place in
                let isGone = backup.settled == .gone
                compare { try await backup.choose(place, isGone: isGone, on: $0) }
            }
        }
        .problem($problem)
    }

    /// Whether "Your NAS" has a row of its own. Somebody else on a NAS with switches reaches "Your account" from the name at the top, so a second row would lead to the same page. A NAS without switches has no name to tap, so the row stays for them.
    nonisolated static func hasNASRow(for me: Me?) -> Bool { me?.runsIt == true || me?.hasSwitches != true }

    /// What's in "NAS settings", in its order there.
    nonisolated static func holds(for me: Me?) -> String {
        let pages = me?.hasSwitches == true
            ? "your account, drives, filing, photos and media, AI, accounts, sharing, activity, connections, backups and updates"
            : "drives, filing, photos and media, AI, connections, people and sharing, security, backups and updates"
        return "What the web app's Settings holds, under the same names: \(pages). Add-ons are there too. Status, Tasks, Trash and the other pages are in the menu at the top of Home."
    }

    /// The version on the NAS, and the one there is to install.
    private var version: some View {
        let config = session.config
        let newer = runsIt && config?.updateAvailable == true ? config?.updateLatest : nil
        return SettingsValue(title: "Nasby on the NAS", icon: "externaldrive",
                             value: newer.map { "\($0) is out" } ?? config?.version ?? "")
    }

    /// Who is signed in, as the web app's "Your account" says it: the name, and what the account is.
    /// Everybody gets their initial, but for the owner of an older NAS, which knows no name for them: that one gets the NAS's own mark.
    private var profile: some View {
        let name = me?.name ?? "You"
        let what = me.map { AccountWords.what($0) }
        // In large text the words stand under it: beside it, and before the arrow of a row that leads on, "Contributor" doesn't fit on a line
        let isStacked = hasSwitches && type.isAccessibilitySize
        let across = isStacked ? AnyLayout(VStackLayout(alignment: .leading, spacing: 12)) : AnyLayout(HStackLayout(spacing: 14))
        let words = VStack(alignment: .leading, spacing: 3) {
            Text(name).font(.title3.weight(.semibold)).foregroundStyle(Theme.ink).lineLimit(isStacked ? nil : 2)
            if let what {
                Text(what).font(.subheadline).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
            }
        }
        return across {
            AccountAvatar(name: name, owner: !hasSwitches && me?.owner ?? true, size: 52)
            // The line under a row starts at its name. An older NAS's stays as it was
            if hasSwitches { words.alignmentGuide(.listRowSeparatorLeading) { $0[.leading] } } else { words }
            if !isStacked { Spacer(minLength: 0) }
        }
        .padding(.vertical, 6)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Signed in as \(name)" + (what.map { ", \($0)" } ?? ""))
    }

    /// How the backup is going, as a mark before its words: turning while it works, a tick when it
    /// has caught up, a warning when something has to be done first.
    @ViewBuilder private var backupMark: some View {
        switch backup.status {
        case .checking, .sending: ProgressView()
        case .upToDate: Image(systemName: "checkmark.circle.fill").foregroundStyle(Theme.good).accessibilityHidden(true)
        case .needsAccess, .needsFolder, .gone, .signedOut, .missed, .away, .stopped:
            Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(Theme.caution).accessibilityHidden(true)
        case .waitingForWiFi: Image(systemName: "wifi").foregroundStyle(Theme.muted).accessibilityHidden(true)
        case .off: Image(systemName: "pause.circle").foregroundStyle(Theme.muted).accessibilityHidden(true)
        }
    }

    /// What can be done about how the backup is going, where something can.
    @ViewBuilder private var backupWay: some View {
        switch backup.settled {
        case .needsAccess where backup.canAsk:
            Button { Task { await backup.turnOn() } } label: { SettingsLabel(title: "Allow it", icon: "checkmark.circle") }
        case .needsAccess: settingsApp("Allow it in the Settings app")
        // To an account that may not open the place where it is now, the NAS says the same as for one that's taken from it
        case .gone, .stopped(PhotoBackup.mayNotAdd):
            Button { choosing = true } label: {
                working(SettingsLabel(title: "Choose a folder", icon: "folder", detail: aboutComparing("If it was moved or renamed, choose it where it is now.")), asksFirst)
            }
            .disabled(asksFirst)
        case .missed, .away, .stopped:
            Button { backup.tryAgain() } label: { SettingsLabel(title: "Try again now", icon: "arrow.clockwise") }
        case .upToDate where backup.isLimited: settingsApp("Allow all photos")
        default: EmptyView()
        }
    }

    /// A row that asks something of the NAS, with a wheel at its end meanwhile.
    private func working(_ label: SettingsLabel, _ isAtIt: Bool) -> some View {
        HStack(spacing: 8) {
            label
            Spacer(minLength: 8)
            if isAtIt { ProgressView() }
        }
    }

    /// The account may not add to its folder any more, another one was chosen, and the NAS is asked what's in that before it's taken. The page has the one
    /// before on it until then, and a third one chosen meanwhile would be dropped. (Where the folder is gone, "Send everything again" has the wheel.)
    nonisolated static func asksFirst(_ settled: PhotoBackup.Status, isComparing: Bool) -> Bool { isComparing && settled == .stopped(PhotoBackup.mayNotAdd) }
    private var asksFirst: Bool { Self.asksFirst(backup.settled, isComparing: backup.isComparing) }

    /// For a NAS that has less than was sent to it: it was restored from an older backup, or the folder is gone.
    private var comparing: some View {
        let isGone = backup.settled == .gone
        return Button { compare { try await backup.compareAgain(on: $0) } } label: {
            working(SettingsLabel(title: isGone ? "Send everything again" : "Compare with the NAS again", icon: "arrow.triangle.2.circlepath",
                                  detail: isGone ? "The folder is made again if it isn't there."
                                                 : aboutComparing("Sends again whatever is missing there, for example after the NAS was restored from a backup.")), backup.isComparing)
        }
        .disabled(backup.isComparing)
        .accessibilityIdentifier("backupCompare")
    }

    private func aboutComparing(_ what: String) -> String { PhotoBackup.aboutComparing(what, hiding: session.config?.sensitiveMode == .hide) }

    /// The NAS is asked first whether it can say what's there.
    private func compare(_ work: @escaping (NasbyClient) async throws -> Void) {
        let asked = backup.comparing { await session.attempt(work) }
        Task { problem = await asked.value }
    }

    private func settingsApp(_ title: String) -> some View {
        Button { URL(string: UIApplication.openSettingsURLString).map { openURL($0) } } label: { SettingsLabel(title: title, icon: "gear") }
    }
}
