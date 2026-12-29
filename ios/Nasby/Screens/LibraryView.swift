import SwiftUI

/// What the Library shows: all of it, or one shelf. Each goes by the name the web app keeps its own
/// "open on" choice under.
enum LibraryTab: String, CaseIterable, Identifiable, OptionValue {
    case home, movies, shows, books, audiobooks

    static let shelves: [LibraryTab] = [.movies, .shows, .books, .audiobooks]

    var id: String { rawValue }

    var title: String {
        switch self {
        case .home: "All"
        case .movies: "Movies"
        case .shows: "TV shows"
        case .books: "Books"
        case .audiobooks: "Audiobooks"
        }
    }

    /// Over the newest of a shelf, on the first page.
    var newest: String { self == .shows ? "New in TV" : "New in \(title)" }

    var icon: String {
        switch self {
        case .home: "books.vertical"
        case .movies: "film"
        case .shows: "tv"
        case .books: "book"
        case .audiobooks: "headphones"
        }
    }

    /// What stands in the search field.
    var search: String {
        switch self {
        case .home: "Search movies & books"
        case .shows: "Search TV shows"
        default: "Search \(title.lowercased())"
        }
    }
}

/// Movies, shows, books, audiobooks and music, by title rather than by file: what's new on each shelf,
/// or one shelf whole, to look through by name, genre or how new. It opens on the one the account's
/// options say.
struct LibraryView: View {
    @Environment(Session.self) private var session
    @Environment(Router.self) private var router: Router?
    @Environment(\.dynamicTypeSize) private var typeSize
    /// One shelf on a page of its own. Nil is the Library itself, with a tab for each.
    var shelf: LibTab?
    @AccountOption("library.tab") private var opensOn: LibraryTab
    /// One order for every shelf, as the web app keeps one.
    @AccountOption("library.sort") private var saved: String
    /// The shelf that's shown, once another was tapped.
    @State private var tapped: LibraryTab?
    /// An order that's only for this visit.
    @State private var picked: String?
    @State private var text = ""
    /// The bar has the tabs. Where they don't fit in it, they're a row on the page.
    @State private var barHasTabs = false
    @State private var genre = ""
    @State private var front: Loaded<Front> = .waiting
    @State private var found: Loaded<Found> = .waiting
    @State private var list: Loaded<LibList> = .waiting
    @State private var round = Round()
    @State private var said: Said?
    /// What's gone on with from "Carry on".
    @State private var desk = GoingDesk()
    /// Bigger type gets wider covers: under a narrow one a name is cut to a few letters.
    @ScaledMetric(relativeTo: .caption) private var coverWidth: CGFloat = 104
    @ScaledMetric(relativeTo: .subheadline) private var albumWidth: CGFloat = 120
    /// A strip's posters where there's room to spare: see `posterWidth`.
    @ScaledMetric(relativeTo: .caption) private var roomyWidth: CGFloat = 118

    /// The first page: what's new, and the newest albums.
    private struct Front {
        var library: Library
        var showsTMDB: Bool
        /// Why no posters come, in the NAS's words.
        var trouble: String?
        var albums: [Album]
    }

    /// What has the words that were typed, on every shelf.
    private struct Found {
        var cards: [LibraryTab: [LibCard]]
        var albums: [Album]

        var isEmpty: Bool { albums.isEmpty && cards.values.allSatisfy(\.isEmpty) }
    }

    init(shelf: LibTab? = nil) {
        self.shelf = shelf
        _picked = State(initialValue: shelf?.sort)
    }

    private var tab: LibraryTab { shelf.flatMap { LibraryTab(rawValue: $0.tab) } ?? tapped ?? opensOn }
    /// The words as the NAS takes them: a hundred letters at the most.
    private var query: String { String(text.trimmingCharacters(in: .whitespacesAndNewlines).prefix(100)) }
    private var sort: String { LibraryListView.order(picked: picked, saved: saved, on: tab.rawValue) }
    /// The owner can hide Music, and an account kept to some folders doesn't have it.
    private var hasMusic: Bool { Page.music.isOffered(by: session.config) }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Space.gap) {
                if shelf == nil, showsTabs, !barHasTabs || !PageBarRoom.holds(PageBarRoom.forAHeading) {
                    WordTabs(tabs: LibraryTab.allCases, tab: Binding(get: { tab }, set: { tapped = $0 }), count: count) { $0.title }
                }
                if tab != .home {
                    LoadedPart(state: list, retry: load) { shelfPane($0) }
                } else if query.isEmpty {
                    LoadedPart(state: front, retry: load) { frontPane($0) }
                } else {
                    LoadedPart(state: found, retry: load) { foundPane($0) }
                }
            }
            .padding(.horizontal, Space.edge)
            .padding(.top, 2)
            .padding(.bottom, 28)
            .pageWidth()
        }
        .keepsPlace { (list.value?.items ?? []).map(\.id) }
        .pulledDown { await load() }
        .catchesUp(load)
        .background(Theme.bg.ignoresSafeArea())
        .navigationTitle(shelf?.title ?? Page.library.title)
        .pageBar(search: BarSearch(text: $text, prompt: tab.search), roomy: shelf == nil ? PageBarRoom.forTabsAndField : PageBarRoom.forTheField) {
            if shelf == nil, showsTabs {
                BarTabs(tabs: LibraryTab.allCases, tab: Binding(get: { tab }, set: { tapped = $0 }), name: Page.library.title, fits: $barHasTabs) { $0.title }
            } else {
                BarName(name: shelf?.title ?? Page.library.title)
            }
        }
        .toolbar {
            ToolbarItemGroup(placement: .topBarTrailing) {
                // A bar that's short has them in one menu, which leaves the shelf's name its room
                let isShort = !PageBarRoom.holds(PageBarRoom.forAHeading), surprises = tab == .movies || tab == .shows
                if surprises, !isShort { surpriseMe }
                if tab == .home {
                    Button("Library options", systemImage: "slider.horizontal.3") { router?.push(.options("library")) }
                } else {
                    Menu(isShort ? "More" : "Sort", systemImage: isShort ? "ellipsis.circle" : "arrow.up.arrow.down") {
                        if surprises, isShort { surpriseMe }
                        orders
                    }
                }
            }
        }
        .opensGoing(desk)
        .said($said)
        .onChange(of: tab) { (list, genre, picked) = (.waiting, "", nil) }
        // What an earlier search found isn't shown for a moment under the next one's words
        .onChange(of: query.isEmpty) { found = .waiting }
        .task(id: [tab.rawValue, query, sort, genre]) {
            // A moment for the typing to stop, so each letter isn't its own question to the NAS
            if !query.isEmpty { try? await Task.sleep(for: .milliseconds(300)) }
            if !Task.isCancelled { await load() }
        }
    }

    // ---------------------------------------------------------------- the first page

    /// A Library with nothing in it says so, and has no use for tabs. One that hasn't been heard of
    /// yet does: they'd push the page down when they came.
    private var showsTabs: Bool { tab != .home || front.value.map { !$0.library.counts.isEmpty } ?? true }

    /// How many there are on a shelf, once the first page has said.
    private func count(_ tab: LibraryTab) -> Int? {
        guard tab != .home, let n = front.value.map({ Self.count(tab.rawValue, in: $0.library) }), n > 0 else { return nil }
        return n
    }

    @ViewBuilder private func frontPane(_ front: Front) -> some View {
        let lib = front.library
        let albums = hasMusic ? front.albums : []
        if let n = lib.found, n > 0 { foundElsewhere(n) }
        // On a wide screen a shelf with little on it shares its line with the next
        FoldedCards {
            if !lib.going.isEmpty {
                let span = Self.columns(for: lib.going.count)
                ShelfSection(title: "Carry on") {
                    // Its strip runs on past its own edges, which beside another shelf would be into that one
                    GoingShelf(going: lib.going, desk: desk, changed: load).clipShape(Rectangle().inset(by: -Self.bleed(spanning: span)))
                }
                .spansColumns(span)
            }
            ForEach(LibraryTab.shelves) { shelf in
                let new = lib.recent[shelf.rawValue] ?? []
                if !new.isEmpty {
                    // On to all of them, the newest first
                    ShelfSection(title: shelf.newest, to: LibTab(tab: shelf.rawValue, title: shelf.title, sort: "added")) { covers(new, of: shelf) }
                        .accessibilityIdentifier("shelf-\(shelf.rawValue)")
                        .spansColumns(Self.columns(for: new.count))
                }
            }
            if !albums.isEmpty {
                records("New in Music", albums).accessibilityIdentifier("shelf-music").spansColumns(Self.columns(for: albums.count))
            }
        }
        if lib.counts.isEmpty, albums.isEmpty { nothingYet }
        if lib.waiting > 0 { note(Self.waiting(lib.waiting)) }
        if let trouble = front.trouble, !trouble.isEmpty { note(trouble) }
        if front.showsTMDB, !lib.counts.isEmpty {
            // TMDB's logo and its own words, which it asks to have wherever its pictures are shown
            VStack(alignment: .leading, spacing: 4) {
                Image("TMDB").resizable().scaledToFit().frame(height: 10).accessibilityHidden(true)
                note("Some posters and descriptions come from TMDB. This product uses TMDB and the TMDB APIs but is not endorsed, certified, or otherwise approved by TMDB.")
            }
        }
    }

    private func foundElsewhere(_ n: Int) -> some View {
        let isLine = Space.shared.isTight && Space.shared.width >= 640 && !typeSize.isAccessibilitySize
        let layout = isLine ? AnyLayout(HStackLayout(spacing: 16)) : AnyLayout(Flow(spacing: 12, lineSpacing: 10))
        return layout {
            Text("Found \(Upkeep.count(n, "folder", "folders")) with movies or TV shows elsewhere on your NAS. Once \(n == 1 ? "it's" : "they're") moved, \(n == 1 ? "it shows" : "they show") up here.")
                .font(.subheadline).foregroundStyle(Theme.ink)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: isLine ? .infinity : nil, alignment: .leading)
            NavigationLink(value: Route.page(.review)) { Text("See \(n == 1 ? "it" : "them") in Review") }
                .buttonStyle(.quiet)
                .layoutPriority(1)
                .accessibilityIdentifier("libraryFound")
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .card()
    }

    /// How many columns a card takes for so many covers: two fit in one, five in two.
    nonisolated static func columns(for covers: Int) -> Int { covers <= 2 ? 1 : covers <= 5 ? 2 : .max }

    /// How far a shelf's strip runs past the page's margin, to the screen's edge. Where room counts, one that may stand beside
    /// another keeps to its own column.
    private static func bleed(spanning columns: Int) -> CGFloat { !Space.shared.isTight || columns == .max ? Space.edge : 0 }

    /// Bigger where there's room. Where there isn't, as many as fit.
    private var posterWidth: CGFloat { min(Space.shared.isTight ? coverWidth : roomyWidth, LibPoster.widest) }

    /// A strip of a shelf's covers. Hundreds, which a search for one letter can find, are only made as
    /// they're scrolled to. Each has room for a name on two lines, so that nothing jumps.
    private func covers(_ cards: [LibCard], of shelf: LibraryTab) -> some View {
        let isLong = cards.count > 30
        return Strip(bleed: Self.bleed(spanning: Self.columns(for: cards.count)), uneven: !isLong) {
            ForEach(cards) { card in
                NavigationLink(value: LibRef(tab: shelf.rawValue, id: card.id, title: card.title ?? "")) {
                    LibPoster(card: card, width: posterWidth, isLevel: true)
                }
                .buttonStyle(.plain)
            }
        }
    }

    private func records(_ title: String, _ albums: [Album]) -> some View {
        ShelfSection(title: title, to: Page.music.route) {
            Strip(bleed: Self.bleed(spanning: Self.columns(for: albums.count))) {
                ForEach(albums, id: \.self) { album in
                    NavigationLink(value: album) { AlbumCard(album: album).lineLimit(1).frame(width: min(albumWidth, LibPoster.widest)) }
                        .buttonStyle(.plain)
                }
            }
        }
    }

    private func note(_ words: String) -> some View {
        Text(words).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
    }

    nonisolated static func waiting(_ files: Int) -> String {
        "\(files.formatted()) more file\(files == 1 ? " is" : "s are") being sorted. They show up here as they're done."
    }

    /// Everything that has the words, a strip for each shelf that has any.
    @ViewBuilder private func foundPane(_ found: Found) -> some View {
        if found.isEmpty {
            EmptyNote(icon: "magnifyingglass", title: "Nothing matches", text: "Try another name.")
        }
        FoldedCards {
            ForEach(LibraryTab.shelves) { shelf in
                if let cards = found.cards[shelf], !cards.isEmpty {
                    ShelfSection(title: shelf.title, note: cards.count.formatted()) { covers(cards, of: shelf) }.spansColumns(Self.columns(for: cards.count))
                }
            }
            if !found.albums.isEmpty { records("Music", found.albums).spansColumns(Self.columns(for: found.albums.count)) }
        }
    }

    // ---------------------------------------------------------------- one shelf

    @ViewBuilder private func shelfPane(_ list: LibList) -> some View {
        if !list.genres.isEmpty { genres(list.genres) }
        if !list.items.isEmpty {
            LazyVGrid(columns: [GridItem(.adaptive(minimum: min(coverWidth, LibPoster.widest)), spacing: 12, alignment: .top)], spacing: 18) {
                ForEach(list.items) { card in
                    NavigationLink(value: LibRef(tab: tab.rawValue, id: card.id, title: card.title ?? "")) { LibPoster(card: card) }
                        .buttonStyle(.plain)
                }
            }
            .scrollTargetLayout()
        } else if !query.isEmpty || !genre.isEmpty {
            EmptyNote(icon: "magnifyingglass", title: "Nothing matches", text: "Try another name\(genre.isEmpty ? "" : " or another genre").")
        } else {
            nothingYet
        }
    }

    private func genres(_ all: [String]) -> some View {
        Strip(bleed: Space.edge, reach: 5) {
            ForEach([""] + all, id: \.self) { name in
                Button { genre = name } label: { SearchChip(text: name.isEmpty ? "Every genre" : name, on: genre == name) }
                    .buttonStyle(.plain)
                    .accessibilityAddTraits(genre == name ? .isSelected : [])
            }
        }
        .environment(\.isOnPage, true)
    }

    private var nothingYet: some View {
        EmptyNote(icon: tab.icon, title: "Nothing here yet",
                  text: tab == .home ? "Files in folders named Movies, TV Shows, Books or Audiobooks show up here by themselves."
                                     : "Files in a folder named \(LibraryListView.folder(for: tab.rawValue)) show up here by themselves.") {
            if session.config?.me.runsIt == true { TextLink("Use other folders", to: .setting("library")) }
        }
    }

    @ViewBuilder private var orders: some View {
        Picker("Sort by", selection: Binding(get: { sort }, set: order)) {
            ForEach(LibraryListView.sorts(for: tab.rawValue), id: \.key) { Text($0.name).tag($0.key) }
        }
        Button("More options…", systemImage: "slider.horizontal.3") { router?.push(.options("library")) }
    }

    private var surpriseMe: some View {
        Button("Surprise me", systemImage: "shuffle", action: surprise).disabled(list.value?.items.isEmpty != false)
    }

    private func order(by key: String) {
        if LibraryListView.isKept(key) { (saved, picked) = (key, nil) } else { picked = key }
    }

    /// The web's "Surprise me": one that hasn't been watched yet, picked for you.
    private func surprise() {
        guard let card = list.value?.items.filter({ $0.seen < $0.n }).randomElement() else { return said = Said("Everything here is watched") }
        router?.push(LibRef(tab: tab.rawValue, id: card.id, title: card.title ?? ""))
    }

    // ---------------------------------------------------------------- asking the NAS

    private func load() async {
        let (tab, query, sort, genre, hasMusic) = (tab.rawValue, query, sort, genre, hasMusic)
        if self.tab != .home {
            await session.load($list, round: $round) { try await $0.libraryList(tab, q: query, sort: sort, genre: genre) }
        } else if query.isEmpty {
            await session.load($front, round: $round) { c in
                async let library = c.libraryFront()
                async let albums = try? hasMusic ? c.recentAlbums(limit: 12) : []
                return try await Front(library: library.library, showsTMDB: library.tmdb, trouble: library.trouble, albums: albums ?? [])
            }
        } else {
            await session.load($found, round: $round) { c in
                async let movies = c.libraryList("movies", q: query)
                async let shows = c.libraryList("shows", q: query)
                async let books = c.libraryList("books", q: query)
                async let audiobooks = c.libraryList("audiobooks", q: query)
                async let albums = try? hasMusic ? c.albums(matching: query).albums : []
                return try await Found(cards: [.movies: movies.items, .shows: shows.items, .books: books.items, .audiobooks: audiobooks.items],
                                       albums: albums ?? [])
            }
        }
    }

    nonisolated static func count(_ tab: String, in lib: Library) -> Int {
        switch tab {
        case "movies": lib.counts.movies
        case "shows": lib.counts.shows
        case "books": lib.counts.books
        default: lib.counts.audiobooks
        }
    }

    nonisolated static func tab(for kind: String) -> String {
        switch kind {
        case "movie": "movies"
        case "episode", "show": "shows"
        case "audiobook": "audiobooks"
        default: "books"
        }
    }
}

/// A shelf straight on the page: its name, the door to all of it on the same line, and what's on it.
private struct ShelfSection<Link: Hashable, Content: View>: View {
    var title: String
    /// How many there are.
    var note: String?
    var to: Link?
    @ViewBuilder var content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if let to {
                NavigationLink(value: to) { head(leads: true) }.buttonStyle(.plain)
            } else {
                head(leads: false)
            }
            content
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func head(leads: Bool) -> some View {
        HStack(spacing: 6) {
            Text(title).font(.headline).foregroundStyle(Theme.ink)
            Spacer(minLength: 8)
            if let note { Text(note).font(.footnote).foregroundStyle(Theme.muted) }
            if leads { Chevron() }
        }
        .frame(minHeight: 44)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
    }
}

extension ShelfSection where Link == Route {
    /// A shelf whose name leads nowhere.
    init(title: String, note: String? = nil, @ViewBuilder content: () -> Content) {
        self.init(title: title, note: note, to: nil, content: content)
    }
}

extension Library.Counts {
    var isEmpty: Bool { movies + shows + books + audiobooks == 0 }
}

/// One shelf on a page of its own, as the first page's headings open it.
struct LibraryListView: View {
    var tab: LibTab

    var body: some View { LibraryView(shelf: tab) }

    /// The ways to order a shelf: the web app's, with an author for what's written and a rating for what's filmed.
    nonisolated static func sorts(for tab: String) -> [(key: String, name: String)] {
        [("title", "Title"), ("added", "Newest here"), ("year", "Year"),
         tab == "books" || tab == "audiobooks" ? ("author", "Author") : ("rating", "Rating")]
    }

    /// Whether the account's option holds this order: the same for every shelf, so not the author or
    /// the rating, which only some have. Those are for the visit.
    nonisolated static func isKept(_ sort: String) -> Bool { ["title", "added", "year"].contains(sort) }

    /// The order a shelf is shown in: what was picked on this visit, or else the account's option.
    /// One this shelf doesn't have ("Author" means nothing to a shelf of films) is passed over.
    nonisolated static func order(picked: String?, saved: String, on tab: String) -> String {
        let all = sorts(for: tab).map(\.key)
        return [picked, saved].compactMap { $0 }.first(where: all.contains) ?? "title"
    }

    nonisolated static func folder(for tab: String) -> String {
        switch tab {
        case "movies": "Movies"
        case "shows": "TV Shows"
        case "books": "Books"
        default: "Audiobooks"
        }
    }
}

/// A shelf to open on a page of its own, in an order of its own when the way there promised one.
struct LibTab: Hashable { var tab: String; var title: String; var sort: String? = nil }
struct LibRef: Hashable { var tab: String; var id: Int; var title: String }

extension LibCard {
    /// An audiobook's cover is square, as a record's is; everything else is a poster.
    var isSquare: Bool { kind == "audiobook" }

    var icon: String {
        switch kind {
        case "book": "book"
        case "audiobook": "headphones"
        case "show": "tv"
        default: "film"
        }
    }

    /// The line under the name, as the web app writes it: a show's episodes, a film's year and
    /// length, a book's author.
    var detail: String {
        switch kind {
        case "show": Upkeep.count(n, "episode", "episodes")
        case "movie": [year.map(String.init), Words.length(duration)].compactMap { $0 }.joined(separator: " · ")
        default: author?.nilIfEmpty ?? year.map(String.init) ?? ""
        }
    }

    /// All of it watched, read or heard.
    var isFinished: Bool { n > 0 && seen >= n }

    /// Episodes still to watch, for a show that's been started.
    var left: Int? { kind == "show" && seen > 0 && seen < n ? n - seen : nil }
}

/// What a cover shows while its picture is on the way, and when there isn't one.
struct CoverBlank: View {
    var icon: String
    var big = true

    var body: some View {
        ZStack {
            Theme.field
            Image(systemName: icon).font(big ? .title : .title3).foregroundStyle(Theme.muted)
        }
    }
}

/// A cover or a still from the NAS, over `CoverBlank`. One the NAS marked sensitive is drawn under
/// the veil a file's square has, as this account chose in Photos' options. Not with Photos' "tap to
/// show": a tap on one here opens the film or plays it, as on the web.
struct LibCover: View {
    @Environment(Session.self) private var session
    var url: URL?
    var icon: String
    var big = true
    /// The NAS marked the picture sensitive. Nil from an older NAS, which doesn't say.
    var sensitive: Bool?
    /// The picture's shorter side, for how much it's blurred and how big the mark on it is.
    var size: CGFloat?
    /// The mark on a blurred picture. Off where something else stands in its middle, a round to play it by.
    var eye = true
    /// For a PDF's first page, which the NAS draws when it has no picture of it yet: see `Pictures.image`.
    var oneAtATime = false
    /// On the title's own page a tap on a blurred cover shows it, as in Photos. On a shelf it opens the title.
    var opens = false
    /// The NAS was asked for the picture and had none.
    @State private var missed = false
    /// It was tapped, to see it. It begins so only in the tests.
    @State var tapped = false

    var body: some View {
        let mode = session.config?.sensitiveMode ?? .blur, hides = Self.hides(sensitive, mode: mode, missed: missed, tapped: tapped)
        RemoteImage(url: url, oneAtATime: oneAtATime, missed: $missed) { CoverBlank(icon: icon, big: big) }
            .veiled(hides, size: size)
            .overlay { if hides, eye { VeilMark(size: size) } }
            .contentShape(Rectangle())
            .gesture(TapGesture().onEnded { tapped = true }, isEnabled: opens && hides)
            .coveredWhenPutAway(mode.unveils(sensitive, tapped: tapped))
    }

    /// Whether the picture is drawn blurred: one the NAS marked, unless the account shows those. Not
    /// where the NAS had no picture to give, as it has none for an account that hides them: the blank
    /// stands as it is. An older NAS marks none, and its covers are drawn as they come.
    nonisolated static func hides(_ sensitive: Bool?, mode: SensitiveMode, missed: Bool, tapped: Bool = false) -> Bool {
        !missed && mode.veils(sensitive, tapped: tapped)
    }
}

struct LibPoster: View {
    @Environment(Session.self) private var session
    @Environment(\.dynamicTypeSize) private var typeSize
    var card: LibCard
    /// Nil fills the width it's given (a grid's cell).
    var width: CGFloat?
    /// As tall as every other, whether its name takes one line or two.
    var isLevel = false

    /// As wide as big type makes a cover on a strip: some of the next one still shows beside it, so
    /// the strip is seen to go on.
    static let widest: CGFloat = 220

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: 10, style: .continuous)
        // In a grid the largest type may take more lines. On a strip a poster is as tall as the others.
        let wraps = width == nil && typeSize.isAccessibilitySize
        VStack(alignment: .leading, spacing: 4) {
            Color.clear
                .aspectRatio(card.isSquare ? 1 : 2 / 3, contentMode: .fit)
                // A PDF's cover is its first page, which the NAS draws when it has no picture of it yet
                .overlay {
                    LibCover(url: session.client?.libraryCoverURL(card.cover), icon: card.icon, sensitive: card.sensitive, size: width,
                             oneAtATime: card.kind == "book")
                }
                .frame(width: width)
                .clipShape(shape)
                .overlay(shape.strokeBorder(Theme.line.opacity(0.8)))
                .overlay(alignment: .topTrailing) { badge }
                .contentShape(Rectangle())          // a filled picture is wider than its frame; a tap outside isn't this poster's
                .accessibilityHidden(true)
            ZStack(alignment: .topLeading) {
                // On a strip the room is kept under the words, so the year stands right under a short name
                if isLevel { words("A\nA", "A", wraps: false).hidden().accessibilityHidden(true) }
                words(card.title ?? "Untitled", card.detail, wraps: wraps)
            }
        }
        .frame(width: width, alignment: .leading)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
        .accessibilityValue(card.isFinished ? "Finished" : card.left.map { "\($0) left" } ?? "")
    }

    private func words(_ title: String, _ detail: String, wraps: Bool) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title).font(.caption.weight(.medium)).foregroundStyle(Theme.ink).lineLimit(wraps ? 4 : 2)
            if !detail.isEmpty { Text(detail).font(.caption2).foregroundStyle(Theme.muted).lineLimit(wraps ? 2 : 1) }
        }
    }

    /// The web's corner marks: a tick once it's finished, the number left of a show that's under way.
    @ViewBuilder private var badge: some View {
        if card.isFinished {
            Image(systemName: "checkmark")
                .font(.caption2.weight(.bold))
                .foregroundStyle(.white)
                .frame(width: 20, height: 20)
                .background(.black.opacity(0.6), in: Circle())
                .padding(6)
        } else if let left = card.left {
            Text(left.formatted())
                .font(.caption2.weight(.bold))
                .foregroundStyle(Theme.shared.accentInk)
                .padding(.horizontal, 6)
                .frame(minWidth: 20, minHeight: 20)
                .background(Theme.shared.fill, in: Capsule())
                .padding(6)
        }
    }
}

extension LibGoing {
    var ref: LibRef { LibRef(tab: LibraryView.tab(for: kind), id: id, title: series ?? title) }

    var icon: String {
        switch kind {
        case "audiobook": "headphones"
        case "book": "book"
        default: "film"
        }
    }

    /// How far along, from 0 to 1. A book's place is kept as that already; anything played needs its length.
    var share: Double? {
        if kind == "book" { return min(1, max(0, position)) }
        guard let d = duration, d > 0 else { return nil }
        return min(1, max(0, position / d))
    }

    /// "1 h 12 min left", "34% read", or "Next up" for the episode after the one just finished.
    var timeLeft: String? {
        if kind == "book" { return "\(Int((min(1, max(0, position)) * 100).rounded()))% read" }
        if position <= 0 { return "Next up" }
        guard let d = duration, d > position else { return nil }
        return Words.length(d - position).map { "\($0) left" }
    }

    /// Under the name: which episode of the show, or who wrote the book.
    var detail: String? {
        if kind == "episode", series != nil {
            let code = episode.map { e in (season ?? 0) > 0 ? "S\(season ?? 1) E\(e.formatted())" : "Special \(e.formatted())" }
            return [code, title].compactMap { $0 }.joined(separator: " · ")
        }
        return series != nil ? title : author?.nilIfEmpty
    }
}

extension String {
    var nilIfEmpty: String? { isEmpty ? nil : self }
}
