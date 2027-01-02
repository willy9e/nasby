import SwiftUI
import CoreImage.CIFilterBuiltins

// The pages around the NAS's settings, for whoever runs Nasby, each drawn as the web app's page of the same name:
// Activity; Sharing, with what it holds (share links, upload links, phones); and Add-ons.

/// The page the web app knows as "security", which alerts lead to. That's Activity: the owner has everybody's sign-ins on it
/// and the way to the log, and an Admin the log itself, for which nothing of the owner's is asked.
struct SecurityPage: View {
    @Environment(Session.self) private var session

    var body: some View {
        if session.config?.me.owner == true {
            OwnerActivityView()
        } else {
            ActivityView(isLog: true)
        }
    }
}

// MARK: - Activity

/// The owner's Activity: the browsers and phones that are signed in, everybody's, each with a way to sign it out, and the way to everything
/// that happened. What's the owner's own of signing in (the password, two-step sign-in, passkeys) is on "Your account".
struct OwnerActivityView: View {
    /// How many are listed until the rest are asked for.
    var few = 5
    @Environment(Session.self) private var session
    @Environment(\.dynamicTypeSize) private var type
    @State private var security: Loaded<Security> = .waiting
    /// One browser can be signed out while the page is still being read after another.
    @State private var round = Round()
    @State private var problem: String?
    @State private var said: Said?
    @State private var showsAll = false
    /// What's being signed out: one of them by its ID, or "others".
    @State private var ending: String?

    var body: some View {
        let words = SettingGroup.activity.note
        LoadedView(state: security, retry: load, showsWayOut: false) { s in
            let all = Security.latest(s.sessions), shown = showsAll ? all : Array(all.prefix(few))
            // Not a list, which would begin at its top again when the iPhone is opened, folded or turned
            Upkeep.Scroll {
                SectionHeading("Signed-in browsers")
                Upkeep.Rows(items: shown, inset: 66, least: 310, isShort: true) { row in
                    SignInRow(row: row, whose: s.whose(row), ending: ending) { end(row.id) { await Security.end(row, on: session) } }
                        .cardRow(tight: Space.shared.isTight)
                }
                // What stands above them would count twice otherwise when iOS tells which are in sight, and the page would go on a row too high
                .geometryGroup()
                if all.count > few { Upkeep.More(total: all.count, open: $showsAll).padding(.horizontal, 4) }
                // Beside each other where there's room. In large text half a page is too narrow for what they say
                let columns = type.isAccessibilitySize ? Int.max : 1
                FoldedCards(fits: true) {
                    if all.count > 1 { others(s).spansColumns(columns) }
                    PageLink { ActivityView(isLog: true) } label: {
                        GlanceRow(icon: Page.activity.icon, title: "What happened", detail: Security.logWords).cardRow(chevron: true, tight: Space.shared.isTight)
                    }
                    .buttonStyle(.plain)
                    .card(padding: 0)
                    .accessibilityIdentifier("whatHappened")
                    .spansColumns(columns)
                }
                PageWords(words)
            }
            .keepsPlace { shown.map(\.id) }
            .pulledDown { await load() }
        }
        .navigationTitle(SettingGroup.activity.title)
        .navigationBarTitleDisplayMode(.inline)
        .problem($problem)
        .said($said)
        .task { await load() }
    }

    private func others(_ s: Security) -> some View {
        AskingButton(question: "Sign out every other browser and phone?", detail: Security.endingOthersMeans(s), yes: "Sign out everywhere else", role: .destructive) {
            end("others") { await Security.endOthers(on: session) }
        } label: {
            SignInRow.Others(isAtIt: ending == "others")
        }
        .card(padding: 0)
        .disabled(ending != nil)
        .accessibilityIdentifier("endOthers")
    }

    private func end(_ which: String, _ work: @escaping @MainActor () async -> (said: Said?, problem: String?)) {
        guard ending == nil else { return }
        ending = which
        Task {
            defer { ending = nil }
            (said, problem) = await work()
            await load()
        }
    }

    private func load() async {
        await session.load($security, round: $round) { try await $0.security() }
    }
}

extension Security {
    /// Whose a sign-in is, as the web app's list has it: once somebody else's is among them it's said of each, and one's own is "You".
    func whose(_ row: Row) -> String? {
        guard hasOthers else { return nil }
        return row.who.flatMap { $0.isEmpty ? nil : $0 } ?? "You"
    }
}

// MARK: - Sign-ins and two-step sign-in

extension Security {
    static let logWords = "Everything that happened: sign-ins, downloads, moves, deletions and changed settings. Kept for a year."

    /// This iPhone first, then whichever was used last.
    static func latest(_ rows: [Security.Row]) -> [Security.Row] {
        rows.sorted { a, b in
            if a.current != b.current { return a.current }
            return (a.lastSeen ?? .distantPast) > (b.lastSeen ?? .distantPast)
        }
    }

    /// What signing out everywhere else means, in the web app's words. It signs out the family's phones as well, which nobody would guess.
    static func endingOthersMeans(_ s: Security) -> String {
        (s.hasOthers ? "That signs out the other accounts too. " : "") + "They'll need the password again."
    }

    /// What two-step sign-in is doing or would do, in the web app's words.
    static func twoStep(isOn: Bool) -> String {
        isOn ? "Signing in needs your password and a code from your authenticator app."
            : "Add a second step to signing in: a 6-digit code from an authenticator app on your phone (Google Authenticator, 1Password, Authy, Microsoft Authenticator…). Someone who learns your password still can't get in."
    }

    /// Whether it's this app.
    static func isThisApp(_ agent: String) -> Bool { agent.hasPrefix("Nasby-iOS") }

    /// The app says what it runs on behind its name, on an iPad only.
    private static func isOnAnIPad(_ agent: String) -> Bool { agent.hasSuffix(" (iPad)") }

    /// The Mac app says so too.
    private static func isOnAMac(_ agent: String) -> Bool { agent.hasSuffix(" (Mac)") }

    /// "Nasby-iOS/0.1.0" or a browser's long name, in a word or two.
    static func device(_ agent: String?) -> String {
        guard let agent, !agent.isEmpty else { return "A device" }
        if isThisApp(agent) { return isOnAMac(agent) ? "Nasby on a Mac" : isOnAnIPad(agent) ? "Nasby on an iPad" : "Nasby on an iPhone" }
        for (mark, name) in [("iPhone", "A browser on an iPhone"), ("iPad", "A browser on an iPad"), ("Android", "A browser on Android"),
                             ("Macintosh", "A browser on a Mac"), ("Windows", "A browser on Windows"), ("Linux", "A browser on Linux")] where agent.contains(mark) {
            return name
        }
        return String(agent.prefix(40))
    }

    /// A picture for the kind of device that is signed in.
    static func icon(_ agent: String?) -> String {
        guard let agent, !agent.isEmpty else { return "globe" }
        if isThisApp(agent) { return isOnAMac(agent) ? "desktopcomputer" : isOnAnIPad(agent) ? "ipad" : "iphone" }
        if agent.contains("iPhone") || agent.contains("Android") { return "iphone" }
        if agent.contains("iPad") { return "ipad" }
        if agent.contains("Mac") || agent.contains("Windows") || agent.contains("Linux") { return "laptopcomputer" }
        return "globe"
    }

    /// "192.168.1.20 · signed in Dec 3 · last used 2 hours ago", with the account's name first when it isn't the owner's.
    static func detail(_ row: Security.Row) -> String { detail(row, whose: row.who) }
    /// The same with whose it is as the list says it, or without.
    static func detail(_ row: Security.Row, whose: String?) -> String {
        [whose, row.ip, row.created.map { "signed in " + AccountWords.day($0) },
         row.lastSeen.map { "last used " + $0.formatted(.relative(presentation: .named)) }]
            .compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · ")
    }

    /// Signs out every browser and phone but this one, and says how that went, or what's wrong.
    @MainActor static func endOthers(on session: Session) async -> (said: Said?, problem: String?) {
        var out: SignedOut?
        let why = await session.attempt { out = try await $0.endOtherSessions() }
        if let why { return (nil, why) }
        guard let out else { return (nil, nil) }
        if let why = stillIn(out) { return (nil, out.ended > 0 ? Problem.titled("Some are still signed in", why) : why) }
        return (Said(signedOut(out.ended)), nil)
    }

    /// "Signed out 3 other browsers and phones"
    static func signedOut(_ n: Int) -> String {
        n == 0 ? "No other browser or phone was signed in" : "Signed out \(Upkeep.count(n, "other browser or phone", "other browsers and phones"))"
    }

    /// What to say when some couldn't be signed out: how many could, and why the rest couldn't.
    static func stillIn(_ out: SignedOut) -> String? {
        guard out.left > 0, let why = out.why else { return nil }
        guard out.ended > 0 else { return why }
        return "Signed out \(out.ended.formatted()) of \((out.ended + out.left).formatted()) other browsers and phones. The rest couldn't be: \(why)"
    }

    /// What the page says once it's known how a sign-out went.
    static func after(_ how: (said: Said?, problem: String?), said: Said?) -> (said: Said?, problem: String?) { (how.said ?? said, how.problem) }

    @MainActor static func end(_ row: Security.Row, on session: Session) async -> (said: Said?, problem: String?) {
        var done = false
        let why = await session.attempt {
            try await $0.endSession(row.id)
            done = true
        }
        return (done ? Said("Signed out") : nil, why)
    }
}

/// Add the NAS to an authenticator app, then type the code it shows. That turns it on, and the
/// recovery codes take the place of the steps: a sheet of their own, which would have to wait for
/// this one to close, might not come, and they are shown only once.
struct TwoStepSetupView: View {
    var setup: TwoStepSetup
    /// It's on: the page under this has that to show.
    var turnedOn: () -> Void
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    @Environment(\.openURL) private var openURL
    @State private var code = ""
    @State private var codes: [String]?
    @State private var problem: String?
    @State private var working = false

    var body: some View {
        if let codes { RecoveryCodesView(codes: codes).aloud("Two-step sign-in is on. Save your recovery codes.") } else { steps }
    }

    private var steps: some View {
        NavigationStack {
            CardForm {
                Section {
                    if let url = URL(string: setup.uri) {
                        Button { openURL(url) } label: {
                            SettingsLabel(title: "Add to an authenticator app on this \(ThisDevice.name)", icon: "plus.app")
                        }
                    }
                    if let image = Self.qr(setup.uri) {
                        VStack(spacing: 8) {
                            // A code is read dark on light, whatever the app's look, with a clear edge around it.
                            Image(uiImage: image).interpolation(.none).resizable().scaledToFit().frame(maxWidth: 200)
                                .padding(10)
                                .background(Color.white, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                                .accessibilityLabel("QR code to scan with another phone")
                            Text("Or scan this with your authenticator app on another phone.")
                                .font(.footnote).foregroundStyle(Theme.muted).multilineTextAlignment(.center)
                        }
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 6)
                    }
                    VStack(alignment: .leading, spacing: 6) {
                        Text("Can't scan? Add an account by hand with this key:").font(.footnote).foregroundStyle(Theme.muted)
                        Text(Self.grouped(setup.secret))
                            .font(.callout.monospaced())
                            .foregroundStyle(Theme.ink)
                            .textSelection(.enabled)
                            .padding(10)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .background(Theme.field, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                    }
                    .padding(.vertical, 2)
                } header: { Text("1. Add Nasby to your authenticator") }
                Section {
                    TextField("Code", text: $code, prompt: .standIn("123456")).keyboardType(.numberPad).textContentType(.oneTimeCode)
                        .font(.title3.monospacedDigit())
                        .foregroundStyle(Theme.ink)
                        .accessibilityLabel("The 6-digit code")
                    Button { confirm() } label: {
                        HStack(spacing: 8) {
                            if working { ProgressView().tint(Theme.shared.accentInk) }
                            Text("Turn on")
                        }
                        .frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.primary)
                    .disabled(working || code.count < 6)
                    .padding(.vertical, 2)
                } header: { Text("2. Then type the 6-digit code it shows") }
            }
            .scrollDismissesKeyboard(.interactively)
            .navigationTitle("Two-step sign-in")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { BarButton("Cancel") { dismiss() }.disabled(working) } }
            .problem($problem)
        }
        .sheetAcross()
        .coveredWhenPutAway(true)
        // Closed now, it would be on all the same, with codes that nobody has seen
        .interactiveDismissDisabled(working)
    }

    static func qr(_ text: String) -> UIImage? {
        let filter = CIFilter.qrCodeGenerator()
        filter.message = Data(text.utf8)
        guard let out = filter.outputImage?.transformed(by: .init(scaleX: 8, y: 8)),
              let cg = CIContext().createCGImage(out, from: out.extent) else { return nil }
        return UIImage(cgImage: cg)
    }

    /// The key in fours, as the web app shows it: easier to read across to another screen.
    nonisolated static func grouped(_ secret: String) -> String {
        var groups: [String] = []
        var rest = Substring(secret)
        while !rest.isEmpty {
            groups.append(String(rest.prefix(4)))
            rest = rest.dropFirst(4)
        }
        return groups.joined(separator: " ")
    }

    private func confirm() {
        working = true
        Task {
            defer { working = false }
            var made: [String]?, unheard = false
            var why = await session.attempt {
                do {
                    made = try await $0.twoStepConfirm(code: code).recoveryCodes
                    session.hasTwoStep(true, by: $0)
                } catch where NasbyClient.mayHaveDone(error) {
                    unheard = true
                    throw error
                }
            }
            var isOn = made != nil
            // The NAS may have turned it on, now or the time before, and its answer been lost on the way:
            // asked once more, it says no more than that the set-up has expired. So it's asked if it's on.
            if why != nil, await session.isBack(), let client = session.client, let isOnNow = try? await client.twoStepIsOn() {
                unheard = false
                if isOnNow {
                    isOn = true
                    session.hasTwoStep(true, by: client)
                    why = "Two-step sign-in is on, but its recovery codes were lost on the way here. Close this, then \(ThisDevice.tap) New recovery codes to make others."
                }
            }
            if unheard { why? += " It may be on all the same. \(ThisDevice.Tap) Turn on again once it answers." }
            codes = made
            problem = why
            if isOn { turnedOn() }
        }
    }
}

/// What can be done about two-step sign-in. Each takes the password once more.
enum TwoStepAsk: String, Identifiable {
    case on, off, codes

    var id: String { rawValue }
    var title: String {
        switch self {
        case .on: "Turn on two-step sign-in"
        case .off: "Turn off two-step sign-in"
        case .codes: "New recovery codes"
        }
    }
    /// What the web app says the change does, before it asks for the password.
    var message: String {
        switch self {
        case .on: "Type your Nasby password to go on."
        case .off: "Signing in will need only your password. Type your Nasby password to go on."
        case .codes: "The old ones stop working. Type your Nasby password to go on."
        }
    }
    var button: String {
        switch self {
        case .on: "Continue"
        case .off: "Turn off"
        case .codes: "Make new codes"
        }
    }
    /// What may have come of it although the NAS wasn't heard again.
    var doubt: String {
        switch self {
        case .on: ""                    // so far it has only made a key to begin with
        case .off: "It may be off all the same. Look here again once it answers."
        case .codes: "It may have made new codes all the same, and then the old ones don't work any more. Make new ones once it answers."
        }
    }
}

/// Asks for the password for it, does it, and shows what comes of it. New recovery codes take the place of the old ones, which stop
/// working the moment the NAS has made others. So the sheet that will show them is up before it's asked, and stays until it has
/// answered: a page that was left meanwhile would have nowhere to show them.
struct TwoStepSheet: View {
    var ask: TwoStepAsk
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    @State private var password = ""
    @State private var setup: TwoStepSetup?
    @State private var codes: [String]?
    @State private var problem: String?
    @State private var working = false
    @FocusState private var typing: Bool

    var body: some View {
        if let codes {
            RecoveryCodesView(codes: codes).aloud("Save your new recovery codes.")
        } else if let setup {
            TwoStepSetupView(setup: setup) {}
        } else {
            question
        }
    }

    private var question: some View {
        NavigationStack {
            CardForm {
                Section {
                    SecureField("Your NAS password", text: $password)
                        .textContentType(.password)
                        .foregroundStyle(Theme.ink)
                        .focused($typing)
                        .submitLabel(.go)
                        .onSubmit(go)
                } footer: {
                    Text(ask.message)
                }
                Section {
                    Button(action: go) {
                        HStack(spacing: 8) {
                            if working { ProgressView().tint(Theme.shared.accentInk) }
                            Text(ask.button)
                        }
                        .frame(maxWidth: .infinity)
                        .contentShape(Rectangle())
                    }
                    .filledRow(enabled: !working && !password.isEmpty)
                }
            }
            .scrollDismissesKeyboard(.interactively)
            .navigationTitle(ask.title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { BarButton("Cancel") { dismiss() }.disabled(working) } }
            .onAppear { typing = true }
            .problem($problem)
        }
        .sheetAcross()
        .interactiveDismissDisabled(working)
    }

    private func go() {
        let typed = password
        guard !typed.isEmpty, !working else { return }
        working = true
        Task {
            defer { working = false }
            var isDone = false
            problem = await session.attempt(inDoubt: ask.doubt) { c in
                switch ask {
                case .on: setup = try await c.twoStepStart(password: typed)
                case .off:
                    try await c.twoStepOff(password: typed)
                    session.hasTwoStep(false, by: c)
                case .codes: codes = try await c.twoStepNewCodes(password: typed).recoveryCodes
                }
                isDone = true
            }
            // A password that wasn't right stays as it was typed
            if isDone { password = "" }
            if isDone, ask == .off { dismiss() }
        }
    }
}

/// Shown once: the codes that get you in without the authenticator.
struct RecoveryCodesView: View {
    var codes: [String]
    @Environment(\.dismiss) private var dismiss
    @Environment(\.dynamicTypeSize) private var type

    var body: some View {
        NavigationStack {
            CardList {
                Section {
                    // One under the other in large text: copied from the screen, a code cut short is no code
                    LazyVGrid(columns: [type.isAccessibilitySize ? GridItem(.flexible()) : GridItem(.adaptive(minimum: 132), spacing: 8)], spacing: 8) {
                        ForEach(codes, id: \.self) { code in
                            Text(code)
                                .font(.callout.monospaced())
                                .foregroundStyle(Theme.ink)
                                .lineLimit(1).minimumScaleFactor(0.5)
                                .textSelection(.enabled)
                                .frame(maxWidth: .infinity)
                                .padding(.vertical, 9).padding(.horizontal, 6)
                                .background(Theme.field, in: RoundedRectangle(cornerRadius: 8, style: .continuous))
                        }
                    }
                    .padding(.vertical, 4)
                } header: {
                    Text("Save your recovery codes")
                } footer: {
                    Text("If you lose your phone, each of these lets you sign in once. Keep them somewhere safe, like your password manager. They won't be shown again.")
                }
                Section {
                    ShareLink(item: codes.joined(separator: "\n")) { SettingsLabel(title: "Save or print them", icon: "square.and.arrow.up") }
                }
            }
            .navigationTitle("Recovery codes")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .confirmationAction) { BarButton("I've saved them") { dismiss() } } }
        }
        .sheetAcross()
        .coveredWhenPutAway(true)
        // A swipe down on the way to the end of the list would be the last anybody sees of them
        .interactiveDismissDisabled()
    }
}

// MARK: - People & sharing

/// The web app's page Sharing: the links that share something with anyone, and the phones that send files in. Each row says how many there are.
struct PeopleSharingView: View {
    @Environment(Session.self) private var session
    @State private var counts = Counts()

    /// How many of each there are. One the NAS didn't answer for is left out of its row.
    struct Counts {
        var shares: Int?
        var uploads: Int?
        var phones: Int?
    }

    var body: some View {
        CardList {
            Section {
                PageLink { LinksView() } label: {
                    row("Share links", "link", "Links that open one file or folder without signing in.", counts.shares)
                }
                PageLink { UploadLinksView() } label: {
                    row("Upload links", "tray.and.arrow.up", "Links someone without an account can use to put files into one folder.", counts.uploads)
                }
                PageLink { PhonesView() } label: {
                    row("Send from your phone", "iphone", "The phones that send photos and files in from their share menu.", counts.phones)
                }
            }
            FilesExtra.ShareAddressSection()
        }
        .navigationTitle(SettingGroup.sharing.title)
        .navigationBarTitleDisplayMode(.inline)
        // Again each time the page shows: coming back from one of its pages may have changed a number.
        .task { await count() }
    }

    private func row(_ title: String, _ icon: String, _ detail: String, _ count: Int?) -> some View {
        HStack(spacing: 8) {
            SettingsLabel(title: title, icon: icon, detail: detail)
            Spacer(minLength: 8)
            if let count, count > 0 { Chip(text: count.formatted()) }
        }
    }

    private func count() async {
        guard let client = session.client else { return }
        async let shares = try? client.shares()
        async let uploads = try? client.uploadLinks()
        async let phones = try? client.phones()
        let (s, u, p) = await (shares, uploads, phones)
        // Leaving the page stops the requests; what the rows said then is left as it was.
        guard !Task.isCancelled else { return }
        counts = Counts(shares: s?.filter(\.live).count ?? counts.shares,
                        uploads: u?.filter(\.live).count ?? counts.uploads, phones: p?.devices.count ?? counts.phones)
    }
}

/// When a link stops working, as a chip: quiet while there's time, amber on its last day.
private struct EndsChip: View {
    var expires: Date?

    var body: some View {
        if let expires {
            ToneChip(text: "until " + AccountWords.day(expires), tone: Words.daysUntil(expires) <= 1 ? .soon : .quiet)
        } else {
            ToneChip(text: "no end date")
        }
    }
}

/// The button on a link's row that sends the link on.
private struct SendLink: View {
    var url: String?

    var body: some View {
        if let url, let link = URL(string: url) {
            ShareLink(item: link) {
                Image(systemName: "square.and.arrow.up").foregroundStyle(Theme.shared.accent).frame(width: 36, height: 36)
            }
            .accessibilityLabel("Send the link")
        }
    }
}

/// The web app's Share links: links to one file or folder that open without signing in. The ones
/// that work come first; the ended ones are folded away under them.
struct LinksView: View {
    @Environment(Session.self) private var session
    @State private var links: Loaded<[SharedLink]> = .waiting
    @State private var problem: String?
    @State private var showsEnded = false
    @State private var ending: SharedLink?
    /// The link whose details are shown.
    @State private var opened: Int?
    /// The NAS's settings, for whoever may change them.
    @State private var settings: [String: J]?

    var body: some View {
        LoadedView(state: links, retry: load, showsWayOut: false) { shares in
            let live = shares.filter(\.live), ended = shares.filter { !$0.live }
            let summary = LinkWords.summary(shares)
            // With numbers the page is one column: a link's four lists stand beside each other in it
            CardList(most: Self.counted(shares) ? 1 : 2) {
                SettingsIntro(text: "Links that open one file or folder without signing in. Anyone with the link can see what it points to until it ends.")
                if live.isEmpty {
                    Section {
                        EmptyNote(icon: "link", title: "No links yet", text: "Open a file and \(ThisDevice.tap) •••, then Share a link.")
                    } header: {
                        if let summary { LinkSummary(text: summary) }
                    }
                } else {
                    Section {
                        ForEach(live) { link in
                            row(link)
                                .rowActions { Button("Turn off") { ending = link }.tint(Theme.critical) }
                                // The web app asks first too: whoever has the link loses it at once.
                                .confirmationDialog("Turn off this link?", isPresented: $ending.isAbout(link), titleVisibility: .visible) {
                                    Button("Turn off", role: .destructive) { change { try await $0.endShare(link.id) } }
                                } message: {
                                    Text("The link to \(Self.file(link)) stops working right away.")
                                }
                            if opened == link.id, link.visitors != nil { LinkDetails(link: link) }
                        }
                    } header: {
                        if let summary { LinkSummary(text: summary) }
                    } footer: {
                        Text("To share a file, open it and \(ThisDevice.tap) •••, then Share a link. \(ThisDevice.Swipe) a link to turn it off: it stops working right away.")
                    }
                }
                if !ended.isEmpty {
                    Section {
                        DisclosureGroup(isExpanded: $showsEnded) {
                            ForEach(ended.prefix(50)) { link in
                                row(link)
                                if opened == link.id, link.visitors != nil { LinkDetails(link: link) }
                            }
                        } label: {
                            Text("\(ended.count) ended").foregroundStyle(Theme.muted)
                        }
                    }
                }
                if Self.counted(shares), let settings, settings["share_place"] != nil {
                    LinkSettings(values: settings, save: save)
                }
            }
            .pulledDown { await load() }
        }
        .navigationTitle("Share links")
        .navigationBarTitleDisplayMode(.inline)
        .problem($problem)
        .task { await load() }
    }

    /// A link's row. Where the NAS counts who used it, pressing it shows that under it.
    @ViewBuilder private func row(_ link: SharedLink) -> some View {
        if link.visitors == nil {
            if link.live {
                GlanceRow(icon: Self.icon(link), title: Self.name(link), detail: Self.detail(link), trouble: link.stopped) {
                    EndsChip(expires: link.expiresAt)
                } accessory: {
                    SendLink(url: link.url)
                }
            } else {
                GlanceRow(icon: Self.icon(link), title: Self.name(link), detail: Self.detail(link), quiet: true)
            }
        } else {
            HStack(spacing: 12) {
                Button {
                    opened = opened == link.id ? nil : link.id
                } label: {
                    Group {
                        if link.live {
                            GlanceRow(icon: Self.icon(link), title: Self.name(link), detail: Self.detail(link), trouble: link.stopped) {
                                EndsChip(expires: link.expiresAt)
                            }
                        } else {
                            GlanceRow(icon: Self.icon(link), title: Self.name(link), detail: Self.detail(link), quiet: true)
                        }
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityValue(opened == link.id ? "Details shown" : "Details hidden")
                if link.live { SendLink(url: link.url).buttonStyle(.borderless) }
            }
        }
    }

    nonisolated private static func icon(_ link: SharedLink) -> String { link.isDir == true ? "folder.fill" : "link" }

    /// Whether the NAS gives links their numbers.
    nonisolated static func counted(_ links: [SharedLink]) -> Bool { links.contains { $0.visitors != nil } }

    /// The file's or folder's own name, without the folders it's in.
    nonisolated static func file(_ link: SharedLink) -> String {
        let last = link.path.split(separator: "/").last.map(String.init) ?? ""
        return last.isEmpty ? (link.path.isEmpty ? "the main folder" : link.path) : last
    }

    /// What a link shares, as its row's name: the file or folder, and the note beside it if it has one.
    nonisolated static func name(_ link: SharedLink) -> String {
        let file = link.path.isEmpty ? "The main folder" : Self.file(link)
        guard let note = link.note, !note.isEmpty else { return file }
        return "\(file) · \(note)"
    }

    /// "opened 3 times · view only · by Ann · Documents/Lease.pdf", with how it ended in front once it has.
    /// With the NAS's numbers, "3 opens · 1 download · 2 visitors" stands where "opened 3 times" does.
    nonisolated static func detail(_ link: SharedLink) -> String {
        var parts: [String] = []
        if !link.live {
            parts.append(link.revokedAt.map { "turned off " + AccountWords.day($0) } ?? link.expiresAt.map { "ended " + AccountWords.day($0) } ?? "ended")
        }
        let views = link.views ?? 0
        // A link from before downloads and visitors were counted has no number of downloads: it says what it always said, until one is
        if let visitors = link.visitors, let downloads = link.downloads {
            parts.append(Upkeep.count(views, "open", "opens"))
            if downloads > 0 {
                parts.append(Upkeep.count(downloads, "download", "downloads"))
            } else if link.download != false {
                parts.append("never downloaded")
            }
            parts.append(Upkeep.count(visitors, "visitor", "visitors"))
        } else {
            parts.append("opened " + Upkeep.count(views, "time", "times"))
        }
        if link.download == false { parts.append("view only") }
        if let by = link.createdBy, !by.isEmpty { parts.append("by \(by)") }
        if !link.path.isEmpty { parts.append(link.path) }
        return parts.joined(separator: " · ")
    }

    private func change(_ work: @escaping (NasbyClient) async throws -> Void) {
        Task {
            problem = await session.attempt(work)
            await load()
        }
    }

    private func load() async {
        await session.load($links) { try await $0.shares() }
        // The two settings are for whoever runs Nasby, and come with the numbers. Without an answer they're left out
        guard let shares = links.value, Self.counted(shares), session.config?.me.runsIt == true, let client = session.client,
              let now = try? await client.nasSettings() else { return }
        settings = now.values
    }

    /// Saves one setting at once. The page shows what the NAS says it has now.
    private func save(_ key: String, _ value: J) async {
        problem = await session.attempt { settings = try await $0.save(settings: [key: value]).values }
    }
}

/// The web app's Upload links: links someone without an account can put files into one folder through.
struct UploadLinksView: View {
    @Environment(Session.self) private var session
    @State private var links: Loaded<[UploadLink]> = .waiting
    @State private var problem: String?
    @State private var choosing = false
    @State private var showsEnded = false

    var body: some View {
        LoadedView(state: links, retry: load, showsWayOut: false) { uploads in
            let live = uploads.filter(\.live), ended = uploads.filter { !$0.live }
            CardList {
                SettingsIntro(text: "A link someone without an account can use to put files into one folder: a tenant's move-in photos, a contractor's invoices, papers for a lender. They can add files and nothing else, and can't see what's already there.")
                Section {
                    ForEach(live) { link in
                        GlanceRow(icon: "tray.and.arrow.up", title: link.title ?? link.folder, detail: Self.detail(link), trouble: link.stopped) {
                            EndsChip(expires: link.expiresAt)
                        } accessory: {
                            SendLink(url: link.url)
                        }
                        // Not the destructive role: the list would take the row away before the answer
                        .rowActions { Button("Turn off") { change { try await $0.endUploadLink(link.id) } }.tint(Theme.critical) }
                    }
                    Button { choosing = true } label: { SettingsLabel(title: "New upload link", icon: "plus") }
                } footer: {
                    Text(live.isEmpty
                         ? "Choose the folder the files land in. The link works for two weeks."
                         : "A new link works for two weeks. \(ThisDevice.Swipe) a link to turn it off: it stops working right away.")
                }
                if !ended.isEmpty {
                    Section {
                        DisclosureGroup(isExpanded: $showsEnded) {
                            ForEach(ended.prefix(50)) { link in
                                GlanceRow(icon: "tray.and.arrow.up", title: link.title ?? link.folder, detail: Self.detail(link), quiet: true)
                            }
                        } label: {
                            Text("\(ended.count) ended").foregroundStyle(Theme.muted)
                        }
                    }
                }
            }
            .pulledDown { await load() }
        }
        .navigationTitle("Upload links")
        .navigationBarTitleDisplayMode(.inline)
        .bareSheet(isPresented: $choosing) {
            FolderPicker(title: "Where the files land") { folder in
                change { _ = try await $0.makeUploadLink(folder: folder, title: "Send files", days: 14) }
            }
        }
        .problem($problem)
        .task { await load() }
    }

    /// "into Inbox/Tenants · 3 files, 4.2 MB, last Dec 3 at 2:10 PM", and when it ended once it has.
    nonisolated static func detail(_ link: UploadLink) -> String {
        var parts = ["into \(link.folder)"]
        if let files = link.files, files > 0 {
            parts.append([Upkeep.count(files, "file", "files"), Words.size(link.bytes),
                          link.lastUsed.map { "last " + $0.asMoment }]
                .compactMap { $0 }.joined(separator: ", "))
        } else {
            parts.append("nothing sent yet")
        }
        if !link.live { parts.append(Self.ending(link)) }
        return parts.joined(separator: " · ")
    }

    /// How one that's over came to its end. One turned off before the NAS noted when has no day for that: the day it would have
    /// ended by itself is then still to come, and isn't when it ended.
    nonisolated static func ending(_ link: UploadLink, now: Date = .now) -> String {
        if let off = link.revokedAt { return "turned off " + AccountWords.day(off) }
        guard let ends = link.expiresAt else { return "ended" }
        return ends > now ? "turned off" : "ended " + AccountWords.day(ends)
    }

    private func change(_ work: @escaping (NasbyClient) async throws -> Void) {
        Task {
            problem = await session.attempt(work)
            await load()
        }
    }

    private func load() async {
        await session.load($links) { try await $0.uploadLinks() }
    }
}

/// The web app's "Send from your phone": the keys this account's phones send files in with, from
/// their share menu. This iPhone made its own when it signed in; it goes when the app signs out.
struct PhonesView: View {
    @Environment(Session.self) private var session
    @State private var phones: Loaded<PhoneKeys> = .waiting
    @State private var problem: String?
    @State private var removing: PhoneKeys.Row?

    var body: some View {
        // This iPhone's own key, when the one it holds is for this NAS.
        let mine = SharedStore().sending.flatMap { $0.address == session.client?.base ? $0.keyID : nil }
        LoadedView(state: phones, retry: load, showsWayOut: false) { keys in
            CardList {
                SettingsIntro(text: "Send a photo, video or file to Nasby from the iPhone's share menu, without opening it. Each phone gets its own key, which can only add files to one folder.")
                if keys.devices.isEmpty {
                    Section { EmptyNote(icon: "iphone", title: "No phones yet", text: "A phone shows here once it has a key to send with. This app makes its own when it signs in.") }
                } else {
                    Section {
                        ForEach(keys.devices) { phone in
                            GlanceRow(icon: "iphone", title: phone.name, detail: Self.detail(phone)) {
                                if phone.id == mine { Chip(text: "this \(ThisDevice.name)") }
                            }
                            .rowActions {
                                // This iPhone's own key is the app's to look after: signing out here turns it off.
                                if phone.id != mine {
                                    Button("Turn off") { removing = phone }.tint(Theme.critical)
                                }
                            }
                            .confirmationDialog("Turn off sending from \(phone.name)?", isPresented: $removing.isAbout(phone), titleVisibility: .visible) {
                                Button("Turn off", role: .destructive) {
                                    Task {
                                        problem = await session.attempt { try await $0.removeDeviceKey(phone.id) }
                                        await load()
                                    }
                                }
                            } message: {
                                Text("Its shortcut stops working.")
                            }
                        }
                    } footer: {
                        Text("\(ThisDevice.Swipe) another phone to turn off sending from it. Signing out of the app turns off this \(ThisDevice.name)'s.")
                    }
                }
                Section {
                    WebPageRow(title: "Add a phone", icon: "plus", detail: "Makes a key and a shortcut for a phone without this app.", page: "settings/phones")
                }
            }
            .pulledDown { await load() }
        }
        .navigationTitle("Send from your phone")
        .navigationBarTitleDisplayMode(.inline)
        .problem($problem)
        .task { await load() }
    }

    /// "into Inbox/Phone · 12 sent, last Dec 3 at 2:10 PM"
    nonisolated static func detail(_ phone: PhoneKeys.Row) -> String {
        var parts: [String] = []
        if let folder = phone.folder, !folder.isEmpty { parts.append("into \(folder)") }
        if let files = phone.files, files > 0 {
            parts.append(["\(files.formatted()) sent", phone.lastUsed.map { "last " + $0.asMoment }]
                .compactMap { $0 }.joined(separator: ", "))
        } else {
            parts.append("nothing sent yet")
        }
        return parts.joined(separator: " · ")
    }

    private func load() async {
        await session.load($phones) { try await $0.phones() }
    }
}

// MARK: - Add-ons

/// The web app's Add-ons page: pages for particular jobs, each on a card that says whether it's added.
struct AddonsView: View {
    @Environment(Session.self) private var session
    @State private var addons: Loaded<Addons> = .waiting
    /// Two changes can end one right after the other.
    @State private var round = Round()
    @State private var problem: String?
    /// The add-ons being added or removed: the NAS takes a while over each, and another can be asked
    /// for meanwhile.
    @State private var busy: Set<String> = []
    @State private var removing: Addon?

    var body: some View {
        LoadedView(state: addons, retry: load, showsWayOut: false) { list in
            CardList {
                SettingsIntro(text: "Nasby keeps to what everyone needs: files, photos, music, search and backups. Add-ons add pages for particular jobs. They come from the same place as Nasby's updates and update with it. Removing one keeps its data unless you say otherwise.")
                if let e = list.error, !e.isEmpty { Section { SettingsWarning(text: e) } }
                if let pending = list.pending, !pending.isEmpty { Section { SettingsWarning(text: Self.waiting(pending)) } }
                if list.addons.isEmpty {
                    Section { EmptyNote(icon: "puzzlepiece.extension", title: "No add-ons listed", text: "\(ThisDevice.PullDown) to look again.") }
                }
                ForEach(list.addons) { addon in
                    Section {
                        GlanceRow(icon: "puzzlepiece.extension", title: addon.name, detail: addon.summary ?? "", quiet: false) {
                            if addon.installed {
                                if addon.running == false { ToneChip(text: "added, not running", tone: .soon) } else { Chip(text: "added") }
                            }
                        }
                        if let more = addon.description, !more.isEmpty, more != addon.summary {
                            Text(more).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
                        }
                        if let p = addon.problem, !p.isEmpty { SettingsWarning(text: p) }
                        // It does nothing before it's told which AI to ask
                        if addon.id == "ai", addon.installed {
                            NavigationLink(value: Route.setting("aiaddon")) { SettingsLabel(title: "Set up the AI", icon: "sparkles") }
                        }
                        if busy.contains(addon.id) {
                            HStack(spacing: 10) { ProgressView(); Text("Working…").foregroundStyle(Theme.muted) }
                        } else if addon.installed {
                            Button("Remove", role: .destructive) { removing = addon }
                                .confirmationDialog("Remove \(addon.name)?", isPresented: $removing.isAbout(addon), titleVisibility: .visible) {
                                    Button("Remove, and keep what you entered") { change(addon.id) { try await $0.removeAddon(addon.id, deleteData: false) } }
                                    Button("Remove and delete what you entered", role: .destructive) { change(addon.id) { try await $0.removeAddon(addon.id, deleteData: true) } }
                                } message: {
                                    Text("Its pages go away. What you entered stays, in case you add it back, unless you delete it here, which can't be undone. Your files on the NAS aren't touched either way.")
                                }
                        } else {
                            Button { change(addon.id) { try await $0.addAddon(addon.id) } } label: { SettingsLabel(title: "Add", icon: "plus") }
                        }
                    }
                }
            }
            .pulledDown { await load() }
        }
        .navigationTitle("Add-ons")
        .navigationBarTitleDisplayMode(.inline)
        .problem($problem)
        .task { await load() }
    }

    /// The web app's note about add-ons this NAS has data for but couldn't download.
    nonisolated static func waiting(_ names: [String]) -> String {
        let one = names.count == 1
        return "This NAS has data for \(names.joined(separator: ", ")), but Nasby couldn't download \(one ? "that add-on" : "those add-ons") yet. Add \(one ? "it" : "them") here to see that data again."
    }

    private func change(_ id: String, _ work: @escaping (NasbyClient) async throws -> Void) {
        busy.insert(id)
        Task {
            problem = await session.attempt(work)
            await load()
            busy.remove(id)
            await session.refreshConfig()       // the menu has its pages, or has them no more
        }
    }

    private func load() async {
        await session.load($addons, round: $round) { try await $0.addons() }
    }
}
