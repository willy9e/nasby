import SwiftUI

// Other people's accounts, for whoever runs Nasby: the list, somebody's page and the one for somebody new, in the web app's words
// (accounts-page.ts). A NAS from before accounts had switches keeps the list and the form it had, which are at the end.

/// The people who can sign in besides the owner.
struct AccountsView: View {
    /// The name of the row that leads here: "Accounts" in NAS settings and the search, as in the web app, and "Other people" in Your account.
    var title = "Accounts"
    @Environment(Session.self) private var session

    var body: some View {
        if session.config?.me.hasSwitches == true { OtherPeopleView(title: title) } else { OlderAccountsView() }
    }

    /// An Admin's account is the owner's to change: the NAS refuses another Admin (accounts.not_an_admin).
    nonisolated static func mayChange(_ account: Account, as me: Me?) -> Bool { account.level != Level.admin.rawValue || me?.owner != false }

    /// What comes of deleting an account. Up to 0.23.17 the NAS leaves the links it made as they are.
    static func leaving(on nas: ServerConfig?) -> String {
        nas?.isAtLeast("0.23.18") == true ? "They're signed out everywhere, and the links they made stop working."
            : "They're signed out everywhere. Their share links keep working until they end."
    }

    /// "Can look and file · only Photos, Taxes · last signed in Dec 3", as the web app's row says it.
    nonisolated static func detail(_ account: Account) -> String {
        let folders = account.folders ?? []
        return [AccountWords.role(account.role),
                folders.isEmpty ? "every folder" : "only " + folders.joined(separator: ", "),
                account.lastLogin.map { "last signed in " + AccountWords.day($0) } ?? "hasn't signed in yet"]
            .joined(separator: " · ")
    }

    /// Two accounts with one private folder between them, in the web app's words. Nil for all others.
    nonisolated static func shared(_ account: Account) -> String? {
        guard let others = account.sameFolder, !others.isEmpty else { return nil }
        return "Has the same private folder as \(others.joined(separator: ", ")), so each can open what the other keeps there. Give one of them another name: "
            + "that one gets a new folder, and all that's in this one stays with the other."
    }
}

/// Everybody's account but the owner's, for the list and for the pages that open from it.
@MainActor @Observable
final class OtherPeople {
    var all: Loaded<[Account]> = .waiting
    /// What was done on a page that's closed by now.
    var said: Said?
    private var round = Round()

    func load(_ session: Session) async {
        @Bindable var this = self
        await session.loadWhileAllowed($this.all, round: $this.round) { c in
            let all = try await c.accounts()
            // The NAS was put back to one without switches. Once the app knows, the older list stands here
            if all.contains(where: { $0.level == nil }) { try await session.refreshMe(from: c) }
            return all
        }
    }
}

private extension Session {
    /// `load`, for what only whoever runs Nasby may see. When that isn't this account any more, the NAS's no stands in the place of what was
    /// read before, which `load` by itself would leave there.
    func loadWhileAllowed<T>(_ into: Binding<Loaded<T>>, round: Binding<Round>, _ work: (NasbyClient) async throws -> T) async {
        await load(into, round: round) { c in
            do {
                return try await work(c)
            } catch APIError.notAllowed(let why) {
                into.wrappedValue = .failed(why)
                throw APIError.notAllowed(why)
            }
        }
    }
}

struct OtherPeopleView: View {
    var title = "Accounts"
    @Environment(Session.self) private var session
    @Environment(Router.self) private var router: Router?
    @State private var people = OtherPeople()

    var body: some View {
        LoadedView(state: people.all, retry: load, showsWayOut: false) { list in
            // Not a list, which would begin at its top again when the iPhone is opened, folded or turned
            Upkeep.Scroll {
                if list.isEmpty {
                    EmptyNote(icon: "person.2", title: "Nobody else yet", text: "Give family or a friend their own sign-in, and choose what they can see and do.")
                } else {
                    Upkeep.Rows(items: list, inset: 66, least: 310, isShort: true) { account in
                        PageLink { AccountPage(AccountForm(of: account, among: people)) } label: { row(account).cardRow(chevron: true, tight: Space.shared.isTight) }
                    }
                }
                FoldedCards(fits: true) {
                    VStack(alignment: .leading, spacing: 8) {
                        Button(action: add) { Text("Add someone").foregroundStyle(Theme.shared.accent).padding(.vertical, 2).cardRow() }
                            .card(padding: 0)
                            .accessibilityIdentifier("addSomeone")
                        Text("Only the owner can make or change an Admin.").font(.footnote).foregroundStyle(Theme.muted).padding(.horizontal, 4)
                    }
                    PageLink { SettingsForm(part: SettingPart.homes.shown(to: session.config?.me) ?? .homes) } label: {
                        GlanceRow(icon: "house", title: "Private folders", detail: "Each person has their own, which other people can't see. The owner and Admins can.")
                            .cardRow(chevron: true, tight: Space.shared.isTight)
                    }
                    .card(padding: 0)
                    .accessibilityIdentifier("privateFolders")
                }
            }
            .buttonStyle(.plain)
            .keepsPlace { list.map(\.id) }
            .pulledDown { await load() }
        }
        .navigationTitle(title)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar { if people.all.value != nil { Button("Add someone", systemImage: "plus", action: add) } }
        .said($people.said)
        .task { await load() }
    }

    private func add() { router?.push(Pushed { [people] in AccountPage(AccountForm(of: nil, among: people)) }) }
    private func load() async { await people.load(session) }

    private func row(_ account: Account) -> some View {
        GlanceRow(icon: "person", person: account.shownName, title: account.shownName, detail: Self.detail(account), trouble: Self.shared(account),
                  quiet: account.isOut) {
            Flow(spacing: 6, lineSpacing: 4) {
                Chip(text: AccountWords.level(account.level ?? account.role, rights: account.rights ?? []))
                StateChip(account: account)
            }
        }
    }

    /// "Photos, House · signed in Dec 20"
    nonisolated static func detail(_ account: Account) -> String {
        [account.sees, account.lastLogin.map { "signed in " + AccountWords.day($0) } ?? "hasn't signed in yet"].compactMap(\.self).joined(separator: " · ")
    }

    /// Two accounts from before that was refused.
    nonisolated static func shared(_ account: Account) -> String? {
        guard let others = account.sameFolder, !others.isEmpty else { return nil }
        return "Shares a private folder with " + others.joined(separator: ", ")
    }

    /// "Ends Jan 31", where there's anything to say of whether they can sign in.
    nonisolated static func state(_ account: Account) -> String? {
        if account.disabled == true { return "Off" }
        if account.ended == true { return "Ended" }
        return account.endsOn.map { "Ends " + AccountWords.lastDay($0) }
    }
}

private struct StateChip: View {
    var account: Account

    var body: some View { if let state = OtherPeopleView.state(account) { ToneChip(text: state) } }
}

private extension Account {
    /// They can't sign in now.
    var isOut: Bool { disabled == true || ended == true }

    /// The folders they see. An Admin sees them all. Nil when the NAS didn't say, which isn't everything.
    var sees: String? {
        if level == Level.admin.rawValue { return "Everything" }
        return folders.map { $0.isEmpty ? "Everything" : $0.joined(separator: ", ") }
    }
}

extension AccountWords {
    /// What goes with a role.
    static func does(_ level: Level) -> String {
        switch level {
        case .viewer: "Opens and searches files. Changes nothing."
        case .contributor: "Also adds files. Can't move or delete what's there."
        case .editor: "Also organizes, edits, deletes and shares."
        case .admin: "Runs Nasby with you: settings, accounts, backups, updates. Only you can give this role."
        }
    }

    /// A switch, and what it's about.
    static func name(_ right: Right) -> String {
        switch right {
        case .add: "Add files"
        case .organize: "Organize and edit"
        case .delete: "Delete"
        case .share: "Share"
        case .ask: "Use Ask"
        case .addons: "Open add-on pages"
        }
    }
    static func about(_ right: Right) -> String {
        switch right {
        case .add: "Upload, scan, and send from a phone"
        case .organize: "Rename, move, tag, edit documents, and answer Review"
        case .delete: "Goes to the Trash, so it can be put back"
        case .share: "Links that people without an account can open, and with others here"
        case .ask: "Answers come only from files they can open"
        case .addons: "Such as Taxes or Rentals"
        }
    }

    /// "Jan 31", for a day as the NAS writes it.
    static func lastDay(_ day: String) -> String { Upkeep.dayAhead(Dates.day(day)) ?? day }

    /// "Signs in as mira · last on Dec 20 4:12 PM"
    static func signsIn(_ account: Account) -> String {
        let isNear = account.lastLogin.map { Calendar.current.isDateInToday($0) || Calendar.current.isDateInYesterday($0) } == true
        let last = Upkeep.dayTime(account.lastLogin, inLine: true).map { (isNear ? "last " : "last on ") + $0 }
        return "Signs in as \(account.name) · \(last ?? "hasn't signed in yet")"
    }

    /// What an Admin can do, in the place of the switches.
    static func admin(hasTwoStep: Bool) -> AttributedString {
        bold("Only for someone you fully trust.")
            + AttributedString(" An Admin sees everything, other people's private folders included. They can't change your account, open locked folders, or download or restore a backup."
                + (hasTwoStep ? "" : " Ask them to turn on two-step sign-in."))
    }

    /// Under the switches.
    static func under(_ level: Level, _ rights: Set<Right>) -> String {
        (rights == level.starts ? "" : "Changed from what \(self.level(level.rawValue)) starts with. ") + "In their own private folder they can always add, change and delete."
    }
}

// MARK: - What's filled in about somebody

/// What's filled in about an account, on somebody's page or for somebody new. Which folders they see and what they can do are open until
/// somebody says so, here or on the NAS: nothing is taken for granted that would let them see more than was meant.
struct AccountDraft: Equatable {
    /// What they're called, and what they sign in with, which goes along with it until somebody types another.
    private var who = ProfileDraft()
    var password = ""
    /// All folders, or only `folders`. Nil while nobody has said.
    var everything: Bool?
    var folders: [String] = []
    var level: Level?
    var rights: Set<Right> = []
    /// The last day they can sign in, as the NAS writes it: "2027-01-31". Nil for no end.
    var lastDay: String?
    /// What was chosen of the folders before they were to be an Admin.
    private var everythingBefore: Bool?, foldersBefore: [String] = []

    init(_ account: Account?) {
        guard let account else { return }
        who = ProfileDraft(Profile(name: account.shownName, login: account.name))
        level = account.level.flatMap(Level.init)
        rights = Set((account.rights ?? []).compactMap(Right.init))
        lastDay = account.endsOn
        // An empty list is everything. One that didn't come along says nothing
        if level == .admin { everything = true } else if let list = account.folders { (everything, folders) = (list.isEmpty, list) }
    }

    var display: String {
        get { who.name }
        set { who.name = newValue }
    }
    var name: String {
        get { who.login }
        set { who.login = newValue }
    }

    /// Gives them a role, with the switches it starts with. An Admin sees everything. Whoever is none after all gets back what was chosen for
    /// them before, and nothing where nothing was.
    mutating func choose(_ role: Level) {
        if role == .admin, level != .admin {
            (everythingBefore, foldersBefore) = (everything, folders)
            (everything, folders) = (true, [])
        } else if role != .admin, level == .admin {
            (everything, folders) = (everythingBefore, foldersBefore)
            (everythingBefore, foldersBefore) = (nil, [])
        }
        (level, rights) = (role, role.starts)
    }

    /// The page asks which folders they see. An Admin sees everything, unless folders chosen here are still waiting to be taken back.
    var asksFolders: Bool { level != .admin || everything == false }

    /// One more folder they may open, once.
    mutating func add(_ folder: String) { if !folders.contains(where: { $0.onDisk == folder.onDisk }) { folders.append(folder) } }

    /// The first thing that's missing or can't be, in the web app's order.
    func trouble(isNew: Bool) -> String? {
        if isNew, display.allSatisfy(\.isWhitespace) { return "Fill in their name" }
        if isNew, password.isEmpty { return "Choose their password" }
        guard let everything else { return "Choose which folders they can see" }
        if !everything, folders.isEmpty { return "Choose at least one folder, or Everything" }
        return level == nil ? "Choose what they can do" : nil
    }

    /// What the NAS is told. What nobody has chosen isn't in it: an empty list of folders, sent for somebody who's there, opens them all.
    func body(isNew: Bool) -> [String: J] {
        var body: [String: J] = ["ends_on": lastDay.map(J.s) ?? .null]
        if let level {
            body["level"] = .s(level.rawValue)
            body["rights"] = .strings(Right.allCases.filter(rights.contains).map(\.rawValue))
        }
        if let everything, everything || !folders.isEmpty {
            body["everything"] = .b(everything)
            body["folders"] = .strings(everything ? [] : folders)
        }
        guard isNew else { return body }
        return body.merging(Self.names(who.profile)) { $1 }.merging(["password": .s(password)]) { $1 }
    }

    /// Both names. What they're called stays empty where that's what they sign in with.
    static func names(_ who: Profile) -> [String: J] {
        let name = who.login.trimmingCharacters(in: .whitespaces), display = who.name.trimmingCharacters(in: .whitespaces)
        return ["name": .s(name), "display": .s(display == name ? "" : display)]
    }

    // ---------------------------------------------------------------- beside what the NAS has

    /// There's something to save.
    func isChanged(from was: AccountDraft) -> Bool { !(sees(as: was) && can(as: was) && lastDay == was.lastDay) }

    /// The account is another one on the NAS by now. What was changed here stays, and the rest goes by that.
    mutating func follow(_ now: AccountDraft, since was: AccountDraft) {
        let isTheirRole = can(as: was), areTheirFolders = sees(as: was)
        if isTheirRole { (level, rights) = (now.level, now.rights) }
        // Who was made an Admin has all the folders for that alone. With another role chosen here they aren't to keep them
        if areTheirFolders, now.level != .admin || level == .admin { (everything, folders) = (now.everything, now.folders) }
        // They were to be one only here. If they aren't after all, what comes back is how the NAS has their folders now
        if level == .admin, now.level != .admin, everythingBefore == was.everything, foldersBefore == was.folders {
            (everythingBefore, foldersBefore) = (now.everything, now.folders)
        }
        if lastDay == was.lastDay { lastDay = now.lastDay }
    }

    private func sees(as other: AccountDraft) -> Bool {
        everything == other.everything && (everything == true || Set(folders.map(\.onDisk)) == Set(other.folders.map(\.onDisk)))
    }
    private func can(as other: AccountDraft) -> Bool { level == other.level && rights == other.rights }
}

/// The last day somebody can sign in: a day of the calendar, with no time and no zone to it. The NAS writes it as "2027-01-31", and an iPhone
/// shows it in the calendar it goes by.
enum LastDay {
    static func text(_ parts: DateComponents, in calendar: Calendar = .current) -> String? {
        // At noon, which every day has
        var noon = parts
        (noon.hour, noon.minute, noon.second) = (12, 0, 0)
        return calendar.date(from: noon).map { Dates.dayText($0, in: calendar.timeZone) }
    }

    static func parts(_ day: String?, in calendar: Calendar = .current) -> DateComponents? {
        day.flatMap { Dates.day($0, in: calendar.timeZone) }.map { calendar.dateComponents([.era, .year, .month, .day], from: $0) }
    }
}

// MARK: - What somebody's page does

/// What's filled in on somebody's page, or for somebody new, beside how the NAS has it, and what the NAS is told. What's done by itself and at
/// once (`tell`) neither sends along what isn't saved yet nor loses it.
@MainActor @Observable
final class AccountForm {
    /// What the NAS says of somebody.
    struct Now {
        /// Nil when they aren't there any more.
        var account: Account?
        var signIns: [Security.Row] = []
        /// What's always done with sensitive photos for them: "blur", "hide", or "" where they choose. Nil when that couldn't be had.
        var sensitive: String?
    }

    /// What this app can do with an account: all there is, nothing because it's an Admin's, or nothing because the app doesn't know enough.
    enum Kind { case open, shut, unknown }

    /// Nil for somebody new.
    let id: Int?
    private let people: OtherPeople
    /// As it was read last. The page goes by their name also once the account is gone.
    private(set) var account: Account?
    private(set) var now: Loaded<Now> = .waiting { didSet { if let account = now.value?.account { follow(account) } } }
    var draft: AccountDraft { didSet { if draft != oldValue { trouble = nil } } }
    /// What would be filled in for how the NAS has it.
    private var filled: AccountDraft
    /// What's missing, or what the NAS had against it. It stands above Save until something is changed.
    private(set) var trouble: String?
    /// How often there was any.
    private(set) var troubles = 0
    /// Something is on its way to the NAS. Nothing else goes there before it's answered.
    private(set) var isBusy = false
    var said: Said?
    var problem: String?
    private var round = Round()
    /// What's to be done with sensitive photos, while that's on its way to the NAS.
    private var sending: String?

    init(of account: Account?, among people: OtherPeople) {
        (id, self.account, self.people) = (account?.id, account, people)
        (draft, filled) = (AccountDraft(account), AccountDraft(account))
    }

    var who: String { account?.shownName ?? draft.display.trimmingCharacters(in: .whitespaces) }
    var isChanged: Bool { id == nil ? draft != filled : draft.isChanged(from: filled) }
    /// Saved as it is, they'd become an Admin.
    var makesAdmin: Bool { draft.level == .admin && filled.level != .admin }

    /// A later NAS may have a role or a switch this app doesn't know. Saved from here, that would be undone.
    nonisolated static func kind(of account: Account, to me: Me?) -> Kind {
        guard AccountsView.mayChange(account, as: me) else { return .shut }
        guard account.level.flatMap(Level.init) != nil, let rights = account.rights, rights.allSatisfy({ Right(rawValue: $0) != nil }) else { return .unknown }
        return .open
    }

    private func follow(_ account: Account) {
        let now = AccountDraft(account)
        draft.follow(now, since: filled)
        (self.account, filled) = (account, now)
        // All of it is there after all, and only the answer had got lost
        if !isChanged { trouble = nil }
    }

    func load(_ session: Session) async {
        guard let id else { return }
        @Bindable var this = self
        await session.loadWhileAllowed($this.now, round: $this.round) { c in
            let all = try await c.accounts()
            people.all = .here(all)
            guard let account = all.first(where: { $0.id == id }) else { return Now() }
            // The NAS says no more of an Admin to another one, and what the app can't change it needn't know more about
            guard Self.kind(of: account, to: session.config?.me) == .open else { return Now(account: account) }
            async let signIns = c.accountSessions(id)
            async let options = try? c.options(of: id)
            let sensitive = await options.map { $0.locked?["photos.sensitive"]?.text ?? "" } ?? now.value?.sensitive
            return Now(account: account, signIns: SecurityView.latest(try await signIns), sensitive: sensitive)
        }
    }

    // ---------------------------------------------------------------- the form

    /// Whether all is there that has to be. If not, it says what's missing.
    func check() -> Bool {
        trouble = nil
        draft.trouble(isNew: id == nil).map(fail)
        return trouble == nil
    }

    private func fail(_ why: String) { (trouble, troubles) = (why, troubles + 1) }

    /// Which folders they see, what they can do there, and until when.
    func save(_ session: Session) async {
        guard let id, !isBusy, check() else { return }
        isBusy = true
        defer { isBusy = false }
        var sent: AccountDraft?, isAnother = false
        let why = await session.attempt { c in
            // First how it is at this moment: what somebody else has changed since isn't put back to what this page still shows
            guard let account = try await c.accounts().first(where: { $0.id == id }), Self.kind(of: account, to: session.config?.me) == .open else { return }
            let shown = draft
            follow(account)
            // What would be saved now was never on the screen. It's shown first, and saved with another tap
            isAnother = draft.isChanged(from: shown)
            guard !isAnother, check() else { return }
            let now = draft
            try await c.editAccount(id, now.body(isNew: false))
            sent = now
        }
        if let sent { (filled, said) = (sent, Said("Saved")) }
        await load(session)
        // Said after the reading, which takes the words away where nothing is left to save
        if isAnother { fail(isChanged ? "This account was changed meanwhile, so nothing was saved. Look it over, then save again." : "This account was changed meanwhile. Look it over.") }
        guard let why else { return }
        // Unless only the answer was lost
        if isChanged { fail(why) } else { said = Said("Saved") }
    }

    /// Makes the account, and says whether it's there.
    func make(_ session: Session) async -> Bool {
        guard id == nil, !isBusy, check() else { return false }
        isBusy = true
        defer { isBusy = false }
        // One without switches takes the account and drops the role and the last day. The NAS may have been put back since this page was opened
        if let why = await session.attempt({ try await session.refreshMe(from: $0) }) {
            fail(why)
            return false
        }
        guard session.config?.me.hasSwitches == true else {
            fail("This NAS has an older Nasby now, so no account was made.")
            return false
        }
        let body = draft.body(isNew: true)
        var made: Account?
        let why = await session.attempt(inDoubt: "It may have been made all the same: look in the list before you try again.") { made = try await $0.addAccount(body) }
        why.map(fail)
        guard let made else { return false }
        draft.password = ""
        // Put back in the moment between: the account is there all the same. It stays on the page to be read
        guard made.level != nil else {
            fail("Account made, but without the role, switches and last day chosen here: this NAS has an older Nasby now. Look in the list.")
            return false
        }
        people.said = Said("Account made. \(made.shownName) signs in as \(made.name).")
        return true
    }

    // ---------------------------------------------------------------- by itself, and at once

    /// Has the NAS do something about the account, and reads it all again. Also after a no: part of it can be done.
    private func tell(_ session: Session, _ words: String, inDoubt doubt: String = "", _ work: (NasbyClient, Int) async throws -> Void) async -> (done: Bool, why: String?) {
        guard let id, !isBusy else { return (false, nil) }
        isBusy = true
        defer { isBusy = false }
        var done = false
        let why = await session.attempt(inDoubt: doubt) {
            try await work($0, id)
            done = true
        }
        if done { said = Said(words) }
        await load(session)
        return (done, why)
    }

    func change(names: Profile, _ session: Session) async -> (done: Bool, why: String?) {
        await tell(session, "Saved") { try await $0.editAccount($1, AccountDraft.names(names)) }
    }

    /// For somebody new it goes to the NAS with the rest, so what's wrong with it has to be said before that.
    func set(password: String, _ session: Session) async -> (done: Bool, why: String?) {
        if id == nil {
            if let why = NewPassword.weak(password) { return (false, why) }
            draft.password = password
            return (true, nil)
        }
        return await tell(session, "Password set", inDoubt: "It may be set all the same.") { try await $0.editAccount($1, ["password": .s(password)]) }
    }

    /// What's always done with sensitive photos: "blur", "hide", or "" for whatever they choose. Nil when that couldn't be had.
    var sensitive: String? { sending ?? now.value?.sensitive }

    func fix(sensitive: String, _ session: Session) async {
        guard !isBusy else { return }
        sending = sensitive
        problem = await tell(session, "Saved") { _ = try await $0.fix(options: ["photos.sensitive": sensitive.isEmpty ? .nothing : .text(sensitive)], for: $1) }.why
        sending = nil
    }

    func turn(on: Bool, _ session: Session) async {
        problem = await tell(session, on ? "Turned on" : "Turned off") { try await $0.editAccount($1, ["disabled": .b(!on)]) }.why
    }

    func endTwoStep(_ session: Session) async {
        problem = await tell(session, "Two-step sign-in is off for them") { try await $0.editAccount($1, ["twofa": false]) }.why
    }

    func signOut(_ session: Session) async {
        problem = await tell(session, "Signed out") { try await $0.signOutAccount($1) }.why
    }

    /// Says whether the account is gone. With that the page is done.
    func delete(_ session: Session) async -> Bool {
        guard let id, !isBusy else { return false }
        isBusy = true
        defer { isBusy = false }
        var done = false
        problem = await session.attempt {
            try await $0.deleteAccount(id)
            done = true
        }
        guard done else {
            await load(session)
            return false
        }
        people.all = .here((people.all.value ?? []).filter { $0.id != id })
        people.said = Said("Account deleted")
        return true
    }

    /// Where everybody's private folders are, none of which is for somebody else to open. Nil when the NAS couldn't say, and why.
    func privateFolders(_ session: Session) async -> (homes: String?, why: String?) {
        if let homes = session.config?.me.homes { return (homes, nil) }
        var homes: String?
        let why = await session.attempt { homes = try await $0.nasSettings().values["homes_folder"]?.text ?? "" }
        return (homes.map { $0.isEmpty ? "Users" : $0 }, why)
    }
}

/// What's asked before it's done, what comes of it, and the words for yes.
enum AccountQuestion {
    case makeAdmin, turnOff, signOut, endTwoStep, delete

    func words(about who: String) -> (question: String, detail: String, yes: String) {
        switch self {
        case .makeAdmin: ("Make \(who) an Admin?", "They'll see everything, private folders included, and run Nasby with you.", "Make them an Admin")
        case .turnOff: ("Turn off \(who)'s account?", "They're signed out, and links they made stop working until you turn it on again. Nothing is deleted.", "Turn off for now")
        case .signOut: ("Sign \(who) out everywhere?", "They can sign in again.", "Sign out everywhere")
        case .endTwoStep: ("Turn off their two-step sign-in?", "Do this when they lost their phone and their recovery codes. They then sign in with just the password.", "Turn it off")
        case .delete: ("Delete \(who)'s account?", "They're signed out everywhere, and the links they made stop working. Their files stay on the NAS.", "Delete account")
        }
    }
}

// MARK: - Somebody's page

/// Which folders somebody sees, what they can do there and until when, which are saved together, and under it what's done at once. Without
/// anybody it's the page for somebody new.
struct AccountPage: View {
    @State private var form: AccountForm
    @Environment(Session.self) private var session
    @Environment(Router.self) private var router: Router?

    init(_ form: AccountForm) { _form = State(initialValue: form) }

    private var isNew: Bool { form.id == nil }
    /// There's something here to fill in, and to save.
    private var isOpen: Bool { isNew || form.now.value?.account.map { AccountForm.kind(of: $0, to: session.config?.me) == .open } == true }

    var body: some View {
        Group {
            if isNew { page { fields } } else {
                LoadedView(state: form.now, retry: load, showsWayOut: false) { now in
                    page {
                        if let account = now.account { about(account, now.signIns) } else {
                            Section { EmptyNote(icon: "person", title: "That account isn't there any more.") }
                        }
                    }
                    .pulledDown { await load() }
                }
            }
        }
        .navigationTitle(isNew ? "Add someone" : form.who)
        .navigationBarTitleDisplayMode(.inline)
        .keepsChanges(isOpen && form.isChanged, isBusy: form.isBusy)
        .toolbar {
            if isOpen, !isNew {
                ToolbarItem(placement: .confirmationAction) {
                    if form.isBusy { ProgressView() } else { SaveButton(form: form) { BarWord("Save") }.disabled(!form.isChanged).accessibilityIdentifier("saveAbove") }
                }
            }
        }
        .said($form.said)
        .problem($form.problem)
        .task { await load() }
    }

    private func load() async { await form.load(session) }

    private func page(@ViewBuilder _ rows: () -> some View) -> some View {
        let rows = rows()
        return ScrollViewReader { place in
            CardForm { rows }
                .scrollDismissesKeyboard(.interactively)
                // iOS brings the keyboard back with a page that had it, and leaves no room for it then: what's under it couldn't be scrolled into sight
                .onChange(of: router?.path.count) { Keyboard.away() }
                // What's wrong is said above Save, and that can be far from the one that was tapped
                .onChange(of: form.troubles) { withAnimation { place.scrollTo(SaveSection.id, anchor: .center) } }
        }
    }

    @ViewBuilder private func about(_ account: Account, _ signIns: [Security.Row]) -> some View {
        let kind = AccountForm.kind(of: account, to: session.config?.me)
        Section { AccountHead(account: account, form: kind == .open ? form : nil) }
        switch kind {
        case .shut: Section { Text("\(account.shownName) is an Admin. Only the owner can change an Admin's account.").foregroundStyle(Theme.ink) }
        case .unknown: UnknownAccount(account: account)
        case .open:
            fields
            TheirSignIns(rows: signIns)
            AtOnce(form: form, account: account, hasSignIns: !signIns.isEmpty)
        }
    }

    /// What's saved together.
    @ViewBuilder private var fields: some View {
        if isNew { NewAccount(form: form) }
        if form.draft.asksFolders { WhichFolders(form: form) }
        WhatTheyCanDo(form: form)
        Limits(form: form)
        SaveSection(form: form)
    }
}

/// A name and what it's about, on a row to choose or to switch.
private struct Named: View {
    var title: String
    var text = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(title).foregroundStyle(Theme.ink)
            if !text.isEmpty { Text(text).font(.footnote).foregroundStyle(Theme.muted).underline(false) }      // see `RowShapes`
        }
        .multilineTextAlignment(.leading)
        .fixedSize(horizontal: false, vertical: true)
    }
}

/// One of a few, ticked when it's the one that's chosen.
private struct Choice: View {
    var title: String
    var text = ""
    var isOn: Bool
    /// There's more to choose on a page behind it.
    var leads = false
    var choose: () -> Void

    var body: some View {
        Button(action: choose) {
            HStack(spacing: 8) {
                Named(title: title, text: text)
                Spacer(minLength: 8)
                Image(systemName: "checkmark").font(.body.weight(.semibold)).foregroundStyle(Theme.shared.accent)
                    .dynamicTypeSize(...DynamicTypeSize.accessibility1)         // the words need the room more
                    .opacity(isOn ? 1 : 0)
                    .accessibilityHidden(true)
                if leads { Chevron() }
            }
            .contentShape(Rectangle())
        }
        .accessibilityAddTraits(isOn ? .isSelected : [])
    }
}

/// Words, and what stands at the end of their row. In large text that's under them, where it doesn't take their room.
private struct Beside<Words: View, End: View>: View {
    @ViewBuilder var words: Words
    @ViewBuilder var end: End
    @Environment(\.dynamicTypeSize) private var type

    var body: some View {
        let way = type.isAccessibilitySize ? AnyLayout(VStackLayout(alignment: .leading, spacing: 10)) : AnyLayout(HStackLayout(spacing: 12))
        way {
            words.frame(maxWidth: .infinity, alignment: .leading)
            end
        }
    }
}

/// Who somebody is, and when they were here last.
private struct AccountHead: View {
    var account: Account
    /// Nil where there's nothing to change.
    var form: AccountForm?
    @Environment(Router.self) private var router: Router?
    @Environment(\.dynamicTypeSize) private var type

    var body: some View {
        Beside {
            let way = type.isAccessibilitySize ? AnyLayout(VStackLayout(alignment: .leading, spacing: 12)) : AnyLayout(HStackLayout(spacing: 12))
            way {
                AccountAvatar(name: account.shownName, size: 52, quiet: account.isOut)
                VStack(alignment: .leading, spacing: 4) {
                    Flow(spacing: 8, lineSpacing: 4) {
                        Text(account.shownName).font(.title3.weight(.semibold)).foregroundStyle(Theme.ink)
                        StateChip(account: account)
                    }
                    Text(AccountWords.signsIn(account)).font(.subheadline).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
                }
            }
            .accessibilityElement(children: .combine)
        } end: {
            if let form {
                TextButton("Edit") { router?.push(Pushed { AccountNamesView(of: account, form: form) }) }
                    .accessibilityLabel("Edit \(account.shownName)'s names")
                    .accessibilityIdentifier("editNames")
            }
        }
        .padding(.vertical, 6)
    }
}

/// All folders or only some. Which ones are on a page of their own.
private struct WhichFolders: View {
    var form: AccountForm
    @Environment(Router.self) private var router: Router?

    var body: some View {
        let draft = form.draft
        Section("Which folders") {
            Choice(title: "Everything", text: "All folders, but nobody's private or locked ones.", isOn: draft.everything == true) { form.draft.everything = true }
                .accessibilityIdentifier("everything")
            Choice(title: "Only some folders", text: draft.everything != false || draft.folders.isEmpty ? SomeFoldersView.about : draft.folders.joined(separator: ", "),
                   isOn: draft.everything == false, leads: true) {
                form.draft.everything = false
                router?.push(Pushed { SomeFoldersView(form: form) })
            }
            .accessibilityIdentifier("onlySome")
        }
    }
}

/// The folders that somebody sees, and beside those the private one that everybody has.
struct SomeFoldersView: View {
    nonisolated fileprivate static let about = "Nothing outside them shows up, in search either."

    var form: AccountForm
    @Environment(Session.self) private var session
    /// Where the private folders are, which aren't on offer.
    @State private var homes = ""
    @State private var isLooking = false
    @State private var isPicking = false
    @State private var problem: String?

    var body: some View {
        CardList {
            Section {
                ForEach(form.draft.folders, id: \.onDisk) { folder in
                    Beside { SettingsLabel(title: folder, icon: "folder") } end: {
                        TextButton("Remove") { form.draft.folders.removeAll { $0.onDisk == folder.onDisk } }.accessibilityLabel("Remove \(folder)")
                    }
                }
                Beside {
                    SettingsLabel(title: form.id == nil ? "Their private folder" : "\(form.who)'s private folder", icon: "house", detail: "Always theirs to add to, change and delete")
                } end: { ToneChip(text: "Always") }
                    .accessibilityElement(children: .combine)
                Button(action: pick) {
                    HStack(spacing: 8) {
                        SettingsLabel(title: form.draft.folders.isEmpty ? "Choose a folder" : "Choose another folder", icon: "plus")
                        Spacer(minLength: 8)
                        if isLooking { ProgressView() }
                    }
                }
                .accessibilityIdentifier("chooseFolder")
            } footer: {
                Text(Self.about)
            }
        }
        .navigationTitle("Only some folders")
        .navigationBarTitleDisplayMode(.inline)
        .savedOnPageBefore(form.isChanged)
        .bareSheet(isPresented: $isPicking) { FolderPicker(title: "Which folder may they open?", hidden: [homes]) { form.draft.add($0) } }
        .problem($problem)
    }

    private func pick() {
        guard !isLooking else { return }
        isLooking = true
        Task {
            defer { isLooking = false }
            let found = await form.privateFolders(session)
            problem = found.why
            if let there = found.homes { (homes, isPicking) = (there, true) }
        }
    }
}

/// Their role, and the switches it set, each of which can be set another way. An Admin has none, and can do everything.
private struct WhatTheyCanDo: View {
    @Bindable var form: AccountForm

    var body: some View {
        let level = form.draft.level
        Section {
            PageLink { RoleView(form: form) } label: { Valued(title: "Role", value: level.map { AccountWords.level($0.rawValue) } ?? "Choose") }
                .accessibilityIdentifier("role")
            if level == .admin {
                Text(AccountWords.admin(hasTwoStep: form.account?.twofa == true)).font(.subheadline).foregroundStyle(Theme.ink).fixedSize(horizontal: false, vertical: true)
            } else if level != nil {
                ForEach(Right.allCases, id: \.self) { right in
                    Toggle(isOn: Binding(get: { form.draft.rights.contains(right) }, set: { isOn in
                        if isOn { form.draft.rights.insert(right) } else { form.draft.rights.remove(right) }
                    })) { Named(title: AccountWords.name(right), text: AccountWords.about(right)) }
                        .accessibilityIdentifier("right-\(right.rawValue)")
                }
            }
        } header: {
            Text("What \(form.id == nil ? "they" : form.who) can do")
        } footer: {
            if let level, level != .admin { Text(AccountWords.under(level, form.draft.rights)) }
        }
    }
}

/// A name, and quietly beside it what that is now.
private struct Valued: View {
    var title: String
    var value: String

    var body: some View {
        LabeledContent { Text(value).foregroundStyle(Theme.muted) } label: { Text(title).foregroundStyle(Theme.ink) }
    }
}

private struct Limits: View {
    var form: AccountForm
    @Environment(Session.self) private var session
    @Environment(\.dynamicTypeSize) private var type

    /// What can be always done with sensitive photos.
    private static let choices = [("", "They choose"), ("blur", "Always blurred"), ("hide", "Always hidden")]

    var body: some View {
        Section("Limits") {
            // It's sent at once, and needs somebody who's there. An Admin's can't be fixed
            if form.id != nil, form.draft.level != .admin {
                sensitive.disabled(form.isBusy).accessibilityIdentifier("sensitive")
            }
            PageLink { LastDayView(form: form) } label: { Valued(title: "Last day", value: form.draft.lastDay.map { AccountWords.lastDay($0).atStart } ?? "No end") }
                .accessibilityIdentifier("lastDay")
        }
    }

    @ViewBuilder private var sensitive: some View {
        let now = form.sensitive, name = "Sensitive photos"
        let choice = Binding(get: { now }, set: { new in if let new { Task { await form.fix(sensitive: new, session) } } })
        let choices = Group {
            if now == nil { Text("").tag(String?.none) }
            ForEach(Self.choices, id: \.0) { Text($0.1).tag(String?.some($0.0)) }
        }
        if type.isAccessibilitySize {
            // What's chosen can take two lines then, and iOS makes its own row too low for them
            VStack(alignment: .leading, spacing: 8) {
                Text(name).foregroundStyle(Theme.ink).accessibilityHidden(true)
                ChoiceMenu(name: name, now: Self.choices.first { $0.0 == now }?.1 ?? "") { Picker(name, selection: choice) { choices } }
            }
        } else {
            Picker(selection: choice) { choices } label: { Text(name).foregroundStyle(Theme.ink) }
        }
    }
}

/// "Save" under what's saved together, with what's wrong with it above.
private struct SaveSection: View {
    static let id = "save"
    var form: AccountForm

    var body: some View {
        let isNew = form.id == nil
        Section {
            SaveButton(form: form) {
                HStack(spacing: 8) {
                    if form.isBusy { ProgressView().tint(Theme.shared.accentInk) }
                    Text(isNew ? "Make account" : "Save").multilineTextAlignment(.center)
                }
                .frame(maxWidth: .infinity)
                .contentShape(Rectangle())
            }
            .filledRow(enabled: !form.isBusy && (isNew || form.isChanged))
            .id(Self.id)
            .accessibilityIdentifier("saveAccount")
        } header: {
            if let trouble = form.trouble {
                DoorNote(icon: "exclamationmark.triangle.fill", text: trouble).textCase(nil).accessibilityRemoveTraits(.isHeader).accessibilityIdentifier("trouble")
            }
        } footer: {
            if !isNew { Text("When what they can do or see changes, they sign in again.") }
        }
    }
}

/// The button that saves, wherever it stands. Before somebody becomes an Admin by it, it asks.
private struct SaveButton<Words: View>: View {
    var form: AccountForm
    @ViewBuilder var words: Words
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    @State private var isAsking = false

    var body: some View {
        let ask = AccountQuestion.makeAdmin.words(about: form.who)
        Button {
            guard form.check() else { return }
            if form.makesAdmin { isAsking = true } else { save() }
        } label: { words }
            .confirmationDialog(ask.question, isPresented: $isAsking, titleVisibility: .visible) { Button(ask.yes, action: save) } message: { Text(ask.detail) }
    }

    private func save() {
        Task {
            if form.id != nil { await form.save(session) } else if await form.make(session) { dismiss() }
        }
    }
}

/// Where they're signed in. All of those end together.
private struct TheirSignIns: View {
    var rows: [Security.Row]

    var body: some View {
        Section("Where they're signed in") {
            if rows.isEmpty { Text("Not signed in anywhere.").foregroundStyle(Theme.muted) }
            ForEach(rows) { GlanceRow(icon: SecurityView.icon($0.agent), title: SignInsView.name(of: $0.agent), detail: SecurityView.detail($0)) }
        }
    }
}

/// What's done by itself, without Save.
private struct AtOnce: View {
    var form: AccountForm
    var account: Account
    var hasSignIns: Bool
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        Section {
            PageLink { AccountPasswordView(form: form) } label: { SettingsLabel(title: "Set a new password", icon: "key") }
                .accessibilityIdentifier("setPassword")
            row("Sign out everywhere", "rectangle.portrait.and.arrow.right", .signOut) { await form.signOut(session) }
                .disabled(!hasSignIns)
                // The row's own colors don't fade by themselves
                .opacity(hasSignIns ? 1 : 0.55)
            if account.twofa == true { row("Turn off their two-step sign-in", "lock.open", .endTwoStep) { await form.endTwoStep(session) } }
            PageLink { AccountOptionsView(account: account) } label: { SettingsLabel(title: "Menu & options", icon: "slider.horizontal.3") }
                .accessibilityIdentifier("accountOptions")
            if account.disabled == true {
                Button { Task { await form.turn(on: true, session) } } label: { SettingsLabel(title: "Turn on again", icon: "play.circle") }
            } else {
                row("Turn off for now", "pause.circle", .turnOff) { await form.turn(on: false, session) }
            }
        }
        .disabled(form.isBusy)
        Section {
            let ask = AccountQuestion.delete.words(about: account.shownName)
            AskingButton(question: ask.question, detail: ask.detail, yes: ask.yes, role: .destructive, action: { Task { if await form.delete(session) { dismiss() } } }) {
                Text("Delete account").multilineTextAlignment(.leading)
            }
        }
        .disabled(form.isBusy)
    }

    private func row(_ title: String, _ icon: String, _ what: AccountQuestion, _ work: @escaping () async -> Void) -> some View {
        let ask = what.words(about: account.shownName)
        return AskingButton(question: ask.question, detail: ask.detail, yes: ask.yes, action: { Task { await work() } }) { SettingsLabel(title: title, icon: icon) }
    }
}

/// An account with a role or a switch from a later NAS, to read. Which of them the app doesn't know is shown as the NAS calls it.
private struct UnknownAccount: View {
    var account: Account

    var body: some View {
        if let sees = account.sees { Section("Which folders") { Text(sees).foregroundStyle(Theme.ink) } }
        Section("What \(account.shownName) can do") {
            Valued(title: "Role", value: AccountWords.level(account.level ?? account.role))
            ForEach(account.rights ?? [], id: \.self) { Text(Right(rawValue: $0).map(AccountWords.name) ?? $0.atStart).foregroundStyle(Theme.ink) }
        }
        Section("Limits") { Valued(title: "Last day", value: account.endsOn.map { AccountWords.lastDay($0).atStart } ?? "No end") }
        Section { WebPageRow(title: "Change this account in the web app.", icon: "globe", detail: "", page: "settings/accounts?person=\(account.id)", heading: account.shownName) }
    }
}

// MARK: - The pages behind it

private extension View {
    /// For a page on which something is chosen that the one before it saves. With another page over it that one isn't drawn, so it can't say
    /// itself that it mustn't be left by now: the open tab, tapped once more, led past it, and what was chosen was gone.
    func savedOnPageBefore(_ isChanged: Bool) -> some View { modifier(SavedOnPageBefore(isChanged: isChanged)) }
}

private struct SavedOnPageBefore: ViewModifier {
    var isChanged: Bool
    @Environment(Router.self) private var router: Router?
    /// How many pages lie under this one.
    @State private var depth: Int?

    func body(content: Content) -> some View {
        content
            .onAppear {
                depth = router?.path.count
                tell()
            }
            .onChange(of: isChanged) { tell() }
    }

    private func tell() { if let depth { router?.hold(isChanged, at: depth - 1) } }
}

private enum AccountField { case name, login }

/// What somebody is called, and what they sign in with.
private struct TheirNames: View {
    @Binding var name: String
    @Binding var login: String
    var label: String
    var hint: String?
    var focus: FocusState<AccountField?>.Binding
    /// What the keyboard's own button does at the last of the two.
    var done: () -> Void

    var body: some View {
        DoorField(label: label, focused: focus.wrappedValue == .name, focus: { focus.wrappedValue = .name }) {
            TextField("", text: $name)
                .textInputAutocapitalization(.words)
                .autocorrectionDisabled()
                .focused(focus, equals: .name)
                .submitLabel(.next)
                .onSubmit { focus.wrappedValue = .login }
                .accessibilityIdentifier("theirName")
        }
        DoorField(label: "Name they sign in with", hint: hint, focused: focus.wrappedValue == .login, focus: { focus.wrappedValue = .login }) {
            TextField("", text: $login)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .focused(focus, equals: .login)
                .submitLabel(.done)
                .onSubmit(done)
                .accessibilityIdentifier("theirLogin")
        }
    }
}

/// Who somebody new is. Their password is typed on a page of its own: with a name beside it iOS takes the two for a new account of whoever has this
/// iPhone, offers to make a password up, and keeps it here.
private struct NewAccount: View {
    @Bindable var form: AccountForm
    @FocusState private var focus: AccountField?

    var body: some View {
        SettingsIntro(text: "They sign in on the same page as you, with their own name and password.", isFirst: true)
        Section {
            VStack(alignment: .leading, spacing: 16) {
                TheirNames(name: $form.draft.display, login: $form.draft.name, label: "Their name", focus: $focus) { focus = nil }
            }
            .padding(.vertical, 8)
            PageLink { AccountPasswordView(form: form) } label: { Valued(title: "Password", value: form.draft.password.isEmpty ? "Choose" : "Set") }
                .accessibilityIdentifier("theirPassword")
        }
    }
}

/// "Edit": what somebody is called and what they sign in with, sent by itself.
struct AccountNamesView: View {
    private let account: Account
    var form: AccountForm
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    @State private var who: Profile
    @State private var problem: String?
    @FocusState private var focus: AccountField?

    init(of account: Account, form: AccountForm) {
        (self.account, self.form) = (account, form)
        _who = State(initialValue: Self.names(of: account))
    }

    private static func names(of account: Account) -> Profile { Profile(name: account.shownName, login: account.name) }

    /// Beside what the NAS has: also where it said no, their name can be another one since.
    private var isChanged: Bool { who != Self.names(of: form.account ?? account) }

    var body: some View {
        CardForm {
            Section {
                VStack(alignment: .leading, spacing: 16) {
                    TheirNames(name: $who.name, login: $who.login, label: "Name shown", hint: "Their private folder gets this name too.", focus: $focus, done: save)
                }
                .padding(.vertical, 8)
            }
        }
        .scrollDismissesKeyboard(.interactively)
        .navigationTitle("\(account.shownName)'s names")
        .navigationBarTitleDisplayMode(.inline)
        .keepsChanges(isChanged, isBusy: form.isBusy)
        .toolbar {
            ToolbarItem(placement: .confirmationAction) {
                if form.isBusy { ProgressView() } else { BarButton("Save", action: save).disabled(!isChanged).accessibilityIdentifier("saveNames") }
            }
        }
        .problem($problem)
    }

    private func save() {
        guard isChanged, !form.isBusy else { return }
        focus = nil
        Task {
            let how = await form.change(names: who, session)
            if how.done { dismiss() } else { problem = how.why }
        }
    }
}

/// The password for somebody new, or another one for somebody who can't get in with theirs. It's typed twice here, and never shown again. The
/// fields don't say to iOS what they're for: it would offer to keep the password on this iPhone, for the one who's signed in here.
struct AccountPasswordView: View {
    var form: AccountForm
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    @State private var password = ""
    @State private var again = ""
    @State private var problem: String?

    private var isNew: Bool { form.id == nil }
    private var isReady: Bool { !form.isBusy && !password.isEmpty && password == again }
    private var hint: String {
        guard isNew else { return "At least 12 characters. A few unrelated words work well." }
        return (password.isEmpty ? "At least 12 characters" : NewPassword.weak(password) ?? "Looks good") + ". Give it to them in person; they can change it once they're in."
    }

    var body: some View {
        CardForm {
            Section {
                SecureField("New password", text: $password).foregroundStyle(Theme.ink)
                SecureField("Type it again", text: $again).foregroundStyle(Theme.ink)
            } header: {
                Text(!isNew ? "A new password for \(form.who)" : form.who.isEmpty ? "Their password" : "A password for \(form.who)")
            } footer: {
                VStack(alignment: .leading, spacing: 6) {
                    if !again.isEmpty, password != again { Text("The two don't match").foregroundStyle(Theme.warn) }
                    Text(hint)
                }
            }
            Section {
                Button(action: set) {
                    HStack(spacing: 8) {
                        if form.isBusy { ProgressView().tint(Theme.shared.accentInk) }
                        Text("Set password").multilineTextAlignment(.center)
                    }
                    .frame(maxWidth: .infinity)
                    .contentShape(Rectangle())
                }
                .filledRow(enabled: isReady)
                .accessibilityIdentifier("savePassword")
            } footer: {
                if !isNew { Text("They're signed out everywhere, and sign in with the new one.") }
            }
        }
        .scrollDismissesKeyboard(.interactively)
        .navigationTitle(isNew ? "Password" : "Set a new password")
        .navigationBarTitleDisplayMode(.inline)
        .keepsChanges(!password.isEmpty || !again.isEmpty, isBusy: form.isBusy)
        .problem($problem)
    }

    private func set() {
        guard isReady else { return }
        Task {
            let how = await form.set(password: password, session)
            problem = how.why
            guard how.done else { return }
            (password, again) = ("", "")
            dismiss()
        }
    }
}

/// What somebody can be here, each with what goes with it.
struct RoleView: View {
    var form: AccountForm
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss

    /// Only the owner makes an Admin.
    nonisolated static func roles(for me: Me?) -> [Level] { Level.allCases.filter { $0 != .admin || me?.owner == true } }

    var body: some View {
        CardList {
            Section {
                ForEach(Self.roles(for: session.config?.me), id: \.self) { role in
                    Choice(title: AccountWords.level(role.rawValue), text: AccountWords.does(role), isOn: form.draft.level == role) {
                        // The one they have already leaves their switches as they are
                        if form.draft.level != role { form.draft.choose(role) }
                        dismiss()
                    }
                    .accessibilityIdentifier("role-\(role.rawValue)")
                }
            }
        }
        .navigationTitle("Role")
        .navigationBarTitleDisplayMode(.inline)
        .savedOnPageBefore(form.isChanged)
    }
}

/// The last day somebody can sign in, picked in iOS's own calendar.
struct LastDayView: View {
    @Bindable var form: AccountForm

    var body: some View {
        CardForm {
            Section {
                Choice(title: "No end", isOn: form.draft.lastDay == nil) { form.draft.lastDay = nil }.accessibilityIdentifier("noEnd")
            }
            Section {
                // Nobody is let in for a day that's over. For somebody who's there it can be one
                DayCalendar(day: $form.draft.lastDay, first: form.id == nil ? Calendar.current.startOfDay(for: .now) : .distantPast)
            } footer: {
                Text("For a guest, a tenant or an accountant.")
            }
        }
        .navigationTitle("Last day")
        .navigationBarTitleDisplayMode(.inline)
        .savedOnPageBefore(form.isChanged)
    }
}

#if os(iOS)
/// A calendar with the one day that's picked in it, or none: SwiftUI's own always has one.
private struct DayCalendar: UIViewRepresentable {
    @Binding var day: String?
    /// The first that can be picked.
    var first: Date

    final class Taps: NSObject, UICalendarSelectionSingleDateDelegate {
        var pick: (DateComponents) -> Void = { _ in }

        func dateSelection(_ selection: UICalendarSelectionSingleDate, didSelectDate parts: DateComponents?) { parts.map(pick) }
        /// Tapped again, a day would be let go of. "No end" is for that.
        func dateSelection(_ selection: UICalendarSelectionSingleDate, canSelectDate parts: DateComponents?) -> Bool { parts != nil }
    }

    func makeCoordinator() -> Taps { Taps() }

    func makeUIView(context: Context) -> UICalendarView {
        let view = UICalendarView()
        view.selectionBehavior = UICalendarSelectionSingleDate(delegate: context.coordinator)
        view.availableDateRange = DateInterval(start: first, end: .distantFuture)
        if let shown { view.visibleDateComponents = shown }
        return view
    }

    func updateUIView(_ view: UICalendarView, context: Context) {
        context.coordinator.pick = { day = LastDay.text($0) }
        view.tintColor = UIColor(Theme.shared.accent)
        guard let choice = view.selectionBehavior as? UICalendarSelectionSingleDate, choice.selectedDate.flatMap({ LastDay.text($0) }) != day else { return }
        choice.setSelected(shown, animated: false)
    }

    /// The day that's picked, where the calendar has it: it takes no other.
    private var shown: DateComponents? { day.flatMap { Dates.day($0) }.flatMap { $0 < first ? nil : LastDay.parts(day) } }

    func sizeThatFits(_ size: ProposedViewSize, uiView: UICalendarView, context: Context) -> CGSize? {
        guard let width = size.width, width.isFinite, width > 0 else { return nil }
        return uiView.systemLayoutSizeFitting(CGSize(width: width, height: UIView.layoutFittingCompressedSize.height), withHorizontalFittingPriority: .required,
                                              verticalFittingPriority: .fittingSizeLevel)
    }
}
#endif

// MARK: - On an older NAS

/// The list as it was before accounts had switches, for a NAS that knows of none.
struct OlderAccountsView: View {
    @Environment(Session.self) private var session
    @State private var accounts: Loaded<[Account]> = .waiting
    @State private var problem: String?
    @State private var adding = false
    @State private var removing: Account?

    var body: some View {
        LoadedView(state: accounts, retry: load, showsWayOut: false) { list in
            CardList {
                SettingsIntro(text: "Give family or a friend their own sign-in. Everyone signs in at the same page with their name and password.\(session.isOwners ? " Settings, security, updates, backups and the activity log stay yours." : "")")
                if list.isEmpty {
                    Section { EmptyNote(icon: "person.2", title: "Only you", text: "Add an account for someone else, with the folders they may see.") }
                } else {
                    Section {
                        ForEach(list) { account in
                            if account.level == nil {
                                PageLink { AccountEditor(account: account) { await load() } } label: { row(account) }
                                // Not the destructive role: the list would take the row away before the answer
                                .rowActions { Button("Delete") { removing = account }.tint(Theme.critical) }
                                .confirmationDialog("Delete \(account.name)? Their files stay on the NAS.", isPresented: $removing.isAbout(account), titleVisibility: .visible) {
                                    Button("Delete the account", role: .destructive) {
                                        Task {
                                            problem = await session.attempt { try await $0.deleteAccount(account.id) }
                                            await load()
                                        }
                                    }
                                } message: {
                                    Text(AccountsView.leaving(on: session.config))
                                }
                            } else {
                                // The NAS has switches by now, and this app is about to know. Their account isn't one for the older form
                                PageLink { AccountPage(AccountForm(of: account, among: OtherPeople())) } label: { row(account) }
                            }
                        }
                    }
                }
                Section {
                    Button { adding = true } label: { SettingsLabel(title: "Add an account", icon: "person.badge.plus") }
                }
            }
            .pulledDown { await load() }
        }
        .navigationTitle("Accounts")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar { Button("Add", systemImage: "plus") { adding = true } }
        .bareSheet(isPresented: $adding, onDismiss: { Task { await load() } }) {
            NavigationStack { AccountEditor(account: nil) { await load() } }.sheetAcross()
        }
        .problem($problem)
        .task { await load() }
    }

    private func row(_ account: Account) -> some View {
        let off = account.disabled == true
        return GlanceRow(icon: "person", person: account.name, title: account.name, detail: AccountsView.detail(account), trouble: AccountsView.shared(account), quiet: off) {
            if off { ToneChip(text: "off") }
        }
    }

    private func load() async {
        await session.load($accounts) { c in
            let all = try await c.accounts()
            // Once the app knows of the switches that the NAS has by now, the other list stands here
            if all.contains(where: { $0.level != nil }) { try await session.refreshMe(from: c) }
            return all
        }
    }
}

/// A new account, or changes to one: the web app's form, in its order and words.
struct AccountEditor: View {
    var account: Account?
    var changed: () async -> Void
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    @State private var name = ""
    @State private var password = ""
    @State private var editor = false
    @State private var off = false
    @State private var folders: [String] = []
    @State private var choosing = false
    @State private var removing = false
    @State private var problem: String?
    @State private var working = false
    /// What the account has was put into the fields. That's done once: whoever comes back from its options finds what they typed.
    @State private var isFilled = false

    /// Something was changed about an account that's there already.
    private var isEdited: Bool {
        guard let account, isFilled else { return false }
        return name != account.name || editor != (account.role == "editor") || off != (account.disabled == true)
            || folders != account.folders ?? [] || !password.isEmpty
    }

    var body: some View {
        CardForm {
            Section("Name they sign in with") {
                TextField("Name", text: $name).textInputAutocapitalization(.words).autocorrectionDisabled()
                    .foregroundStyle(Theme.ink)
            }
            Section("What they can do") {
                can(false, "Look at everything, change nothing")
                can(true, "Look and file (Review, moves, renames, playlists)")
            }
            Section {
                ForEach(folders, id: \.self) { folder in
                    Label {
                        Text(folder).foregroundStyle(Theme.ink)
                    } icon: {
                        Image(systemName: "folder.fill").foregroundStyle(Theme.shared.accent)
                    }
                }
                .onDelete { folders.remove(atOffsets: $0) }
                Button { choosing = true } label: { SettingsLabel(title: "Add a folder", icon: "plus") }
            } header: {
                Text("Folders")
            } footer: {
                Text(folders.isEmpty
                     ? "Leave empty for every folder. With folders, they can only search, browse and open files inside them, besides their own home folder."
                     : "They can only search, browse and open files inside these, besides their own home folder. \(ThisDevice.Swipe) one to take it away.")
            }
            Section {
                SecureField("Password", text: $password, prompt: .standIn(account == nil ? "Password" : "New password (leave empty to keep it)"))
                    .textContentType(.newPassword)
                    .foregroundStyle(Theme.ink)
                    .accessibilityLabel(account == nil ? "Password" : "New password, leave empty to keep it")
            } header: {
                Text("Password")
            } footer: {
                Text("At least 12 characters. Give it to them in person or in a password manager; they can change it after signing in.")
            }
            if let account {
                Section {
                    PageLink { AccountOptionsView(account: account) } label: { SettingsLabel(title: "Menu & options", icon: "slider.horizontal.3") }
                        .accessibilityIdentifier("accountOptions")
                } footer: {
                    Text("How \(account.name) has the menu and each page, and what you lock for them.")
                }
                Section {
                    Toggle(isOn: $off) { Text("Turned off (can't sign in)").foregroundStyle(Theme.ink) }
                }
                Section {
                    Button("Delete account", role: .destructive) { removing = true }
                        .confirmationDialog("Delete \(account.name)? Their files stay on the NAS.", isPresented: $removing, titleVisibility: .visible) {
                            Button("Delete the account", role: .destructive) { remove(account) }
                        } message: {
                            Text(AccountsView.leaving(on: session.config))
                        }
                }
            }
        }
        .scrollDismissesKeyboard(.interactively)
        .navigationTitle(account?.name ?? "New account")
        .navigationBarTitleDisplayMode(.inline)
        .keepsChanges(isEdited, isBusy: working)
        .toolbar {
            if account == nil { ToolbarItem(placement: .cancellationAction) { BarButton("Cancel") { dismiss() } } }
            ToolbarItem(placement: .confirmationAction) {
                BarButton(account == nil ? "Add" : "Save") { save() }
                    .disabled(working || name.trimmingCharacters(in: .whitespaces).isEmpty || (account == nil && password.isEmpty))
            }
        }
        .bareSheet(isPresented: $choosing) {
            FolderPicker(title: "A folder they can open") { if !folders.contains($0) { folders.append($0) } }
        }
        .problem($problem)
        .onAppear {
            guard let account, !isFilled else { return }
            isFilled = true
            name = account.name
            editor = account.role == "editor"
            off = account.disabled == true
            folders = account.folders ?? []
        }
    }

    /// One of the two things an account can do, ticked when it's the one chosen. The web app's
    /// words for each run to a line or two, so they are rows and not a picker.
    private func can(_ files: Bool, _ words: String) -> some View {
        Button { editor = files } label: {
            HStack(spacing: 8) {
                Text(words).foregroundStyle(Theme.ink).multilineTextAlignment(.leading)
                Spacer(minLength: 8)
                Image(systemName: "checkmark").font(.body.weight(.semibold)).foregroundStyle(Theme.shared.accent)
                    .opacity(editor == files ? 1 : 0)
                    .accessibilityHidden(true)
            }
            .contentShape(Rectangle())
        }
        .accessibilityAddTraits(editor == files ? .isSelected : [])
    }

    private func save() {
        working = true
        Task {
            defer { working = false }
            var done = false
            problem = await session.attempt { c in
                let role = editor ? "editor" : "viewer"
                if let account {
                    var changes: [String: J] = ["name": .s(name), "role": .s(role), "folders": .strings(folders), "disabled": .b(off)]
                    if !password.isEmpty { changes["password"] = .s(password) }
                    try await c.editAccount(account.id, changes)
                } else {
                    try await c.addAccount(name: name, password: password, role: role, folders: folders)
                }
                done = true
            }
            if done {
                await changed()
                dismiss()
            }
        }
    }

    private func remove(_ account: Account) {
        working = true
        Task {
            defer { working = false }
            var done = false
            problem = await session.attempt {
                try await $0.deleteAccount(account.id)
                done = true
            }
            if done {
                await changed()
                dismiss()
            }
        }
    }
}
