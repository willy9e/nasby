import SwiftUI

/// The front page, card for card the web app's Home: what's waiting in Review, what's coming up,
/// how the NAS is doing, what the add-ons have to say and what's new. A phone adds its own: where you
/// left off, your latest photos, and shortcuts to the sections that aren't tabs. Which cards show,
/// their order and the greeting are chosen in Settings, Home.
struct HomeView: View {
    @Environment(Session.self) private var session
    @Environment(\.dynamicTypeSize) private var typeSize
    @Environment(\.scenePhase) private var scenePhase
    @State private var home: Loaded<Home> = .waiting
    @State private var round = Round()
    @State private var adding: Adding?
    @State private var prefs = Prefs.shared
    /// What each add-on last had to say. They're asked by themselves, beside the rest: one with a year of
    /// receipts to add up keeps nobody waiting.
    @State private var heard: [String: AddonCard] = [:]
    /// Off-site copies and clean-ups are on hold.
    @State private var hold: Changes.Hold?
    @State private var carryingOn = false
    /// The PDFs that wait for a password.
    @State private var locked: [LockedPdf] = []
    /// What takes the space, by sort of file. It can take the NAS a moment after files were added.
    @State private var space: [Insight.Analytics.Share] = []
    @State private var skipping = false
    /// Goes up when the add-ons, the hold and the locked PDFs are to be asked about again.
    @State private var asks = 0
    @State private var said: Said?
    /// What the greeting and the date go by.
    @State private var now = Date.now
    /// What's gone on with from "Carry on".
    @State private var desk = GoingDesk()
    @State private var problem: String?
    #if os(macOS)
    @Environment(\.macShell) private var shell
    // A Mac's Home has the cards of the account's Home, as the web page does
    @AccountOption("home.cards") private var cardOrder: [String]
    @AccountOption("home.hidden") private var cardsOut: [String]
    @AccountOption("home.recent") private var recentCount: Int
    private var shownCards: [HomeCard] { MacHomeCards.shown(order: cardOrder, hidden: cardsOut) }
    /// The ones that aren't there aren't asked for either; the iPhone's own never are.
    private var hiddenCards: Set<HomeCard> { Set(cardsOut.compactMap(HomeCard.init(rawValue:))).union([.going, .photos, .shortcuts]) }
    #else
    private var shownCards: [HomeCard] { prefs.shown }
    private var hiddenCards: Set<HomeCard> { prefs.hidden }
    private var recentCount: Int { prefs.recent }
    #endif

    struct Home {
        var due: [Due]
        var recent: [Item]
        var sidebar: Sidebar?
        var review: SuggestionGroups
        var drives: DriveHealth?
        var integrity: Integrity?
        var going: [LibGoing]
        var photos: [Shot]
    }

    /// Who's signed in: an account that doesn't run Nasby gets fewer cards, as on the web.
    private var me: Me? { session.config?.me }
    private var mode: SensitiveMode { session.config?.sensitiveMode ?? .blur }

    /// How far ahead "Coming up" looks, and what it leaves out: the same choices as its own page's.
    @AccountOption("due.days") private var dueDays: Int
    @AccountOption("due.hidden_sources") private var leftOut: [String]
    @AccountOption("addons.home_hidden") private var quietAddons: [String]
    /// The narrowest a shortcut may be: three stand across an iPhone held upright, and bigger type gets fewer.
    @ScaledMetric(relativeTo: .footnote) private var shortcutWidth: CGFloat = 96
    /// Room for the first letters of a file's name, whatever size the type is.
    @ScaledMetric(relativeTo: .caption) private var nameWidth: CGFloat = 64
    private var edge: CGFloat { Space.edge }
    #if os(macOS)
    private var gap: CGFloat { MacWeb.gap }
    #else
    private var gap: CGFloat { Space.gap }
    #endif

    var body: some View {
        LoadedView(state: home, retry: loadAll) { home in
            let cards = shownCards.filter { has($0, home) }
            // Review leads the page while something waits, unless it was moved down among the cards. That goes by
            // the order that was chosen: a card that has nothing to show today is still above it.
            let leads = home.review.total > 0 && shownCards.first(where: gets) == .review
            let needs = NeedsYou.rows(hold: hold != nil, leads: leads, locked: locked.count)
            ScrollView {
                VStack(alignment: .leading, spacing: gap) {
                    SetUpCard()
                    if !needs.isEmpty {
                        #if os(macOS)
                        MacNeedsYou(rows: needs, hold: hold, review: home.review, locked: locked, carryingOn: carryingOn,
                                    skipping: skipping, me: session.config?.me, carryOn: carryOn, skip: skipLocked)
                        #else
                        NeedsYou(rows: needs, hold: hold, review: home.review, locked: locked, carryingOn: carryingOn,
                                 skipping: skipping, me: session.config?.me, carryOn: carryOn, skip: skipLocked)
                        #endif
                    }
                    BackupNotice()
                    UpdatePieces.Out()
                    // As the web app lays it out: side by side once there's room (an iPhone on its
                    // side, a foldable's inner screen), with what's new running the full width.
                    #if os(macOS)
                    // As the web app's: one grid of equal columns, and under it what's new across the page
                    WebGrid {
                        ForEach(cards.filter { $0 != .recent && !($0 == .review && leads) }) { card(for: $0, home) }
                    }
                    if cards.contains(.recent) { card(for: .recent, home) }
                    #else
                    FoldedCards {
                        // While something waits and Review leads, it's a row on the card above, not a card here
                        ForEach(cards.filter { !($0 == .review && leads) }) { one in
                            card(for: one, home).spansColumns(one == .recent ? .max : 1)
                        }
                    }
                    #endif
                    PageLink { HomeCardsView() } label: {
                        Label("Customize Home", systemImage: "slider.horizontal.3").font(.footnote.weight(.medium))
                            .padding(.horizontal, 16).frame(minHeight: 44).contentShape(Rectangle())
                    }
                    .frame(maxWidth: .infinity)
                    .accessibilityIdentifier("customizeHomeHere")
                }
                #if os(macOS)
                .padding(.horizontal, MacWeb.edge)
                .padding(.top, 18)
                .padding(.bottom, 40)
                .environment(\.isWebCard, true)
                #else
                .padding(.horizontal, edge)
                .padding(.top, 4)
                .padding(.bottom, 28)
                .pageWidth()
                #endif
            }
            .pulledDown(itself: true) {
                // Who this is and what they chose first: which cards there are goes by it
                await session.refreshConfig()
                await loadAll()
            }
        }
        .background(Theme.bg.ignoresSafeArea())
        .navigationTitle("Home")
        #if os(macOS)
        .toolbar(removing: .title)
        #endif
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            // The page's buttons are one block, and the greeting stands right beside it, where a page's name does. "Home"
            // is still what the back button calls it.
            #if os(iOS)
            ToolbarItem(placement: .topBarLeading) { HomeBlock(adding: $adding) }
            ToolbarItem(placement: .principal) {
                HomeHeading(greets: prefs.greeting, name: session.config?.me.firstName, address: session.shortAddress, now: now)
                    .id(Space.shared.bar)            // see `PageBar`: iOS measures it once
            }
            #else
            // The web app's bar: the greeting at the left, and at the right search and who's signed in
            ToolbarItem(placement: .navigation) {
                MacGreeting(greets: prefs.greeting, name: session.config?.me.firstName, address: session.shortAddress, now: now)
            }
            .bare()
            pushApart()
            MacTopActions(shell: shell, name: session.config?.me.firstName)
            #endif
        }
        .addSheets($adding, folder: session.ownPlaceToAdd)
        #if os(macOS)
        .focusedSceneValue(\.macUpload, session.placeToAdd(session.config?.inbox ?? "your NAS") == nil ? nil : MacAction { adding = .files })
        #endif
        .task(id: scenePhase) {
            // Left open overnight, it would still wish a good evening at breakfast
            while scenePhase == .active, !Task.isCancelled {
                now = .now
                try? await Task.sleep(for: .seconds(Self.lasts(from: now)))
            }
        }
        .opensGoing(desk)
        .said($said)
        .problem($problem)
        // Files approved in Review can take the NAS minutes, and Home may be back on the screen by then. A
        // folder's own page, opened from here, leaves word of what was done as it closes.
        .follows(.of(.review, session), by: String(dueDays), problem: $problem, said: $said) { await load() }
        .task(id: Beside(addons: addons, runsIt: me?.runsIt == true, mayEdit: me?.mayEverywhere(.organize) == true, asks: asks,
                         tellsSpace: !hiddenCards.contains(.storage))) {
            async let held: Void = askAboutHold()
            async let waiting: Void = askAboutLocked()
            async let taken: Void = askAboutSpace()
            await askAddons()
            await held
            await waiting
            await taken
        }
    }

    // ---------------------------------------------------------------- the heading

    /// The web app's greeting, by the hour: the small hours still count as the evening.
    nonisolated static func greeting(at date: Date = .now, calendar: Calendar = .current) -> String {
        switch calendar.component(.hour, from: date) {
        case 5..<12: "Good morning"
        case 12..<18: "Good afternoon"
        default: "Good evening"
        }
    }

    /// How long the greeting and the date are right: until midnight, five, noon or six. An hour at most, since somebody can
    /// land in another time zone meanwhile.
    nonisolated static func lasts(from date: Date, calendar: Calendar = .current) -> TimeInterval {
        let next = [0, 5, 12, 18].compactMap { calendar.nextDate(after: date, matching: DateComponents(hour: $0), matchingPolicy: .nextTime) }
        return next.map { $0.timeIntervalSince(date) }.reduce(3600, min)
    }

    // ---------------------------------------------------------------- the cards

    /// The web's cards say so when they're empty. The phone's own just step aside, and the add-ons' do in
    /// both.
    private func has(_ card: HomeCard, _ home: Home) -> Bool {
        switch card {
        case .review: Page.review.isOpen(to: me)
        case .due: Page.due.isOpen(to: me)
        case .going: !home.going.isEmpty && Page.library.isOffered(by: session.config)
        case .photos: !photos(in: home).isEmpty
        case .shortcuts: !shortcuts.isEmpty && !ThisDevice.isMac        // the sidebar has them all
        case .recent: recentCount > 0
        case .storage: home.sidebar != nil
        case .addons: !addonCards.isEmpty
        }
    }

    /// Whether this account gets the card at all, whatever is in it today.
    private func gets(_ card: HomeCard) -> Bool {
        switch card {
        case .review: Page.review.isOpen(to: me)
        case .due: Page.due.isOpen(to: me)
        case .going: Page.library.isOffered(by: session.config)
        case .photos: Page.photos.isOpen(to: me)
        case .recent: recentCount > 0
        case .storage: me?.isLimited != true
        case .shortcuts, .addons: true
        }
    }

    /// The add-ons to ask for a card. They share one place among Home's cards, so they're moved and hidden
    /// together; each by itself is left out in the account's options. None are asked while it's hidden.
    private var addons: [String] {
        hiddenCards.contains(.addons) ? [] : AddonCard.wanted(on: session.config, hiding: quietAddons)
    }

    private var addonCards: [AddonCard] { addons.compactMap { heard[$0] } }

    /// The pages chosen as shortcuts, less the tabs and the ones that already have a card here.
    private var shortcuts: [Page] { prefs.chosen.filter { ShortcutsView.aside($0, prefs, session.config) == nil } }

    @ViewBuilder
    private func card(for card: HomeCard, _ home: Home) -> some View {
        switch card {
        case .review: reviewCard(home.review)
        case .due: dueCard(home.due)
        case .going: goingCard(home.going)
        case .photos: photosCard(photos(in: home))
        case .shortcuts: shortcutsCard
        case .recent: recentCard(Array(home.recent.filter { !mode.leavesOut($0.sensitive) && Self.isNews($0) }.prefix(recentCount)))
        case .storage:
            if let side = home.sidebar {
                StorageCard(side: side, drives: home.drives, integrity: home.integrity, space: space, leads: Page.status.isOpen(to: me))
            }
        case .addons:
            // Each is a card of its own, and takes its own column where there are several
            ForEach(addonCards) { AddonHomeCard(card: $0, me: me) }
        }
    }

    private func reviewCard(_ review: SuggestionGroups) -> some View {
        TitledCard(title: "Review", to: Page.review.route) {
            if review.total > 0 {
                NavigationLink(value: Page.review.route) {
                    BigNumber(value: review.total.formatted(),
                              words: review.total == 1 ? "filing suggestion waiting" : "filing suggestions waiting")
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .contentShape(Rectangle())
                    .accessibilityElement(children: .combine)
                }
                .buttonStyle(.plain)
                .accessibilityIdentifier("reviewCount")
                let groups = Array(review.groups.prefix(3))
                if !groups.isEmpty {
                    VStack(spacing: 0) {
                        ForEach(groups, id: \.self) { group in
                            CardDivider()
                            // A folder's row opens what's waiting for that folder, as on the web
                            NavigationLink(value: Route.reviewGroup(group.key ?? "")) {
                                // With very large text the folder and the count can't share a line
                                // without the folder losing its middle: then one goes under the other
                                let stacked = typeSize.isAccessibilitySize
                                let layout = stacked ? AnyLayout(VStackLayout(alignment: .leading, spacing: 2)) : AnyLayout(HStackLayout(spacing: 10))
                                layout {
                                    Text(group.key?.isEmpty == false ? group.key! : "(top folder)")
                                        .font(.subheadline).foregroundStyle(Theme.ink).lineLimit(stacked ? 3 : 1).truncationMode(.middle)
                                        .multilineTextAlignment(.leading)
                                    if !stacked { Spacer(minLength: 6) }
                                    Text(Self.sure(group)).font(.footnote).foregroundStyle(Theme.muted).lineLimit(1).layoutPriority(1)
                                }
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .padding(.vertical, 9)
                                .frame(minHeight: 44)
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                        }
                    }
                    .padding(.bottom, -10)
                }
            } else {
                CardEmpty(icon: "tray", text: "All caught up. New files get a suggestion as the AI reads them.")
            }
        }
    }

    /// "12 · 86% sure"
    nonisolated static func sure(_ group: SuggestionGroup) -> String {
        guard let conf = group.avgConf else { return group.n.formatted() }
        return "\(group.n.formatted()) · \(Int((conf * 100).rounded()))% sure"
    }

    private func dueCard(_ all: [Due]) -> some View {
        let due = all.filter { !leftOut.contains($0.source) }
        return TitledCard(title: "Coming up", to: Page.due.route) {
            if due.isEmpty {
                CardEmpty(icon: "calendar", text: "Nothing in the next \(dueDays) days.")
            } else {
                let rows = Array(due.prefix(4))
                VStack(spacing: 0) {
                    ForEach(rows, id: \.self) { one in
                        if one != rows.first { CardDivider(inset: 56) }
                        DueLink(due: one) { DueRow(due: one).padding(.vertical, 8).contentShape(Rectangle()) }
                    }
                }
                .padding(.vertical, -8)
            }
        }
    }

    private func goingCard(_ going: [LibGoing]) -> some View {
        TitledCard(title: "Carry on", to: Page.library.route) { GoingShelf(going: going, desk: desk) }
    }

    /// The newest dozen. The NAS sends none that this account hides: this is for one that has only
    /// just come to hide them.
    private func photos(in home: Home) -> [Shot] { Array(home.photos.filter { !mode.leavesOut($0.sensitive) }.prefix(12)) }

    private func photosCard(_ photos: [Shot]) -> some View {
        TitledCard(title: "Recent photos", to: Page.photos.route) {
            Strip(bleed: 16) {
                ForEach(photos) { shot in
                    NavigationLink(value: Page.photos.route) {
                        PhotoTile(url: shot.thumb, veiled: mode.veils(shot.sensitive), tapShows: false, corner: 10)
                            .frame(width: 96, height: 96)
                    }
                    .buttonStyle(.plain)
                }
            }
            // A dozen pictures that all open Photos, as the card's name does: one stop for VoiceOver, not thirteen
            .accessibilityHidden(true)
        }
    }

    private var shortcutsCard: some View {
        TitledCard(title: "Shortcuts") {
            TileGrid(least: shortcutWidth, spacing: 10) {
                ForEach(shortcuts) { page in
                    NavigationLink(value: page.route) {
                        VStack(spacing: 5) {
                            Image(systemName: page.icon).font(.body.weight(.medium)).foregroundStyle(Theme.shared.accent).frame(height: 22)
                                .accessibilityHidden(true)
                            Text(page.title).font(.footnote.weight(.medium)).foregroundStyle(Theme.ink)
                                .multilineTextAlignment(.center).minimumScaleFactor(0.85).fixedSize(horizontal: false, vertical: true)
                        }
                        .padding(.horizontal, 6)
                        .padding(.vertical, 8)
                        .frame(maxWidth: .infinity, minHeight: 64, maxHeight: .infinity)
                        .background(Theme.field, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityIdentifier("shortcut-\(page.rawValue)")
                }
            }
        }
    }

    /// A subtitle or a film's description belongs to the film, and isn't news by itself.
    nonisolated static func isNews(_ item: Item) -> Bool {
        let ending = item.type.isEmpty ? (item.name as NSString).pathExtension.lowercased() : item.type
        return item.kind != "sidecar" && !["nfo", "srt", "vtt", "sub"].contains(ending)
    }

    private func recentCard(_ items: [Item]) -> some View {
        // Three across an iPhone held upright, and two with very large type
        #if os(macOS)
        let least: CGFloat = 110, lines = 1          // .hthumbs: squares of at least 110, a name of one line under each
        #else
        let least = min(150, max(96, nameWidth)), lines = typeSize.isAccessibilitySize ? 3 : 2
        #endif
        return TitledCard(title: "Recently added", to: Route.search(SearchQuery(sort: .newest))) {
            if items.isEmpty {
                CardEmpty(icon: "folder", text: "Nothing indexed yet. Nasby looks for new files every few minutes.")
            } else {
                LazyVGrid(columns: [GridItem(.adaptive(minimum: least), spacing: 10, alignment: .top)], spacing: 12) {
                    ForEach(items) { item in
                        NavigationLink(value: Route.item(item)) {
                            VStack(alignment: .leading, spacing: 6) {
                                ItemThumb(item: item, size: nil)
                                Text(item.displayName).font(.caption).foregroundStyle(Theme.ink)
                                    .lineLimit(lines, reservesSpace: false).multilineTextAlignment(.leading)
                            }
                            .contentShape(Rectangle())
                            .accessibilityElement(children: .combine)
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
        }
    }

    // ---------------------------------------------------------------- loading

    /// The cards, and with them what stands beside them. That isn't waited for.
    private func loadAll() async {
        asks += 1
        await load()
    }

    /// What decides which add-ons are asked, whether the hold and the locked PDFs are, and that all of
    /// them are asked again.
    private struct Beside: Equatable {
        var addons: [String]
        var runsIt: Bool
        var mayEdit: Bool
        var asks: Int
        var tellsSpace: Bool
    }

    /// Asks the add-ons, all at once, and shows each one's card as it comes. One that doesn't answer keeps
    /// the card it had.
    private func askAddons() async {
        let wanted = addons
        guard !wanted.isEmpty, await session.isBack(), let client = session.client else { return }
        await withTaskGroup(of: (id: String, answer: Result<AddonCard?, any Error>).self) { group in
            for id in wanted {
                group.addTask {
                    do { return (id, .success(try await client.homeCard(of: id))) } catch { return (id, .failure(error)) }
                }
            }
            for await one in group {
                // Asked again since, or somebody else's by now
                guard !Task.isCancelled, session.client === client else { return }
                switch one.answer {
                case .success(let card): heard[one.id] = card
                case .failure(APIError.notSignedIn): session.ended(for: client)
                case .failure: break
                }
            }
        }
    }

    /// Asks whether off-site copies and clean-ups are on hold. The NAS tells only whoever runs it to begin with.
    private func askAboutHold() async {
        guard me?.runsIt == true, await session.isBack(), let client = session.client else { return }
        let mine = asks
        do {
            let now = try await client.holdOnChanges()
            guard !Task.isCancelled, mine == asks, session.client === client else { return }
            hold = now
        } catch APIError.notSignedIn {
            session.ended(for: client)
        } catch {
            // It isn't known to be over, so what's said about it stays
        }
    }

    /// Asks what takes the space, which is for whoever runs the NAS.
    private func askAboutSpace() async {
        guard me?.runsIt == true, !hiddenCards.contains(.storage) else { return space = [] }
        guard await session.isBack(), let client = session.client else { return }
        let mine = asks
        do {
            let now = try await client.stats().shares
            guard !Task.isCancelled, mine == asks, session.client === client else { return }
            withAnimation(space.isEmpty ? .easeOut(duration: 0.2) : nil) { space = now }
        } catch APIError.notSignedIn {
            session.ended(for: client)
        } catch {
            // What was known before stays
        }
    }

    private func carryOn() {
        carryingOn = true
        Task {
            var isOff = false
            problem = await session.attempt {
                try await $0.holdChanges(false)
                isOff = true
            }
            if isOff {
                hold = nil
                said = Said("Carrying on")
            }
            carryingOn = false
            // Also after a no: it may have been taken off hold somewhere else
            asks += 1
        }
    }

    /// Asks which PDFs wait for a password, for an account that may organize everything. An older Nasby doesn't
    /// ask for passwords, and has no such list.
    private func askAboutLocked() async {
        guard me?.mayEverywhere(.organize) == true else { return locked = [] }
        guard await session.isBack(), let client = session.client else { return }
        let mine = asks
        do {
            let now = try await client.lockedPdfs()
            guard !Task.isCancelled, mine == asks, session.client === client else { return }
            locked = now
        } catch APIError.notSignedIn {
            session.ended(for: client)
        } catch APIError.notFound {
            locked = []
        } catch {
            // None has been settled that's known of, so what's said about them stays
        }
    }

    private func skipLocked() {
        skipping = true
        Task {
            var skipped: Int?
            problem = await session.attempt { skipped = try await $0.skipLockedPdfs() }
            if let skipped {
                locked = []
                said = Said(LockedPdfs.skipped(skipped))
            }
            skipping = false
            asks += 1
        }
    }

    /// As the web app loads its Home: the cards ask separately, and one that gets no answer shows
    /// its empty state. Only the newest files have to come back, which every account may ask for:
    /// without them the NAS isn't answering at all. What this account isn't given isn't asked for.
    private func load() async {
        let days = dueDays
        // A card that's switched off isn't asked for
        let hidden = hiddenCards
        await session.load($home, round: $round) { c in
            // Read in here: when the app was opened without the NAS, who this is comes in as the
            // NAS is found again, which `load` waits for first
            let feed = PhotoFeed(session.config)
            // With neither chosen, Photos shows Immich's where there is one. This card makes do with the
            // NAS's own folders when Immich doesn't answer.
            let either = feed.source == "both"
            let me = me
            // Twice the most Home shows: subtitles and film descriptions are left out of these
            async let recent = c.recent(limit: 60)
            async let due = Self.unless(!Page.due.isOpen(to: me)) { try await c.deadlines(days: days, past: 0) }
            async let groups = Self.unless(!Page.review.isOpen(to: me)) { try await Self.waiting(from: c, session.config) }
            async let side = Self.unless(me?.isLimited == true) { try await c.sidebar() }
            async let drives = Self.unless(me?.runsIt == false) { try await c.drives() }
            async let integrity = Self.unless(me?.runsIt == false) { try await c.integrity() }
            async let library = Self.unless(hidden.contains(.going)) { try await c.library() }
            async let photos = Self.unless(!Page.photos.isOpen(to: me) || hidden.contains(.photos)) { await Self.photos(from: c, feed, orItsOwn: either) }
            let home = try await Home(due: due ?? [], recent: recent, sidebar: side, review: groups ?? SuggestionGroups(total: 0, groups: []),
                                      drives: drives, integrity: integrity, going: library?.going ?? [], photos: photos ?? [])
            // Left part-way (another tab, a card tapped): the cards that hadn't answered would
            // read as empty. A load that was cut short changes nothing.
            try Task.checkCancellation()
            return home
        }
        // Not after a load that found nobody there: that would only be asked again. It goes on by
        // itself, so Home can be left, and pulled down, without waiting for a big file.
        if !session.away { Offline.shared.refreshNowAndThen(for: session) }
    }

    /// What a request brought back, or nothing when it failed or wasn't made.
    private nonisolated static func unless<T: Sendable>(_ skip: Bool, _ ask: @Sendable () async throws -> T) async -> T? {
        skip ? nil : try? await ask()
    }

    /// What waits for a yes, as far as this account is shown it. Where the NAS counts other people's files with it,
    /// Review has nothing for what Home says is waiting: there it's counted from the list. The NAS cuts that to the
    /// most it's asked for before it leaves those files out, so a short list by itself isn't all there is.
    nonisolated static func waiting(from c: NasbyClient, _ config: ServerConfig?) async throws -> SuggestionGroups {
        let counted = try await c.suggestionGroups(), most = 500
        guard config?.countsOthersFiles == true, (1...most).contains(counted.total), let rows = try? await c.suggestions(limit: most) else { return counted }
        return counted.kept(to: rows)
    }

    /// The newest photos, asked for as Photos asks for its first page, so no picture stands here that
    /// isn't there. Immich gets a few seconds: with its machine off the NAS waits half a minute on it,
    /// and Home shouldn't sit on its spinner for one card. `orItsOwn` then takes the pictures among the
    /// NAS's own files.
    nonisolated static func photos(from c: NasbyClient, _ feed: PhotoFeed, orItsOwn: Bool) async -> [Shot] {
        var feed = feed
        if !feed.nas {
            // The NAS answers at once, with an error, when Immich refuses it: that falls back as a slow one does
            let asked = feed
            if let page = try? await Session.within(4, { try await Self.newest(from: c, asked) }) { return page }
            guard orItsOwn else { return [] }
            feed.nas = true
        }
        return (try? await newest(from: c, feed)) ?? []
    }

    /// How many pages Home asks for at most, to find one with photos on it.
    nonisolated static let pagesTried = 10

    /// The first page that has anything on it. One can come with nothing to show and still name the
    /// next: all of it left out by this account's options, or, right after a big copy from a phone,
    /// all of it the short videos of Live Photos, which are no pictures of their own. Photos asks on
    /// by itself then, and so does Home: for the page the NAS names, so nothing is skipped or comes
    /// twice, and not for ever, since every other card waits for this one.
    nonisolated static func newest(from c: NasbyClient, _ feed: PhotoFeed) async throws -> [Shot] {
        var page = 1
        for _ in 0..<pagesTried {
            let got = try await c.shots(feed, page: page)
            // A next page that isn't further on would go round for ever: that's the end, as in Photos
            guard got.shots.isEmpty, let next = got.next, next > page else { return got.shots }
            page = next
        }
        return []
    }
}

// MARK: - The pieces

/// Everything that waits for the person, as one card in their color across the top of Home, as on the web:
/// a hold on the off-site copies first, in red and never folded away, then what's waiting for a yes and the
/// PDFs that want a password. A row's button is on the row; a tap on its words opens what's behind it.
struct NeedsYou: View {
    enum Row: Equatable { case hold, review, locked }

    /// The rows there are, in their order. `leads` is the rule for Review: something waits, and Review is first among the cards.
    nonisolated static func rows(hold: Bool, leads: Bool, locked: Int) -> [Row] {
        [hold ? Row.hold : nil, leads ? .review : nil, locked > 0 ? .locked : nil].compactMap { $0 }
    }

    /// "128 files are waiting for your yes"
    nonisolated static func waiting(_ n: Int) -> String {
        "\(n.formatted()) \(n == 1 ? "file is" : "files are") waiting for your yes"
    }

    var rows: [Row]
    var hold: Changes.Hold?
    var review: SuggestionGroups
    var locked: [LockedPdf]
    var carryingOn: Bool
    var skipping: Bool
    var me: Me?
    var carryOn: () -> Void
    var skip: () -> Void

    /// Closed at first, every time.
    @State private var open: [Row] = []
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        // One row says it by itself. A hold keeps its room: it's a card of its own inside.
        let isAlone = rows.count == 1
        return VStack(alignment: .leading, spacing: 8) {
            if !isAlone {
                Text("Needs you · \(rows.count)")
                    .font(.headline)
                    .accessibilityAddTraits(.isHeader)
            }
            ForEach(rows, id: \.self) { row in
                if row != rows.first, row != .hold { Theme.shared.accentInk.opacity(0.25).frame(height: 1) }
                switch row {
                case .hold:
                    if let hold {
                        HoldNotice(hold: hold, busy: carryingOn, me: me, carryOn: carryOn) {
                            TextLink("See what changed", to: Page.activity.route, small: true)
                        }
                        .overlay(RoundedRectangle(cornerRadius: Theme.corner, style: .continuous).fill(Theme.warn.opacity(0.08)).allowsHitTesting(false))
                        .foregroundStyle(Theme.ink)
                    }
                case .review: reviewRow
                case .locked: lockedRow
                }
            }
        }
        .foregroundStyle(Theme.shared.accentInk)
        .padding(.horizontal, Space.shared.isTight ? 14 : 18)
        .padding(.vertical, isAlone && rows != [.hold] ? 8 : Space.shared.isTight ? 12 : 16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Theme.shared.fill, in: RoundedRectangle(cornerRadius: Theme.corner, style: .continuous))
        .accessibilityElement(children: .contain)
        .accessibilityLabel(isAlone ? "Needs you" : "")
        .accessibilityIdentifier("needsYou")
    }

    /// The words, which open what's behind them, and the row's button: beside them, or under them with the largest type.
    private func line(_ row: Row, icon: String, words: String, @ViewBuilder button: () -> some View) -> some View {
        let isOpen = open.contains(row)
        let layout = typeSize.isAccessibilitySize ? AnyLayout(VStackLayout(alignment: .leading, spacing: 6)) : AnyLayout(HStackLayout(spacing: 10))
        return layout {
            Button {
                withAnimation(.snappy(duration: 0.25)) {
                    if isOpen { open.removeAll { $0 == row } } else { open.append(row) }
                }
            } label: {
                HStack(spacing: 10) {
                    Image(systemName: icon).iconColumn(24).accessibilityHidden(true)
                    Text(words).font(.subheadline.weight(.semibold)).multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                    Image(systemName: isOpen ? "chevron.up" : "chevron.down").font(.caption2.weight(.bold)).accessibilityHidden(true)
                    Spacer(minLength: 0)
                }
                .frame(minHeight: 44)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityValue(isOpen ? "Open" : "Closed")
            button()
        }
    }

    private var reviewRow: some View {
        let isOne = review.total == 1
        return VStack(alignment: .leading, spacing: 0) {
            line(.review, icon: "tray.full", words: Self.waiting(review.total)) {
                NavigationLink(value: Page.review.route) {
                    NeedsButton.Face(title: isOne ? "Review it" : "Review them", filled: true)
                }
                .buttonStyle(.plain)
                .accessibilityIdentifier("reviewCount")
            }
            if open.contains(.review) {
                Text("Nasby worked out where \(isOne ? "it belongs" : "they belong"). Nothing moves until you approve it.")
                    .font(.footnote).fixedSize(horizontal: false, vertical: true).padding(.bottom, 4)
                ForEach(Array(review.groups.prefix(4)), id: \.self) { group in
                    NavigationLink(value: Route.reviewGroup(group.key ?? "")) {
                        let stacked = typeSize.isAccessibilitySize
                        let layout = stacked ? AnyLayout(VStackLayout(alignment: .leading, spacing: 2)) : AnyLayout(HStackLayout(spacing: 12))
                        layout {
                            Text(group.key?.isEmpty == false ? group.key! : "(top folder)")
                                .lineLimit(stacked ? 3 : 1).truncationMode(.middle).multilineTextAlignment(.leading)
                            if !stacked { Spacer(minLength: 0) }
                            Text(group.n.formatted()).fontWeight(.semibold).monospacedDigit().lineLimit(1).layoutPriority(1)
                        }
                        .font(.subheadline)
                        .padding(.vertical, 8)
                        .frame(maxWidth: .infinity, minHeight: 40, alignment: .leading)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                }
            }
        }
    }

    private var lockedRow: some View {
        VStack(alignment: .leading, spacing: 0) {
            line(.locked, icon: "lock.doc", words: LockedPdfs.title(locked.count)) {
                LockedPdfs.SkipButton(files: locked, busy: skipping, skip: skip)
            }
            if open.contains(.locked) { LockedPdfs.HomeNames(files: locked) }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("lockedPdfs")
    }
}

/// A button on the card that waits for the person: its ink on the card's color, or the other way round.
struct NeedsButton: ButtonStyle {
    struct Face: View {
        var title: String
        var filled: Bool

        var body: some View {
            Text(title).font(.subheadline.weight(.semibold))
                .multilineTextAlignment(.center)
                .padding(.horizontal, 14).padding(.vertical, 6).frame(minHeight: 34)
                .foregroundStyle(filled ? Theme.shared.fill : Theme.shared.accentInk)
                .background(filled ? Theme.shared.accentInk : .clear, in: Capsule())
                .overlay(Capsule().strokeBorder(Theme.shared.accentInk.opacity(filled ? 0 : 0.6)))
                .frame(minHeight: 44)
                .contentShape(Rectangle())
                .fixedSize(horizontal: true, vertical: false)
        }
    }

    func makeBody(configuration: Configuration) -> some View {
        configuration.label.opacity(configuration.isPressed ? 0.6 : 1)
    }
}

/// What takes the NAS's space, as one bar: a piece for each sort of file, what else is used and what's free.
struct SpaceBar: View {
    var shares: [Insight.Analytics.Share]
    var disk: DiskSpace?
    @Environment(\.dynamicTypeSize) private var typeSize

    /// A stretch of the bar.
    struct Piece: Equatable {
        enum Sort: Equatable { case kind, unindexed, free }
        var sort = Sort.kind
        var label: String
        var bytes: Int64
    }

    /// What there is to draw.
    enum Plan: Equatable {
        /// No kinds are known: only how full the disk is.
        case meter
        /// The bar is the whole disk.
        case disk([Piece])
        /// The bar is only about the kinds: no disk is known, or they add up to more than it says is used, as with files on
        /// several volumes.
        case kinds([Piece])
    }

    nonisolated static func plan(_ shares: [Insight.Analytics.Share], disk: DiskSpace?) -> Plan {
        var pieces = shares.filter { $0.bytes > 0 }.map { Piece(label: $0.label, bytes: $0.bytes) }
        guard !pieces.isEmpty else { return .meter }
        let sum = pieces.reduce(0) { $0 + $1.bytes }
        guard let disk, disk.total > 0, sum <= disk.used else { return .kinds(pieces) }
        // A sliver of what isn't indexed would only be noise
        let rest = disk.used - sum
        if Double(rest) > Double(disk.used) / 100 { pieces.append(Piece(sort: .unindexed, label: "Not indexed", bytes: rest)) }
        if disk.total > disk.used { pieces.append(Piece(sort: .free, label: "Free", bytes: disk.total - disk.used)) }
        return .disk(pieces)
    }

    /// How wide each piece is on a bar this wide: its share of `whole`, and never too thin to see. What the thin ones
    /// gain comes off the others.
    nonisolated static func widths(_ bytes: [Int64], of whole: Int64, in width: CGFloat, least: CGFloat = 3, gap: CGFloat = 2) -> [CGFloat] {
        guard whole > 0 else { return bytes.map { _ in 0 } }
        let room = max(0, width - gap * CGFloat(max(0, bytes.count - 1)))
        let widths = bytes.map { max(least, room * CGFloat(Double($0) / Double(whole))) }
        let over = widths.reduce(0, +) - room, spare = widths.reduce(0) { $0 + $1 - least }
        guard over > 0, spare > 0 else { return widths }
        return widths.map { $0 - ($0 - least) * min(1, over / spare) }
    }

    var body: some View {
        // Words this large don't fit around a bar: there it's a plain list
        let plan = typeSize.isAccessibilitySize ? .meter : Self.plan(shares, disk: disk)
        VStack(alignment: .leading, spacing: 12) {
            switch plan {
            case .meter:
                if typeSize.isAccessibilitySize, !shares.isEmpty { list }
                if let disk { meter(disk) }
            case .disk(let pieces):
                if let disk {
                    VStack(alignment: .leading, spacing: 8) {
                        heading(disk)
                        bar(pieces, of: disk.total)
                        legend(pieces)
                    }
                    .modifier(Spoken(words: used(disk) + ". " + Self.said(shares, pieces)))
                }
            case .kinds(let pieces):
                VStack(alignment: .leading, spacing: 8) {
                    bar(pieces, of: pieces.reduce(0) { $0 + $1.bytes })
                    legend(pieces)
                }
                .modifier(Spoken(words: Self.said(shares, pieces)))
                if let disk { meter(disk) }
            }
        }
    }

    /// Every sort with its size, and what isn't indexed where the bar shows it.
    nonisolated static func said(_ shares: [Insight.Analytics.Share], _ pieces: [Piece]) -> String {
        let all = shares.map { "\($0.label) \(Words.size($0.bytes) ?? "")" }
            + pieces.filter { $0.sort == .unindexed }.map { "\($0.label) \(Words.size($0.bytes) ?? "")" }
        return "Space by kind of file: " + all.joined(separator: ", ")
    }

    private struct Spoken: ViewModifier {
        var words: String

        func body(content: Content) -> some View {
            content.accessibilityElement(children: .ignore).accessibilityLabel(words).accessibilityIdentifier("spaceBars")
        }
    }

    private var list: some View {
        VStack(spacing: 8) {
            ForEach(shares) { one in
                HStack {
                    Text(one.label).foregroundStyle(Theme.muted)
                    Spacer(minLength: 8)
                    Text(Words.size(one.bytes) ?? "").foregroundStyle(Theme.ink).monospacedDigit()
                }
            }
        }
        .font(.footnote)
        .modifier(Spoken(words: Self.said(shares, [])))
    }

    private func used(_ disk: DiskSpace) -> String {
        "Storage: \(Words.size(disk.used) ?? "") used of \(Words.size(disk.total) ?? "")"
    }

    private func heading(_ disk: DiskSpace) -> some View {
        HStack {
            Text("Storage").font(.footnote.weight(.medium)).foregroundStyle(Theme.ink)
            Spacer(minLength: 8)
            Text("\(Words.size(disk.used) ?? "") of \(Words.size(disk.total) ?? "")").font(.footnote).foregroundStyle(Theme.muted)
        }
    }

    private func meter(_ disk: DiskSpace) -> some View {
        VStack(spacing: 7) {
            heading(disk)
            Meter(share: Double(disk.used) / Double(disk.total))
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel(used(disk))
    }

    private func bar(_ pieces: [Piece], of whole: Int64) -> some View {
        GeometryReader { room in
            let widths = Self.widths(pieces.map(\.bytes), of: whole, in: room.size.width)
            HStack(spacing: 2) {
                ForEach(Array(zip(pieces, widths).enumerated()), id: \.offset) { _, one in
                    color(one.0).frame(width: one.1)
                }
            }
        }
        .frame(height: 12)
        .clipShape(Capsule())
    }

    private func legend(_ pieces: [Piece]) -> some View {
        Flow(spacing: 12, lineSpacing: 6) {
            ForEach(pieces.filter { $0.sort != .free }, id: \.label) { one in
                HStack(spacing: 5) {
                    Circle().fill(color(one)).frame(width: 9, height: 9)
                    Text(one.label).foregroundStyle(Theme.ink)
                    Text(Words.size(one.bytes) ?? "").foregroundStyle(Theme.muted).monospacedDigit()
                }
                .lineLimit(1)
            }
        }
        .font(.caption)
    }

    /// The web app's own chart colors.
    private func color(_ piece: Piece) -> Color {
        switch piece.sort {
        case .unindexed: Theme.muted.opacity(0.45)
        case .free: Theme.line
        case .kind:
            switch piece.label {
            case "Photos": Color(light: 0x257de0, dark: 0x338ced)
            case "Videos": Color(light: 0xf47230, dark: 0xe76624)
            case "Music": Color(light: 0x00b894, dark: 0x00a888)
            case "Papers": Color(light: 0xf2a600, dark: 0xd28e05)
            default: Color(light: 0xee7fac, dark: 0xe24d8b)
            }
        }
    }
}

/// How full the NAS is, whether it's backed up, and how its drives and files are. Leads to Status,
/// for whoever runs Nasby, whose page that is.
private struct StorageCard: View {
    var side: Sidebar
    var drives: DriveHealth?
    var integrity: Integrity?
    var space: [Insight.Analytics.Share] = []
    var leads = true

    private var ailing: Int { drives?.drives.filter { $0.status != "ok" }.count ?? 0 }
    private var damaged: Int { integrity?.issues.count ?? 0 }
    private var unchecked: Bool { drives.map(StatusView.isUnchecked) ?? false }

    var body: some View {
        TitledCard(title: "Storage & backups", to: leads ? Page.status.route : nil, warn: ailing > 0 || damaged > 0 || unchecked) {
            VStack(alignment: .leading, spacing: 12) {
                #if os(macOS)
                MacSpace(shares: space, disk: side.disk.flatMap { $0.total > 0 ? $0 : nil })
                #else
                SpaceBar(shares: space, disk: side.disk.flatMap { $0.total > 0 ? $0 : nil })
                #endif
                line(side.backup.isBad ? "icloud.slash" : "icloud") {
                    Text(side.backup.label).foregroundStyle(side.backup.isBad ? Theme.warn : Theme.ink)
                    Spacer(minLength: 6)
                    if let check = side.backup.verified {
                        if check.ok { Chip(text: "restore checked") } else { ToneChip(text: "restore check failed", tone: .over) }
                    }
                }
                if let drives, !drives.drives.isEmpty {
                    line("internaldrive") {
                        if ailing > 0 {
                            Text(ailing == 1 ? "1 drive needs attention" : "\(ailing) drives need attention")
                                .fontWeight(.semibold).foregroundStyle(Theme.warn)
                        } else if unchecked {
                            Text("Drives aren't being checked").fontWeight(.semibold).foregroundStyle(Theme.warn)
                        } else {
                            Text(drives.drives.count == 1 ? "1 drive healthy" : "\(drives.drives.count) drives healthy").foregroundStyle(Theme.ink)
                        }
                        Spacer(minLength: 0)
                    }
                } else if let note = drives?.note, !note.isEmpty {
                    line("internaldrive") { Text(note).foregroundStyle(Theme.muted); Spacer(minLength: 0) }
                }
                if damaged > 0 {
                    line("exclamationmark.shield") {
                        Text(Integrity.found(integrity?.issues ?? []))
                            .fontWeight(.semibold).foregroundStyle(Theme.warn)
                        Spacer(minLength: 0)
                    }
                }
            }
        }
        .accessibilityIdentifier("storageCard")
    }

    private func line(_ icon: String, @ViewBuilder _ words: () -> some View) -> some View {
        HStack(spacing: 10) {
            Image(systemName: icon).font(.subheadline).foregroundStyle(Theme.muted).iconColumn(22).accessibilityHidden(true)
            words()
        }
        .font(.footnote)
        .accessibilityElement(children: .combine)
    }
}

/// Home's buttons, as one block: the sections, adding and settings. They stand closer together than iOS puts buttons of
/// one group, so that the greeting beside them has its place on a folded iPhone Duo too.
struct HomeBlock: View {
    @Binding var adding: Adding?
    @Environment(Session.self) private var session
    @State private var prefs = Prefs.shared

    var body: some View {
        HStack(spacing: 0) {
            if !prefs.isTab(.menu) {
                NavigationLink(value: Page.menu.route) { icon(Page.menu.title, Page.menu.icon) }
                    .accessibilityIdentifier("menu")
            }
            // Not for an account that may add nothing anywhere
            if let place = session.placeToAdd(session.config?.inbox ?? "your NAS") {
                Menu {
                    Section("Add to \(place)") { AddMenu(adding: $adding) }
                } label: {
                    icon("Add", "plus")
                }
            }
            NavigationLink(value: Route.settings) { icon("Settings", "gearshape") }
                .accessibilityIdentifier("settings")
        }
        .buttonStyle(.borderless)
        .tint(Theme.shared.accent)
        .background {
            // From iOS 26 on, the bar lays its own glass under them
            if #unavailable(iOS 26.0) {
                Capsule().fill(Theme.card).overlay { Capsule().stroke(Theme.line) }.padding(.vertical, 3)
            }
        }
    }

    private func icon(_ title: String, _ name: String) -> some View {
        Image(systemName: name)
            .font(.system(size: 18, weight: .medium))
            .frame(width: 42, height: 44)
            .contentShape(Rectangle())
            .accessibilityLabel(title)
            .accessibilityShowsLargeContentViewer { Label(title, systemImage: name) }
    }
}

/// Home's heading, in the bar at the top right beside its buttons: the squid, the greeting with the account's name and the
/// day, or whose NAS this is for somebody who'd rather not be greeted.
struct HomeHeading: View {
    var greets: Bool
    /// The account's first name, where the NAS has one.
    var name: String?
    var address: String
    var now = Date.now
    @Environment(\.horizontalSizeClass) private var across
    @Environment(\.verticalSizeClass) private var height

    /// A foldable's inner screen has room for larger letters and the whole date.
    private var roomy: Bool { across == .regular && height == .regular }
    private var hello: String { HomeView.greeting(at: now) }
    private var day: String { now.formatted(.dateTime.weekday(.wide).month(roomy ? .wide : .abbreviated).day()) }
    private var title: String { greets ? name.map { "\(hello), \($0)" } ?? hello : "Nasby" }
    private var under: String { greets ? day : address }

    var body: some View {
        // All of it where there's room. Where there isn't, the letters are a little smaller, then the name goes under the
        // greeting, and beside the clock of a folded iPhone Duo the squid goes too.
        ViewThatFits(in: .horizontal) {
            marked { lines(title, under) }
            marked { lines(title, under, small: true) }
            if greets, let name {
                marked { stacked(name) }
                stacked(name)
            } else {
                lines(title, under, small: true)
            }
        }
        .lineLimit(1)
        .minimumScaleFactor(0.75)
        .dynamicTypeSize(...DynamicTypeSize.xLarge)              // the bar doesn't grow with the type: hold it to see it large
        // It takes what's free in the bar and stands at the left of it. It asks for little: the bar leaves a heading out
        // altogether when it asks for more than there is.
        .frame(idealWidth: 60, maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(title), \(under)")
        .accessibilityAddTraits(.isHeader)
        .accessibilityShowsLargeContentViewer { Text("\(title)\n\(under)") }
    }

    private func marked(@ViewBuilder _ words: () -> some View) -> some View {
        HStack(spacing: roomy ? 11 : 9) {
            Mark(size: roomy ? 40 : 32)
            words()
        }
    }

    private func lines(_ first: String, _ second: String, small: Bool = false) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            Text(first).font(small ? .subheadline.weight(.semibold) : roomy ? .title3.weight(.bold) : .headline).foregroundStyle(Theme.ink)
            Text(second).font(roomy ? .footnote : .caption).foregroundStyle(Theme.muted).truncationMode(.middle)
        }
    }

    private func stacked(_ name: String) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            Text(hello).font(.caption).foregroundStyle(Theme.muted)
            Text(name).font(.headline).foregroundStyle(Theme.ink)
        }
    }
}
