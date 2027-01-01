import SwiftUI

/// A photo or video in the grid, from Immich or from the NAS's own folders.
struct Shot: Identifiable, Hashable {
    /// Where it lives, which decides what can be asked about it and done to it.
    enum Home: Hashable {
        case immich(String)
        case nas(Int)
    }

    var id: String
    var home: Home
    var name: String
    var taken: Date?
    /// That's the day its file has. When it was taken can be another day: see `LivePlayer.learn`.
    var hasFileDay = false
    var isVideo: Bool
    var length: String?
    var thumb: URL
    var big: URL
    var play: Playable?
    /// The NAS found nudity or sex in it, or someone marked it so.
    var sensitive = false
    /// A Live Photo: Immich's id for its short clip.
    var live: String?
    /// The same for one in the NAS's own folders: the number of the short video beside it. Where a list doesn't
    /// say, the photo's own page does: see `LivePlayer.learn`.
    var liveFile: Int?
    /// On the NAS, of a photo that was edited: the edit. That's the file that's looked at, played and saved; all else is done to the photo.
    var edit: Int?
    /// The number of the file that's looked at.
    var shownFile: Int? { if case .nas(let id) = home { edit ?? id } else { nil } }
    /// The same for two copies of one picture, so a copy shows once.
    var checksum: String?
    /// Its page in Immich.
    var link: URL?
    var place: String?
    var people: [String] = []
    var camera: String?
    var lens: String?
    var settings: String?
    /// What's in the picture, in a sentence the NAS wrote.
    var caption: String?
    var dims: String?
    /// Width ÷ height as it's shown, where the NAS says.
    var ratio: Double?
    var bytes: Int64?
    /// This account's marks. Nil where the NAS doesn't say, and nothing is offered then.
    var favorite: Bool?
    var archived: Bool?
    /// On the NAS: the file itself, for its own page.
    var file: Item?
    /// In an album that somebody else shared: what it's played through, in place of `play`.
    var inAlbum: AlbumFile?

    /// A Live Photo, as far as the list it came in says.
    var isLive: Bool { live != nil || liveFile != nil }

    /// `play` with the mark the video has now: it may have been marked sensitive since the list came.
    var film: Playable? {
        switch play {
        case .file(var item):
            item.sensitive = sensitive
            return .file(item)
        case .immich(let id, let name, _): return .immich(id: id, name: name, sensitive: sensitive)
        case nil: return nil
        }
    }

    /// The file on the NAS, and where it is when only the NAS's own answer about it says so: one that Ask
    /// found comes without that.
    func file(knowing extra: PhotoFacts?) -> Item? {
        guard var file else { return nil }
        if file.path.isEmpty, let path = extra?.path { file.path = path }
        return file
    }

    /// Immich writes when a photo was taken as the clock on the wall there read, sometimes with a
    /// zone on the end that isn't the photo's. As the web app does: read the clock, drop the zone.
    static func wallClock(_ text: String?) -> Date? {
        guard var clock = text, !clock.isEmpty else { return nil }
        if clock.hasSuffix("Z") {
            clock.removeLast()
        } else if let zone = clock.range(of: #"[+-]\d\d:\d\d$"#, options: .regularExpression) {
            clock.removeSubrange(zone)
        }
        return Dates.parse(clock)
    }

    /// A screenshot, by the web's rule for a name: for accounts that keep those out of Photos.
    static func isScreenshot(_ name: String?) -> Bool {
        let name = (name ?? "").lowercased()
        return name.hasPrefix("screenshot") || name.hasPrefix("screen shot") || name.hasPrefix("scr_") || name.contains("_screenshot")
    }

    /// An address a browser can open. The NAS sends one without a host when it hasn't been told Immich's.
    static func link(_ text: String?) -> URL? {
        guard let text, let url = URL(string: text), let scheme = url.scheme?.lowercased(),
              scheme == "http" || scheme == "https", url.host?.isEmpty == false else { return nil }
        return url
    }
}

extension NasbyClient {
    func shot(_ p: Photo) -> Shot {
        var s = Shot(id: "i\(p.id)", home: .immich(p.id), name: p.name ?? "", taken: Shot.wallClock(p.taken), isVideo: p.isVideo, length: p.duration,
                     thumb: immichThumbURL(p.id, preview: false, video: p.isVideo), big: immichThumbURL(p.id, preview: true, video: p.isVideo),
                     play: p.isVideo ? .immich(id: p.id, name: p.name ?? "") : nil)
        s.sensitive = p.sensitive == true
        s.live = p.isVideo ? nil : p.live
        s.checksum = p.checksum
        s.link = Shot.link(p.url)
        s.place = p.place
        s.people = p.people ?? []
        s.camera = p.camera
        s.lens = p.lens
        s.settings = p.settings
        s.caption = p.caption
        s.dims = p.dims
        s.ratio = p.ratio
        s.bytes = p.bytes
        return s
    }

    func shot(_ p: NasPhoto) -> Shot {
        let video = p.kind == "video"
        let file = Item(id: p.id, path: p.path, name: p.name, kind: p.kind, size: p.size)
        // The list doesn't say when a file was changed. Its size does nearly as well: the picture's address is
        // another one after an edit, so a picture kept from before isn't shown for it.
        let shown = p.editId ?? p.id
        let film = p.editId.map { Item(id: $0, path: p.path, name: p.name, kind: p.kind) } ?? file
        var s = Shot(id: "n\(p.id)", home: .nas(p.id), name: p.name, taken: p.taken, isVideo: video, length: p.length,
                     thumb: p.editV.map { thumbURL(shown, edit: $0) } ?? thumbURL(shown, size: p.size),
                     big: p.editV.map { thumbURL(shown, large: true, edit: $0) } ?? thumbURL(shown, large: true, size: p.size), play: video ? .file(film) : nil)
        s.edit = p.editId
        s.sensitive = p.sensitive == true
        s.liveFile = video ? nil : p.clip
        s.ratio = p.ratio
        s.bytes = p.size
        s.favorite = p.favorite
        s.archived = p.archived
        s.place = p.place
        s.file = file
        return s
    }

    /// One month, from where `after` says (nil: its newest), and where to go on from (nil: that was all of it).
    /// `raw` is how many the NAS sent, before any was left out here.
    func shots(_ feed: PhotoFeed, month: String, after: String?) async throws -> (shots: [Shot], after: String?) {
        if feed.nas {
            let p = try await nasPhotos(month: month, after: after, kind: feed.kind, screenshots: feed.screenshots, exclude: feed.exclude,
                                        favorites: feed.favorites, archived: feed.archived, filter: feed.filter)
            return (p.items.map { shot($0) }, p.after)
        }
        let p = try await photoTimeline(month: month, after: after, kind: feed.kind)
        if let e = p.error, p.items.isEmpty { throw APIError.server(status: 502, message: e) }
        return (p.items.filter { feed.screenshots || !Shot.isScreenshot($0.name) }.map { shot($0) }, p.after)
    }

    /// A photo or video that came as a file: one the NAS's own search found, or one in an album.
    func shot(_ item: Item) -> Shot {
        let video = item.kind == "video"
        var s = Shot(id: "n\(item.id)", home: .nas(item.id), name: item.name, taken: item.mtime, isVideo: video, length: nil,
                     thumb: thumbURL(item.shownId, edit: item.editV, changed: item.mtime), big: thumbURL(item.shownId, large: true, edit: item.editV, changed: item.mtime),
                     play: video ? .file(item.editId.map { Item(id: $0, path: item.path, name: item.name, kind: item.kind) } ?? item) : nil)
        s.edit = item.editId
        s.sensitive = item.sensitive == true
        s.liveFile = video ? nil : item.clip
        s.bytes = item.size
        s.favorite = item.favorite
        s.archived = item.archived
        s.file = item
        s.taken = item.taken ?? item.mtime
        s.hasFileDay = item.taken == nil
        return s
    }

    /// One that Ask found. It comes without its folder and its day: its details ask for them.
    func shot(_ p: Asking.Picture) -> Shot {
        var s = shot(Item(id: p.id, path: "", name: p.name, ext: Upkeep.ending(p.name), kind: p.kind))
        s.sensitive = p.sensitive == true
        return s
    }

    /// A page of what Photos shows, newest first, and the page after it: from Immich or from the NAS's
    /// own folders, as this account's options have it. Nothing when it's to be Immich and there is none.
    func shots(_ feed: PhotoFeed, page: Int = 1) async throws -> (shots: [Shot], next: Int?) {
        guard feed.nas || feed.immich else { return ([], nil) }
        if feed.nas {
            let p = try await nasPhotos(page: page, kind: feed.kind, screenshots: feed.screenshots, exclude: feed.exclude,
                                        favorites: feed.favorites, archived: feed.archived)
            return (p.items.map { shot($0) }, p.next)
        }
        let p = try await photoTimeline(page: page, kind: feed.kind)
        if let e = p.error, p.items.isEmpty { throw APIError.server(status: 502, message: e) }
        return (p.items.filter { feed.screenshots || !Shot.isScreenshot($0.name) }.map { shot($0) }, p.next)
    }
}

/// Every photo and video, newest first, under the day, month or year it was taken: the web app's
/// Photos page. They come from Immich when the NAS has it, else (or when chosen) from the NAS's own
/// folders. A picture the NAS marked sensitive is blurred until tapped, shown or left out, as the
/// account chose.
struct PhotosView: View {
    /// The archive: the same page with what was archived, opened from Photos' menu.
    var isArchive = false
    /// The filter the page starts with: the archive is opened with what Photos was filtered by.
    var startFilter = PhotoFilter()
    @State private var filtering = PhotoFiltering()
    /// Goes up when something was done with pictures: what can be chosen is asked for again.
    @State private var edits = 0
    @Environment(Session.self) private var session
    @Environment(Router.self) private var router: Router?
    /// The photos by month: all of them laid out, those near the screen here.
    @State private var timeline = Timeline()
    /// The NAS counts by month. False: it's from before that, and is read a page at a time. Nil until it has said.
    @State private var byMonth: Bool?
    /// The month in view, by its place in the timeline.
    @State private var month = 0
    /// How far into each month the screen wants to see.
    @State private var wanted: [String: Int] = [:]
    /// The months are being read on.
    @State private var reading = false
    /// The page is moving: a month above mustn't be laid out anew under it.
    @State private var moving = false
    /// Every shot's id and checksum so far, so the same picture isn't shown twice.
    @State private var seen: Set<String> = []
    @State private var next: Int? = 1
    /// Goes up each time the timeline starts over, so an answer meant for the old one is dropped.
    @State private var round = 0
    /// The round a page is being fetched for, so two aren't asked for at once.
    @State private var inFlight: Int?
    /// The end of what's loaded is on the screen or close under it: time for the next page.
    @State private var nearEnd = true
    @State private var problem: String?
    @State private var text = ""
    @State private var found: [Shot]?
    @State private var searching = false
    /// Goes up with each search, and when one is left: an answer to an earlier asking is dropped.
    @State private var searchRound = 0
    /// Why a search couldn't be made, when it couldn't: said in place of "nothing matched".
    @State private var searchNote: String?
    @State private var viewing: Viewing?
    /// The timeline was to be read again while a picture was open: it is once that's closed.
    @State private var owed = false
    /// What was searched for is to be looked for again: see `catchUp`.
    @State private var searchOwed = false
    /// Something was done with pictures here, and what became of them isn't known: when the timeline is
    /// next read, none of it is kept.
    @State private var stale = false
    @State private var picks = Picks()
    @State private var deeds = ShotDeeds()
    /// How often the page was pulled down to refresh.
    @State private var pulls = 0
    /// What's picked at the top of the page: "photos", "videos", or "" for both. Nil until something is.
    @State private var picked: String?
    /// Sensitive pictures that were tapped to show. They stay shown until the page is refreshed.
    @State private var shown: Set<String> = []
    @State private var width: CGFloat = 0
    @State private var pushed: Item?
    /// The archive, on its way to being opened.
    @State private var archive: Pushed?
    /// Marked while the viewer is open: what no longer belongs here goes when it's closed.
    @State private var unsettled: Set<String> = []
    @AccountOption("photos.group") private var grouping: Grouping
    @AccountOption("photos.source") private var source: String
    @AccountOption("photos.sensitive") private var sensitive: SensitiveMode
    /// This iPhone's own, as the web keeps one in each browser: what the account has is a size for a
    /// computer's screen.
    @AppStorage(PhotoTile.Size.key) private var tileChoice = 0

    private var shots: [Shot] { timeline.shots }

    /// The picture the viewer was opened on.
    struct Viewing: Identifiable {
        var id: String
        /// Read by month: the month it was opened in, from which the viewer goes on both ways.
        var month = ""
        /// Opened from what a search found: that's what swiping moves through.
        var searching = false
    }

    /// What the timeline's headings go by: the web's "Group by". A month always has its heading and each day's first
    /// photo its date; by year each year stands above its months besides.
    enum Grouping: String, CaseIterable, Identifiable, OptionValue {
        case day, month, year

        var id: String { rawValue }
        var title: String { rawValue.capitalized }
    }

    private var config: ServerConfig? { session.config }
    /// Everything the timeline is asked for with. When any of it changes, the timeline starts over.
    private var feed: PhotoFeed { PhotoFeed(config, kind: kind, archived: isArchive, filter: filtering.filter) }
    private var canFilter: Bool { nas && config?.filtersPhotos == true }
    /// Favorites and the archive are of the NAS's own pictures.
    private var marks: Bool { config?.marksPhotos == true && PhotoFeed(config).nas }
    private var isFavorites: Bool { kind == "favorites" }
    private var immich: Bool { feed.immich }
    private var nas: Bool { feed.nas }
    private var mode: SensitiveMode { config?.sensitiveMode ?? .blur }
    /// The NAS's owner has photos and videos on one page, to be told apart with All, Photos and
    /// Videos. Otherwise (the NAS's way until told) the web gives each a tab of its own. An older
    /// NAS doesn't say: then both together, as this page always had them.
    private var together: Bool { config?.mediaTabs != "separate" }
    /// The web's "kind": "photos", "videos", or "" for both, which is only on offer when they're together.
    private var kind: String {
        // The archive is all there is in it
        if isArchive { return "" }
        var chosen = picked ?? ""
        if chosen == "favorites", !marks { chosen = "" }
        return chosen.isEmpty && !together ? "photos" : chosen
    }
    private var tile: PhotoTile.Size { .nearest(tileChoice) }
    private var showsLive: Bool { config?.showsLivePhotos ?? true }
    private var canSearch: Bool { !isArchive && (nas ? config?.pictures == true || config?.places == true : immich) }
    private var what: String { kind == "videos" ? "videos" : kind == "photos" ? "photos" : "photos and videos" }
    private var columns: [GridItem] { PhotoTile.columns(tile, in: width) }
    private var shownMonth: MonthSection? { timeline.sections.indices.contains(month) ? timeline.sections[month] : timeline.sections.first }

    /// The timeline, as a page that's here or isn't. Once some of it is, it stays: how it goes with
    /// the next page is said under it.
    private var first: Loaded<Void> {
        if !timeline.sections.isEmpty || next == nil { return .here(()) }
        return problem.map { .failed($0) } ?? .waiting
    }

    /// Time for the next page: the end of the timeline is near, and the last asking didn't fail.
    /// After one that did, it's "Try again" that asks, not every turn of the scrolling.
    private var wantsMore: Bool { nearEnd && found == nil && problem == nil }

    var body: some View {
        Group {
            if found == nil, first.value != nil, !timeline.sections.isEmpty {
                scroll
            } else {
                elsewhere
            }
        }
        .task(id: [round, next ?? 0, wantsMore ? 1 : 0]) {
            // Asked for on its own, so a page on its way is let arrive when this is called off (the
            // end of the grid scrolled away again). Called off half way, it could leave the next
            // asking waiting on a page that never came.
            if wantsMore { Task { await more() } }
        }
        // Searching photos by what's in them is Immich's doing, or the NAS's own once its owner has turned that on: the
        // field is there only when one of them can answer
        .task(id: [feed.hashValue, edits]) { await loadChoices() }
        .onChange(of: shownCount, initial: true) { filtering.shown = shownCount }
        .task { if startFilter.isOn, !filtering.filter.isOn { filtering.filter = startFilter } }
        .bareSheet(isPresented: $filtering.open) { PhotoFilterSheet(model: filtering) }
        .pageBar(search: canSearch ? BarSearch(text: $text, prompt: nas ? "Dog on the beach, red car at night…" : "Beach, birthday, a person's name…", submit: {
            picks.stop()
            Task { await search() }
        }) : nil, isOff: picks.on) {
            // The month in view and its count, as this page's name. On a Mac the sidebar has Videos under Photos, as
            // the web's menu does
            HStack(spacing: 12) {
                monthName
                #if os(iOS)
                if !isArchive { kindSwitch }
                #else
                // The sidebar has Videos; Favorites is what the page itself still has to offer
                if !isArchive, marks { kindSwitch }
                #endif
            }
        }
        .background(Theme.bg.ignoresSafeArea())
        .coveredWhenPutAway(mode == .blur && !shown.isEmpty)
        .shotDesk(deeds, $picks, of: onPage, details: true, heard)
        .navigationTitle(picks.on ? picks.title(kind == "videos" ? "videos" : "photos") : isArchive ? "Archive" : "Photos")
        .toolbar {
            if picks.on {
                PicksTools(picks: $picks, all: onPage.map(\.id))
            } else {
                #if os(macOS)
                // The web's funnel
                if canFilter, filtering.offered {
                    ToolbarItem(placement: .topBarTrailing) {
                        Button("Filter", systemImage: filtering.filter.isOn ? "line.3.horizontal.decrease.circle.fill" : "line.3.horizontal.decrease.circle") { filtering.open = true }
                            .foregroundStyle(filtering.filter.isOn ? Theme.shared.accent : Theme.ink)
                            .accessibilityIdentifier("photoFilter")
                    }
                }
                #endif
                ToolbarItem(placement: .topBarTrailing) { options }
            }
        }
        .onChange(of: text) { _, now in if now.isEmpty { endSearch() } }
        .onChange(of: feed) {
            // What this account hides from now on goes at once, not when the NAS has answered
            found?.removeAll { mode.leavesOut($0.sensitive) }
            reload()
            // What a search found answers the page as it was: it's asked again as the page is now
            if found != nil, canSearch { Task { await search() } }
        }
        // Without the field, what was typed in it and what that found go too
        .onChange(of: canSearch) { _, can in if !can { text = "" } }
        .pulledDown { await refresh() }
        // Come back to, from another tab or a file's page, and when the app looks afresh. The first
        // time there's nothing here yet, and the end of it asks (above).
        .task { if first.value != nil { await renew() } }
        .whenBack { Task { await readOn() } }
        .catchesUp { await catchUp() }
        .tryOut("viewer") { if let first = shots.first { viewing = Viewing(id: first.id, month: timeline.sections.first?.id ?? "") } }
        .bareCover(item: $viewing, onDismiss: {
            sweep(unsettled)
            unsettled = []
            if owed || searchOwed { Task { await catchUp() } }
        }) { v in
            PhotoViewer(shots: v.searching ? found ?? [] : viewed(from: v.month), start: v.id, mode: mode, shown: $shown, showsLive: showsLive,
                        onNearEnd: { if !v.searching { Task { await older(than: v.month) } } },
                        onNearStart: { if !v.searching { Task { await newer(than: v.month) } } },
                        onMark: { await mark($0, sensitive: $1) },
                        onFile: { leave(for: $0) },
                        onFolder: { viewing = nil; router?.push(.folder($0)) },
                        onNews: heardInViewer,
                        leaving: v.searching ? nil : !isArchive)
        }
        .opens($pushed) { Route.item($0) }
        .opens($archive) { $0 }
    }

    // ---------------------------------------------------------------- the page

    /// The page's choices, as the web's options for Photos: the account's, but for the tiles' size.
    private var options: some View {
        Menu {
            Section {
                Button("Select", systemImage: "checkmark.circle") { picks.start() }
                    .disabled(onPage.isEmpty)
                #if os(iOS)
                if canFilter, filtering.offered {
                    Button("Filter…", systemImage: filtering.filter.isOn ? "line.3.horizontal.decrease.circle.fill" : "line.3.horizontal.decrease.circle") { filtering.open = true }
                }
                #endif
            }
            if !isArchive, marks {
                Section {
                    Button("Archive", systemImage: "archivebox") { let now = filtering.filter; archive = Pushed { PhotosView(isArchive: true, startFilter: now) } }
                }
            }
            // The archive's menu has Select alone
            if !isArchive {
                Picker("Group by", selection: $grouping) {
                    ForEach(Grouping.allCases) { Text($0.title).tag($0) }
                }
                .pickerStyle(.menu)
                Picker("Tile size", selection: Binding(get: { tile }, set: { tileChoice = $0.rawValue })) {
                    ForEach(PhotoTile.Size.allCases) { Text($0.title).tag($0) }
                }
                .pickerStyle(.menu)
                if immich || source == "immich" {
                    Picker("Show photos from", selection: $source) {
                        Text("Immich, or the NAS's folders without it").tag("both")
                        Text("Immich").tag("immich")
                        Text("The NAS's own folders").tag("nas")
                    }
                    .pickerStyle(.menu)
                }
                if config != nil {
                    let locked = config?.sensitiveIsLocked == true
                    Section {
                        Picker("Photos with nudity or sexual content", selection: $sensitive) {
                            ForEach(SensitiveMode.allCases) { Text($0.title).tag($0) }
                        }
                        .pickerStyle(.menu)
                        .disabled(locked)
                        Button("More options…", systemImage: "slider.horizontal.3") { router?.push(.options("photos")) }
                    } header: {
                        if locked { Text("\(session.whoRuns.atStart) set this for your account") }
                    }
                }
            }
        } label: {
            // Filled while a filter is on, so that it's seen with the menu shut
            Label("View", systemImage: filtering.filter.isOn && canFilter ? "ellipsis.circle.fill" : "ellipsis.circle")
        }
        .accessibilityValue(filtering.filter.isOn && canFilter ? "Filtered" : "")
        .accessibilityIdentifier("photoOptions")
    }

    /// What stands for the page's name in its bar. On the web, Photos and Videos are two tabs, or one tab with this same switch
    /// between All, Photos and Videos, as the NAS's owner set it up. Here they're one page either way, so the two tabs are the
    /// switch's two halves.
    private var kindSwitch: some View {
        var tabs = together ? ["", "photos", "videos"] : ["photos", "videos"]
        if marks { tabs.append("favorites") }
        return BarTabs(tabs: tabs, tab: Binding(get: { kind }, set: { picked = $0 }), icon: { $0 == "favorites" ? "heart" : nil }) {
            $0.isEmpty ? "All" : $0.capitalized
        }
        .accessibilityIdentifier("photoKind")
    }

    /// The month being looked at, with how many it has.
    private var monthName: some View {
        VStack(alignment: .leading, spacing: 0) {
            // What's filtered by stands in the line the count has, in the accent colour, and opens the filter
            let filtered = canFilter ? filtering.filter.inShort(tight: Space.shared.isTight) : ""
            if isArchive {
                Text("Archive").font(.headline).foregroundStyle(Theme.ink)
                if byMonth == true { under(timeline.sections.reduce(0) { $0 + $1.count }, filtered) } else { under(nil, filtered) }
            } else if found == nil, let section = shownMonth {
                // Beside a folded iPhone Duo's clock a whole month's name pushed the switch into the menu button
                Text(Space.shared.isTight && !PageBarRoom.holds() ? section.shortTitle : section.title).font(.headline).foregroundStyle(Theme.ink)
                    .accessibilityLabel(section.title)
                // Read a page at a time, what's here isn't all there is: no count then. Nor, as on the web, among the favorites on a Mac
                under(byMonth == true && !(ThisDevice.isMac && isFavorites) ? section.count : nil, filtered)
            } else {
                Text(kind == "videos" ? "Videos" : isFavorites ? "Favorites" : "Photos").font(.headline).foregroundStyle(Theme.ink)
                under(nil, filtered)
            }
        }
        .lineLimit(1)
        .fixedSize()
        .dynamicTypeSize(...DynamicTypeSize.xLarge)          // the bar doesn't grow with the type
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
        .accessibilityIdentifier("photosMonth")
        .onTapGesture { if canFilter, filtering.filter.isOn { filtering.open = true } }
    }

    @ViewBuilder private func under(_ count: Int?, _ filtered: String) -> some View {
        // Beside a folded Duo's clock there's room for one of them: the sheet says how many there are
        let parts = [Space.shared.isTight && !filtered.isEmpty ? nil : count?.formatted(), filtered.isEmpty ? nil : filtered].compactMap { $0 }
        if !parts.isEmpty {
            Text(parts.joined(separator: " · ")).font(.caption).foregroundStyle(filtered.isEmpty ? Theme.muted : Theme.shared.accent).monospacedDigit()
        }
    }

    /// Above the pictures. It stays where it is while pictures are being picked, or they'd all move up under the finger.
    @ViewBuilder private var above: some View {
        #if os(macOS)
        if canFilter, filtering.filter.isOn { PhotoFilterChips(model: filtering) }
        #endif
        if nas, !isArchive, config?.me.runsIt == true { PictureSearchNote(pulls: pulls).disabled(picks.on) }
        if isArchive, !timeline.sections.isEmpty {
            Text("Kept out of Photos, for you only. They're still in their folders, albums and Search.")
                .font(.footnote)
                .foregroundStyle(Theme.muted)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.vertical, 6)
        }
    }

    private var scroll: some View {
        TimelineScroll(model: timeline, size: tile, byYear: grouping == .year, jumps: byMonth == true, want: want, month: $month,
                       nearEnd: { nearEnd = $0 }, moving: { moving = $0 }) {
            above
        } tile: { section, index, shot in
            cell(shot, in: section, at: index)
        } heading: { section in
            heading(section)
        } foot: {
            foot
        }
    }

    /// What the page is while there's no timeline to show: waiting, why not, nothing, or what a search found.
    private var elsewhere: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                above
                if let found {
                    results(found)
                } else {
                    LoadedPart(state: first, retry: more) { _ in foot }
                }
            }
            .frame(maxWidth: .infinity, alignment: .topLeading)
            .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
            .padding(.horizontal, Space.edge)
            .padding(.bottom, 28)
            .pageWidth()
        }
        .keepsPlace { (found ?? []).map(\.id) }
    }

    /// Under what's loaded: that more is on its way, why it couldn't be had, or that there's nothing.
    @ViewBuilder private var foot: some View {
        if let problem {
            EmptyNote(icon: "wifi.exclamationmark", title: "Couldn't load more \(what)",
                      text: session.away ? "Your Nasby isn't answering. This loads by itself when it's back." : problem) {
                PagingButton(title: "Try again", busy: inFlight == round || reading) { Task { self.problem = nil; await more(); await readOn() } }
            }
            .whenBack { Task { await more() } }
        } else if next != nil {
            ProgressView().frame(maxWidth: .infinity).padding(30)
        } else if timeline.sections.isEmpty {
            nothing.padding(.horizontal, 16).padding(.top, 12)
        }
    }

    /// What a search found: one grid, best match first, with no dates between.
    @ViewBuilder private func results(_ list: [Shot]) -> some View {
        HStack(spacing: 10) {
            if searching { ProgressView() }
            Spacer(minLength: 0)
            BackToTimeline {
                text = ""
                endSearch()
            }
        }
        // The room its words have to be tapped in, and none of it on the first row of pictures
        .padding(.top, 10)
        .padding(.bottom, 12)
        if list.isEmpty, !searching {
            Group {
                if searchNote == nil, feed.filter.isOn {
                    nothingFiltered
                } else if let searchNote {
                    EmptyNote(icon: "wifi.exclamationmark", title: "Couldn't search", text: searchNote)
                        .whenBack { Task { await search() } }
                } else if nas {
                    EmptyNote(icon: "magnifyingglass", title: "No \(what) look like that", text: "Try simpler words, like the main thing in the picture.")
                } else {
                    EmptyNote(icon: "magnifyingglass", title: "No \(what) matched")
                }
            }
            .padding(.horizontal, 16)
            .padding(.top, 12)
        }
        LazyVGrid(columns: columns, spacing: PhotoTile.gap) {
            ForEach(list) { cell($0, searching: true) }
        }
        .scrollTargetLayout()
    }

    /// A month's name over its pictures. While pictures are being picked it picks all of its own at once.
    @ViewBuilder private func heading(_ section: MonthSection) -> some View {
        let words = Text(section.title)
            .font(.headline)
            .foregroundStyle(Theme.ink)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.bottom, Space.shared.isTight ? 5 : 7)
        if picks.on {
            let mine = section.shots.map(\.id), some = picks.mark(mine)
            // Not all of it here: it can't be all picked
            let mark: PickMark.Picked = some == .yes && !section.whole ? .some : some
            Button { Task { await pick(month: section.id) } } label: {
                HStack(alignment: .firstTextBaseline, spacing: 10) {
                    words
                    PickMark(picked: mark).padding(.trailing, 6)
                }
                .frame(minHeight: 44, alignment: .bottom)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel(section.title)
            .accessibilityValue(mark == .some ? "Some selected" : "")
            .accessibilityHint("Selects everything under it")
            .accessibilityAddTraits(mark == .yes ? [.isHeader, .isSelected] : .isHeader)
        } else {
            words.accessibilityAddTraits(.isHeader)
        }
    }

    /// A tile of the timeline: the first of each day carries its date, as there's no heading for a day.
    private func cell(_ shot: Shot, in section: MonthSection, at index: Int) -> some View {
        var day: String?
        if let taken = shot.taken,
           index == 0 || !section.shots.indices.contains(index - 1) || section.shots[index - 1].taken.map({ !Calendar.current.isDate($0, inSameDayAs: taken) }) ?? true {
            day = taken.formatted(.dateTime.weekday(.abbreviated).month(.abbreviated).day())
            // Where there's room, the place too, which Immich knows
            if (ThisDevice.isPad || ThisDevice.isMac), let place = shot.place, !place.isEmpty { day? += " · \(place)" }
        }
        return cell(shot, month: section.id, day: day, fills: true)
    }

    private func cell(_ shot: Shot, searching: Bool = false, month: String = "", day: String? = nil, fills: Bool = false) -> some View {
        let veiled = isVeiled(shot), lives = shot.isLive && showsLive
        let loved = shot.has(.favorite), boxed = searching && shot.has(.archived)
        return Button {
            if picks.on {
                picks.tap(shot.id)
            } else if veiled {
                // As on the web: the first tap shows a blurred picture, the next one opens it
                withAnimation(.easeOut(duration: 0.2)) { _ = shown.insert(shot.id) }
            } else {
                viewing = Viewing(id: shot.id, month: month, searching: searching)
            }
        } label: {
            // The mark that it's picked goes where the one for a Live Photo is
            PhotoTile(url: shot.thumb, video: shot.isVideo, length: shot.length, live: lives && !picks.on, veiled: veiled, tapShows: !picks.on,
                      fills: fills, day: picks.on && picks.ids.contains(shot.id) ? nil : day, keep: !shot.sensitive, favorite: loved, archived: boxed)
        }
        .buttonStyle(.plain)
        .pickable(picks, shot.id, away: ShotDeeds.isAway(shot, on: session.client))
        .accessibilityLabel(PhotoTile.spoken(video: shot.isVideo, length: shot.length, live: lives, veiled: veiled, favorite: loved, archived: boxed, shot.taken?.asMoment))
        .accessibilityHint(veiled && !picks.on ? "Shows it" : "")
        .heldForMenu(shot, veiled: veiled, $picks, deeds, session, tell: heard)
    }

    private func isVeiled(_ shot: Shot) -> Bool { mode.veils(shot.sensitive, tapped: shown.contains(shot.id)) }

    /// What can be picked: all that's loaded of the timeline, or what a search found.
    private var onPage: [Shot] { found ?? shots }

    /// What to do about Immich when it isn't connected: whoever runs Nasby is told where that's done.
    static func notConnected(for me: Me?) -> String {
        let until = "Until then, the pictures in the NAS's own folders can be shown."
        guard let me else { return "The NAS's owner can connect it. \(until)" }
        return me.runsIt ? "Connect it in NAS settings, under Photos & media. \(until)" : "\(Me.whoRuns(for: me).atStart) can connect it. \(until)"
    }

    /// What the page says when there's nothing to show, in the web's words for each case.
    @ViewBuilder private var nothing: some View {
        if !nas, !immich {
            EmptyNote(icon: "photo.on.rectangle", title: "Immich isn't connected", text: Self.notConnected(for: config?.me)) {
                Button("Show the NAS's own folders") { source = "nas" }.buttonStyle(.quiet)
                if config?.me.runsIt == true { TextLink("Connect Immich", to: .setting("immich")) }
            }
        } else if feed.filter.isOn {
            nothingFiltered
        } else if isArchive {
            EmptyNote(icon: "archivebox", title: "The archive is empty", text: "Photos you archive leave the timeline and wait here.")
        } else if isFavorites {
            EmptyNote(icon: "heart", title: "No favorites yet", text: "Open a photo and \(ThisDevice.isMac ? "press" : "tap") the heart.")
        } else if nas {
            EmptyNote(icon: "photo.on.rectangle", title: "No \(what) found", text: "Pictures and videos in the NAS's folders show up here.")
        } else {
            EmptyNote(icon: "photo.on.rectangle", title: "No \(what) yet", text: "Has Immich finished scanning your library?")
        }
    }

    private var nothingFiltered: some View {
        EmptyNote(icon: "line.3.horizontal.decrease.circle", title: "No photos with these filters.") {
            Button("Clear") { filtering.filter = PhotoFilter() }.buttonStyle(.quiet)
        }
    }

    private var shownCount: String {
        if let found { return searching ? "" : PhotoFiltering.count(found.count, kind: kind) }
        guard byMonth == true, !timeline.sections.isEmpty || next == nil else { return "" }
        return PhotoFiltering.count(timeline.sections.reduce(0) { $0 + $1.count }, kind: kind)
    }

    /// No answer leaves what was there: the photos are the page, and they say it when the NAS is away.
    private func loadChoices() async {
        guard canFilter, let c = session.client else { return filtering.choices = nil }
        let feed = feed
        do {
            let got = try await c.photoChoices(feed)
            guard feed == self.feed else { return }
            filtering.choices = got
            filtering.failed = nil
        } catch is CancellationError {
        } catch {
            if !Task.isCancelled { filtering.failed = error.localizedDescription }
        }
    }

    // ---------------------------------------------------------------- fetching

    /// What a month's photos are asked for with. What was done meanwhile is asked again, see `ShotDeeds.latest`.
    private func months(_ c: NasbyClient, _ feed: PhotoFeed) -> Timeline.Fetch {
        { month, after in try await deeds.latest { try await c.shots(feed, month: month, after: after) } }
    }

    private func counts(_ c: NasbyClient, _ feed: PhotoFeed) async throws -> PhotoMonths? {
        guard feed.nas || feed.immich else { return nil }
        let got = try await deeds.latest {
            try await c.photoMonths(nas: feed.nas, kind: feed.kind, screenshots: feed.screenshots, exclude: feed.exclude,
                                    favorites: feed.favorites, archived: feed.archived, filter: feed.filter)
        }
        if let e = got?.error, got?.months.isEmpty == true { throw APIError.server(status: 502, message: e) }
        return got
    }

    /// What the timeline has next: its months, and from a NAS from before those the next page. Asked for at the
    /// start, when the end of what's loaded nears the screen, and by the viewer when it's swiped near the last
    /// picture there is so far.
    private func more() async {
        let mine = round
        guard inFlight != mine, next != nil else { return }
        inFlight = mine
        defer { if inFlight == mine { inFlight = nil } }
        // After the NAS went quiet the page doesn't sit out a whole request to learn that it still
        // is: it asks first, for a few seconds, as every other screen does
        guard await session.isBack() else {
            if mine == round { problem = "Your Nasby isn't answering." }
            return
        }
        // Read now and not before: with the NAS can come what this account's options are
        let feed = feed
        guard mine == round, var page = next, let c = session.client else { return }
        do {
            if byMonth == nil {
                let got = try await counts(c, feed)
                guard mine == round else { return }
                if let got {
                    byMonth = true
                    timeline.set(got.months)
                    (next, problem) = (nil, nil)
                    return
                }
                byMonth = false
            }
            let got = try await deeds.latest {
                // Something trashed meanwhile has moved it: see `next(_:without:)`
                page = next ?? page
                return try await c.shots(feed, page: page)
            }
            guard mine == round else { return }
            let new = Self.fresh(got.shots, seen: &seen, mode: mode)
            timeline.set(shots: shots + new)
            // The NAS says whether there's more, as the web takes it: a page can come with nothing
            // to show (all of it left out, by Immich or by this account's options) and still have
            // more after it. A next page that isn't further on would go round for ever: that's the end.
            next = got.next.flatMap { $0 > page ? $0 : nil }
            problem = nil
        } catch APIError.notSignedIn {
            session.ended(for: c)
        } catch is CancellationError {
        } catch {
            if case APIError.unreachable = error, session.client === c { session.wentQuiet() }
            // The page is still the one to ask for: "Try again" goes on from here, not from the top
            guard mine == round else { return }
            problem = error.localizedDescription
        }
    }

    /// The screen wants to see this far into these months.
    private func want(_ now: [String: Int]) {
        guard byMonth == true else { return }
        wanted = now
        timeline.trim(keeping: viewing == nil ? Set(now.keys) : Set(timeline.sections.map(\.id)), picked: picks.ids)
        // In a task of its own, as one that's on its way is let arrive
        Task { await readOn() }
    }

    /// Reads the wanted months, one after the other, until what's wanted is here. What's wanted can change meanwhile:
    /// each time it goes by what is by then.
    private func readOn() async {
        guard !reading, byMonth == true, problem == nil else { return }
        reading = true
        defer { reading = false }
        while let month = timeline.next(wanted), await read(month) {}
    }

    /// One month's next photos. False when that couldn't be had, and why is on the page.
    @discardableResult private func read(_ month: String) async -> Bool {
        let mine = round, feed = feed
        guard await session.isBack(), let c = session.client else {
            if mine == round { problem = "Your Nasby isn't answering." }
            return false
        }
        do {
            try await timeline.readOn(month, mode: mode, hold: { moving && $0 <= self.month }, months(c, feed))
            if mine == round { problem = nil }
            return true
        } catch APIError.notSignedIn {
            session.ended(for: c)
        } catch is CancellationError {
        } catch {
            if case APIError.unreachable = error, session.client === c { session.wentQuiet() }
            if mine == round { problem = error.localizedDescription }
        }
        return false
    }

    /// What the viewer swipes through: the months around the one it was opened in that are here without a gap.
    private func viewed(from month: String) -> [Shot] {
        guard byMonth == true else { return shots }
        return timeline.sections[timeline.run(around: month)].flatMap(\.shots)
    }

    private func older(than month: String) async {
        guard byMonth == true else { return await more() }
        if !reading, let next = timeline.more(of: timeline.run(around: month), older: true) { await read(next) }
    }

    private func newer(than month: String) async {
        guard byMonth == true, !reading, let before = timeline.more(of: timeline.run(around: month), older: false) else { return }
        // All of it, or it isn't next to what's there
        while timeline.sections.first(where: { $0.id == before })?.whole == false, await read(before) {}
    }

    /// A month's heading was tapped while picking: all of it, which is fetched first where it isn't here.
    private func pick(month: String) async {
        while picks.on, timeline.sections.first(where: { $0.id == month })?.whole == false, await read(month) {}
        guard picks.on, let section = timeline.sections.first(where: { $0.id == month }), section.whole else { return }
        picks.tap(section.shots.map(\.id))
    }

    /// Of a page's shots, those that aren't in the timeline yet: the same photo twice (a repeat across
    /// pages, or an exact copy in Immich) shows once, as on the web. The NAS leaves out what an account
    /// hides, and one that slipped through is left out here.
    nonisolated static func fresh(_ page: [Shot], seen: inout Set<String>, mode: SensitiveMode) -> [Shot] {
        var out: [Shot] = []
        for shot in page where !mode.leavesOut(shot.sensitive) {
            let copy = shot.checksum ?? shot.id
            guard !seen.contains(shot.id), !seen.contains(copy) else { continue }
            seen.insert(shot.id)
            seen.insert(copy)
            out.append(shot)
        }
        return out
    }

    /// Reads the top of the timeline again, for what's new. When that's nothing the page stays exactly
    /// as it is, at the place it was scrolled to. What's here also stays when the NAS doesn't answer:
    /// the strip above the tab bar then says that it's from before. `over` keeps none of the pages under
    /// the first, as loading the page again in a browser would.
    private func renew(over: Bool = false) async {
        guard first.value != nil else { return await more() }
        // Pictures aren't moved about under the one that's open
        guard viewing == nil else { return owed = true }
        owed = false
        let mine = round, over = over || stale
        if byMonth == true { return await renewMonths(over: over) }
        await session.load(.constant(.here(()))) { c in
            let got = try await deeds.latest { try await c.shots(feed) }
            try Task.checkCancellation()
            guard mine == round else { return }
            guard viewing == nil else { return owed = true }
            if over { stale = false }
            let rest = over || got.next == nil ? [] : Self.rest(of: shots, under: got.shots)
            var had = Set<String>()
            let all = Self.fresh(got.shots + rest, seen: &had, mode: mode)
            let same = all.map(\.id) == shots.map(\.id)
            if rest.isEmpty {
                next = got.next
            } else if !same {
                // Something went from the top, maybe, and what was on the next page moved up onto the
                // one before it. So that's asked for once more, and what's here already isn't put in twice.
                next = next.map { max(2, $0 - 1) }
            }
            if !same {
                round += 1
                problem = nil
            }
            // The same pictures can have been marked, or read, since
            guard all != shots else { return }
            seen = had
            timeline.set(shots: all)
            if found == nil { picks.keep(only: all.lazy.map(\.id)) }
        }
    }

    static func forget(_ before: [Shot], but now: [Shot], in shelf: KeptThumbs = Pictures.shared.kept) {
        let stay = Set(now.map(\.thumb))
        for shot in before where !stay.contains(shot.thumb) { shelf.forget(shot.thumb) }
    }

    /// The same by month: the counts anew, and the months that are here read again, then swapped in at once.
    private func renewMonths(over: Bool) async {
        let mine = round, feed = feed
        await session.load(.constant(.here(()))) { c in
            guard let got = try await counts(c, feed), mine == round else { return }
            guard viewing == nil else { return owed = true }
            if over { stale = false }
            let before = shots
            let changed = try await timeline.renew(got.months, mode: mode, months(c, feed))
            guard mine == round else { return }
            // Moved to the Trash, locked or not this account's any more: no picture of it stays here
            if changed { Self.forget(before, but: shots) }
            problem = nil
            if changed, found == nil { picks.keep(only: shots.lazy.map(\.id)) }
        }
    }

    /// Reads again what had to wait for the NAS to be back, or for the viewer to close.
    private func catchUp() async {
        await renew()
        if searchOwed, found != nil, viewing == nil, !session.away { await search() }
    }

    /// What stays of a timeline under its first page once that has been read again: all that came
    /// after the last of the page's shots. Nothing when the two have too little in common to say where
    /// the one goes on in the other. The timeline then starts over from the page.
    nonisolated static func rest(of old: [Shot], under page: [Shot]) -> ArraySlice<Shot> {
        let places = Dictionary(old.enumerated().map { ($1.id, $0) }, uniquingKeysWith: { first, _ in first })
        let known = page.compactMap { places[$0.id] }
        guard let last = known.last, zip(known, known.dropFirst()).allSatisfy({ $0 < $1 }), last < page.count * 2 else { return [] }
        return old[(last + 1)...]
    }

    /// Starts the timeline over. The first page is then asked for like any other.
    private func reload() {
        round += 1
        viewing = nil           // the picture that's open goes with the rest
        picks.stop()
        stale = false
        problem = nil
        timeline.clear()
        byMonth = nil
        month = 0
        wanted = [:]
        seen = []
        shown = []
        unsettled = []
        next = 1
        // With nothing loaded, the end is on the screen. Said here, and not left to the scrolling
        // to report: that tells of a change, and to a page just made nothing has changed yet.
        nearEnd = true
    }

    /// Pulled down to refresh: what's shown is looked for or read again, and what was tapped to show is
    /// blurred again.
    private func refresh() async {
        shown = []
        pulls += 1
        // While pictures are being picked, those further down stay: they may be among them
        if found != nil { await search() } else { await renew(over: !picks.on) }
    }

    private func search() async {
        let asked = text.trimmingCharacters(in: .whitespaces)
        guard !asked.isEmpty, let c = session.client else { return }
        searchRound += 1
        let mine = searchRound
        searchOwed = false
        searching = true
        found = found ?? []
        searchNote = nil
        // An answer that comes after a newer asking leaves that one's spinner turning
        defer { if mine == searchRound { searching = false } }
        // After it went quiet nothing sits out a whole request to learn that it still is
        guard await session.isBack() else {
            if mine == searchRound, !Task.isCancelled { found = []; searchNote = "Your Nasby isn't answering." }
            return
        }
        do {
            let (hits, note) = try await deeds.latest { () -> ([Shot], String?) in
                if nas {
                    let items = try await c.pictureSearch(asked, kind: feed.kind, filter: feed.filter).items.map { c.shot($0) }
                    return (feed.favorites ? items.filter { $0.has(.favorite) } : items, nil)
                }
                let r = try await c.photoSearch(asked, kind: kind), screenshots = feed.screenshots
                return (r.results.filter { screenshots || !Shot.isScreenshot($0.name) }.map { c.shot($0) }, r.error)
            }
            // Something else has been asked for since: this answer is to an old question
            guard mine == searchRound else { return }
            var had = Set<String>()
            found = Self.fresh(hits, seen: &had, mode: mode)
            picks.keep(only: had)
            searchNote = note
        } catch APIError.notSignedIn {
            session.ended(for: c)
        } catch is CancellationError {
        } catch {
            if case APIError.unreachable = error, session.client === c { session.wentQuiet() }
            // What an earlier search found isn't the answer to this one
            guard mine == searchRound else { return }
            found = []
            searchNote = error.localizedDescription
        }
    }

    /// Back to the timeline: the search box was emptied, or left. An answer still on its way is
    /// for nobody now.
    private func endSearch() {
        searchRound += 1
        searchOwed = false
        searching = false
        searchNote = nil
        // What's picked in the timeline stays when a word is only typed and taken back
        if found != nil { picks.stop() }
        found = nil
    }

    // ---------------------------------------------------------------- what's done with pictures

    /// Tells the NAS a picture is sensitive, or isn't, and has the page show it that way at once.
    /// Gives back what went wrong, if anything did.
    private func mark(_ shot: Shot, sensitive on: Bool) async -> String? {
        if let failed = await session.attempt({ try await $0.mark(shot, sensitive: on) }) { return failed }
        // Hidden means gone: from the timeline, and from in front of whoever just marked it
        if mode.leavesOut(on) { viewing = nil }
        heard(ShotDeeds.News(what: .marked(on), ids: [shot.id]))
        return nil
    }

    /// Something was done with pictures, and the page shows it at once.
    private func heard(_ news: ShotDeeds.News) {
        deeds.noted()
        if news.isGone(mode) { return drop(news.ids) }
        switch news.what {
        case .marked(let on):
            if on { shown.subtract(news.ids) }
            change(news.ids) { $0.sensitive = on }
        case .moved(let folder): change(news.ids) { $0.move(to: folder) }
        case .renamed(let name): change(news.ids) { $0.rename(to: name) }
        case .partly, .unsure:
            stale = true
            Task {
                // What was found waits for a NAS that's gone quiet, and isn't changed under a picture that's open
                searchOwed = found != nil
                await catchUp()
            }
        case .favorite(let on):
            change(news.ids) { $0.favorite = on }
            marked(news.ids, comesBack: on && isFavorites)
        case .archived(let on):
            change(news.ids) { $0.archived = on }
            marked(news.ids, comesBack: on == isArchive)
        case .edited(let field):
            // The grid shows no stars: they matter when they're filtered by, and to what the filter offers. A new
            // date moves pictures about and changes what the months count: they're read again where the page
            // stands, once no picture is open over it, and what no longer fits the filter is gone with that
            edits += 1
            if field != .rating || filtering.filter.rating > 0 {
                Task {
                    if feed.filter.isOn { searchOwed = found != nil }
                    await catchUp()
                }
            }
        case .gone, .changed, .cover: break
        }
    }

    /// What was marked may belong here no more, or again. Nothing goes from under the open viewer; one that
    /// was undone after it had gone is read back from the NAS.
    private func marked(_ ids: Set<String>, comesBack: Bool) {
        let back = comesBack && !ids.isSubset(of: Set(shots.map(\.id)))
        if viewing == nil {
            sweep(ids)
            if back { Task { await renew() } }
        } else {
            unsettled.formUnion(ids)
            if back { owed = true }
        }
    }

    /// Takes from the page what its marks say isn't of it any more.
    private func sweep(_ ids: Set<String>) {
        let out = Set(shots.filter { ids.contains($0.id) && !Self.belongs($0, archive: isArchive, favorites: isFavorites) }.map(\.id))
        let unloved = isFavorites ? Set((found ?? []).filter { ids.contains($0.id) && !$0.has(.favorite) }.map(\.id)) : []
        guard !out.isEmpty || !unloved.isEmpty else { return }
        withAnimation(.easeOut(duration: 0.2)) {
            if !out.isEmpty { timeline.drop(out) }
            found?.removeAll { unloved.contains($0.id) }
        }
    }

    /// Whether the timeline, the favorites or the archive has this one.
    nonisolated static func belongs(_ shot: Shot, archive: Bool, favorites: Bool) -> Bool {
        shot.has(.archived) == archive && (!favorites || shot.has(.favorite))
    }

    /// The same from the viewer. When it closes, with the last picture it had, what was done with that is
    /// said here.
    private func heardInViewer(_ news: ShotDeeds.News) {
        if news.closes {
            viewing = nil
            // Its Undo must be this page's: the viewer's goes with it
            if let done = news.marked { deeds.say(done, with: session, heard) } else { deeds.said = news.said }
        }
        heard(news)
    }

    private func change(_ ids: Set<String>, _ change: (inout Shot) -> Void) {
        timeline.change(ids, change)
        found?.change(ids, change)
    }

    private func drop(_ ids: Set<String>) {
        let before = shots.count
        Self.forget(shots.filter { ids.contains($0.id) }, but: [])
        withAnimation(.easeOut(duration: 0.2)) {
            timeline.drop(ids)
            found?.removeAll { ids.contains($0.id) }
        }
        next = next.map { Self.next($0, without: before - shots.count) }
    }

    /// The page to ask for next, once so many of those that came are gone: as many have moved up onto the
    /// pages before it, which the NAS sends 120 at a time, and would never be seen. What's here already
    /// isn't put in twice.
    nonisolated static func next(_ page: Int, without gone: Int) -> Int { max(1, page - (gone + 119) / 120) }

    /// From the viewer to a file's own page: the viewer closes, and the page is there under it.
    private func leave(for file: Item) {
        viewing = nil
        pushed = file
    }
}

/// The way out of what a search found, in the web's words. The field is left as well.
private struct BackToTimeline: View {
    var clear: () -> Void

    var body: some View {
        TextButton("Back to timeline") {
            Keyboard.away()
            clear()
        }
    }
}

/// One photo at a time, swiping between them. Always on black, as the web's own viewer is,
/// whichever of dark and light the app is in.
struct PhotoViewer: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    var shots: [Shot]
    var start: String
    /// What this account wants done with sensitive pictures.
    var mode: SensitiveMode
    /// The sensitive pictures tapped to show so far: the grid behind keeps the same list.
    @Binding var shown: Set<String>
    var showsLive = true
    /// The last few pictures have been reached: time to fetch more.
    var onNearEnd: () -> Void = {}
    /// The same at the other end, for a list that doesn't begin with the newest.
    var onNearStart: () -> Void = {}
    /// A picture has come to the screen: for a page that knows more about each only once it asks.
    var onArrive: (Shot) -> Void = { _ in }
    /// Marks a picture sensitive or not, and gives back what went wrong. Nil when this account may not.
    var onMark: ((Shot, Bool) async -> String?)?
    /// Leaves for a file's own page.
    var onFile: ((Item) -> Void)?
    /// Leaves for the folder a file is in.
    var onFolder: ((String) -> Void)?
    /// The album these are in, which has things of its own to do with them.
    var album: AlbumPage.Info?
    /// Told what became of a picture that something was done with here. Without it nothing can be.
    var onNews: ShotDeeds.Teller?
    /// What being archived has to be for a picture to leave this page: see `ShotDeeds.News.isGone`.
    var leaving: Bool?
    /// Those that left the page while this was open: the page lets go of them when it's closed.
    @State private var away: Set<String> = []
    @State private var deeds = ShotDeeds()
    @State private var live = LivePlayer()
    @State private var at: String?
    /// The picture last come to rest on: the one to stay with when the screen changes size.
    @State private var settled: String?
    @State private var chrome = true
    @State private var details = false
    @State private var playing: Playable?
    /// A video in an album that somebody else shared, which has a player of its own.
    @State private var clip: AlbumFile?
    /// The picture that's zoomed into, if one is.
    @State private var zoomed: String?

    /// What's swiped through.
    private var pages: [Shot] { away.isEmpty ? shots : shots.filter { !away.contains($0.id) } }
    private var shot: Shot? { pages.first { $0.id == at } }
    private func hasHeart(_ shot: Shot) -> Bool { onNews != nil && shot.markable(on: session.config) }

    private func isVeiled(_ shot: Shot) -> Bool { mode.veils(shot.sensitive, tapped: shown.contains(shot.id)) }
    /// Where the clip of a Live Photo is, for an account that wants them to move.
    private func liveClip(_ shot: Shot) -> URL? { showsLive && !isVeiled(shot) ? live.clip(of: shot, on: session.client) : nil }

    var body: some View {
        ZStack {
            Color.black.ignoresSafeArea()
            ScrollViewReader { reader in
                ScrollView(.horizontal) {
                    LazyHStack(spacing: 0) {
                        ForEach(pages) { shot in
                            ZoomablePhoto(shot: shot, veiled: isVeiled(shot), live: live,
                                          onHold: liveClip(shot) == nil ? nil : { held in if held { move(shot, aloud: true) } else { live.rest() } },
                                          onTap: { withAnimation { chrome.toggle() } },
                                          onPlay: { if let file = shot.inAlbum { clip = file } else { playing = shot.film } },
                                          onReveal: { withAnimation(.easeOut(duration: 0.2)) { _ = shown.insert(shot.id) } },
                                          onZoom: { big in
                                              if big { zoomed = shot.id } else if zoomed == shot.id { zoomed = nil }
                                          })
                                .containerRelativeFrame([.horizontal, .vertical])
                                .id(shot.id)
                        }
                    }
                    .scrollTargetLayout()
                }
                .scrollTargetBehavior(.paging)
                .scrollPosition(id: $at)
                .scrollIndicators(.hidden)
                // A finger on a zoomed picture moves the picture, not on to the next one
                .scrollDisabled(zoomed != nil && zoomed == at)
                .ignoresSafeArea()
                .onScrollPhaseChange { _, phase in
                    if phase == .idle, let at { settled = at }
                }
                .onChange(of: pages.map(\.id)) { was, now in
                    // Some have gone from among them, or newer ones have come in before: the pages have moved, so
                    // stay with the one that's there
                    guard let here = settled, was.firstIndex(of: here) != now.firstIndex(of: here) else { return }
                    Task {
                        reader.scrollTo(here, anchor: .leading)
                        at = here
                    }
                }
                .onGeometryChange(for: CGSize.self) { $0.size } action: { _ in
                    // The iPhone was turned, or a folding one opened or closed. Every page is a new width,
                    // so where the pages were scrolled to may now fall between two pictures: go back to
                    // the one that was showing.
                    guard let here = settled else { return }
                    Task {
                        reader.scrollTo(here, anchor: .leading)
                        at = here
                    }
                }
            }
        }
        .overlay(alignment: .top) {
            if chrome {
                HStack(spacing: 8) {
                    Button { dismiss() } label: { Self.mark("xmark") }
                        .accessibilityLabel("Close")
                        // Both ends as wide as each other, so the day stands in the middle
                        .frame(maxWidth: .infinity, alignment: .leading)
                    if let shot, let d = live.taken[shot.id] ?? shot.taken {
                        VStack(spacing: 0) {
                            Text(d.asDay).font(.subheadline.weight(.semibold))
                            Text(d.asTime).font(.caption)
                        }
                        .multilineTextAlignment(.center)
                        .padding(.horizontal, 14).padding(.vertical, 6).background(.ultraThinMaterial, in: Capsule())
                        .layoutPriority(1)
                    }
                    HStack(spacing: 8) {
                        #if os(macOS)
                        // As on the web, first of the buttons
                        if let shot, hasHeart(shot) { heart(shot) }
                        #endif
                        if let shot, onNews != nil { menu(shot) }
                        Button { details = true } label: { Self.mark("info") }
                            .accessibilityLabel("Details")
                    }
                    .frame(maxWidth: .infinity, alignment: .trailing)
                }
                .foregroundStyle(.white)
                .padding(.horizontal)
                .offTheTopEdge()
            }
        }
        .overlay(alignment: .bottom) {
            VStack(spacing: 0) {
                if chrome, let shot {
                    #if os(iOS)
                    ZStack(alignment: .bottomTrailing) {
                        Group {
                            if !isVeiled(shot) { foot(shot).padding(.horizontal, hasHeart(shot) ? 56 : 0) }
                        }
                        .frame(maxWidth: .infinity)
                        if hasHeart(shot) { heart(shot).padding(.trailing).padding(.bottom, 8) }
                    }
                    #else
                    if !isVeiled(shot) { foot(shot) }
                    #endif
                }
                // The way to stop it stays when the rest is tapped away
                if deeds.work.busy { OneByOneStrip(work: deeds.work).transition(.opacity) }
            }
            .animation(.easeOut(duration: 0.2), value: deeds.work.busy)
        }
        // The pictures are on black whatever the app's look, so what's drawn over them is the dark kind
        .environment(\.colorScheme, .dark)
        .coveredWhenPutAway(mode == .blur && !shown.isEmpty)
        .shotAsks(deeds, lift: ThisDevice.isMac ? 0 : 64, heard)
        .problem($live.problem)
        .statusBarHidden(!chrome)
        #if os(macOS)
        .modifier(MacViewerKeys(step: step, close: { dismiss() }, mark: { mark in
            guard let shot, hasHeart(shot) else { return }
            deeds.set(mark, !shot.has(mark), of: [shot], say: .one, with: session, heard)
        }))
        .modifier(macCommands)
        #endif
        .onAppear {
            if at == nil {
                at = start
                settled = start
            }
        }
        .onChange(of: at) {
            if live.on != at { live.leave() }
            guard let at, let i = pages.firstIndex(where: { $0.id == at }) else { return }
            onArrive(pages[i])
            if i >= pages.count - 6 { onNearEnd() }
            if i < 6 { onNearStart() }
        }
        .task(id: landing) { await land() }
        .onDisappear { live.rest() }
        .bareSheet(isPresented: $details) {
            if let shot { PhotoDetails(shot: shot, mode: mode, onMark: onMark, onFile: onFile, onNews: heard) }
        }
        .bareCover(item: $playing) { VideoScreen(what: $0) }
        .bareCover(item: $clip) { AlbumPlayer(file: $0) }
    }

    #if os(macOS)
    /// The menu bar's file commands, for the picture that's open: as its menu has them.
    private var macCommands: MacFileCommands {
        let shot = shot, me = session.config?.me
        let rows = shot.map { one in
            onNews == nil ? [] : FileMenus.shot(one, me: me, album: album, markable: one.markable(on: session.config), picking: false,
                                                shows: onFolder != nil, kept: one.file.map { Offline.shared.has($0.id) } ?? false)
        } ?? []
        func act(_ row: FileMenuRow) {
            guard let shot else { return }
            ShotMenu(shot: shot, deeds: deeds, session: session, album: album, show: onFolder, askTrash: {
                // The question hangs on the menu's button, which has to be there
                chrome = true
                Task { deeds.trashing = shot.id }
            }, tell: heard).act(row)
        }
        return MacFileCommands(offer: .menu(rows, of: shot?.file, me: me), file: shot?.file, veiled: shot.map(isVeiled) ?? false,
                               rename: { act(.rename) }, trash: { act(.trash) })
    }

    private func step(_ by: Int) {
        guard let i = pages.firstIndex(where: { $0.id == at }), pages.indices.contains(i + by) else { return }
        withAnimation(reduceMotion ? nil : .snappy) { at = pages[i + by].id }
        settled = pages[i + by].id
    }
    #endif

    /// One of the round marks over the picture.
    private static func mark(_ icon: String) -> some View {
        Image(systemName: icon).font(.headline).foregroundStyle(.white).frame(width: 44, height: 44).background(.ultraThinMaterial, in: Circle())
    }

    private func heart(_ shot: Shot) -> some View {
        let loved = shot.has(.favorite)
        return Button {
            deeds.set(.favorite, !loved, of: [shot], say: .nothing, with: session, heard)
        } label: {
            Self.mark(loved ? "heart.fill" : "heart")
        }
        .accessibilityLabel(loved ? "Not a favorite" : "Favorite")
        .accessibilityIdentifier("photoFavorite")
    }

    /// What can be done with the picture that's open.
    private func menu(_ shot: Shot) -> some View {
        Menu {
            ShotMenu(shot: shot, deeds: deeds, session: session, album: album, show: onFolder, askTrash: { deeds.trashing = shot.id }, tell: heard)
        } label: {
            Self.mark("ellipsis")
        }
        .wholeLabel()
        .accessibilityLabel("More")
        .accessibilityIdentifier("photoMore")
        .asksToTrash(shot, deeds, session, heard)
    }

    private func heard(_ news: ShotDeeds.News) {
        if case .edited(.taken) = news.what, let client = session.client {
            // The day over the picture may be one that was learned from its file
            for one in pages where news.ids.contains(one.id) { Task { await live.relearn(one, from: client) } }
        }
        var news = news
        // Undone: it's among them again, and on the screen
        if case .archived(let on) = news.what, on != leaving, !away.isDisjoint(with: news.ids) {
            let back = shots.first { news.ids.contains($0.id) && away.contains($0.id) }?.id
            away.subtract(news.ids)
            if let back { (at, settled) = (back, back) }
        }
        let gone = news.isGone(mode, leaving: leaving)
        // An archived one is still in the page's list while this is open
        defer { if gone, case .archived = news.what, !news.closes { away.formUnion(news.ids) } }
        if gone, let here = at, news.ids.contains(here) {
            if let next = Self.next(after: here, in: pages.map(\.id), without: news.ids) {
                at = next
                settled = next
            } else {
                // It's said on the page behind
                news.closes = true
                deeds.said = nil
            }
        }
        // There's no way from here to another page of the app
        if let now = deeds.said, now.to != nil { deeds.said = Said(now.words) }
        onNews?(news)
    }

    /// Where to go when the picture that's open has gone: on to the next, as in iOS's own Photos, or back to
    /// the one before when there's none after it.
    nonisolated static func next(after id: String, in all: [String], without gone: Set<String>) -> String? {
        guard let i = all.firstIndex(of: id) else { return nil }
        return all[(i + 1)...].first { !gone.contains($0) } ?? all[..<i].last { !gone.contains($0) }
    }

    /// The picture the pages have come to rest on. It's looked at again when it's tapped to show, and when
    /// it has only now become known that it's a Live Photo.
    private struct Landing: Equatable {
        var on: String?
        var live: Bool
        var veiled: Bool
    }

    private var landing: Landing {
        let shot = pages.first { $0.id == settled }
        return Landing(on: shot?.id, live: shot?.isLive == true, veiled: shot.map(isVeiled) ?? true)
    }

    /// A Live Photo that's come to moves once, quietly, as on the web: but not for someone who wants less of
    /// that, nor while the iPhone is saving its battery.
    private func land() async {
        guard let shot = pages.first(where: { $0.id == settled }), let client = session.client else { return }
        async let known: Void = live.learn(shot, from: client)
        guard showsLive, !isVeiled(shot) else { return await known }
        // Swiping on from picture to picture fetches no clips
        try? await Task.sleep(for: .milliseconds(350))
        await known
        guard !Task.isCancelled, session.client === client, at == shot.id, live.on != shot.id, !reduceMotion,
              !ProcessInfo.processInfo.isLowPowerModeEnabled, let clip = liveClip(shot) else { return }
        live.play(clip, in: shot, aloud: false, wanted: false, from: client)
    }

    /// Somebody asks for it to move.
    private func move(_ shot: Shot, aloud: Bool) {
        guard let client = session.client, let clip = liveClip(shot) else { return }
        live.play(clip, in: shot, aloud: aloud, wanted: true, from: client)
    }

    /// Under the picture, as the web's viewer has it: what's in it, in the NAS's words, and for a
    /// Live Photo the way to see it move.
    private func foot(_ shot: Shot) -> some View {
        VStack(spacing: 10) {
            if liveClip(shot) != nil {
                Button { move(shot, aloud: true) } label: {
                    Label("Play Live", systemImage: "livephoto")
                        .font(.subheadline.weight(.semibold))
                        .opacity(live.isWaiting ? 0 : 1)
                        .overlay { if live.isWaiting { ProgressView().tint(.white) } }
                        .padding(.horizontal, 14).padding(.vertical, 8)
                        .background(.ultraThinMaterial, in: Capsule())
                        .padding(.vertical, 5)
                        .contentShape(Rectangle())
                }
                .padding(.vertical, -5)
                .accessibilityLabel("Play Live Photo")
            }
            if let caption = shot.caption, !caption.isEmpty {
                Text(caption)
                    .font(.footnote)
                    .multilineTextAlignment(.center)
                    .lineLimit(3)
                    .padding(.horizontal, 14).padding(.vertical, 8)
                    .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
            }
        }
        .foregroundStyle(.white)
        .frame(maxWidth: 720)
        .padding(.horizontal)
        .padding(.bottom, 8)
    }
}

/// What's known about one photo, read the way the web's card for it reads: when, where, who, with
/// what, what's in it, then the file. Under that, what can be done about it.
struct PhotoDetails: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    @Environment(\.openURL) private var openURL
    var shot: Shot
    var mode: SensitiveMode
    var onMark: ((Shot, Bool) async -> String?)?
    var onFile: ((Item) -> Void)?
    /// Told when its date, place or stars were changed here.
    var onNews: ShotDeeds.Teller?
    /// What the camera wrote into a file on the NAS: asked for when the sheet opens.
    @State private var extra: PhotoFacts?
    /// Who the NAS found in it.
    @State private var faces: [FoundFace] = []
    /// Goes up when something was changed here: it's all asked for again.
    @State private var changes = 0
    @State private var deeds = ShotDeeds()
    @State private var marking = false
    /// What marking it did, in the web's words.
    @State private var said: String?
    @State private var problem: String?

    /// A line of the sheet: a small mark for the kind of fact, the fact, and a quieter line under it.
    struct Fact: Identifiable, Hashable {
        var icon: String
        var text: String
        var detail = ""
        var strong = false
        /// It can be changed, with this.
        var edits: PhotoChange.Field?

        var id: String { icon + text }
    }

    /// The lines, in the web's order. `extra` and `people` fill in the camera and the names for a file on the NAS.
    /// `own`: its date and place can be set by hand on this NAS, and `edits` by this account. `called` is the
    /// place's name.
    nonisolated static func facts(for shot: Shot, extra: PhotoFacts? = nil, people: [String] = [], own: Bool = false, edits: Bool = false,
                                  called: String? = nil) -> [Fact] {
        func pick(_ own: String?, _ read: String?) -> String { own?.isEmpty == false ? own! : read ?? "" }
        var out: [Fact] = []
        let kind = [shot.isVideo ? "Video" : nil, shot.length, shot.isLive || extra?.clip != nil ? "Live Photo" : nil].compactMap { $0 }.joined(separator: " · ")
        let hand = own ? extra?.photoDetails?.set ?? [] : []
        // Set by hand, the list it came from may still have the old day
        if let day = own ? extra?.wallClock.map(WallClock.here) ?? shot.taken : extra?.taken ?? shot.taken ?? extra?.mtime {
            let detail = [kind, hand.contains("taken") ? "changed by hand" : ""].filter { !$0.isEmpty }.joined(separator: " · ")
            out.append(Fact(icon: "calendar", text: day.asLongMoment, detail: detail, strong: true, edits: edits ? .taken : nil))
        } else if shot.file == nil || extra != nil {
            // One of the NAS's own that came without its day isn't undated: that's for the NAS to say
            out.append(Fact(icon: "calendar", text: "Undated", detail: kind, strong: true))
        }
        let place = own ? called ?? extra?.spot?.words ?? "" : pick(shot.place, extra?.place)
        let names = shot.people.isEmpty ? people : shot.people
        // With ages in them a comma would tell nobody apart
        let who = names.isEmpty ? nil : Fact(icon: "person.2", text: names.joined(separator: names.contains { $0.contains(",") } ? " · " : ", "))
        if own {
            // The web's order: who, then where
            if let who { out.insert(who, at: 0) }
            let detail = hand.contains("place") ? "Changed by hand" : place.isEmpty ? "Not known" : ""
            out.append(Fact(icon: "mappin.and.ellipse", text: !place.isEmpty ? place : edits ? "Add a place" : "Place", detail: detail,
                            edits: edits ? .place : nil))
        } else {
            if !place.isEmpty { out.append(Fact(icon: "mappin.and.ellipse", text: place)) }
            if let who { out.append(who) }
        }
        let camera = [pick(shot.camera, extra?.camera), pick(shot.settings, extra?.settings), pick(shot.lens, extra?.lens)].filter { !$0.isEmpty }
        if let first = camera.first { out.append(Fact(icon: "camera", text: first, detail: camera.dropFirst().joined(separator: "\n"))) }
        if let caption = shot.caption, !caption.isEmpty { out.append(Fact(icon: "text.quote", text: caption)) }
        // One that came without its place says nothing of it until the NAS has said
        if let file = shot.file(knowing: extra), !file.path.isEmpty { out.append(Fact(icon: "folder", text: Upkeep.place(file.folder))) }
        let about = [extra?.format, shot.dims, Words.size(shot.bytes)].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · ")
        if !shot.name.isEmpty {
            out.append(Fact(icon: shot.isVideo ? "film" : "photo", text: shot.name, detail: about))
        } else if !about.isEmpty {
            out.append(Fact(icon: shot.isVideo ? "film" : "photo", text: about))
        }
        if let with = PhotoFile.line(extra?.parts) { out.append(Fact(icon: "square.on.square", text: "", detail: with)) }
        return out
    }

    /// What the web says once a picture is marked: what became of it, by this account's choice.
    nonisolated static func words(marked on: Bool, mode: SensitiveMode) -> String {
        guard on else { return "Marked as not sensitive" }
        switch mode {
        case .show: return "Marked as sensitive: it's still shown, by your Photos options"
        case .blur: return "Marked as sensitive: it's blurred now"
        case .hide: return "Marked as sensitive: it's hidden now"
        }
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    lines
                    if hasActions { actions }
                    if let said {
                        Text(said).font(.footnote).foregroundStyle(Theme.muted).padding(.horizontal, 4)
                    }
                }
                .padding(.horizontal, 16)
                .padding(.top, 8)
                .padding(.bottom, 28)
                .pageWidth(720)
            }
            .background(Theme.bg.ignoresSafeArea())
            .navigationTitle("Details")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) { BarButton("Done") { dismiss() } }
            }
        }
        .sheetAcross(isWhole: false)
        .presentationDetents([.medium, .large])
        .presentationBackground(Theme.bg)
        .presentationDragIndicator(.visible)
        .problem($problem)
        .shotAsks(deeds, heard)
        .task(id: "\(shot.id) \(changes)") {
            guard case .nas(let id) = shot.home, let c = session.client else { return }
            async let found = c.faces(in: id)
            let got = try? await c.photoFacts(id)
            let all = (try? await found) ?? []
            // Refused or away after a change: what was there stays
            guard !Task.isCancelled else { return }
            if let got { extra = got }
            if !all.isEmpty || got != nil { faces = all }
        }
        .onChange(of: shot.id) { (extra, faces, said) = (nil, [], nil) }
    }

    /// Its date, place and stars are kept by this NAS: one that does, and a file of its own there.
    private var own: Bool { session.config?.editsPhotos == true && extra?.photoDetails != nil && shot.inAlbum == nil }
    private var edits: Bool {
        guard own, let path = extra?.path ?? shot.file?.path, !path.isEmpty else { return false }
        return session.may(.organize, at: [path])
    }

    /// The shot with where it is, which one that came without only has from the NAS.
    private var located: Shot {
        var shot = shot
        shot.file = shot.file(knowing: extra)
        return shot
    }

    private func change(_ field: PhotoChange.Field) {
        deeds.editing = DetailsAsk(field: field, shots: [located])
    }

    /// The star that's set takes them all off.
    private func star(_ n: Int) {
        let stars = extra?.stars == n ? 0 : n
        Task {
            if let failed = await deeds.setDetails(DetailsAsk(field: .rating, shots: [located]), PhotoChange(rating: stars), with: session, heard) {
                problem = failed
            }
        }
    }

    private func heard(_ news: ShotDeeds.News) {
        changes += 1
        onNews?(news)
    }

    private var lines: some View {
        let born = own ? extra?.wallClock : nil
        let names = born == nil ? FoundFace.names(in: faces) : FoundFace.names(in: faces, at: born)
        let facts = Self.facts(for: shot, extra: extra, people: names, own: own, edits: edits, called: extra?.named)
        return VStack(spacing: 0) {
            if own {
                StarRow(stars: extra?.stars ?? 0, can: edits, pick: star).padding(.horizontal, 4).frame(maxWidth: .infinity, alignment: .leading)
                CardDivider(inset: 0)
            }
            ForEach(Array(facts.enumerated()), id: \.element.id) { i, fact in
                if i > 0 { CardDivider(inset: 48) }
                if let field = fact.edits {
                    Button { change(field) } label: { line(fact) }
                        .buttonStyle(.plain)
                        .accessibilityHint(field == .taken ? "Change the date and time" : "Change the place")
                        .accessibilityIdentifier(field == .taken ? "editDate" : "editPlace")
                } else {
                    line(fact).accessibilityElement(children: .combine)
                }
            }
        }
        .card(padding: 0)
    }

    private func line(_ fact: Fact) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            Image(systemName: fact.icon).font(.subheadline).foregroundStyle(Theme.muted).iconColumn(22).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                if !fact.text.isEmpty { Text(fact.text).font(fact.strong ? .body.weight(.semibold) : .body).foregroundStyle(Theme.ink) }
                if !fact.detail.isEmpty { Text(fact.detail).font(.footnote).foregroundStyle(Theme.muted) }
            }
            .multilineTextAlignment(.leading)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            if fact.edits != nil {
                Image(systemName: "pencil").font(.subheadline).foregroundStyle(Theme.shared.accent).accessibilityHidden(true)
            }
        }
        .cardRow()
        .frame(minHeight: 44)
        .contentShape(Rectangle())
    }

    /// Whether the file itself is this account's to go to. One in an album that somebody else shared may
    /// not be: it is once the NAS has said something about it.
    private var reaches: Bool { shot.inAlbum == nil || extra != nil }
    /// Marking a picture takes organizing it, and one of Immich's organizing everything. The rest is for anyone.
    private var canMark: Bool {
        guard onMark != nil, reaches else { return false }
        guard let file = shot.file(knowing: extra) else { return session.mayEverywhere(.organize) }
        return session.may(.organize, at: file.path.isEmpty ? [] : [file.path])
    }
    /// The file, once it's known where it is: without that its page would have it in the top folder.
    private var goesTo: Item? { reaches ? shot.file(knowing: extra).flatMap { $0.path.isEmpty ? nil : $0 } : nil }
    private var hasActions: Bool { canMark || shot.link != nil || (goesTo != nil && onFile != nil) }

    private var actions: some View {
        VStack(spacing: 0) {
            if canMark {
                Button { Task { await mark() } } label: {
                    HStack {
                        action(shot.sensitive ? "Not sensitive" : "Mark as sensitive", icon: shot.sensitive ? "eye" : "eye.slash")
                        Spacer(minLength: 8)
                        if marking { ProgressView() }
                    }
                    .cardRow()
                }
                .disabled(marking)
                .accessibilityIdentifier("markSensitive")
            }
            if let link = shot.link {
                if canMark { CardDivider(inset: 48) }
                Button { openURL(link) } label: {
                    action("Open in Immich", icon: "arrow.up.forward.square").cardRow()
                }
            }
            if let file = goesTo, let onFile {
                if canMark || shot.link != nil { CardDivider(inset: 48) }
                Button { onFile(file) } label: {
                    action("Go to the file", icon: "doc", detail: "Open it, share it, keep it on this \(ThisDevice.name), add it to an album.")
                        .cardRow(chevron: true)
                }
            }
        }
        .buttonStyle(.plain)
        .foregroundStyle(Theme.shared.accent)
        .card(padding: 0)
    }

    /// Something to do about it, its mark and its words under those of the lines above.
    private func action(_ words: String, icon: String, detail: String? = nil) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            Image(systemName: icon).font(.subheadline).iconColumn(22).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(words)
                if let detail { Text(detail).font(.footnote).foregroundStyle(Theme.muted) }
            }
            .multilineTextAlignment(.leading)
            .fixedSize(horizontal: false, vertical: true)
        }
    }

    private func mark() async {
        guard let onMark, !marking else { return }
        marking = true
        defer { marking = false }
        let on = !shot.sensitive
        if let failed = await onMark(shot, on) {
            problem = failed
        } else {
            said = Self.words(marked: on, mode: mode)
        }
    }
}

/// In a picture's place when the NAS has none to give: the web app's line for it, so nobody waits
/// at a spinner that never ends. It's asked for again when the NAS is back.
struct NoPicture: View {
    @Environment(Session.self) private var session
    var shot: Shot

    /// What to say: Immich draws its own previews, some time after a photo arrives.
    nonisolated static func words(immich: Bool, reachable: Bool) -> String {
        if !reachable { return "The NAS isn't answering, so this can't be shown right now." }
        return immich ? "Immich hasn't made a preview for this yet." : "The NAS has no picture of this to show."
    }

    private var fromImmich: Bool { if case .immich = shot.home { true } else { false } }

    var body: some View {
        VStack(spacing: 10) {
            Image(systemName: shot.isVideo ? "video.slash" : "photo")
                .font(.system(size: 34, weight: .light))
                .accessibilityHidden(true)
            Text(Self.words(immich: fromImmich, reachable: !session.away))
                .font(.subheadline)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
        }
        .foregroundStyle(.white.opacity(0.75))
        .padding(.horizontal, 40)
        .accessibilityElement(children: .combine)
    }
}

/// A photo that can be pinched and double-tapped to zoom. A video shows its still with a play
/// button. One marked sensitive stays blurred until it's tapped.
struct ZoomablePhoto: View {
    var shot: Shot
    var veiled = false
    /// What plays the clip of a Live Photo, in the picture's place.
    var live: LivePlayer?
    /// A finger is held on a Live Photo, or is lifted again. Nil for any other picture.
    var onHold: ((Bool) -> Void)?
    var onTap: () -> Void
    var onPlay: () -> Void
    var onReveal: () -> Void = {}
    /// Told when the picture grows past the screen and when it's back to fitting, so swiping
    /// between pictures can wait while a finger is moving this one about.
    var onZoom: (Bool) -> Void = { _ in }
    @State private var scale: CGFloat = 1
    @State private var base: CGFloat = 1
    @State private var offset: CGSize = .zero
    @State private var baseOffset: CGSize = .zero
    /// The room the picture has: the screen, as it is now.
    @State private var box: CGSize = .zero
    /// Neither the picture nor its small one came: there's nothing to wait for.
    @State private var missed = false
    /// The file itself, once somebody has zoomed in past what the preview holds.
    @State private var full: UIImage?
    @State private var isCloser = false
    @Environment(Session.self) private var session
    @Environment(\.displayScale) private var pixelsPerPoint

    var body: some View {
        RemoteImage(url: shot.big, fill: false) {
            RemoteImage(url: shot.thumb, fill: false, missed: $missed) {
                if missed { NoPicture(shot: shot) } else { PageSquid(white: true) }
            }
        }
        // Over the preview, which stays where this doesn't come
        .overlay {
            if let full { Image(uiImage: full).resizable().aspectRatio(contentMode: .fit).accessibilityHidden(true) }
        }
        .blur(radius: veiled ? 40 : 0)
        .saturation(veiled ? 0.6 : 1)
        .overlay {
            if let live, live.on == shot.id, !veiled {
                LiveClip(player: live.player)
                    .opacity(live.isShowing ? 1 : 0)
                    .animation(.easeOut(duration: 0.18), value: live.isShowing)
                    .allowsHitTesting(false)
                    .accessibilityHidden(true)
            }
        }
        .scaleEffect(scale)
        .offset(offset)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .clipped()
        .contentShape(Rectangle())
        .onGeometryChange(for: CGSize.self) { $0.size } action: { size in
            // The iPhone was turned, or a folding one opened or closed: what was within the old
            // edges may be past the new ones
            box = size
            settle()
        }
        .gesture(
            MagnifyGesture()
                .onChanged { scale = min(max(base * $0.magnification, 1), 5) }
                .onEnded { _ in
                    base = scale
                    withAnimation(.snappy) { settle() }
                }
        )
        .simultaneousGesture(
            // Dragging moves a zoomed photo. Unzoomed, the drag is left to the swipe between photos.
            DragGesture(minimumDistance: scale > 1 ? 0 : .infinity)
                .onChanged {
                    offset = Self.limit(CGSize(width: baseOffset.width + $0.translation.width, height: baseOffset.height + $0.translation.height),
                                        scale: scale, picture: pictureSize, in: box)
                }
                .onEnded { _ in baseOffset = offset }
        )
        .onTapGesture(count: 2) {
            guard !veiled else { return }
            withAnimation(.snappy) {
                if scale > 1 { reset() } else { scale = 2.5; base = 2.5 }
            }
        }
        .onTapGesture {
            if live?.isEndOfHold() == true { return }
            if veiled { onReveal() } else { onTap() }
        }
        // A finger resting on a zoomed picture is there to move it about
        .gesture(HoldGesture(on: onHold != nil && !veiled && scale <= 1.01) { held in
            live?.finger(held)
            onHold?(held)
        })
        .onChange(of: scale > 1.01) { _, big in
            onZoom(big)
            // Back to fitting: the memory it takes is given back
            if !big { (full, isCloser) = (nil, false) }
        }
        .onChange(of: scale) {
            guard !veiled, !isCloser, let preview = Pictures.shared.cached(shot.big),
                  FullPicture.isNeeded(scale: scale, preview: preview.pixels, box: box, pixelsPerPoint: pixelsPerPoint) else { return }
            isCloser = true
        }
        .task(id: isCloser) {
            guard isCloser, full == nil, let client = session.client else { return }
            let got = await FullPicture.load(shot, from: client)
            if !Task.isCancelled, session.client === client { full = got }
        }
        .onDisappear { (full, isCloser) = (nil, false) }
        // A page made again after being scrolled away starts unzoomed, whatever it was before
        .onAppear { onZoom(scale > 1.01) }
        .overlay {
            if veiled {
                Label("Sensitive · \(ThisDevice.tap) to show", systemImage: "eye.slash.fill")
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(.white)
                    .padding(.horizontal, 14).padding(.vertical, 8)
                    .background(.black.opacity(0.45), in: Capsule())
                    .allowsHitTesting(false)        // the whole picture takes the tap
            } else if shot.isVideo {
                Button(action: onPlay) {
                    Image(systemName: "play.fill").font(.system(size: 34)).foregroundStyle(.white)
                        .frame(width: 84, height: 84).background(.ultraThinMaterial, in: Circle())
                }
                .accessibilityLabel("Play video")
            }
        }
        .accessibilityLabel(veiled ? "Sensitive \(shot.isVideo ? "video" : "photo"), blurred" : shot.isVideo ? "Video" : onHold != nil ? "Live Photo" : "Photo")
        .accessibilityHint(veiled ? "Shows it" : "")
        .accessibilityActions {
            if let onHold, !veiled { Button("Play Live Photo") { onHold(true) } }
        }
    }

    /// The picture's own shape, once any of it has arrived.
    private var pictureSize: CGSize? {
        (Pictures.shared.cached(shot.big) ?? Pictures.shared.cached(shot.thumb))?.size
    }

    /// How far a zoomed picture may be moved: until its edge meets the screen's, and no further.
    /// A side that still fits the screen when zoomed stays in the middle.
    nonisolated static func limit(_ offset: CGSize, scale: CGFloat, picture: CGSize?, in box: CGSize) -> CGSize {
        guard scale > 1, box.width > 0, box.height > 0 else { return .zero }
        var fitted = box
        if let picture, picture.width > 0, picture.height > 0 {
            let fit = min(box.width / picture.width, box.height / picture.height)
            fitted = CGSize(width: picture.width * fit, height: picture.height * fit)
        }
        let x = max(0, (fitted.width * scale - box.width) / 2), y = max(0, (fitted.height * scale - box.height) / 2)
        return CGSize(width: min(max(offset.width, -x), x), height: min(max(offset.height, -y), y))
    }

    /// Brings the picture back inside the edges: after a pinch, and when the screen changes size.
    private func settle() {
        if scale <= 1.01 { return reset() }
        offset = Self.limit(offset, scale: scale, picture: pictureSize, in: box)
        baseOffset = offset
    }

    private func reset() {
        scale = 1
        base = 1
        offset = .zero
        baseOffset = .zero
    }
}
