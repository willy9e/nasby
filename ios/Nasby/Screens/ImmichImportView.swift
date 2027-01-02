import SwiftUI

/// The Import page: from Immich, or from Google or iCloud. A NAS that's too old to import from Immich gets no
/// choice, and the page as it was.
struct ImportPage: View {
    @Environment(Session.self) private var session
    /// Nil inside: this NAS can't import from Immich.
    @State private var immich: Loaded<ImmichImport?> = .waiting
    /// Why the last time it was asked brought nothing, while an earlier answer stays on the page.
    @State private var stale: String?
    @State private var round = Round()
    @State private var source = Source.immich
    /// The bar has the choice. Where it doesn't fit there, it's a row on the page.
    @State private var barHasTabs = false

    enum Source: CaseIterable {
        case immich, other

        var title: String { self == .immich ? "Immich" : "Google or iCloud" }
    }

    var body: some View {
        if case .here(.none) = immich {
            ImportView()
        } else if case .waiting = immich {
            PageSquid().background(Theme.bg.ignoresSafeArea())
                .navigationTitle("Import")
                .navigationBarTitleDisplayMode(.inline)
                .task { await load() }
        } else {
            VStack(spacing: 0) {
                if !barHasTabs || !PageBarRoom.holds(PageBarRoom.forAHeading) {
                    WordTabs(tabs: Source.allCases, tab: $source) { $0.title }.padding(.horizontal, Space.edge)
                }
                switch source {
                case .immich:
                    LoadedView(state: immich, retry: load) { now in
                        if let now { ImmichImportView(now: now, stale: stale, load: load) }
                    }
                case .other:
                    ImportView(isOneOfTwo: true)
                }
            }
            .background(Theme.bg.ignoresSafeArea())
            .navigationTitle("Import")
            .navigationBarTitleDisplayMode(.inline)
            .pageBar(search: nil) {
                BarTabs(tabs: Source.allCases, tab: $source, name: "Import", fits: $barHasTabs) { $0.title }.accessibilityIdentifier("importTabs")
            }
        }
    }

    private func load() async {
        var failed: String? = "Your Nasby isn't answering."
        await session.load($immich, round: $round) { c in
            do {
                let answer = try await c.immichImport()
                failed = nil
                return answer
            } catch {
                failed = error.localizedDescription
                throw error
            }
        }
        guard !Task.isCancelled else { return }
        stale = immich.value == nil ? nil : failed
    }
}

/// What's typed and chosen before a count. The key is held here only until it's sent, and nowhere else: not on
/// this device, and not in what's remembered of the page.
struct ImmichForm: Equatable {
    /// Whose the photos become, where somebody chose.
    var picked: String?
    /// The folder, where somebody typed one: it then stays when the account is changed.
    var typedInto: String?
    var address = ""
    var key = ""
    /// "Use another" was tapped, or the key is to be entered again.
    var another = false

    /// There's enough to ask with.
    func isFilled(for connection: ImmichImportView.Connection) -> Bool {
        connection != .typed || !address.trimmingCharacters(in: .whitespaces).isEmpty && !key.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    /// What's sent, and with that the key is gone from here.
    mutating func take(for connection: ImmichImportView.Connection, who: String, into: String) -> [String: J] {
        defer { key = "" }
        return Self.asks(connection, address: address, key: key, who: who, into: into)
    }

    /// What "Copy them to Nasby" sends: nothing, but where some folders were asked about, all of those that are the
    /// person's. An empty list takes back what was said before; left out, the NAS would keep it.
    static func starting(_ counts: ImmichImport.Counts?, mine: Set<String>) -> [String: J] {
        let folders = (counts?.unsure ?? []).map(\.folder).filter(mine.contains)
        return counts?.unsure.isEmpty == false ? ["mine": .strings(folders)] : [:]
    }

    /// What's sent to count or to start. The key only when it was just typed.
    static func asks(_ connection: ImmichImportView.Connection, address: String, key: String, who: String, into: String) -> [String: J] {
        var out: [String: J] = ["who": .s(who), "into": .s(into.trimmingCharacters(in: .whitespaces))]
        switch connection {
        case .kept(let url): out["url"] = .s(url)
        case .settings: out["connected"] = .b(true)        // the NAS takes address and key from its Settings
        case .typed:
            out["url"] = .s(address.trimmingCharacters(in: .whitespaces))
            out["key"] = .s(key.trimmingCharacters(in: .whitespacesAndNewlines))
        }
        return out
    }
}

/// Bringing somebody's library from Immich, as the web app's page does it: connect, see what would come over, copy
/// with pause and go on, and what came of it. The work is the NAS's own: it carries on when this page is left.
struct ImmichImportView: View {
    var now: ImmichImport
    var stale: String?
    var load: () async -> Void
    @Environment(Session.self) private var session
    /// What's typed and chosen on the first step.
    @State private var form = ImmichForm()
    /// Back to the first step, from what the NAS last said.
    @State private var showsForm = false
    /// Something is on its way to the NAS: a second tap does nothing.
    @State private var sending = false
    /// Pause or Stop was tapped, and the NAS hasn't got to it yet.
    @State private var stopping = false
    @State private var problem: String?
    @State private var asksToForget = false
    /// The folders the person said are theirs, of those that look like Immich's own. None while the switches are as the
    /// NAS has them.
    @State private var picked: Set<String>?
    @FocusState private var typing: Field?

    private enum Field { case address, key, into }

    private var status: ImmichImport.Status? { now.status }
    private var who: String { Self.who(form.picked, in: now) }
    private var into: String { Self.into(form.typedInto, who: who, in: now) }
    private var connection: Connection { Self.connection(who: who, status: status, connected: now.connected, another: form.another) }
    /// Another import is running, and it isn't the one shown here.
    private var isTaken: Bool { now.busy && status?.isAtWork != true }

    var body: some View {
        Upkeep.Scroll(most: 860) {
            if let stale { Insight.Note("This may be out of date. \(stale)").accessibilityIdentifier("immichStale") }
            if isTaken { Insight.Note(Self.taken).accessibilityIdentifier("immichBusy") }
            switch Self.screen(status, showsForm: showsForm) {
            case .connect:
                if let status, status.state == "failed" || !["counted", "stopped", "done"].contains(status.state), !showsForm { failure(status) }
                connect
            case .counting: if let status { counting(status) }
            case .counted: if let status { counted(status) }
            case .running: if let status { running(status) }
            case .stopped: if let status { stopped(status) }
            case .done: if let status { done(status) }
            }
            Insight.Note(status?.state == "done" && !showsForm ? Self.keep : Self.onlyReads).padding(.horizontal, 4)
        }
        .scrollDismissesKeyboard(.interactively)
        .pulledDown { await load() }
        .task { await load() }
        .keepsCurrent(every: 2, while: status?.isAtWork == true || now.busy, load)
        .onChange(of: status?.state) {
            showsForm = false
            picked = nil                // as the NAS has it again
            if status?.isAtWork != true { stopping = false }
        }
        .problem($problem)
    }

    // MARK: - What's shown, and what's offered

    enum Screen: Equatable { case connect, counting, counted, running, stopped, done }

    /// What runs is always shown. A count that failed, and a state this app doesn't know, are the first step
    /// with the NAS's words over it.
    nonisolated static func screen(_ status: ImmichImport.Status?, showsForm: Bool) -> Screen {
        guard let status else { return .connect }
        if status.state == "counting" { return .counting }
        if status.state == "running" { return .running }
        guard !showsForm else { return .connect }
        return switch status.state {
        case "counted": .counted
        case "stopped": .stopped
        case "done": .done
        default: .connect
        }
    }

    /// Which Immich and which key: the one typed earlier that the NAS still has, the one in its Settings, or
    /// what's typed now.
    enum Connection: Equatable {
        case kept(String), settings(String), typed
    }

    nonisolated static func connection(who: String, status: ImmichImport.Status?, connected: String?, another: Bool) -> Connection {
        guard !another else { return .typed }
        // Refused for what it is, not for a permission it lacks: that key is no use
        let refused = status.map { $0.reason == "refused" && $0.missing.isEmpty } == true
        if let status, status.keyKept, status.who == who, !status.url.isEmpty, !refused { return .kept(status.url) }
        // The key in Settings is the owner's own: somebody else's photos need their own
        if who == "owner", let connected, !connected.isEmpty, !(refused && status?.url == connected) { return .settings(connected) }
        return .typed
    }

    nonisolated static func who(_ picked: String?, in now: ImmichImport) -> String {
        let all = now.accounts.map(\.who)
        return [picked, now.status?.who].compactMap { $0 }.first { all.contains($0) } ?? all.first ?? "owner"
    }

    /// What was typed; else the folder of the last time for this account; else the account's usual one.
    nonisolated static func into(_ typed: String?, who: String, in now: ImmichImport) -> String {
        if let typed { return typed }
        if let status = now.status, status.who == who, !status.into.isEmpty { return status.into }
        return now.accounts.first { $0.who == who }?.into ?? ""
    }

    /// An address without what's only in the way of reading it.
    nonisolated static func plain(_ url: String) -> String {
        var out = url
        for scheme in ["http://", "https://"] where out.lowercased().hasPrefix(scheme) { out.removeFirst(scheme.count) }
        while out.hasSuffix("/") { out.removeLast() }
        return out
    }

    /// What of it stays free on the drive.
    nonisolated static let spare: Int64 = 1 << 30

    /// How much room is missing. Nil where there's enough, or nothing to copy.
    nonisolated static func short(_ counts: ImmichImport.Counts) -> Int64? {
        let short = counts.need + spare - counts.free
        return counts.new > 0 && short > 0 ? short : nil
    }

    /// What's still to copy once the folders in `mine` are left where they are.
    nonisolated static func toCopy(_ counts: ImmichImport.Counts, mine: Set<String>) -> ImmichImport.Counts {
        var out = counts
        for one in counts.unsure where mine.contains(one.folder) {
            out.new = max(0, out.new - one.n)
            out.need = max(0, out.need - one.bytes)
        }
        return out
    }

    /// The words on the button that copies. None where there's no room, or nothing at all to do.
    nonisolated static func copying(_ counts: ImmichImport.Counts, mine: Set<String> = []) -> String? {
        let left = toCopy(counts, mine: mine)
        if short(left) != nil { return nil }
        if left.new > 0 { return "Copy them to Nasby" }
        if counts.unsure.contains(where: { mine.contains($0.folder) }) { return "Bring over the rest" }
        return counts.here > 0 ? "Add their albums and favorites" : nil
    }

    nonisolated static func looksImmichs(_ one: ImmichImport.Unsure, isMine: Bool = false) -> (label: String, note: String, mine: String) {
        let folder = one.folder.isEmpty ? "the main folder" : one.folder
        return one.n == 1 ? ("1 photo in \(folder) looks like Immich's own file", isMine ? "It stays where it is, and still gets its albums and favorites." : "It's copied, in case it goes when Immich does.", "It's mine, don't copy it again")
            : ("\(one.n.formatted()) photos in \(folder) look like Immich's own files", isMine ? "They stay where they are, and still get their albums and favorites." : "They're copied, in case they go when Immich does.", "They're mine, don't copy them again")
    }

    /// Over one that stopped or a count that failed. A key that lacks something it can be given isn't a refused one.
    nonisolated static func title(of status: ImmichImport.Status) -> String {
        status.missing.contains(where: \.needed) ? "The key isn't allowed everything" : title(stopped: status.reason)
    }

    nonisolated static func title(stopped reason: String?) -> String {
        switch reason {
        case "you": "Paused"
        case "restart": "Nasby restarted"
        case "away": "Immich isn't answering"
        case "refused": "Immich refused the key"
        case "immich": "Immich had errors"
        case "full": "The NAS is full"
        case "drive": "The drive is away"
        case "folder": "That folder can't be used"
        case "account": "This account can't go on with it"
        case "nasby": "Something went wrong"
        default: "Stopped"
        }
    }

    /// How far a stopped one got. Nil where it never got to counting what was to come.
    nonisolated static func here(_ status: ImmichImport.Status) -> String? {
        guard status.total > 0 else { return nil }
        let earlier = before(status)
        return "\((earlier + status.copied + status.found).formatted()) of \((earlier + status.total).formatted()) are here and checked. Nothing is lost, and Nasby goes on where it stopped."
    }

    /// What came in the runs before this one and is still here: `done` and `total` are only about this run.
    nonisolated static func before(_ status: ImmichImport.Status) -> Int { max(0, (status.counts?.came ?? 0) - (status.counts?.gone ?? 0)) }

    /// How far a running one is, all runs together. Nil while there's no number to stand by: the list is being
    /// read, or it waits for Immich or the drive after a restart.
    nonisolated static func far(_ status: ImmichImport.Status) -> (done: Int, total: Int)? {
        guard status.total > 0, !status.message.hasPrefix("Waiting to go on") else { return nil }
        return (before(status) + status.done, before(status) + status.total)
    }

    nonisolated static func notCome(_ all: Int, listed: Int) -> String {
        "\(all.formatted()) didn't come over, or not all of it" + (all > listed && listed > 0 ? " (the first \(listed.formatted()) are listed)" : "")
    }

    /// About the names of the people in the photos, which are laid once Nasby has found the faces itself.
    nonisolated static func names(waiting: Int, off: Bool) -> String {
        if off { return "Their names wait, as Nasby doesn't look for faces. It can be turned on in Settings, Smart features." }
        return waiting > 0 ? "The names follow as Nasby finds the faces: \(Upkeep.count(waiting, "photo", "photos")) to go" : "Matched once Nasby has found the faces itself"
    }

    nonisolated static let onlyReads = "Nasby only reads from Immich. Nothing there is changed or deleted."
    nonisolated static let keep = "Keep Immich until you've looked through your photos here and have a backup of them."
    nonisolated static let taken = "Another import is running, from Immich or from Google or iCloud. This one can start when it's done."
    nonisolated static let keyHelp = "In Immich: profile icon → Account Settings → API Keys → New API Key. Each person in Immich has a key of their own."

    nonisolated static func question(forgetting status: ImmichImport.Status) -> String {
        status.state == "done" || status.state == "counted"
            ? "Forget the key? What came stays. For another count or import you enter it again."
            : "Forget the key? What came stays. The list of what hasn't come goes too, and this import can't go on without the key."
    }

    // MARK: - Connect

    private var ready: Bool {
        !sending && !isTaken && form.isFilled(for: connection)
    }

    private var connect: some View {
        TitledCard(title: "Bring your Immich library to Nasby") {
            Insight.Note("Photos and videos are copied to this NAS, with your albums, people, favorites, dates and places. First you see what would come over.")
            switch connection {
            case .kept(let url): known(url, from: "with the key you entered")
            case .settings(let url): known(url, from: "from Settings")
            case .typed:
                ImmichPair {
                    labelled("Immich's address") {
                        TextField("Immich's address", text: $form.address, prompt: .standIn("http://nas.local:2283"))
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .keyboardType(.URL)
                            .submitLabel(.next)
                            .focused($typing, equals: .address)
                            .onSubmit { typing = .key }
                            .accessibilityLabel("Immich's address")
                            .accessibilityIdentifier("immichAddress")
                            .typed(on: typing == .address) { typing = .address }
                    }
                } second: {
                    labelled("API key") {
                        SecureField("API key", text: $form.key, prompt: .standIn("Paste it here"))
                            // Not a password of this device's: nothing is to offer to keep it
                            .textContentType(.oneTimeCode)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .submitLabel(.done)
                            .focused($typing, equals: .key)
                            .accessibilityLabel("API key")
                            .accessibilityIdentifier("immichKey")
                            .typed(on: typing == .key) { typing = .key }
                    }
                }
                Insight.Note(Self.keyHelp)
            }
            ImmichPair {
                if now.accounts.count > 1 {
                    labelled("Whose photos are they?") {
                        Upkeep.Choice(name: "Whose photos are they?", value: Binding(get: { who }, set: { pick($0) }),
                                      options: now.accounts.map { ($0.who, name($0)) })
                            .frame(minHeight: 44)
                            .accessibilityIdentifier("immichWho")
                    }
                }
            } second: {
                labelled("Copy them to") {
                    TextField("Copy them to", text: Binding(get: { into }, set: { if $0 != into { form.typedInto = $0 } }), prompt: .standIn("Photos/Imported/Immich"))
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .submitLabel(.done)
                        .focused($typing, equals: .into)
                        .accessibilityLabel("Copy them to")
                        .accessibilityIdentifier("immichInto")
                        .typed(on: typing == .into) { typing = .into }
                }
            }
            Button { count() } label: { Text("See what would come over").frame(maxWidth: .infinity) }
                .buttonStyle(.primary)
                .disabled(!ready)
                .accessibilityIdentifier("immichCount")
        }
    }

    /// Somebody else's key is on the same Immich as a rule: its address stands ready.
    private func pick(_ account: String) {
        form.picked = account
        if account != "owner", form.address.isEmpty { form.address = status?.url ?? now.connected ?? "" }
    }

    private func name(_ account: ImmichImport.Account) -> String {
        account.who == "owner" && session.config?.me.owner == true ? "Me" : account.name
    }

    private func known(_ url: String, from: String) -> some View {
        HStack(spacing: 12) {
            VStack(alignment: .leading, spacing: 2) {
                Text("Immich").font(.subheadline.weight(.medium)).foregroundStyle(Theme.ink)
                Insight.Note("\(Self.plain(url)), \(from)")
            }
            .accessibilityElement(children: .combine)
            Spacer(minLength: 8)
            Button("Use another") {
                if form.address.isEmpty { form.address = url }
                form.another = true
            }
            .buttonStyle(.quiet)
            .controlSize(.small)
            .accessibilityIdentifier("immichOther")
        }
    }

    private func labelled(_ label: String, @ViewBuilder _ control: () -> some View) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(label).font(.footnote).foregroundStyle(Theme.muted).accessibilityHidden(true)
            control()
        }
        .font(.subheadline)
        .foregroundStyle(Theme.ink)
    }

    /// A count that failed: what the NAS says about why.
    private func failure(_ status: ImmichImport.Status) -> some View {
        TitledCard(title: Self.title(of: status), warn: true) {
            words(status.message)
            missing(status)
            forget(status)
        }
    }

    // MARK: - Counting and copying

    private func counting(_ status: ImmichImport.Status) -> some View {
        TitledCard(title: "Counting what's in Immich") {
            HStack(spacing: 10) {
                ProgressView()
                words(status.message)
            }
            Insight.Note("Nothing has been copied. You can leave this page.")
            if stopping {
                Insight.Note("Stopping.")
            } else {
                Button("Stop") { stop() }.buttonStyle(.quiet).disabled(sending).accessibilityIdentifier("immichStop")
            }
        }
    }

    private func running(_ status: ImmichImport.Status) -> some View {
        TitledCard(title: "Copying from Immich") {
            // Before the copying itself, and between its parts, the NAS says what it's at
            let says = !status.message.isEmpty && !status.message.hasPrefix("Copying from Immich")
            if let far = Self.far(status) {
                if says { words(status.message) }
                Meter(share: Double(far.done) / Double(far.total), warns: false)
                ImmichPair(least: 0) {
                    Text("\(far.done.formatted()) of \(far.total.formatted())").font(.subheadline).foregroundStyle(Theme.ink)
                } second: {
                    if let need = status.counts?.need, need > 0 {
                        Text("\(Words.size(status.bytes) ?? "") of \(Words.size(need) ?? "")").font(.subheadline).foregroundStyle(Theme.muted)
                            .frame(maxWidth: .infinity, alignment: .trailing)
                    }
                }
                .monospacedDigit()
            } else {
                HStack(spacing: 10) {
                    ProgressView()
                    if says { words(status.message) }
                }
            }
            forWhom(status)
            Insight.Note("You can leave this page. Each file is checked against Immich before it counts. After a restart, Nasby goes on from here.")
            if stopping { Insight.Note("Pausing.") }
        }
        .overlay(alignment: .topTrailing) {
            Button("Pause") { stop() }
                .buttonStyle(.quiet)
                .controlSize(.small)
                .disabled(sending || stopping)
                .padding(.top, Space.edge - 7)
                .padding(.trailing, Space.edge)
                .accessibilityIdentifier("immichPause")
        }
    }

    @ViewBuilder private func forWhom(_ status: ImmichImport.Status) -> some View {
        if now.accounts.count > 1, status.who != "owner", !status.name.isEmpty { Insight.Note("For \(status.name), into \(status.into)") }
    }

    private func stopped(_ status: ImmichImport.Status) -> some View {
        TitledCard(title: Self.title(of: status), warn: status.reason != "you") {
            if !status.message.isEmpty { words(status.message) }
            if let here = Self.here(status) {
                Insight.Note(here)
                Meter(share: Double(Self.before(status) + status.copied + status.found) / Double(Self.before(status) + status.total), warns: false)
            }
            forWhom(status)
            if status.reason == "full", let counts = status.counts, let short = Self.short(counts) { words("\(Words.size(short) ?? "") short.") }
            missing(status)
            problems(status, isOpen: false)
            if !status.canGoOn { Insight.Note("Nasby needs the key again to go on.") }
            Flow(spacing: 10, lineSpacing: 10) {
                if status.canGoOn {
                    Button("Go on") { goOn() }.buttonStyle(.primary).disabled(sending || isTaken).accessibilityIdentifier("immichGoOn")
                    Button("Change the address") { again(status, anew: true) }.buttonStyle(.quiet).disabled(sending).accessibilityIdentifier("immichChange")
                } else {
                    Button("Enter the key again") { again(status, anew: true) }.buttonStyle(.primary).disabled(sending).accessibilityIdentifier("immichAgain")
                }
            }
            forget(status)
        }
    }

    // MARK: - Counted and done

    private func counted(_ status: ImmichImport.Status) -> some View {
        TitledCard(title: "This would come over") {
            Insight.Note("Nothing has been copied yet.")
            if let counts = status.counts {
                let left = Self.toCopy(counts, mine: mine)
                figures([(counts.photos.formatted(), counts.photos == 1 ? "photo" : "photos"),
                         (counts.videos.formatted(), counts.videos == 1 ? "video" : "videos"),
                         (Words.size(left.need) ?? "", "to copy")])
                facts(Self.facts(counts, facesOff: status.facesOff, mine: mine))
                if let short = Self.short(left) {
                    words("Not enough room: \(Words.size(short) ?? "") short. It needs \(Words.size(left.need) ?? "") and the NAS has \(Words.size(counts.free) ?? "") free, of which 1 GB is to stay so.")
                        .accessibilityIdentifier("immichShort")
                } else if counts.new == 0 {
                    words("Nothing new: everything in Immich is already on this NAS.")
                }
            } else if !status.message.isEmpty {
                words(status.message)
            }
            forWhom(status)
            missing(status)
            leftOut(status)
            Flow(spacing: 10, lineSpacing: 10) {
                if let title = status.counts.flatMap({ Self.copying($0, mine: mine) }) {
                    Button(title) { start() }.buttonStyle(.primary).disabled(sending || isTaken).accessibilityIdentifier("immichStart")
                }
                Button("Back") { showsForm = true }.buttonStyle(.quiet).disabled(sending).accessibilityIdentifier("immichBack")
            }
            forget(status)
        }
    }

    /// A line of what was found: what it is, how many, and what's to know about it.
    struct Line: Equatable {
        var label: String
        var value = ""
        var note = ""
        /// A folder that looks like Immich's own: the line has a switch to say it's the person's.
        var unsure: ImmichImport.Unsure?
    }

    nonisolated static func facts(_ n: ImmichImport.Counts, facesOff: Bool, mine: Set<String> = []) -> [Line] {
        var out: [Line] = []
        if n.here + n.came > 0 {
            out.append(Line(label: "Already on this NAS", value: (n.here + n.came).formatted(), note: "Not copied again. They still get their albums and favorites."))
        }
        for one in n.unsure {
            let words = looksImmichs(one, isMine: mine.contains(one.folder))
            out.append(Line(label: words.label, note: words.note, unsure: one))
        }
        if n.gone > 0 { out.append(Line(label: "Deleted here since they came", value: n.gone.formatted(), note: "Not brought again")) }
        if n.inImmich > 0 {
            out.append(Line(label: "In Immich's own storage", value: n.inImmich.formatted(), note: "On this NAS, and copied all the same: those go when Immich does."))
        }
        if n.compare > 0 { out.append(Line(label: "To compare", value: n.compare.formatted(), note: "In a folder Immich only looks at: compared once they're copied")) }
        if let albums = n.albums { out.append(Line(label: "Albums", value: albums.formatted())) }
        if let people = n.people { out.append(Line(label: "People with a name", value: people.formatted(), note: people > 0 ? names(waiting: 0, off: facesOff) : "")) }
        out.append(Line(label: "Favorites", value: n.favorites.formatted()))
        out.append(Line(label: "Archived", value: n.archived.formatted()))
        out.append(Line(label: "Dates, places and stars", note: "\(n.dates.formatted()) with a date, \(n.places.formatted()) with a place, \(n.stars.formatted()) with stars"))
        out.append(Line(label: "Free space", value: Words.size(n.free) ?? ""))
        return out
    }

    private func done(_ status: ImmichImport.Status) -> some View {
        let here = Self.before(status) + status.copied + status.found
        let albums = status.counts?.albums ?? status.laid.albums, favorites = status.counts?.favorites ?? status.laid.favorites
        return TitledCard(title: Self.title(done: here, problems: status.problemTotal)) {
            Insight.Note(Self.finished(Upkeep.moment(status.at)) + (status.copied > 0 ? "Every copied file was checked against Immich." : ""))
            figures([(here.formatted(), here == 1 ? "photo or video here" : "photos and videos here"), (albums.formatted(), albums == 1 ? "album" : "albums"),
                     (favorites.formatted(), favorites == 1 ? "favorite" : "favorites")])
            facts(Self.after(status))
            forWhom(status)
            missing(status)
            problems(status, isOpen: true)
            leftOut(status)
            Flow(spacing: 10, lineSpacing: 10) {
                Button("Get what's new since") { catchUp(status) }.buttonStyle(.primary).disabled(sending || isTaken).accessibilityIdentifier("immichNew")
                NavigationLink(value: Route.page(.photos)) { Text("Open Photos") }.buttonStyle(.quiet).accessibilityIdentifier("immichPhotos")
                // Somebody else's library has a key of its own
                Button("Import another library") { again(status, anew: true, who: nil) }.buttonStyle(.quiet).disabled(sending).accessibilityIdentifier("immichAnother")
            }
            forget(status)
        }
    }

    nonisolated static func title(done here: Int, problems: Int) -> String {
        here > 0 ? "Your Immich library is here" : problems > 0 ? "Nothing came over" : "Nothing new in Immich"
    }

    nonisolated static func finished(_ at: Date?) -> String {
        guard let at, let day = Upkeep.day(at) else { return "" }
        return "Finished \(day) at \(at.asTime). "
    }

    nonisolated static func after(_ status: ImmichImport.Status) -> [Line] {
        var out: [Line] = []
        if status.copied > 0, status.copied != before(status) + status.copied + status.found {
            out.append(Line(label: "Copied this time", value: status.copied.formatted()))
        }
        if status.found > 0 { out.append(Line(label: "On the NAS already", value: status.found.formatted(), note: "Not copied again")) }
        if let gone = status.counts?.gone, gone > 0 { out.append(Line(label: "Deleted here since they came", value: gone.formatted(), note: "Not brought again")) }
        let archived = status.counts?.archived ?? status.laid.archived
        if archived > 0 { out.append(Line(label: "Archived", value: archived.formatted())) }
        if let people = status.counts?.people, people > 0 { out.append(peopleLine(people, status)) }
        if status.waitingDetails > 0 {
            out.append(Line(label: "Dates, places, stars and tags", note: "Still being added to \(Upkeep.count(status.waitingDetails, "photo", "photos")), in the background"))
        }
        return out
    }

    /// "12 of 17": those whose name is on a photo here, never more than there are. An older NAS says only how many.
    nonisolated static func peopleLine(_ people: Int, _ status: ImmichImport.Status) -> Line {
        guard let said = status.peopleHere else {
            return Line(label: "People with a name", value: people.formatted(), note: names(waiting: status.waitingFaces, off: status.facesOff))
        }
        let here = min(max(said, 0), people)
        let note = status.facesOff ? names(waiting: 0, off: true) : here < people ? "The rest follow as Nasby finds the faces" : ""
        return Line(label: "People with a name", value: "\(here.formatted()) of \(people.formatted())", note: note)
    }

    // MARK: - Pieces

    private func words(_ text: String) -> some View {
        Text(text).font(.subheadline).foregroundStyle(Theme.ink).fixedSize(horizontal: false, vertical: true).frame(maxWidth: .infinity, alignment: .leading)
    }

    private func figures(_ all: [(String, String)]) -> some View {
        Flow(spacing: 28, lineSpacing: 10) {
            ForEach(Array(all.enumerated()), id: \.offset) { _, one in
                VStack(alignment: .leading, spacing: 0) {
                    Text(one.0).font(.title2.weight(.semibold)).monospacedDigit().foregroundStyle(Theme.ink)
                    Text(one.1).font(.footnote).foregroundStyle(Theme.muted)
                }
                .accessibilityElement(children: .combine)
            }
        }
    }

    /// The lines one under the other or, where there's room, in two columns.
    @ViewBuilder private func facts(_ lines: [Line]) -> some View {
        if !lines.isEmpty {
            let half = (lines.count + 1) / 2
            ImmichPair(least: 600, spacing: 24, between: 0) {
                column(Array(lines.prefix(half)))
            } second: {
                column(Array(lines.dropFirst(half)))
            }
        }
    }

    private func column(_ lines: [Line]) -> some View {
        VStack(spacing: 0) {
            ForEach(Array(lines.enumerated()), id: \.offset) { _, line in
                CardDivider()
                HStack(alignment: .firstTextBaseline, spacing: 12) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(line.label).font(.subheadline).foregroundStyle(Theme.ink)
                        if !line.note.isEmpty { Insight.Note(line.note) }
                    }
                    Spacer(minLength: 8)
                    Text(line.value).font(.subheadline.weight(.medium)).monospacedDigit().foregroundStyle(Theme.ink).multilineTextAlignment(.trailing)
                }
                .padding(.vertical, 8)
                .accessibilityElement(children: .combine)
                if let one = line.unsure {
                    Toggle(Self.looksImmichs(one).mine, isOn: Binding(get: { mine.contains(one.folder) },
                                                                      set: { on in
                                                                          var next = mine
                                                                          if on { next.insert(one.folder) } else { next.remove(one.folder) }
                                                                          picked = next
                                                                      }))
                        .toggleStyle(.switch)
                        .tint(Theme.shared.accent)
                        .font(.subheadline)
                        .foregroundStyle(Theme.ink)
                        .frame(minHeight: 44)
                        .disabled(sending)
                        .accessibilityIdentifier("immichMine")
                }
            }
        }
    }

    @ViewBuilder private func leftOut(_ status: ImmichImport.Status) -> some View {
        if !status.leftOut.isEmpty {
            ImmichFold(title: "What doesn't come over", isOpen: false) {
                column(status.leftOut.map { Line(label: $0.why, value: $0.n?.formatted() ?? ($0.what == "comments" ? "stay in Immich" : "")) })
            }
            .accessibilityIdentifier("immichLeft")
        }
    }

    @ViewBuilder private func problems(_ status: ImmichImport.Status, isOpen: Bool) -> some View {
        if status.problemTotal > 0 {
            ImmichFold(title: Self.notCome(status.problemTotal, listed: status.problems.count), warns: true, isOpen: isOpen) {
                column(status.problems.map { Line(label: $0.name, note: $0.why) })
            }
            .accessibilityIdentifier("immichProblems")
        }
    }

    @ViewBuilder private func missing(_ status: ImmichImport.Status) -> some View {
        if !status.missing.isEmpty {
            VStack(alignment: .leading, spacing: 4) {
                words("The key isn't allowed everything. In Immich it can be given:")
                ForEach(status.missing, id: \.permission) { one in Insight.Note("\(one.permission), \(one.why)") }
            }
        }
    }

    @ViewBuilder private func forget(_ status: ImmichImport.Status) -> some View {
        if status.keyKept {
            TextButton("Forget the key", small: true) { asksToForget = true }.disabled(sending).accessibilityIdentifier("immichForget")
                .confirmationDialog(Self.question(forgetting: status), isPresented: $asksToForget, titleVisibility: .visible) {
                    Button("Forget the key", role: .destructive) { forgetKey() }
                }
        }
    }

    // MARK: - Asking

    /// One thing at a time, and then the page is read again.
    private func send(_ work: @escaping (NasbyClient) async throws -> Void, then: @escaping () -> Void = {}) {
        guard !sending else { return }
        sending = true
        typing = nil
        Task {
            let failed = await session.attempt(work)
            problem = failed
            if failed == nil {
                showsForm = false
                then()
            }
            await load()
            sending = false
        }
    }

    private func count() {
        guard !sending else { return }
        let asks = form.take(for: connection, who: who, into: into)
        send({ try await $0.countImmich(asks) }) { form.another = false }
    }

    private var mine: Set<String> { picked ?? Set(status?.mine ?? []) }

    private func start() {
        let asks = ImmichForm.starting(status?.counts, mine: mine)
        send { try await $0.startImmich(asks) }
    }
    private func goOn() { send { try await $0.startImmich() } }
    private func stop() { send({ try await $0.stopImmich() }) { stopping = true } }
    private func forgetKey() { send({ try await $0.forgetImmichKey() }) { (form.another, showsForm) = (false, false) } }

    /// To the first step, with what's to be typed there.
    private func again(_ status: ImmichImport.Status, anew: Bool, who: String?) {
        form.picked = who
        form.address = status.url
        form.typedInto = nil
        form.another = anew && (status.url != now.connected || status.reason == "refused")
        showsForm = true
    }

    private func again(_ status: ImmichImport.Status, anew: Bool) { again(status, anew: anew, who: status.who) }

    /// Only what's new since. A key that went by itself once everything had come is asked for again.
    private func catchUp(_ status: ImmichImport.Status) {
        if status.keyKept { return start() }
        guard status.who == "owner", status.url == now.connected else { return again(status, anew: true) }
        let asks = ImmichForm.asks(.settings(status.url), address: "", key: "", who: status.who, into: status.into)
        send { try await $0.startImmich(asks) }
    }
}

/// Two things side by side where there's room for both, else one under the other.
struct ImmichPair<First: View, Second: View>: View {
    var least: CGFloat = 520
    var spacing: CGFloat = 14
    var between: CGFloat = 12
    @ViewBuilder var first: First
    @ViewBuilder var second: Second
    @State private var width: CGFloat = 0

    var body: some View {
        let isWide = width >= least && width > 0
        let way = isWide ? AnyLayout(HStackLayout(alignment: .top, spacing: spacing)) : AnyLayout(VStackLayout(alignment: .leading, spacing: between))
        way {
            Group(subviews: first) { views in if !views.isEmpty { VStack(spacing: 0) { views }.frame(maxWidth: .infinity, alignment: .leading) } }
            Group(subviews: second) { views in if !views.isEmpty { VStack(spacing: 0) { views }.frame(maxWidth: .infinity, alignment: .leading) } }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
    }
}

/// A part of a card that folds away.
private struct ImmichFold<Content: View>: View {
    var title: String
    var warns = false
    @State var isOpen: Bool
    @ViewBuilder var content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            CardDivider()
            DisclosureGroup(isExpanded: $isOpen) {
                content.padding(.top, 6)
            } label: {
                Text(title).font(.subheadline).foregroundStyle(warns ? Theme.warn : Theme.ink).multilineTextAlignment(.leading)
                    .frame(minHeight: 44)
            }
            .tint(Theme.shared.accent)
        }
    }
}

private extension View {
    /// A field of this page in its well, under its name.
    func typed(on: Bool, tap: @escaping () -> Void) -> some View {
        frame(maxWidth: .infinity, alignment: .leading).typingWell(on: on, tap: tap)
    }
}
