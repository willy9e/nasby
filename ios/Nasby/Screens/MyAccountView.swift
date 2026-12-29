import SwiftUI

// "Your account": what everybody has of their own on this NAS. Who they are, what they can do, their password, two-step sign-in, passkeys
// and where they're signed in, in the web app's words (accounts-page.ts).

/// One's own account. On a NAS where accounts have switches it's one page for everybody. An older one keeps the page it had.
struct MyAccountView: View {
    @Environment(Session.self) private var session

    var body: some View {
        if let me = session.config?.me, me.hasSwitches { MyAccountPage(me: me) } else { OlderAccountPage() }
    }
}

/// The page as everybody has it. It's drawn from what the app knows of them already, and asks how that stands now.
struct MyAccountPage: View {
    var me: Me
    @Environment(Session.self) private var session
    @Environment(Router.self) private var router: Router?
    @Environment(\.dynamicTypeSize) private var type
    @State private var around: Loaded<Around> = .here(Around())
    @State private var round = Round()
    @State private var signingOut = SigningOut()
    @State private var said: Said?

    /// What the page says beside who this is. Nil until the NAS has said it.
    struct Around {
        /// How many browsers and phones are signed in with it, and how many other people have an account.
        var signIns: Int?, people: Int?
        var reset: ResetSetup?
        /// How many recovery codes are left. The NAS says that to its owner alone.
        var codesLeft: Int?
    }

    enum Row { case password, twoStep, passkeys, signIns, reset, people, signOut }

    /// The cards under who somebody is and what they can do, with the rows on each.
    nonisolated static func cards(for me: Me) -> [[Row]] {
        // Somebody who's no Admin any more is still asked for the code, and can put an end to that here
        let own: [Row] = [.password] + (me.runsIt || me.twofa == true ? [.twoStep] : []) + [.passkeys, .signIns] + (me.owner ? [.reset] : [])
        return me.runsIt ? [own, [.people], [.signOut]] : [own, [.signOut]]
    }

    var body: some View {
        CardList {
            Section { who }
            if !me.owner { Section("What you can do") { may } }
            ForEach(Self.cards(for: me), id: \.first) { card in
                Section { ForEach(card, id: \.self) { row($0) } }
            }
        }
        .pulledDown { await load() }
        .catchesUp { await load() }
        .task { await load() }
        .said($said)
        .navigationTitle("Your account")
        .navigationBarTitleDisplayMode(.inline)
    }

    /// Who this is, with "Edit" beside it. In large text it's under it, where it doesn't take the room from the name.
    private var who: some View {
        let across = type.isAccessibilitySize ? AnyLayout(VStackLayout(alignment: .leading, spacing: 12)) : AnyLayout(HStackLayout(spacing: 12))
        return across {
            across {
                AccountAvatar(name: me.name, size: 52)
                VStack(alignment: .leading, spacing: 4) {
                    // The chip is beside a name that fits on one line with it, and under any other
                    ViewThatFits(in: .horizontal) {
                        HStack(spacing: 8) {
                            name.lineLimit(1)
                            Chip(text: AccountWords.what(me))
                        }
                        VStack(alignment: .leading, spacing: 4) {
                            name
                            Chip(text: AccountWords.what(me))
                        }
                    }
                    Text(Self.signsIn(me)).font(.subheadline).foregroundStyle(Theme.muted)
                }
                .fixedSize(horizontal: false, vertical: true)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityElement(children: .combine)
            TextButton("Edit") { router?.push(Pushed { DetailsView(of: me, said: $said) }) }
                .accessibilityLabel("Edit your details")
                .accessibilityIdentifier("editDetails")
        }
        .padding(.vertical, 6)
    }

    private var name: some View { Text(me.name).font(.title3.weight(.semibold)).foregroundStyle(Theme.ink) }

    /// "Signs in as sam · sam@example.com". The NAS knows an owner by "owner" too, and one who has no name there by nothing else.
    nonisolated static func signsIn(_ me: Me) -> String {
        let login = me.owner ? me.login.flatMap { $0.isEmpty ? nil : $0 } ?? "owner" : me.login ?? me.name
        return ["Signs in as \(login)", me.email ?? ""].filter { !$0.isEmpty }.joined(separator: " · ")
    }

    private var may: some View {
        let words = AccountWords.mayShown(me)
        return VStack(alignment: .leading, spacing: 8) {
            Text(words.can).foregroundStyle(Theme.ink)
            Group {
                if let cannot = words.cannot { Text(cannot) }
                if let home = words.home { Text(home) }
            }
            .font(.footnote).foregroundStyle(Theme.muted)
        }
        .fixedSize(horizontal: false, vertical: true)
        .padding(.vertical, 4)
    }

    @ViewBuilder private func row(_ row: Row) -> some View {
        let now = around.value
        switch row {
        case .password:
            PageLink { PasswordView() } label: { SettingsValue(title: "Password", icon: "key", value: "Change") }
                .accessibilityIdentifier("myPassword")
        case .twoStep:
            PageLink {
                TwoStepView(codesLeft: now?.codesLeft) { left in
                    if var now = around.value {
                        now.codesLeft = left
                        around = .here(now)
                    }
                }
            } label: {
                SettingsValue(title: "Two-step sign-in", icon: "lock.shield", detail: Self.twoStepLine(me, codesLeft: now?.codesLeft), value: me.twofa == true ? "On" : "Off")
            }
            .accessibilityIdentifier("myTwoStep")
        case .passkeys:
            PasskeysRow(me: me, page: Self.passkeysPage(for: me))
        case .signIns:
            PageLink { SignInsView() } label: { SettingsValue(title: "Where you're signed in", icon: "laptopcomputer.and.iphone", value: now?.signIns?.formatted() ?? "") }
                .accessibilityIdentifier("mySignIns")
        case .reset:
            let reset = now?.reset
            PageLink { RecoveryEmailView() } label: {
                SettingsValue(title: "If you forget your password", icon: "envelope", detail: reset.map(Self.resetLine), value: reset.map(Self.resetValue) ?? "")
            }
            .accessibilityIdentifier("myReset")
        case .people:
            PageLink { AccountsView(title: "Other people") } label: { SettingsValue(title: "Other people", icon: "person.2", value: now?.people?.formatted() ?? "") }
                .accessibilityIdentifier("otherPeople")
        case .signOut: SignOutRow(signingOut: signingOut)
        }
    }

    /// Why to turn it on, while it's off. For the owner, how many recovery codes are left while it's on.
    nonisolated static func twoStepLine(_ me: Me, codesLeft: Int? = nil) -> String? {
        if me.twofa == true { return me.owner ? codesLeft.map(TwoStepView.left) : nil }
        return me.owner ? "A code from an authenticator app on your phone, besides the password" : "You help run this Nasby, so turning it on is a good idea"
    }

    /// Where the web app has them for this account.
    nonisolated static func passkeysPage(for me: Me) -> String { me.runsIt ? "settings/accounts" : "me" }

    /// An address can be there with nothing left to send a code to it with.
    nonisolated static func resetLine(_ setup: ResetSetup) -> String {
        guard setup.isOn else { return "Email isn't set up yet, so you'd reset it on the NAS itself" }
        return setup.canSend ? "A code goes to \(setup.email)" : "Nasby has no email account to send a code with yet"
    }

    nonisolated static func resetValue(_ setup: ResetSetup) -> String { setup.isOn && setup.canSend ? "Change" : "Set up" }

    private func load() async {
        let had = around.value ?? Around()
        await session.load($around, round: $round) { c in
            // Somebody else may have changed this account meanwhile. That comes first, for what else there is to ask goes by it
            try await session.refreshMe(from: c)
            let me = session.config?.me ?? me
            async let signIns = try? c.mySessions().count
            async let people = Self.people(for: me, by: c)
            async let reset = Self.reset(of: me, by: c)
            async let codes = TwoStepView.codesLeft(of: me, by: c)
            // What couldn't be had stays as it was. A number of codes that may be another by now isn't one to rely on
            return await Around(signIns: signIns ?? had.signIns, people: people ?? had.people, reset: reset ?? had.reset, codesLeft: codes)
        }
    }

    /// As many as the page behind it lists: everybody but the owner. For an Admin, who's on that list, it's the right number as well.
    nonisolated private static func people(for me: Me, by c: NasbyClient) async -> Int? { me.runsIt ? (try? await c.accounts())?.count : nil }

    nonisolated private static func reset(of me: Me, by c: NasbyClient) async -> ResetSetup? { me.owner ? try? await c.resetSetup() : nil }
}

/// Passkeys, which only a browser can add: it leads to the web app's page that has them.
struct PasskeysRow: View {
    var me: Me?
    var page: String

    var body: some View { InBrowserRow(title: "Passkeys", icon: "person.badge.key", detail: Self.line(for: me), page: page) }

    /// An older NAS's page says here what they are. Since accounts have switches, that's left to the page it opens.
    nonisolated static func line(for me: Me?) -> String {
        me?.hasSwitches == true ? InBrowserRow.opens
            : "Sign in with Face ID, Touch ID or a security key instead of typing your password. A passkey is added in a browser, on an https address."
    }
}

// MARK: - One's name

/// "Edit": for the owner who they are, for anybody else the name they're shown by. What they sign in with isn't theirs to change.
struct DetailsView: View {
    private let me: Me?
    /// Said on the page that this one goes back to.
    @Binding var said: Said?
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    @State private var draft: ProfileDraft
    @State private var problem: String?
    @State private var saving = false
    @FocusState private var focus: ProfileField?

    init(of me: Me?, said: Binding<Said?>) {
        self.me = me
        _said = said
        _draft = State(initialValue: ProfileDraft(of: me))
    }

    private var changed: Bool { draft.profile != ProfileDraft(of: me).profile }

    var body: some View {
        CardForm {
            Section {
                VStack(alignment: .leading, spacing: 16) {
                    if me?.owner == true {
                        // The email says nothing about resetting: a code goes to the address that's behind "If you forget your password"
                        ProfileFields(draft: $draft, focus: $focus, loginHint: "Just your password, or “owner”, works too.", emailHint: nil, last: .done, done: save)
                    } else {
                        ProfileNameField(draft: $draft, focus: $focus, submit: .done, done: save)
                        if let me { Text(Self.signInNote(me)).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true) }
                    }
                }
                .padding(.vertical, 8)
            }
        }
        .scrollDismissesKeyboard(.interactively)
        .navigationTitle("Your details")
        .navigationBarTitleDisplayMode(.inline)
        .keepsChanges(changed, isBusy: saving)
        .toolbar {
            ToolbarItem(placement: .confirmationAction) {
                if saving { ProgressView() } else { BarButton("Save", action: save).disabled(!changed).accessibilityIdentifier("saveDetails") }
            }
        }
        .problem($problem)
    }

    /// Who can change what somebody signs in with. An Admin's is the owner's to change.
    nonisolated static func signInNote(_ me: Me) -> AttributedString {
        AttributedString("You sign in as ") + AccountWords.bold(me.login ?? me.name) + AttributedString(". \(Me.whoRuns(for: me).atStart) can change that.")
    }

    private func save() {
        guard changed, !saving else { return }
        saving = true
        Task {
            defer { saving = false }
            problem = me?.owner == true ? await session.save(draft.profile) : await session.save(myName: draft.name)
            guard problem == nil, session.phase == .signedIn else { return }
            said = Said("Saved")
            dismiss()
        }
    }
}

extension Session {
    /// Tells the NAS what somebody other than the owner wants to be called, and returns why it wouldn't have that, in its own words.
    func save(myName: String) async -> String? {
        await attempt { adopt(try await $0.change(myName: myName), from: $0) }
    }
}

// MARK: - One's password

/// What's typed to change a password.
struct PasswordDraft: Equatable {
    var current = "", new = "", again = ""

    /// There's something to ask the NAS for.
    var isReady: Bool { !current.isEmpty && !new.isEmpty && new == again }
}

/// Changing your own password, as the sections of a form: on a page of its own, and on the one page an older NAS's account has.
struct PasswordSections: View {
    /// Says what it is over the fields, where the page's own name doesn't.
    var titled = false
    @Binding var draft: PasswordDraft
    @Binding var working: Bool
    /// The page says at its foot that it's done, and what that did to the other browsers.
    @Binding var said: Said?
    @Environment(Session.self) private var session
    @State private var problem: String?
    /// Somebody with an account of their own is signed in right now.
    @State private var hasOthers = false

    private var owner: Bool { session.config?.me.owner == true }

    /// In the web app's words, which are other ones since accounts have switches.
    nonisolated static func words(for me: Me?) -> (title: String, hint: String, differ: String, done: String) {
        let isOwners = me?.owner == true
        guard me?.hasSwitches == true else {
            return ("Password", "At least 12 characters. A few unrelated words make a strong password that's easy to remember.", "The new passwords don't match.",
                    "Password changed. \(isOwners ? "Other" : "Your other") browsers are signed out.")
        }
        return ("Change your password", "At least 12 characters. A few unrelated words work well.", "The two don't match",
                "Password changed. \(isOwners ? "Every other browser is" : "Your other browsers are") signed out.")
    }

    var body: some View {
        let words = Self.words(for: session.config?.me)
        Section {
            SecureField("Current password", text: $draft.current).textContentType(.password).foregroundStyle(Theme.ink)
        } header: {
            if titled { Text(words.title) }
        }
        Section {
            SecureField("New password", text: $draft.new).textContentType(.newPassword).foregroundStyle(Theme.ink)
            SecureField("Type it again", text: $draft.again).textContentType(.newPassword).foregroundStyle(Theme.ink)
        } footer: {
            VStack(alignment: .leading, spacing: 6) {
                if !draft.again.isEmpty, draft.new != draft.again { Text(words.differ).foregroundStyle(Theme.warn) }
                Text(words.hint)
            }
        }
        Section {
            Button { change() } label: {
                HStack(spacing: 8) {
                    if working { ProgressView().tint(Theme.shared.accentInk) }
                    Text("Change password")
                }
                .frame(maxWidth: .infinity)
                .contentShape(Rectangle())
            }
            .filledRow(enabled: !working && draft.isReady)
            .problem($problem)
            .task(id: owner) {
                if owner, let client = session.client { hasOthers = (try? await client.security())?.hasOthers == true }
            }
        } footer: {
            Text(owner
                 ? "A password protects Nasby. Changing it signs out every other device and browser\(hasOthers ? ", the other accounts' too" : ""). This \(ThisDevice.name) stays signed in."
                 : "Changing it signs you out everywhere else.")
        }
    }

    private func change() {
        working = true
        // As they were at the tap: a NAS that was quiet is looked for first, and what's typed here
        // meanwhile was never typed twice
        let typed = draft, done = Self.words(for: session.config?.me).done
        Task {
            defer { working = false }
            let how = await session.changePassword(from: typed.current, to: typed.new)
            problem = how.why
            guard how.done else { return }
            draft = PasswordDraft()
            said = Said(done)
        }
    }
}

/// Your own password on the NAS.
struct PasswordView: View {
    @Environment(Session.self) private var session
    @State private var draft = PasswordDraft()
    @State private var working = false
    @State private var said: Said?

    var body: some View {
        let me = session.config?.me
        CardForm { PasswordSections(draft: $draft, working: $working, said: $said) }
            .scrollDismissesKeyboard(.interactively)
            .said($said)
            .navigationTitle(PasswordSections.words(for: me).title)
            .navigationBarTitleDisplayMode(.inline)
            // On an older NAS it's the page it was, which could be left at any time
            .keepsChanges(me?.hasSwitches == true && draft != PasswordDraft(), isBusy: working)
    }
}

extension Session {
    /// Changes the password of whoever is signed in, and keeps this iPhone signed in with it.
    func changePassword(from current: String, to new: String) async -> (done: Bool, why: String?) {
        let isOwners = config?.me.owner == true
        var done = false
        let why = await attempt(inDoubt: "It may be changed all the same: if the old password isn't taken any more, use the new one.") {
            if isOwners { try await $0.changeOwnerPassword(current: current, new: new) } else { try await $0.changeMyPassword(current: current, new: new) }
            done = true
        }
        if done { await sessionRenewed() }
        return (done, why)
    }
}

// MARK: - One's second step

/// Two-step sign-in, for whoever can have it: how it is, and what can be done about that.
struct TwoStepView: View {
    @Environment(Session.self) private var session
    @State private var codesLeft: Loaded<Int?>
    @State private var round = Round()
    @State private var asking: TwoStepAsk?
    @State private var said: Said?
    private let heard: (Int?) -> Void

    /// With the number that the page before this one has already, which is told each other one that's heard here: new codes change it.
    /// What's being asked is given only by the tests.
    init(codesLeft: Int? = nil, asking: TwoStepAsk? = nil, heard: @escaping (Int?) -> Void = { _ in }) {
        _codesLeft = State(initialValue: .here(codesLeft))
        _asking = State(initialValue: asking)
        self.heard = heard
    }

    var body: some View {
        // Only whoever runs Nasby can turn it on. Anybody else has it from when they did, and can have new codes or turn it off
        let isOn = session.config?.me.twofa == true, canHaveIt = session.runsIt
        // A form, and not a list: that would be divided where there's room for two columns, with the button away from what it's about
        CardForm {
            Section {
                GlanceRow(icon: "lock.shield", title: "Two-step sign-in", detail: isOn || canHaveIt ? Self.words(isOn: isOn, codesLeft: codesLeft.value ?? nil) : "") {
                    if isOn { Chip(text: "On") } else { ToneChip(text: "Off") }
                }
                if isOn {
                    Button { asking = .codes } label: { SettingsLabel(title: "New recovery codes", icon: "arrow.triangle.2.circlepath") }
                    Button("Turn off", role: .destructive) { asking = .off }
                } else if canHaveIt {
                    Button("Turn on two-step sign-in") { asking = .on }
                        .buttonStyle(.primary)
                        .padding(.vertical, 2)
                }
            }
        }
        .pulledDown { await look() }
        .catchesUp { await look() }
        .task { await look() }
        .navigationTitle("Two-step sign-in")
        .navigationBarTitleDisplayMode(.inline)
        // However it was closed, the page looks again: it may be on or off although the answer never came
        .bareSheet(item: $asking, onDismiss: { Task { await look() } }) { TwoStepSheet(ask: $0) }
        // Not after the wait in `look`: a page that has been closed may not read its number there any more
        .onChange(of: codesLeft.value ?? nil) { _, left in heard(left) }
        .onChange(of: isOn) { if !isOn { said = Said("Two-step sign-in is off") } }
        .said($said)
    }

    /// Whether it's on comes with who this is. While that can't be had the page stays as it is, and the strip above the tab bar says that it's from before.
    private func look() async {
        await session.load($codesLeft, round: $round) { c in
            try await session.refreshMe(from: c)
            return await Self.codesLeft(of: session.config?.me, by: c)
        }
    }

    /// Only its owner may ask the NAS for that. One where accounts have no switches says it on Security.
    nonisolated static func codesLeft(of me: Me?, by c: NasbyClient) async -> Int? {
        guard let me, me.owner, me.hasSwitches, me.twofa == true else { return nil }
        return (try? await c.security())?.recoveryLeft
    }

    /// As Security says it.
    nonisolated static func words(isOn: Bool, codesLeft: Int?) -> String {
        SecurityView.twoStep(isOn: isOn) + (isOn ? codesLeft.map { " \(left($0))." } ?? "" : "")
    }

    nonisolated static func left(_ codes: Int) -> String { Upkeep.count(codes, "recovery code", "recovery codes") + " left" }
}

extension Session {
    /// The NAS has said yes to turning two-step sign-in on or off. The app's pages go by that at once, also when nothing more is heard of the NAS.
    /// On an older one `me` doesn't tell whether it's on, and nothing goes by it.
    func hasTwoStep(_ isOn: Bool, by c: NasbyClient) {
        guard var me = config?.me, me.hasSwitches else { return }
        me.twofa = isOn
        adopt(me, from: c)
    }
}

// MARK: - Where one's signed in

/// The browsers and phones that are signed in with this account, each with a way to sign it out. This iPhone has none here: that's on the
/// page before and in Settings, where it's looked for first what would be lost with it.
struct SignInsView: View {
    @Environment(Session.self) private var session
    @State private var signIns: Loaded<[Security.Row]> = .waiting
    @State private var round = Round()
    @State private var problem: String?
    @State private var said: Said?
    @State private var asksOthers = false
    /// What's being signed out: one of them by its ID, or "others".
    @State private var ending: String?

    var body: some View {
        LoadedView(state: signIns, retry: load, showsWayOut: false) { rows in
            // Not a list, which would begin at its top again when the iPhone is opened, folded or turned
            Upkeep.Scroll {
                if rows.isEmpty {
                    CardEmpty(icon: "laptopcomputer.and.iphone", text: "Not signed in anywhere.").card()
                } else {
                    Upkeep.Rows(items: rows, inset: 66, least: 310, isShort: true) { row in
                        SignInRow(row: row, ending: ending) { end(row.id) }.cardRow(tight: Space.shared.isTight)
                    }
                }
                if rows.count > 1 { others }
            }
            .keepsPlace { rows.map(\.id) }
            .pulledDown { await load() }
        }
        .navigationTitle("Where you're signed in")
        .navigationBarTitleDisplayMode(.inline)
        .problem($problem)
        .said($said)
        .task { await load() }
    }

    private var others: some View {
        Button(role: .destructive) { asksOthers = true } label: {
            SignInRow.Others(isAtIt: ending == "others")
        }
        .card(padding: 0)
        .disabled(ending != nil)
        .accessibilityIdentifier("endOthers")
        .confirmationDialog("Sign out every other browser and phone?", isPresented: $asksOthers, titleVisibility: .visible) {
            Button("Sign out everywhere else", role: .destructive) { end("others") }
        } message: {
            Text("They'll need the password again.")
        }
    }

    /// "Safari on Mac", as the NAS words it. Of this app it has no words, only what it calls itself.
    nonisolated static func name(of agent: String?) -> String {
        guard let agent, !["", "unknown"].contains(agent) else { return "Unknown browser" }
        return SecurityView.isThisApp(agent) ? SecurityView.device(agent) : agent
    }

    private func end(_ which: String) {
        guard ending == nil else { return }
        ending = which
        Task {
            defer { ending = nil }
            var ended: Int?
            problem = await session.attempt { ended = try await $0.endMySession(which) }
            if let ended { said = Said("Signed out \(ended.formatted())") }
            await load()
        }
    }

    private func load() async {
        await session.load($signIns, round: $round) { SecurityView.latest(try await $0.mySessions()) }
    }
}

/// One browser or phone that's signed in, with the way to sign it out: here, and on Activity among everybody's.
struct SignInRow: View {
    var row: Security.Row
    /// Whose it is, where that has to be said.
    var whose: String?
    /// What's being signed out: one of them by its ID, or "others".
    var ending: String?
    var end: () -> Void

    var body: some View {
        let name = SignInsView.name(of: row.agent)
        Across {
            GlanceRow(icon: SecurityView.icon(row.agent), title: name, detail: SecurityView.detail(row, whose: whose)) {
                if row.current { Chip(text: "this one") }
            }
            if ending == row.id {
                ProgressView()
            } else if !row.current {
                TextButton("Sign out", action: end)
                    .disabled(ending != nil)
                    .accessibilityLabel(["Sign out \(name)", whose].compactMap(\.self).joined(separator: ", "))
            }
        }
    }

    /// What stands under them, for all of them but this one.
    struct Others: View {
        var isAtIt: Bool

        var body: some View {
            Across {
                Text("Sign out everywhere else").multilineTextAlignment(.leading).frame(maxWidth: .infinity, alignment: .leading)
                if isAtIt { ProgressView() }
            }
            .cardRow()
        }
    }

    /// In large text what belongs beside the words goes under them. It would leave them half a row.
    private struct Across<Content: View>: View {
        @ViewBuilder var content: Content
        @Environment(\.dynamicTypeSize) private var type

        var body: some View {
            let across = type.isAccessibilitySize ? AnyLayout(VStackLayout(alignment: .leading, spacing: 10)) : AnyLayout(HStackLayout(spacing: 12))
            across { content }
        }
    }
}

// MARK: - On an older NAS

/// The page as it was before accounts had switches, for a NAS that knows of none: who somebody is there, their password on the page itself,
/// and passkeys, which a browser adds.
struct OlderAccountPage: View {
    @Environment(Session.self) private var session
    @State private var draft = PasswordDraft()
    @State private var working = false
    @State private var said: Said?

    var body: some View {
        let me = session.config?.me
        CardForm {
            Section {
                HStack(spacing: 14) {
                    AccountAvatar(name: me?.name ?? "", owner: me?.owner ?? false, size: 48)
                    VStack(alignment: .leading, spacing: 3) {
                        Text(me?.name ?? "You").font(.title3.weight(.semibold)).foregroundStyle(Theme.ink).lineLimit(2)
                        if let me {
                            Text(Self.sentence(me)).font(.subheadline).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
                        }
                    }
                }
                .padding(.vertical, 6)
                .accessibilityElement(children: .combine)
            }
            PasswordSections(titled: true, draft: $draft, working: $working, said: $said)
            Section {
                PasskeysRow(me: me, page: "me")
            } footer: {
                if me?.runsIt != true { Text("The rest of the NAS's settings are the owner's to change.") }
            }
        }
        .scrollDismissesKeyboard(.interactively)
        .said($said)
        .navigationTitle("Your account")
        .navigationBarTitleDisplayMode(.inline)
    }

    /// "Your account on this Nasby: can look and file, in Photos, Taxes."
    nonisolated static func sentence(_ me: Me) -> String {
        let folders = me.folders ?? []
        let what = me.owner ? "the owner" : AccountWords.role(me.role).lowercased()
        return "Your account on this Nasby: \(what)\(me.owner || folders.isEmpty ? "" : ", in " + folders.joined(separator: ", "))."
    }
}
