import LinkPresentation
import SwiftUI

// Picking photos and videos, many at once, and what can be done with one of them or with many: the web
// app's bulk bar, for every page that shows pictures. The bar, its buttons and its words are those of
// Files (`FilesExtra`), so a photo is picked and put away as any other file is.

// MARK: - Which are picked

/// Which of a page's pictures are picked, by the names their page knows them by.
struct Picks: Equatable {
    /// Pictures are being picked: a tap picks one, and the bar of what to do with them is up.
    private(set) var on = false
    private(set) var ids: Set<String> = []

    /// Starts picking, with one picked already when it was started from that one's menu.
    mutating func start(with first: String? = nil) {
        on = true
        ids = first.map { [$0] } ?? []
    }

    mutating func stop() { self = Picks() }

    mutating func tap(_ id: String) {
        if ids.remove(id) == nil { ids.insert(id) }
    }

    /// A mark that stands for several, as a month's does: all of them, or none when all were picked.
    mutating func tap(_ all: [String]) {
        if mark(all) == .yes { ids.subtract(all) } else { ids.formUnion(all) }
    }

    /// How that mark is drawn.
    func mark(_ all: [String]) -> PickMark.Picked {
        let n = all.reduce(0) { $0 + (ids.contains($1) ? 1 : 0) }
        return n == 0 ? .no : n == all.count ? .yes : .some
    }

    /// What isn't on the page any more can't stay picked.
    mutating func keep(only there: some Sequence<String>) {
        if on { ids.formIntersection(there) }
    }

    /// Something was done with these. Others picked since then still are; with none left it's over.
    mutating func letGo(_ done: Set<String>) {
        ids.subtract(done)
        if ids.isEmpty { stop() }
    }

    /// The page's title meanwhile.
    func title(_ what: String) -> String { ids.isEmpty ? "Select \(what)" : FilesExtra.selected(ids.count) }
}

extension Shot {
    /// A photo or a video. An album holds any kind of file.
    var isPicture: Bool { file == nil || file?.kind == "image" || file?.kind == "video" }

    /// A file's place in a folder.
    static func path(_ name: String, in folder: String) -> String { folder.isEmpty ? name : "\(folder)/\(name)" }

    /// The file is in another folder now. It may have been given another name there, so as not to go over
    /// one that has its name; the NAS says that when it's next asked.
    mutating func move(to folder: String) {
        guard var file else { return }
        file.path = Self.path(file.name, in: folder)
        self.file = file
        if case .file = play { play = .file(file) }
    }
}

extension [Shot] {
    /// Changes those of them that have these names.
    mutating func change(_ ids: Set<String>, _ change: (inout Shot) -> Void) {
        for i in indices where ids.contains(self[i].id) { change(&self[i]) }
    }
}

/// The bar's two ends while pictures are being picked: all or none of what's on the page, and Done.
struct PicksTools: ToolbarContent {
    @Binding var picks: Picks
    /// Everything on the page that can be picked.
    var all: [String]

    var body: some ToolbarContent {
        ToolbarItem(placement: .topBarLeading) {
            let whole = !all.isEmpty && picks.mark(all) == .yes
            BarButton(whole ? "Deselect all" : "Select all") { picks.tap(all) }
                .disabled(all.isEmpty)
                .accessibilityIdentifier("photosSelectAll")
        }
        ToolbarItem(placement: .topBarTrailing) {
            BarButton("Done") { picks.stop() }
                .fontWeight(.semibold)
                .accessibilityIdentifier("photosSelectDone")
        }
    }
}

extension View {
    /// A tile that can be picked: its mark while pictures are being picked, and how it steps back while
    /// the NAS is taking it somewhere else.
    func pickable(_ picks: Picks, _ id: String, away: Bool = false) -> some View {
        let picked = picks.on && picks.ids.contains(id)
        return overlay(alignment: .topLeading) {
            if picks.on {
                PickMark(picked: picked ? .yes : .no, overPicture: true)
                    .padding(6)
                    // The tile doesn't grow with the type, and the mark mustn't cover it
                    .dynamicTypeSize(...DynamicTypeSize.accessibility1)
                    .allowsHitTesting(false)
            }
        }
        .accessibilityAddTraits(picked ? .isSelected : [])
        .disabled(away)
        .opacity(away ? 0.45 : 1)
        // Held for its menu, it's lifted off the page as it's drawn there
        .contentShape(.contextMenuPreview, RoundedRectangle(cornerRadius: 6, style: .continuous))
    }
}

// MARK: - What can be done with them

/// What can be done with some pictures, all at once. The NAS's API sets the bounds: a picture that Immich
/// holds isn't one of Nasby's files, and can only be looked at, handed on and marked; one in an album
/// that somebody else shared can only be had through that album.
struct ShotPowers: Equatable {
    /// They're files of this account's: they go in an album, and are kept on this iPhone.
    var files = false
    /// And it may change them: move, tag and rename.
    var organizes = false
    /// And put them in the Trash.
    var deletes = false
    /// And make a link to them.
    var links = false
    /// And make a PDF of them.
    var makes = false
    /// Marked sensitive or not.
    var marks = false
    /// Taken out of the album they're in.
    var takesOut = false

    /// Before the NAS has said who this is, nothing is held back.
    init(_ shots: [Shot], me: Me?, album: AlbumPage.Info? = nil) {
        guard !shots.isEmpty else { return }
        files = shots.allSatisfy { $0.file != nil && $0.inAlbum == nil }
        if files {
            let items = shots.compactMap(\.file), can = FilesExtra.FilePowers(items, me: me)
            (organizes, deletes, makes) = (can.organizes, can.deletes, can.makes)
            links = me.map { me in items.allSatisfy { me.mayLink(to: $0.path) } } ?? true
        }
        // Immich's are in no folder: marking those is for who sees every folder
        marks = shots.allSatisfy { shot in
            shot.inAlbum == nil && shot.isPicture && (me.map { me in shot.file.map { me.may(.organize, at: [$0.path]) } ?? me.mayEverywhere(.organize) } ?? true)
        }
        takesOut = album?.takesFiles == true
    }

    /// What a page can offer before anything is picked: whatever can be done with any one on it.
    static func anywhere(in shots: [Shot], me: Me?, album: AlbumPage.Info? = nil) -> ShotPowers {
        var out = ShotPowers([], me: me)
        func may(_ right: Right) -> Bool { me?.maySomewhere(right) ?? true }
        let mayOrganize = may(.organize), mayDelete = may(.delete), mayLink = me?.may(.share) ?? true, mayMake = mayOrganize || may(.add)
        for shot in shots {
            let one = ShotPowers([shot], me: me, album: album)
            out.files = out.files || one.files
            out.organizes = out.organizes || one.organizes
            out.deletes = out.deletes || one.deletes
            out.links = out.links || one.links
            out.makes = out.makes || one.makes
            out.marks = out.marks || one.marks
            out.takesOut = out.takesOut || one.takesOut
            // There's no more to find
            if out.files, out.organizes && out.marks || !mayOrganize, out.deletes || !mayDelete, out.links || !mayLink, out.makes || !mayMake { break }
        }
        return out
    }

    /// What a page offers, worked out again only when its pictures or the account are others: the bar is
    /// drawn anew with every tap, and there can be thousands of pictures.
    @MainActor final class OfPage {
        private var last: (shots: [Shot], me: Me?, takesFiles: Bool?, powers: ShotPowers)?
        private(set) var times = 0

        func powers(for shots: [Shot], me: Me?, album: AlbumPage.Info?) -> ShotPowers {
            if let last, last.me == me, last.takesFiles == album?.takesFiles, last.shots == shots { return last.powers }
            times += 1
            let powers = ShotPowers.anywhere(in: shots, me: me, album: album)
            last = (shots, me, album?.takesFiles, powers)
            return powers
        }
    }
}

/// What's done with pictures, whichever page they're on: what asks first, what goes on meanwhile, and what
/// is said about it. A page has one of these, and so has the viewer that opens over it.
@MainActor @Observable
final class ShotDeeds {
    /// What became of pictures, for the page to show at once.
    struct News {
        enum What: Equatable {
            /// They've left the page: for the Trash, or out of the album.
            case gone
            case marked(Bool)
            /// They're in this folder now.
            case moved(String)
            /// Tagged, given a category, or put in an album: a page of photos shows none of that.
            case changed
            /// The album they're in has this one on its front now, or the one the NAS chooses.
            case cover(Int?)
            case favorite(Bool)
            case archived(Bool)
            /// When or where they were taken, or their stars, are other than they were.
            case edited(PhotoChange.Field)
            /// Some went and some didn't, and the NAS doesn't say which.
            case partly
            /// The NAS went quiet over it: it may have done it, and may not.
            case unsure
        }

        var what: What
        var ids: Set<String>
        /// The words for it, when the viewer they were done in closes with the picture.
        var said: Said?
        /// It was the last picture the viewer had, which closes now.
        var closes = false
        /// What was marked, for a page to say and undo when the viewer it was done in closes.
        var marked: Marking?

        /// Whether they're to be seen no more, so that the viewer goes on to another. Hidden means gone, too.
        /// `leaving` is what being archived has to be for a picture to leave the page: in the timeline
        /// archived ones go, in the archive those put back, and elsewhere neither.
        func isGone(_ mode: SensitiveMode, leaving: Bool? = nil) -> Bool {
            if case .marked(let on) = what { return mode.leavesOut(on) }
            if case .archived(let on) = what { return on == leaving }
            return what == .gone
        }
    }

    typealias Teller = @MainActor (News) -> Void

    /// Something that's asked on a sheet, with the pictures it was asked for: the sheet's words stay as they
    /// are while the picking is over.
    struct Ask: Identifiable {
        enum What { case album, move, link }

        var what: What
        var shots: [Shot]

        var id: What { what }
        var files: [Item] { shots.compactMap(\.file) }
        /// What a link is made to: the photo as it's shown, so its edit, and not the original with what was cropped away.
        var linked: FilesExtra.SharedLinkTarget? {
            shots.lazy.compactMap { shot in shot.file.map { .file(id: shot.edit ?? $0.id, name: $0.name) } }.first
        }
    }

    /// A tag that's asked for, to put on these or to take off them.
    struct Tagging {
        var which: FilesExtra.BulkTagging
        var shots: [Shot]
    }

    /// Fewer copies came than were asked for.
    struct Short {
        var copies: Handover
        var title: String
        var why: String
    }

    var asking: Ask?
    /// A date, a place or stars asked for.
    var editing: DetailsAsk?
    var tagging: Tagging?
    var tag = ""
    /// The picture whose tile asks whether it's to go to the Trash.
    var trashing: String?
    /// Copies that are here, on their way to another app.
    var handing: Handover?
    var short: Short?
    var said: Said?
    var problem: String?
    let work = OneByOne()
    /// The files whose heart or archive mark is on its way to the NAS.
    @ObservationIgnored var marking: Set<Int> = []
    /// Goes up with each thing that became of the page's pictures: see `latest`.
    @ObservationIgnored private var changes = 0

    /// Something was done with pictures of the page, here or in the viewer.
    func noted() { changes += 1 }

    /// Asks the NAS for what's on the page. When something is done with pictures before the answer comes, it
    /// may have been put together before that: what's in the Trash now would be back on the page, and what
    /// was just marked sensitive be shown. So then it's asked again.
    func latest<T>(_ ask: () async throws -> T) async throws -> T {
        while true {
            let before = changes, got = try await ask()
            if before == changes { return got }
        }
    }

    /// Where the pages of pictures look for what the NAS is at. No folder's path starts with a slash.
    static let here = "/photos"

    /// What the NAS is doing with files, asked for on any page of pictures.
    static func going(on client: NasbyClient?) -> [FilesExtra.Underway.Change] {
        FilesExtra.Underway.shared.changes(in: here, on: client)
    }

    /// Whether the NAS is at work on this one, and it's on its way somewhere.
    static func isAway(_ shot: Shot, on client: NasbyClient?) -> Bool {
        guard let id = shot.file?.id else { return false }
        return going(on: client).contains { $0.files.contains(id) }
    }

    // ---------------------------------------------------------------- one after another

    /// Fetches a copy of each and hands them to the system's share sheet.
    func share(_ shots: [Shot], with session: Session) {
        let copies = Handover(), all = shots.count, mode = session.config?.sensitiveMode ?? .blur
        work.run(all, words: { all == 1 ? "Fetching a copy…" : "Fetching \($0.formatted()) of \(all.formatted())…" }, with: session) { i, client, part in
            var copy = try await ShotCopy.of(shots[i], from: client, progress: part)
            copy.isVeiled = mode.veils(shots[i].sensitive)
            copies.add(copy)
        } then: { [weak self] out in
            guard let self, !out.stopped else { return }
            if copies.isEmpty {
                problem = out.why
            } else if out.done.count < all {
                short = Short(copies: copies, title: "Only \(out.done.count.formatted()) of \(all.formatted()) came", why: out.why ?? "")
            } else {
                handing = copies
            }
        }
    }

    /// Says that pictures are sensitive, or aren't. The NAS takes these one at a time. That goes on when the
    /// viewer or the page is closed over it, as a move to the Trash does: this is held on to until it's done.
    /// Stopped with them, a picture somebody has just marked would be left as it was, without a word.
    func mark(_ shots: [Shot], _ on: Bool, with session: Session, _ tell: @escaping Teller) {
        let these = shots.filter { $0.sensitive != on }, all = these.count
        work.run(all, words: { all == 1 ? "Marking it…" : "Marking \($0.formatted()) of \(all.formatted())…" }, with: session) { i, client, _ in
            try await client.mark(these[i], sensitive: on)
        } then: { [self] out in
            let n = out.done.count, mode = session.config?.sensitiveMode ?? .blur
            let words = Said(n == all ? Self.words(marked: n, on, mode: mode) : "Marked \(n.formatted()) of \(all.formatted())")
            // Where some weren't marked it's said why, unless somebody stopped it, who knows that
            if n == all || out.stopped { said = words } else { problem = n == 0 ? out.why : "\(words.words). \(out.why ?? "")" }
            // Those that were so already are done with too, and don't stay picked
            let ids = Set(out.done.map { these[$0].id }).union(shots.lazy.filter { $0.sensitive == on }.map(\.id))
            if n > 0 { tell(News(what: .marked(on), ids: ids, said: words)) }
        }
    }

    /// The web's words once pictures are marked: what became of them, by this account's choice.
    nonisolated static func words(marked n: Int, _ on: Bool, mode: SensitiveMode) -> String {
        if n == 1 { return PhotoDetails.words(marked: on, mode: mode) }
        guard on else { return "Marked \(n.formatted()) as not sensitive" }
        return switch mode {
        case .show: "Marked \(n.formatted()) as sensitive: they're still shown, by your Photos options"
        case .blur: "Marked \(n.formatted()) as sensitive: they're blurred now"
        case .hide: "Marked \(n.formatted()) as sensitive: they're hidden now"
        }
    }

    // ---------------------------------------------------------------- all at once

    /// Copies of the files, kept on this iPhone. That goes on by itself, with a strip of its own on every page.
    func keep(_ shots: [Shot], with session: Session) {
        FilesExtra.BulkKeeper.shared.keep(shots.compactMap(\.file), with: session)
    }

    func trash(_ shots: [Shot], with session: Session, _ tell: @escaping Teller) {
        change(shots, "Moving \(FilesExtra.files(shots.count)) to the Trash…", means: .gone, with: session, tell) { client, ids in
            try await FilesExtra.trash(ids, with: client)
        }
    }

    func move(_ shots: [Shot], to folder: String, with session: Session, _ tell: @escaping Teller) {
        // The NAS would take one that's there already for one it has moved
        let away = shots.filter { $0.file?.folder.onDisk != folder.onDisk }
        guard !away.isEmpty else { return said = Said(shots.count == 1 ? "It's in this folder already" : "They're in this folder already") }
        change(away, "Moving \(FilesExtra.files(away.count))…", to: folder, means: .moved(folder), with: session, tell) { client, ids in
            try FilesExtra.moved(await client.move(items: ids, to: folder))
        }
    }

    /// Puts a tag on them, takes one off, or sets their category.
    func edit(_ shots: [Shot], _ what: FilesExtra.BulkChange, with session: Session, _ tell: @escaping Teller) {
        change(shots, "Updating \(FilesExtra.files(shots.count))…", means: .changed, with: session, tell) { client, ids in
            FilesExtra.BulkResult(words: "Updated \(FilesExtra.files(try await client.bulkEdit(ids, what)))")
        }
    }

    /// Takes them out of an album they were put in by hand. The files stay where they are, so it isn't asked.
    func takeOut(_ shots: [Shot], of album: AlbumPage.Info, with session: Session, _ tell: @escaping Teller) {
        let all = album.mayTakeOutAll(on: session.config)
        change(shots, "Taking out \(FilesExtra.files(shots.count))…", means: .gone, with: session, tell) { client, ids in
            let before = all ? nil : try await client.albumFacts(album.id).total
            try await client.takeOut(ids, of: album.id)
            // The NAS doesn't say that it left some in
            let after = before == nil ? nil : try? await client.albumFacts(album.id).total
            return FilesExtra.takenOut(ids.count, before: before, after: after)
        }
    }

    /// Puts a picture on the front of the album it's in. Nil has the NAS choose one again.
    func cover(_ shot: Shot?, of album: AlbumPage.Info, with session: Session, _ tell: @escaping Teller) {
        let item = shot?.file?.id, client = session.client
        Task {
            if let failed = await session.attempt({ try await $0.setCover(of: album.id, to: item) }) { return problem = failed }
            guard session.client === client else { return }
            said = Said(item == nil ? "The album has its usual cover again" : "That's the album's cover now")
            tell(News(what: .cover(item), ids: []))
        }
    }

    /// Makes one change to many files. When the NAS has taken it, what it did is said in the web's words. It
    /// may take minutes over it, from one drive to another: so it counts as under way, here and in the
    /// folders the files are in, and can't be asked for twice.
    private func change(_ shots: [Shot], _ doing: String, to folder: String? = nil, means what: News.What, with session: Session,
                        _ tell: @escaping Teller, _ work: @escaping (NasbyClient, [Int]) async throws -> FilesExtra.BulkResult) {
        let files = shots.compactMap(\.file), names = Set(shots.map(\.id)), client = session.client
        guard !files.isEmpty, let client else { return }
        let places = Set(files.map(\.folder) + [folder].compactMap { $0 } + [Self.here])
        let this = FilesExtra.Underway.Change(words: doing, places: Array(places), files: Set(files.map(\.id)), client: client)
        Task {
            await FilesExtra.Underway.shared.during(this) {
                var result: FilesExtra.BulkResult?, asked = false
                let failed = await session.attempt {
                    asked = true
                    result = try await work($0, files.map(\.id))
                }
                guard session.client === client else { return }
                if let result {
                    if let why = result.why {
                        problem = Problem.titled(result.words, why)
                        tell(News(what: .partly, ids: []))
                    } else {
                        let words = result.page.map { Said(result.words, see: $0, me: session.config?.me) } ?? Said(result.words)
                        said = words
                        tell(News(what: what, ids: names, said: words))
                    }
                } else {
                    problem = failed
                    // It went off and wasn't heard of again: one more tap would ask for it twice
                    if asked, session.away { tell(News(what: .unsure, ids: names)) }
                }
            }
        }
    }
}

extension NasbyClient {
    /// Says a picture is sensitive, or isn't, wherever it lives.
    func mark(_ shot: Shot, sensitive on: Bool) async throws {
        switch shot.home {
        case .immich(let id): try await markSensitive(asset: id, on: on)
        case .nas(let id):
            try await markSensitive(item: id, on: on)
            await Marks.shared.mark([id], on)
        }
    }
}

// MARK: - One after another

/// Something done with many pictures one after another, where the NAS takes them one at a time: copies
/// fetched to be shared, pictures marked sensitive. It goes on while its page is covered, and stops by Stop
/// or when the page is closed. What's to be finished without the page holds on to this in its `then`.
@MainActor @Observable
final class OneByOne {
    /// What came of it.
    struct Outcome {
        /// The ones that went well, by their places in the list.
        var done: [Int] = []
        /// Why the last one that didn't go well didn't.
        var why: String?
        var stopped = false
    }

    typealias Part = @MainActor @Sendable (Double) -> Void

    private(set) var busy = false
    private(set) var words = ""
    /// How far it is with all of them, 0 to 1.
    private(set) var share = 0.0
    @ObservationIgnored private var task: Task<Void, Never>?

    /// `words` are for the first, the second… `one` does it for the one in that place, and may say how
    /// much of it is done. One at a time: while it's at it, asking again does nothing.
    func run(_ count: Int, words: @escaping (Int) -> String, with session: Session,
             _ one: @escaping (Int, NasbyClient, @escaping Part) async throws -> Void, then: @escaping (Outcome) -> Void) {
        guard !busy, count > 0, let client = session.client else { return }
        busy = true
        share = 0
        self.words = words(1)
        // Held weakly: a page that's closed lets go of this, which stops the work
        task = Task { [weak self] in
            // Locked by itself meanwhile, the iPhone would cut off a long video each time
            let hold = Hold(), awake = UUID().uuidString
            Awake.stay(true, for: awake)
            defer {
                Awake.stay(false, for: awake)
                hold.end()
            }
            var out = Outcome(), again = false, at = 0
            loop: while at < count, session.client === client, client.token != nil, !Task.isCancelled {
                let now = at
                self?.words = words(now + 1)
                do {
                    // A NAS that went quiet is asked first, for a few seconds, whether it's there
                    guard await session.isBack() else { throw APIError.unreachable("Your Nasby isn't answering.") }
                    try await one(now, client) { [weak self] part in self?.share = (Double(now) + min(1, part)) / Double(count) }
                    out.done.append(now)
                    again = false
                } catch is CancellationError {
                    break loop
                } catch APIError.notSignedIn {
                    session.ended(for: client)
                    break loop
                } catch APIError.unreachable(let why) {
                    // The app may only have been put away for a while: once more. Then the NAS is gone, and
                    // the rest would fail one after another, each after a long wait.
                    if again {
                        out.why = why
                        if session.client === client { session.wentQuiet() }
                        break loop
                    }
                    again = true
                    try? await Task.sleep(for: .seconds(1))
                    continue loop
                } catch let full as CocoaError where full.code == .fileWriteOutOfSpace {
                    out.why = "There's no room left on this \(ThisDevice.name)."
                    break loop
                } catch {
                    out.why = error.localizedDescription
                }
                at += 1
                self?.share = Double(at) / Double(count)
            }
            guard let self else { return }
            busy = false
            task = nil
            guard session.client === client, client.token != nil else { return }
            out.stopped = Task.isCancelled && out.done.count < count
            then(out)
        }
    }

    func stop() { task?.cancel() }

    deinit { task?.cancel() }
}

/// How far that is, with a way to stop it: a strip like the one for files being kept on this iPhone.
struct OneByOneStrip: View {
    var work: OneByOne

    var body: some View {
        HStack(spacing: 10) {
            ProgressView(value: min(1, max(0, work.share))).tint(Theme.shared.fill).frame(width: 60)
            Text(work.words).font(.subheadline).foregroundStyle(Theme.ink).lineLimit(3).monospacedDigit()
                .frame(maxWidth: .infinity, alignment: .leading)
            Button { work.stop() } label: {
                Text("Stop").font(.subheadline.weight(.semibold)).foregroundStyle(Theme.shared.accent)
                    .frame(minWidth: 44, minHeight: 44)
                    .contentShape(Rectangle())
            }
            .accessibilityIdentifier("photosWorkStop")
        }
        .padding(.horizontal, 14).padding(.vertical, 3)
        .footStrip()
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("photosWork")
    }
}

// MARK: - Copies for another app

/// A picture as a file on this iPhone, to hand to another app.
struct ShotCopy: Sendable {
    var file: URL
    /// Made only to be handed on, so it goes when that's done. What's kept on this iPhone stays, and what
    /// was fetched to look at has a place and an end of its own.
    var isPassing: Bool
    /// It's drawn blurred for this account, unless it's tapped: see `VeiledCopy`.
    var isVeiled = false

    /// Fetches it, unless it's here already. A file of the NAS's comes whole. Of a photo in Immich the NAS
    /// has only the size a screen shows to give; a video comes whole.
    @MainActor static func of(_ shot: Shot, from client: NasbyClient, progress: @escaping OneByOne.Part) async throws -> ShotCopy {
        if let shared = shot.inAlbum {
            // Asked first: it says why not, and a NAS that says nothing isn't waited for as long as a file may take
            try await client.checkAlbumFile(shared.album, item: shared.item.id)
            let came = try await client.download(client.albumFileURL(shared.album, item: shared.item.id), expecting: shared.item.size, progress: progress)
            return try passing(came, named: shared.item.name)
        }
        switch shot.home {
        case .nas(let id):
            // Asked for anew: a list can be old, and Photos' own doesn't say when a file changed
            let now = try await client.item(shot.edit ?? id)
            if let kept = Offline.shared.file(for: now) { return ShotCopy(file: kept, isPassing: false) }
            return ShotCopy(file: try await Opened.shared.file(for: now, from: client, progress: progress), isPassing: false)
        case .immich(let id):
            // The map knows only where one was taken: neither its name nor whether it's a video
            let shot = shot.name.isEmpty ? client.shot(try await client.immichPhoto(id)) : shot
            if shot.isVideo {
                let came = try await client.download(client.immichVideoURL(id), progress: progress)
                let start = (try? FileHandle(forReadingFrom: came)).flatMap { try? $0.read(upToCount: 16) } ?? Data()
                return try passing(came, named: name(shot, ending: ending(of: start) ?? "mp4"))
            }
            let data = try await client.data(client.immichThumbURL(id, preview: true, video: false))
            let came = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
            try data.write(to: came)
            return try passing(came, named: name(shot, ending: ending(of: data.prefix(16)) ?? "jpg"))
        }
    }

    /// Among the copies that nothing keeps. Whoever it's handed to may still be reading it when the iPhone
    /// is locked, so unlike a locked folder's file it can be read then.
    private static func passing(_ came: URL, named name: String) throws -> ShotCopy {
        let file = try FilesExtra.lockedCopy(of: came, named: name)
        try? FileManager.default.setAttributes([.protectionKey: FileProtectionType.completeUntilFirstUserAuthentication], ofItemAtPath: file.path)
        return ShotCopy(file: file, isPassing: true)
    }

    /// What a copy from Immich is called: the photo's own name with the ending of what came, which may be
    /// another kind of file than the original ("IMG_0068.HEIC" comes as a JPEG).
    nonisolated static func name(_ shot: Shot, ending: String) -> String {
        let own = (shot.name as NSString).deletingPathExtension.trimmingCharacters(in: .whitespaces)
        return "\(own.isEmpty ? (shot.isVideo ? "Video" : "Photo") : own).\(ending)"
    }

    /// The kind of picture or video these first bytes are the start of, as a file's ending.
    nonisolated static func ending(of start: Data) -> String? {
        let bytes = [UInt8](start.prefix(12))
        func text(_ range: Range<Int>) -> String { bytes.count >= range.upperBound ? String(decoding: bytes[range], as: UTF8.self) : "" }
        if bytes.starts(with: [0xFF, 0xD8, 0xFF]) { return "jpg" }
        if bytes.starts(with: [0x89, 0x50, 0x4E, 0x47]) { return "png" }
        if text(0..<4) == "GIF8" { return "gif" }
        if text(0..<4) == "RIFF", text(8..<12) == "WEBP" { return "webp" }
        guard text(4..<8) == "ftyp" else { return nil }
        switch text(8..<12) {
        case "qt  ": return "mov"
        case "heic", "heix", "hevc", "mif1", "msf1": return "heic"
        case "avif", "avis": return "avif"
        default: return "mp4"
        }
    }
}

/// Copies fetched to be handed on. Those made only for that go when this does: a while after the share
/// sheet has closed, for the app they went to may still be reading them, or when it never came to one.
@MainActor
final class Handover: Identifiable {
    private(set) var copies: [ShotCopy] = []
    var isEmpty: Bool { copies.isEmpty }

    func add(_ copy: ShotCopy) { copies.append(copy) }

    deinit {
        let passing = copies.filter(\.isPassing).map(\.file)
        guard !passing.isEmpty else { return }
        Task.detached {
            try? await Task.sleep(for: .seconds(60))
            passing.forEach(FilesExtra.forgetLockedCopy)
        }
    }
}

#if os(iOS)
/// The system's share sheet for several files at once: AirDrop, Save to Files, other apps.
private struct ShareFiles: UIViewControllerRepresentable {
    var copies: [ShotCopy]

    func makeUIViewController(context: Context) -> UIActivityViewController {
        UIActivityViewController(activityItems: copies.map { $0.isVeiled ? VeiledCopy($0.file) : $0.file as Any }, applicationActivities: nil)
    }

    func updateUIViewController(_ sheet: UIActivityViewController, context: Context) {}
}

/// A copy of a picture that this account has blurred. The share sheet draws at its top what it's given, sharp:
/// of this one it has only the name and a mark. Whoever it's shared with gets it like any other.
final class VeiledCopy: NSObject, UIActivityItemSource {
    let file: URL

    init(_ file: URL) { self.file = file }

    func activityViewControllerPlaceholderItem(_ sheet: UIActivityViewController) -> Any { file }
    func activityViewController(_ sheet: UIActivityViewController, itemForActivityType activity: UIActivity.ActivityType?) -> Any? { file }

    func activityViewControllerLinkMetadata(_ sheet: UIActivityViewController) -> LPLinkMetadata? { about }

    /// Without the file's address: iOS would draw the picture from that.
    var about: LPLinkMetadata {
        let about = LPLinkMetadata()
        about.title = file.lastPathComponent
        // Gray, which can be seen on a light sheet and on a dark one
        let mark = UIImage(systemName: "eye.slash", withConfiguration: UIImage.SymbolConfiguration(pointSize: 40))
        about.iconProvider = mark.map { NSItemProvider(object: $0.withTintColor(.systemGray, renderingMode: .alwaysOriginal)) }
        return about
    }
}
#endif

// MARK: - The bar, the menu and what they ask

extension View {
    /// The questions, sheets and words of `ShotDeeds`: for a page of pictures, and for the viewer over it.
    func shotAsks(_ deeds: ShotDeeds, lift: CGFloat = 0, _ tell: @escaping ShotDeeds.Teller) -> some View {
        modifier(ShotAsks(deeds: deeds, lift: lift, tell: tell))
    }

    /// All that a page of pictures has for picking them: the bar, the strips that say how it goes, and what
    /// they ask. `shots` is everything on the page that can be picked, in its order. `details`: its date, place and
    /// stars are changed from here too.
    func shotDesk(_ deeds: ShotDeeds, _ picks: Binding<Picks>, of shots: [Shot], in album: AlbumPage.Info? = nil, details: Bool = false,
                  _ tell: @escaping ShotDeeds.Teller) -> some View {
        modifier(ShotDesk(deeds: deeds, picks: picks, shots: shots, album: album, details: details, tell: tell))
    }
}

private struct ShotAsks: ViewModifier {
    @Environment(Session.self) private var session
    @Bindable var deeds: ShotDeeds
    var lift: CGFloat = 0
    var tell: ShotDeeds.Teller

    func body(content: Content) -> some View {
        content
            .said($deeds.said, lift: lift)
            .problem($deeds.problem)
            .alert(deeds.tagging?.which.title ?? "", isPresented: Binding(get: { deeds.tagging != nil }, set: { if !$0 { deeds.tagging = nil } }),
                   presenting: deeds.tagging) { now in
                TextField("Tag", text: $deeds.tag)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                Button("Cancel", role: .cancel) {}
                Button(now.which.action) {
                    let tag = deeds.tag.trimmingCharacters(in: .whitespacesAndNewlines)
                    if !tag.isEmpty { deeds.edit(now.shots, now.which == .add ? .addTag(tag) : .removeTag(tag), with: session, tell) }
                }
                .disabled(deeds.tag.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            } message: { now in
                Text(now.which.question)
            }
            .alert(deeds.short?.title ?? "", isPresented: Binding(get: { deeds.short != nil }, set: { if !$0 { deeds.short = nil } }),
                   presenting: deeds.short) { short in
                Button("Cancel", role: .cancel) {}
                Button("Share \(short.copies.copies.count.formatted())") { deeds.handing = short.copies }
            } message: { short in
                Text(short.why)
            }
            .bareSheet(item: $deeds.asking) { ask in
                switch ask.what {
                case .album:
                    AlbumChooser(files: ask.files) { words in
                        let said = Said(words)
                        deeds.said = said
                        tell(ShotDeeds.News(what: .changed, ids: Set(ask.shots.map(\.id)), said: said))
                    }
                case .move:
                    FolderPicker(title: "Move \(FilesExtra.files(ask.files.count)) to", action: "Move here", needs: .organize) { deeds.move(ask.shots, to: $0, with: session, tell) }
                case .link:
                    if let linked = ask.linked {
                        FilesExtra.SharedLinkSheet(to: linked).presentationDetents([.medium, .large])
                    }
                }
            }
            .bareSheet(item: $deeds.handing) { ShareFiles(copies: $0.copies) }
            .bareSheet(item: $deeds.editing) { DetailsSheet(ask: $0, deeds: deeds, tell: tell) }
    }
}

private struct ShotDesk: ViewModifier {
    @Environment(Session.self) private var session
    var deeds: ShotDeeds
    @Binding var picks: Picks
    var shots: [Shot]
    var album: AlbumPage.Info?
    var details: Bool
    var tell: ShotDeeds.Teller

    func body(content: Content) -> some View {
        let going = ShotDeeds.going(on: session.client).filter(\.shows)
        content
            .shotAsks(deeds, heard)
            // Above the tab bar, and above the playing song's strip when there is one, as in Files
            .footBar {
                VStack(spacing: 0) {
                    if !going.isEmpty { FilesExtra.UnderwayStrip(changes: going).transition(.opacity) }
                    if deeds.work.busy { OneByOneStrip(work: deeds.work).transition(.opacity) }
                    if picks.on {
                        ShotBar(deeds: deeds, picks: $picks, shots: shots, album: album, details: details, tell: heard).transition(.opacity)
                    }
                }
                .animation(.easeOut(duration: 0.2), value: picks.on)
                .animation(.easeOut(duration: 0.2), value: deeds.work.busy)
                .animation(.easeOut(duration: 0.2), value: going.map(\.id))
            }
            .hidesBack(picks.on)
    }

    private func heard(_ news: ShotDeeds.News) {
        tell(news)
        if picks.on, !news.ids.isEmpty { picks.letGo(news.ids) }
    }
}

/// What can be done with the picked pictures. An account gets what it may do.
private struct ShotBar: View {
    @Environment(Session.self) private var session
    @Environment(Router.self) private var router: Router?
    var deeds: ShotDeeds
    @Binding var picks: Picks
    /// Everything on the page.
    var shots: [Shot]
    var album: AlbumPage.Info?
    var details: Bool
    var tell: ShotDeeds.Teller
    @State private var trashing = false
    @State private var ofPage = ShotPowers.OfPage()

    var body: some View {
        let chosen = shots.filter { picks.ids.contains($0.id) }
        let away = chosen.contains { ShotDeeds.isAway($0, on: session.client) }
        // The buttons are the page's, and stay where they are; which of them do something is up to what's picked
        let page = ofPage.powers(for: shots, me: session.config?.me, album: album)
        let can = ShotPowers(chosen, me: session.config?.me, album: album)
        let hasMore = page.organizes || page.makes
        let config = session.config
        let hearts = shots.contains { $0.markable(on: config) }
        let markable = !chosen.isEmpty && chosen.allSatisfy { $0.markable(on: config) }
        let loved = markable && chosen.allSatisfy { $0.has(.favorite) }
        FilesExtra.BulkBar {
            if hearts {
                FilesExtra.BulkButton(title: loved ? "Not favorite" : "Favorite", icon: loved ? "heart.fill" : "heart",
                                      says: loved ? "Not a favorite" : "Favorite") {
                    deeds.set(.favorite, !loved, of: chosen, say: .counted, with: session, tell)
                }
                .disabled(!markable)
                .accessibilityIdentifier("photosBulkFavorite")
            }
            // With the heart there's no room for it on the bar: it's in More
            if page.takesOut, !hearts, let album {
                FilesExtra.BulkButton(title: "Take out", icon: "minus.circle", says: "Take out of the album") {
                    deeds.takeOut(chosen, of: album, with: session, tell)
                }
                .accessibilityIdentifier("photosBulkTakeOut")
            }
            if page.files {
                FilesExtra.BulkButton(title: "Album", icon: "rectangle.stack.badge.plus", says: "Add to album") {
                    deeds.asking = .init(what: .album, shots: chosen)
                }
                .disabled(!can.files)
                .accessibilityIdentifier("photosBulkAlbum")
            }
            // They stay picked: what's shared is often put away next
            FilesExtra.BulkButton(title: "Share", icon: "square.and.arrow.up", says: "Share or save copies") { deeds.share(chosen, with: session) }
            .disabled(deeds.work.busy)
            .accessibilityIdentifier("photosBulkShare")
            // With five on the bar already, it's in the menu
            if page.files, !(page.takesOut && hasMore), !hearts {
                FilesExtra.BulkButton(title: "Keep", icon: "arrow.down.circle", says: "Keep on this \(ThisDevice.name)") { keep(chosen) }
                    .disabled(!can.files)
                    .accessibilityIdentifier("photosBulkKeep")
            }
            if page.deletes {
                FilesExtra.BulkButton(title: "Trash", icon: "trash", says: "Move to Trash", warns: true) { trashing = true }
                    .disabled(!can.deletes)
                    .accessibilityIdentifier("photosBulkTrash")
                    .confirmationDialog(FilesExtra.trashQuestion(chosen.count), isPresented: $trashing, titleVisibility: .visible) {
                        Button("Move to Trash", role: .destructive) { deeds.trash(chosen, with: session, tell) }
                    } message: {
                        Text(chosen.count == 1 ? "You can put it back from the Trash." : "You can put them back from the Trash.")
                    }
            }
            let edits = details && shots.contains { $0.editsDetails(config) }
            if hasMore || hearts || edits {
                more(chosen, can, page, hearts: hearts, markable: markable, edits: edits)
            } else if page.marks {
                // Immich's own, of which there's nothing else to do
                FilesExtra.BulkButton(title: "Sensitive", icon: "eye.slash", says: "Mark as sensitive") { deeds.mark(chosen, true, with: session, tell) }
                    .disabled(!can.marks || deeds.work.busy || chosen.allSatisfy(\.sensitive))
                    .accessibilityIdentifier("photosBulkSensitive")
                FilesExtra.BulkButton(title: "Not sensitive", icon: "eye") { deeds.mark(chosen, false, with: session, tell) }
                    .disabled(!can.marks || deeds.work.busy || !chosen.contains(where: \.sensitive))
                    .accessibilityIdentifier("photosBulkNotSensitive")
            }
        }
        .disabled(chosen.isEmpty || away)
    }

    private func keep(_ chosen: [Shot]) {
        deeds.keep(chosen, with: session)
        picks.stop()
    }

    /// The rest of the web's bulk bar.
    private func more(_ chosen: [Shot], _ can: ShotPowers, _ page: ShotPowers, hearts: Bool, markable: Bool, edits: Bool) -> some View {
        let editable = edits ? chosen.filter { $0.editsDetails(session.config) } : []
        let files = chosen.compactMap(\.file)
        let archived = markable && chosen.allSatisfy { $0.has(.archived) }
        return Menu {
            if edits {
                Section {
                    Button("Date and time…", systemImage: "calendar") { askDetails(.taken, editable, of: chosen) }
                    Button("Place…", systemImage: "mappin.and.ellipse") { askDetails(.place, editable, of: chosen) }
                    Button("Rating…", systemImage: "star") { askDetails(.rating, editable, of: chosen) }
                }
                .disabled(editable.isEmpty)
            }
            if hearts, page.takesOut, let album {
                Button("Take out of the album", systemImage: "minus.circle") { deeds.takeOut(chosen, of: album, with: session, tell) }
            }
            if page.takesOut || hearts, can.files {
                Button("Keep on this \(ThisDevice.name)", systemImage: "arrow.down.circle") { keep(chosen) }
            }
            if markable {
                Button(archived ? "Put back in Photos" : "Archive", systemImage: archived ? "tray.and.arrow.up" : "archivebox") {
                    deeds.set(.archived, !archived, of: chosen, say: .counted, with: session, tell)
                }
            }
            if can.marks {
                Section {
                    if chosen.contains(where: { !$0.sensitive }) {
                        Button("Mark as sensitive", systemImage: "eye.slash") { deeds.mark(chosen, true, with: session, tell) }
                    }
                    if chosen.contains(where: \.sensitive) {
                        Button("Not sensitive", systemImage: "eye") { deeds.mark(chosen, false, with: session, tell) }
                    }
                }
                .disabled(deeds.work.busy)
            }
            if can.organizes {
                Section {
                    Button("Add tag", systemImage: "tag") { ask(.add, chosen) }
                    Button("Remove tag", systemImage: "tag.slash") { ask(.remove, chosen) }
                    Menu("Set category", systemImage: "square.grid.2x2") {
                        Button("(none)") { deeds.edit(chosen, .category(""), with: session, tell) }
                        ForEach(session.config?.categories ?? [], id: \.self) { name in
                            Button(name) { deeds.edit(chosen, .category(name), with: session, tell) }
                        }
                    }
                }
            }
            Section {
                if can.organizes {
                    Button("Move to…", systemImage: "folder") { deeds.asking = .init(what: .move, shots: chosen) }
                    Button("Rename…", systemImage: "pencil") { leave(for: .rename(files)) }
                }
                if can.makes {
                    Button(files.count > 1 ? "Combine into a PDF" : "Edit pages", systemImage: "doc.on.doc") { leave(for: .pdfPages(files)) }
                }
            }
        } label: {
            FilesExtra.BulkLabel(title: "More", icon: "ellipsis.circle")
        }
        // In the order written, from the top: the menu opens upwards from the bar, and iOS would turn it round
        .menuOrder(edits ? .fixed : .automatic)
        // Picked are some that this account may do nothing of this with
        .disabled(!(can.organizes || can.makes || can.marks || markable || !editable.isEmpty || ((page.takesOut || hearts) && can.files) || (hearts && page.takesOut)))
        .accessibilityLabel("More for the selected photos")
        .accessibilityIdentifier("photosBulkMore")
    }

    private func askDetails(_ field: PhotoChange.Field, _ editable: [Shot], of chosen: [Shot]) {
        deeds.editing = DetailsAsk(field: field, shots: editable, left: chosen.count - editable.count)
    }

    private func ask(_ which: FilesExtra.BulkTagging, _ chosen: [Shot]) {
        deeds.tag = ""
        deeds.tagging = .init(which: which, shots: chosen)
    }

    /// To a page that goes on with the picked files: that was what they were picked for.
    private func leave(for route: Route) {
        router?.push(route)
        picks.stop()
    }
}

/// What can be done with one picture: held on a page, or from the viewer.
struct ShotMenu: View {
    var shot: Shot
    var deeds: ShotDeeds
    var session: Session
    /// The album it's shown in, which has things of its own to do with it.
    var album: AlbumPage.Info?
    /// Starts picking, with this one. Not in the viewer.
    var select: (() -> Void)?
    /// Leaves for the file's own page.
    var open: ((Item) -> Void)?
    var askTrash: () -> Void
    var tell: ShotDeeds.Teller

    var body: some View {
        let can = ShotPowers([shot], me: session.config?.me, album: album)
        let markable = shot.markable(on: session.config), loved = shot.has(.favorite), archived = shot.has(.archived)
        if let select {
            Section { Button("Select", systemImage: "checkmark.circle", action: select) }
            // The viewer has its own heart
            if markable {
                Section {
                    Button(loved ? "Not a favorite" : "Favorite", systemImage: loved ? "heart.fill" : "heart") {
                        deeds.set(.favorite, !loved, of: [shot], say: .nothing, with: session, tell)
                    }
                }
            }
        }
        Section {
            Button("Share or save a copy", systemImage: "square.and.arrow.up") { deeds.share([shot], with: session) }.disabled(deeds.work.busy)
            if can.files, let file = shot.file {
                Button("Add to album", systemImage: "rectangle.stack.badge.plus") { deeds.asking = .init(what: .album, shots: [shot]) }
                if !Offline.shared.has(file.id) {
                    Button("Keep on this \(ThisDevice.name)", systemImage: "arrow.down.circle") {
                        deeds.keep([shot], with: session)
                        // The strip that says how it goes is on the page under the viewer
                        if select == nil { deeds.said = Said("Keeping a copy on this \(ThisDevice.name)…") }
                    }
                }
                if can.links { Button("Share a link…", systemImage: "link") { deeds.asking = .init(what: .link, shots: [shot]) } }
                if let open { Button("Go to the file", systemImage: "doc") { open(file) } }
            }
            if let link = shot.link { Link(destination: link) { Label("Open in Immich", systemImage: "arrow.up.forward.square") } }
        }
        Section {
            if markable {
                Button(archived ? "Put back in Photos" : "Archive", systemImage: archived ? "tray.and.arrow.up" : "archivebox") {
                    deeds.set(.archived, !archived, of: [shot], say: .one, with: session, tell)
                }
            }
            // The NAS takes no cover that this account can't open, which comes without its folder
            if let album, shot.isPicture, album.mine || can.takesOut, album.cover != shot.file?.id, shot.file?.path != "" {
                Button("Use as the album's cover", systemImage: "photo.on.rectangle") { deeds.cover(shot, of: album, with: session, tell) }
            }
            if can.marks {
                Button(shot.sensitive ? "Not sensitive" : "Mark as sensitive", systemImage: shot.sensitive ? "eye" : "eye.slash") {
                    deeds.mark([shot], !shot.sensitive, with: session, tell)
                }
                .disabled(deeds.work.busy)
            }
            if can.takesOut, let album {
                Button("Take out of the album", systemImage: "minus.circle") { deeds.takeOut([shot], of: album, with: session, tell) }
            }
        }
        if can.organizes || can.deletes {
            Section {
                if can.organizes { Button("Move", systemImage: "folder") { deeds.asking = .init(what: .move, shots: [shot]) } }
                if can.deletes { Button("Move to Trash", systemImage: "trash", role: .destructive, action: askTrash).tint(.red) }
            }
        }
    }
}

extension View {
    /// A tile held down: the whole picture, and what can be done with it. `first` is what its page has of
    /// its own to do, over the rest. While pictures are being picked there's no menu.
    func heldForMenu(_ shot: Shot?, veiled: Bool, _ picks: Binding<Picks>, _ deeds: ShotDeeds, _ session: Session, in album: AlbumPage.Info? = nil,
                     open: @escaping (Item) -> Void, tell: @escaping ShotDeeds.Teller, @ViewBuilder first: () -> some View = { EmptyView() }) -> some View {
        modifier(HeldTile(shot: shot, veiled: veiled, picks: picks, deeds: deeds, session: session, album: album, open: open, tell: tell, first: first()))
    }

    /// Asks before a picture goes to the Trash. It hangs on the tile, or on the button of the menu it was
    /// asked from: iOS draws the question beside what it's attached to.
    func asksToTrash(_ shot: Shot?, _ deeds: ShotDeeds, _ session: Session, _ tell: @escaping ShotDeeds.Teller) -> some View {
        let isAsked = Binding(get: { shot != nil && deeds.trashing == shot?.id }, set: { if !$0, deeds.trashing == shot?.id { deeds.trashing = nil } })
        return confirmationDialog("Move “\(shot?.file?.name ?? "")” to the Trash?", isPresented: isAsked, titleVisibility: .visible) {
            Button("Move to Trash", role: .destructive) {
                if let shot { deeds.trash([shot], with: session, tell) }
            }
        } message: {
            Text("It stays in Nasby's Trash for a while, where it can be put back.")
        }
    }
}

private struct HeldTile<First: View>: ViewModifier {
    var shot: Shot?
    var veiled: Bool
    @Binding var picks: Picks
    var deeds: ShotDeeds
    var session: Session
    var album: AlbumPage.Info?
    var open: (Item) -> Void
    var tell: ShotDeeds.Teller
    var first: First

    func body(content: Content) -> some View {
        Group {
            if let shot, shot.isPicture {
                content.contextMenu { menu(shot) } preview: { ShotPeek(shot: shot, veiled: veiled, session: session) }
            } else {
                // A song or a paper is on its tile whole
                content.contextMenu { if let shot { menu(shot) } }
            }
        }
        .asksToTrash(shot, deeds, session, tell)
    }

    @ViewBuilder private func menu(_ shot: Shot) -> some View {
        if !picks.on {
            first
            ShotMenu(shot: shot, deeds: deeds, session: session, album: album, select: { picks.start(with: shot.id) }, open: open,
                     askTrash: { deeds.trashing = shot.id }, tell: tell)
        }
    }
}
