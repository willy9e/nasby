import XCTest
#if os(iOS)
import UIKit
#else
import ImageIO
#endif
@testable import Nasby

extension ServerTests {
    /// The table of who may do what, and where. Every kind of account asks the NAS for all that the app can offer, in every kind of folder,
    /// by the calls the app makes for it. Before each the app's own functions have said whether it's offered, the very ones its pages ask, and
    /// that has to be what the NAS answers: an offer that's turned down is a fault, and so is what would be done and is offered nowhere.
    /// It fails once, with a line for each. What differs and stays as it is stands in `known`, by name and with the reason.
    func testTheAppOffersWhatTheNASThenDoes() async throws {
        let owner = try await client()
        let config = try await owner.config()
        let table = WhoMayWhat(owner: owner, config: config)
        addTeardownBlock { try await table.clear() }
        let rows = try await table.rows(), faults = table.faults(in: rows)
        XCTAssertGreaterThan(rows.count, table.isOld ? 500 : 2000)
        if !faults.isEmpty { XCTFail("\(faults.count) of \(rows.count) questions:\n" + faults.joined(separator: "\n")) }
    }
}

/// So many at a time, each as soon as there's room for it. What came of them is in the order they were given in.
private func sideBySide<In: Sendable, Out: Sendable>(_ most: Int, _ all: [In], _ work: @escaping @Sendable (In) async throws -> Out) async throws -> [Out] {
    try await withThrowingTaskGroup(of: (Int, Out).self) { group in
        var out = [Out?](repeating: nil, count: all.count), next = 0
        while next < min(most, all.count) {
            group.addTask { [next] in (next, try await work(all[next])) }
            next += 1
        }
        while let (n, one) = try await group.next() {
            out[n] = one
            if next < all.count {
                group.addTask { [next] in (next, try await work(all[next])) }
                next += 1
            }
        }
        return out.compactMap(\.self)
    }
}

private struct WhoMayWhat: Sendable {
    let owner: NasbyClient
    /// What the NAS says of itself: its version, and what it has.
    let config: ServerConfig
    /// A NAS from before there were switches. It knows editors and viewers.
    var isOld: Bool { !config.me.hasSwitches }
    /// From 0.23.18 on a NAS keeps the accounts' private files apart, and turns some of what one does to another's down.
    var keepsApart: Bool { config.isAtLeast("0.23.18") }
    let tag = "table\(Int.random(in: 100_000...999_999))", secret = "Aa1-\(UUID().uuidString)"          // made up, for made-up accounts

    // MARK: - One line

    enum Answer: Sendable, Equatable {
        /// With the NAS's words when it's a mistake in what was asked, and not about who asks.
        case yes(String? = nil), no(String)
        /// Too many questions at once, a mistake of the NAS's own, or nobody there: it says nothing about who may do what.
        case neither(String)
    }

    struct Row: Sendable {
        var who: String, what: String, place: String
        /// Where this account is shown the thing, and whether it's offered there. Empty when it isn't shown it at all.
        var offers: [(at: String, says: Bool)]
        var nas: Answer

        /// Each place in the app that says something else than the NAS, in a line.
        var faults: [(is: Fault, line: String)] {
            let line = "\(who) | \(what) | \(place)"
            switch nas {
            case .neither(let words): return [(.unanswered, "\(line) | no answer to go by: \(words)")]
            case .yes(let words):
                let nas = "the NAS: yes" + (words.map { ", but \($0)" } ?? "")
                return offers.isEmpty ? [(.hidden, "\(line) | the app: isn't shown | \(nas)")] : offers.filter { !$0.says }.map { (.hidden, "\(line) | the app (\($0.at)): no | \(nas)") }
            case .no(let words): return offers.filter(\.says).map { (.offered, "\(line) | the app (\($0.at)): yes | the NAS: \(words)") }
            }
        }
    }

    /// The app hides what the NAS would do, or offers what it turns down.
    enum Fault: Sendable { case hidden, offered, unanswered }

    /// The NAS said "done", and nothing was: the words say why.
    struct Nothing: Error { var words: String }

    /// What one account asks in one place.
    struct Sheet {
        var who: String, place: String
        var rows: [Row] = []

        /// Asks for something to be done. `isMadeUp` is for what's asked about something that isn't there: the NAS looks first at who is
        /// asking, so "not found" says that this one may. Answers whether it was a yes.
        @discardableResult
        mutating func ask(_ what: String, _ offers: KeyValuePairs<String, Bool?>, isMadeUp: Bool = false, _ work: () async throws -> Void) async -> Bool {
            let nas = await Self.answer(isMadeUp, work)
            rows.append(Row(who: who, what: what, place: place, offers: offers.compactMap { at, says in says.map { (at, $0) } }, nas: nas))
            if case .yes = nas { return true }
            return false
        }

        /// The same for what the NAS answers with how much was done, and why the rest wasn't.
        @discardableResult
        mutating func count(_ what: String, _ offers: KeyValuePairs<String, Bool?>, _ work: () async throws -> (done: Int, why: [String])) async -> Bool {
            await ask(what, offers) {
                let reply = try await work()
                if reply.done == 0 { throw Nothing(words: reply.why.first ?? "none") }
            }
        }

        private static func answer(_ isMadeUp: Bool, _ work: () async throws -> Void) async -> Answer {
            do {
                try await work()
                return .yes()
            } catch let nothing as Nothing {
                return .no("nothing was done: \(nothing.words)")
            } catch APIError.notAllowed(let words) {
                return .no("403 \(words)")
            } catch APIError.notFound(let words) {
                return isMadeUp ? .yes("404 \(words)") : .no("404 \(words)")
            } catch is Asking.NotHere {                     // the AI is an add-on, which the test server hasn't got
                return .yes("there's no AI")
            } catch APIError.server(let status, let words) where (400..<500).contains(status) && status != 408 {
                // It's about what was asked, and not about who asks. But for these
                return refusals.contains(where: words.contains) ? .no("\(status) \(words)") : .yes("\(status) \(words)")
            } catch {
                return .neither("\(error)")
            }
        }

        /// What the NAS says of a place, or of what isn't there for an account, with the numbers it has for a mistake in the question.
        private static let refusals = ["so only the owner can do that", "your own folder", "private folder, called after", "locked folder", "Locked folders",
                                       "a place inside Nasby", "Pick a folder", "not found or already undone", "not pending", "not in the Trash"]
    }

    // MARK: - Who

    struct Kind: Sendable {
        var key: String, who: String, level: Level, rights: Set<Right>
        /// Kept to `Documents`, `Books` and some folders in its corner.
        var isKept = false
    }

    private var kinds: [Kind] {
        if isOld {
            return [Kind(key: "editor", who: "an editor", level: .editor, rights: []), Kind(key: "viewer", who: "a viewer", level: .viewer, rights: []),
                    Kind(key: "kept-editor", who: "an editor kept to folders", level: .editor, rights: [], isKept: true),
                    Kind(key: "kept-viewer", who: "a viewer kept to folders", level: .viewer, rights: [], isKept: true)]
        }
        return [Kind(key: "admin", who: "an Admin", level: .admin, rights: Level.admin.starts), Kind(key: "editor", who: "an Editor", level: .editor, rights: Level.editor.starts),
                Kind(key: "no-delete", who: "an Editor without Delete", level: .editor, rights: Level.editor.starts.subtracting([.delete])),
                Kind(key: "contributor", who: "a Contributor", level: .contributor, rights: Level.contributor.starts), Kind(key: "viewer", who: "a Viewer", level: .viewer, rights: Level.viewer.starts)]
            + Right.allCases.map { Kind(key: "only-\($0)", who: "only \($0)", level: .viewer, rights: [$0]) }
            + [Kind(key: "kept-contributor", who: "a Contributor kept to folders", level: .contributor, rights: Level.contributor.starts, isKept: true),
               Kind(key: "kept-editor", who: "an Editor kept to folders", level: .editor, rights: Level.editor.starts, isKept: true)]
    }

    /// One of them, signed in.
    struct Person: Sendable {
        var key: String, who: String, nas: NasbyClient, me: Me, inbox: String
        /// Where it may put anything: its private folder. The owner has none, and takes another.
        var own: String
        /// The folder in "Empty folder" that its own folders are in, for one that's kept to some.
        var corner: String?
        /// The folders that "Find a folder" looks through.
        var found: Set<String> = []
    }

    private var common: String { "Documents/Table \(tag)" }
    /// Where everybody's private folders are for a while, at the end.
    private var house: String { "Empty folder/House \(tag)" }
    private var theirs: String { "Users/somebody-\(tag)" }

    private func make(_ kind: Kind) async throws {
        let corner = "Empty folder/Corner \(kind.key) \(tag)"
        if kind.isKept { for path in ["Kept", "Kept too", "Given", "Given too", "Given with more/In it", "Outside"].map({ "\(corner)/\($0)" }) { try await owner.newFolder(in: Upkeep.folder(path), name: Upkeep.name(path)) } }
        let folders = kind.isKept ? ["Documents", "Books", house, "\(corner)/Kept", "\(corner)/Kept too"] : [], name = "\(kind.key)-\(tag)"
        if isOld { return try await owner.addAccount(name: name, password: secret, role: kind.level.rawValue, folders: folders) }
        var asked: [String: J] = ["name": .s(name), "password": .s(secret), "level": .s(kind.level.rawValue), "folders": .strings(folders), "everything": .b(folders.isEmpty)]
        if kind.level != .admin { asked["rights"] = .strings(kind.rights.map(\.rawValue)) }
        try await owner.act("/api/accounts", .o(asked))
    }

    private func signIn(_ kind: Kind) async throws -> Person {
        let nas = NasbyClient(base: ServerTests.base)
        try await nas.login(password: secret, name: "\(kind.key)-\(tag)")
        let config = try await nas.config()
        return Person(key: kind.key, who: kind.who, nas: nas, me: config.me, inbox: config.inbox, own: try XCTUnwrap(config.me.home),
                      corner: kind.isKept ? "Empty folder/Corner \(kind.key) \(tag)" : nil)
    }

    // MARK: - Where

    struct Place: Sendable {
        var name: String, path: String
        /// The owner puts two files in it for the account, to do things with.
        var hasFiles = true
        /// Another one like it, which is moved in its place. For those that an account doesn't get back.
        var twin: String?
        /// What this account isn't asked to do: it would be done, and taken away from under everybody.
        var without: Set<String> = []
        /// It comes when all the others are through.
        var isLast = false
    }

    private func places(of p: Person) -> [Place] {
        var all = [Place(name: "a folder everybody has", path: "\(common)/\(p.key)"), Place(name: "one further down", path: "\(common)/Below/\(p.key)"),
                   Place(name: "somebody else's private folder", path: "\(theirs)/\(p.key)"), Place(name: "what somebody shared from theirs", path: "\(theirs)/For all/\(p.key)"),
                   Place(name: "somebody's private folder itself", path: theirs, hasFiles: false, without: p.me.runsIt ? ["trash it"] : []),
                   Place(name: "a locked folder", path: "\(common)/Locked", hasFiles: false),
                   // A NAS that doesn't keep the accounts apart lets an editor rename, move and trash this one and their private folder, which would
                   // take them from under what else is being asked. So there the two come after all the rest, one at a time
                   Place(name: "the folder with all private ones", path: "Users", hasFiles: false, without: p.me.runsIt ? ["rename it", "move it", "trash it"] : [], isLast: !keepsApart),
                   Place(name: "a folder with that one in it", path: house, hasFiles: false, without: p.me.runsIt ? ["trash it"] : [], isLast: true)]
        if p.me.home != nil {
            all += [Place(name: "in the private folder", path: "\(p.own)/Mine"), Place(name: "the private folder itself", path: p.own, hasFiles: false, isLast: !keepsApart)]
        }
        if let corner = p.corner {
            all += [Place(name: "the folder it's kept to", path: "\(corner)/Kept", twin: "\(corner)/Kept too"), Place(name: "a folder outside its own", path: "\(corner)/Outside"),
                    Place(name: "a folder shared with it", path: "\(corner)/Given", twin: "\(corner)/Given too"), Place(name: "a folder in one shared with it", path: "\(corner)/Given with more/In it"),
                    Place(name: "the way down to its own", path: corner, hasFiles: false)]
        }
        return all
    }

    /// One account in one place, with the numbers of what's there for it.
    struct Visit: Sendable {
        var person: Person, place: Place, number: Int
        /// A folder in the account's private one, to move things to, and a file that's in it.
        var aside: String { "\(person.own)/Aside \(number)" }
        var spare = 0
        /// In the place itself, a PDF of two pages and a picture.
        var pdf = 0, picture = 0
    }

    // MARK: - All of it

    /// What there is to ask about besides folders.
    struct World: Sendable {
        /// Two accounts that things are done to: somebody's, whose private folder is looked into, and the Admin's.
        var somebody: Account, admin: Account?
        /// An album of the owner's that everybody may put things in.
        var album: Int
        /// One that waits in Review for each account, by its key, and a PDF that has a password.
        var waiting: [String: Int], locked: [String: Int] = [:]
        var views: [Filing.SavedView]
        var photo: Photo?
    }

    func rows() async throws -> [Row] {
        // What the owner has made before anybody asks
        for path in ["\(common)/Aside", "\(common)/Below", "\(common)/Locked", house] { try await owner.newFolder(in: Upkeep.folder(path), name: Upkeep.name(path)) }
        try await withPasswords(["owner"] + kinds.map(\.key))
        _ = try await sideBySide(5, kinds + [Kind(key: "somebody", who: "somebody", level: .viewer, rights: [])]) { try await make($0) }
        let accounts = try await owner.accounts().filter { $0.name.hasSuffix(tag) }, somebody = try XCTUnwrap(accounts.first { $0.name.hasPrefix("somebody") })
        let ids = accounts.filter { $0.id != somebody.id }.map(\.id)
        try await owner.newFolder(in: theirs, name: "For all")
        try await owner.shareFolder("\(theirs)/For all", with: ids)
        let album = try await owner.makeAlbum("For all \(tag)")
        try await owner.shareAlbum(album, with: ids)
        try await owner.letOthersAdd(true, to: album)
        _ = try await owner.lockFolder("\(common)/Locked")

        // More at a time, and the NAS takes it for somebody trying passwords
        let config = try await owner.config()
        var people = [Person(key: "owner", who: "the owner", nas: owner, me: config.me, inbox: config.inbox, own: "\(common)/Aside")]
        people += try await sideBySide(3, kinds) { try await signIn($0) }
        for p in people {
            guard let corner = p.corner, let id = accounts.first(where: { $0.name == "\(p.key)-\(tag)" })?.id else { continue }
            for name in ["Given", "Given too", "Given with more"] { try await owner.shareFolder("\(corner)/\(name)", with: [id]) }
        }
        let visits = try await filled(people)
        people = try await asTheyAre(people)
        var world = World(somebody: somebody, admin: accounts.first { $0.level == Level.admin.rawValue }, album: album, waiting: try await waiting(for: people),
                          views: try await owner.savedViews(), photo: try await owner.photoTimeline().items.first)

        // The owner goes from place to place one after another: the NAS keeps its locked folders in one list, and of two that are
        // locked or unlocked at the same moment it can forget one
        let first = visits.filter { !$0.place.isLast }, now = people, about = world
        async let owners = asks(first.filter { $0.person.key == "owner" }, by: now, 1, about)
        var rows = try await asks(first.filter { $0.person.key != "owner" }, by: now, isOld ? 6 : 15, about)         // an older NAS drops some of more
        rows += try await owners
        world.locked = try await locked(for: people)
        rows += try await sideBySide(8, people) { [world] in try await asksEverywhere($0, world) }.flatMap(\.self)

        // A NAS from before there were switches can't move a folder back to the top, so it keeps them where they are
        if isOld {
            if keepsApart { return rows }
            // There the folders that were left for last come now, when nothing else needs what's in them
            // The one with all private ones at the very end: trashing it takes everybody's files with it for a moment
            let left = visits.filter { $0.place.isLast && $0.place.path != house }
            rows += try await asks(left.filter { $0.place.path != "Users" }, by: people, 1, world)
            // What was in the Trash and is back has another number once the NAS has looked again
            try await owner.scanNow()
            var all = left.filter { $0.place.path == "Users" }
            for n in all.indices { all[n].spare = try await numbers(of: ["spare \(all[n].person.key) \(tag).txt"], in: all[n].aside)[0] }
            return try await rows + asks(all, by: people, 1, world)
        }

        // Everybody's private folders can be moved, and the NAS goes by where they are then. In one that isn't at the top there are other
        // things as well: an account may open it and add to it, and what would take the others' along is for whoever runs Nasby
        var sheet = Sheet(who: people[0].who, place: "the folder with all private ones")
        let users = try await owner.browse().folders.first { $0.name == "Users" }.map { FilesExtra.FolderPowers(listed: $0, at: "Users", me: people[0].me) }
        guard await sheet.count("move it", ["its menu": users?.moves], { let r = try await owner.move(folders: ["Users"], to: house); return (r.moved, r.errors) }) else { return rows + sheet.rows }
        people = try await asTheyAre(people)
        let last = visits.filter(\.place.isLast)
        rows += try await sheet.rows + asks(last.filter { !$0.person.me.runsIt }, by: people, 16, world) + asks(last.filter(\.person.me.runsIt), by: people, 1, world)
        try await owner.move(folders: ["\(house)/Users"], to: "").checked()
        return rows
    }

    /// What the NAS says of each now, and the folders each can find by name.
    private func asTheyAre(_ people: [Person]) async throws -> [Person] {
        try await sideBySide(8, people) { p in
            var p = p
            p.me = try await p.nas.config().me
            p.own = p.me.home ?? p.own
            p.found = Set(try await p.nas.folders(for: p.me, deep: 4))
            return p
        }
    }

    /// Everything asked in these places, so many of them at a time.
    private func asks(_ visits: [Visit], by people: [Person], _ most: Int, _ world: World) async throws -> [Row] {
        try await sideBySide(most, visits) { visit in
            var visit = visit
            visit.person = people.first { $0.key == visit.person.key } ?? visit.person
            do {
                return try await asks(visit, world)
            } catch {
                throw Nothing(words: "\(visit.person.who), \(visit.place.name): \(error)")
            }
        }.flatMap(\.self)
    }

    /// The folders of all accounts, and in them what's asked about.
    private func filled(_ people: [Person]) async throws -> [Visit] {
        let page = CGRect(x: 0, y: 0, width: 200, height: 200)
        #if os(iOS)
        let pdf = UIGraphicsPDFRenderer(bounds: page).pdfData { file in for _ in 0..<2 { file.beginPage() } }
        let picture = UIGraphicsImageRenderer(size: CGSize(width: 40, height: 40)).pngData { UIColor.orange.setFill(); $0.fill(page) }
        #else
        let pdf = drawnPDF(page, pages: 2)
        let picture = drawnPicture(side: 40)
        #endif
        let visits = people.flatMap { p in places(of: p).enumerated().map { Visit(person: p, place: $1, number: $0) } }
        _ = try await sideBySide(16, visits) { visit in
            let path = visit.place.path, name = "\(visit.person.key) \(tag)"
            try await owner.newFolder(in: visit.person.own, name: Upkeep.name(visit.aside))
            try await owner.upload(Data("made up".utf8), name: "spare \(name).txt", to: visit.aside)
            guard visit.place.hasFiles else { return }
            if visit.person.corner.map({ path.hasPrefix($0) }) != true { try await owner.newFolder(in: Upkeep.folder(path), name: Upkeep.name(path)) }
            try await owner.upload(pdf, name: "pages \(name).pdf", to: path)
            try await owner.upload(picture, name: "picture \(name).png", to: path)
        }
        if isOld { try await owner.scanNow() }                  // it lists a file once it has looked through its folders
        return try await sideBySide(16, visits) { visit in
            var visit = visit
            let name = "\(visit.person.key) \(tag)"
            visit.spare = try await numbers(of: ["spare \(name).txt"], in: visit.aside)[0]
            if visit.place.hasFiles {
                let files = try await numbers(of: ["pages \(name).pdf", "picture \(name).png"], in: visit.place.path)
                (visit.pdf, visit.picture) = (files[0], files[1])
            }
            return visit
        }
    }

    private func numbers(of names: [String], in folder: String) async throws -> [Int] {
        for _ in 0..<60 {
            let files = try await owner.browse(folder).files, ids = names.compactMap { name in files.first { $0.name == name }?.id }
            if ids.count == names.count { return ids }
            try await Task.sleep(for: .milliseconds(500))
        }
        throw Nothing(words: "The NAS doesn't list \(names) in \(folder)")
    }

    /// A PDF for each account that opens only with a password.
    private func withPasswords(_ keys: [String]) async throws {
        let secrets = [kCGPDFContextUserPassword as String: "made up", kCGPDFContextOwnerPassword as String: "made up too"]
        #if os(iOS)
        let format = UIGraphicsPDFRendererFormat()
        format.documentInfo = secrets
        let pdf = UIGraphicsPDFRenderer(bounds: CGRect(x: 0, y: 0, width: 200, height: 200), format: format).pdfData { $0.beginPage() }
        #else
        let pdf = drawnPDF(CGRect(x: 0, y: 0, width: 200, height: 200), pages: 1, info: secrets)
        #endif
        _ = try await sideBySide(8, keys) { try await owner.upload(pdf, name: "locked \($0) \(tag).pdf", to: "\(common)/Aside") }
        if isOld { try await owner.scanNow() }
    }

    /// A rule of the owner's puts a file into Review for each account.
    private func waiting(for people: [Person]) async throws -> [String: Int] {
        let folder = "\(common)/Aside", names = people.map { "to review \($0.key) \(tag).txt" }
        _ = try await sideBySide(8, names) { try await owner.upload(Data("made up".utf8), name: $0, to: folder) }
        if isOld { try await owner.scanNow() }
        _ = try await numbers(of: names, in: folder)
        var rule = Filing.Rule.blank
        (rule.name, rule.field, rule.matchType, rule.pattern, rule.targetFolder) = ("Review \(tag)", "name", "regex", "^to review .* \(tag)", "\(common)/Below")
        rule = try await owner.makeRule(rule)
        _ = try await owner.applyRule(rule.id)
        try await owner.deleteRule(rule.id)
        let rows = try await owner.suggestions(limit: 500)
        return Dictionary(people.compactMap { p in rows.first { $0.fromPath.hasSuffix("/to review \(p.key) \(tag).txt") }.map { (p.key, $0.id) } }) { a, _ in a }
    }

    /// The PDFs with a password, by account: the NAS says so of one once it has read it. None on a NAS that doesn't ask for passwords.
    private func locked(for people: [Person]) async throws -> [String: Int] {
        for _ in 0..<60 {
            let all: [LockedPdf]
            do { all = try await owner.lockedPdfs() } catch APIError.notFound { return [:] }          // the app's Home says nothing of them then
            let files = all.filter { $0.name.hasSuffix("\(tag).pdf") }
            if files.count == people.count { return Dictionary(people.compactMap { p in files.first { $0.name == "locked \(p.key) \(tag).pdf" }.map { (p.key, $0.id) } }) { a, _ in a } }
            try await Task.sleep(for: .milliseconds(500))
        }
        throw Nothing(words: "The NAS doesn't say which PDFs have a password")
    }

    // MARK: - What's asked in a place

    /// What an account gets to see of a folder. Nil when there isn't one for it.
    private func shown(_ path: String, to p: Person) async throws -> BrowseResult? {
        do {
            let page = try await p.nas.browse(path)
            return page.missing == true || page.locked == true ? nil : page
        } catch APIError.notFound, APIError.notAllowed {
            return nil
        }
    }

    private func asks(_ v: Visit, _ world: World) async throws -> [Row] {
        let p = v.person, me = p.me, nas = p.nas, path = v.place.path, name = Upkeep.name(path), mine = "\(p.key) \(tag)"
        var sheet = Sheet(who: p.who, place: v.place.name)
        let listed = try await shown(Upkeep.folder(path), to: p)?.folders.first { $0.name == name }
        // A NAS from before there were switches answers for a locked folder as for an empty one. Nobody gets to its page there: the
        // owner's list says it's locked, and nobody else's has it
        let page = listed?.locked == true || (isOld && listed == nil && path == "\(common)/Locked") ? nil : try await shown(path, to: p)
        let here = page.map { FilesExtra.FolderPowers(page: path, showing: $0.folders, me: me) }
        let inList = listed.map { FilesExtra.FolderPowers(listed: $0, at: path, me: me) }
        /// The sheet for choosing a folder, which has a button for this one when it may be used.
        func picks(_ right: Right) -> Bool? { page.map { FilesExtra.may(right, in: path, showing: $0.folders, me: me) } }

        await sheet.ask("find it", ["Find a folder": p.found.contains(path)]) { if page == nil { throw Nothing(words: "it isn't shown") } }
        await sheet.ask("add a file", ["its page": here?.adds, "the chooser": picks(.add)]) { try await nas.upload(Data("made up".utf8), name: "added by \(mine).txt", to: path) }
        await sheet.ask("make a folder", ["its page": here?.adds, "the chooser": picks(.add)]) { try await nas.newFolder(in: path, name: "Made by \(mine)", there: true) }
        await sheet.count("move a file there", ["the chooser": picks(.organize)]) { let r = try await nas.move(items: [v.spare], to: path); return (r.moved, r.errors) }
        await sheet.ask("get files by a link", ["its page": here?.gets]) { _ = try await nas.dropLink(into: path, .init(title: tag)) }
        await sheet.ask("have a phone send there", ["Add a phone": page.map { _ in (!me.hasSwitches || picks(.add) == true) && AddPhoneView.mayUse(path, me: me) }]) {
            try await nas.removeDeviceKey(nas.makeDeviceKey(name: mine, folder: path).id)
        }
        await sheet.ask("make a link to it", ["its page": here?.links, "its menu": inList?.links]) { _ = try await nas.shareLink(to: .folder(path), .init(note: tag)) }
        await sheet.ask("share it with somebody", ["its page": here?.gives, "its menu": inList?.gives]) { try await nas.shareFolder(path, with: [world.somebody.id]) }
        await sheet.count("change what's in it by asking", ["Ask": page.map { _ in me.mayChangeByAsking(in: path) }]) {
            try await change("Tag all \(mine) files as asked \(v.number)", in: path, by: nas)          // each with its own: one place lies in another
        }
        if v.place.hasFiles {
            sheet = try await asksOfFiles(v, page, world, sheet)
            if await sheet.ask("lock it", ["its menu": inList?.locks], { _ = try await nas.lockFolder(path) }) { try await owner.stopLocking(path, password: ServerTests.password) }
        }

        // The folder itself comes last. It goes back where it was, for what's asked next
        let above = Upkeep.folder(path), aside = Me.path(v.aside, isIn: path) ? common : v.aside, without = v.place.without
        // A NAS that lets an account do this makes a private folder again as soon as its account asks for anything, so what was renamed or moved couldn't go
        // back beside the new one. There the two are asked to take the name they have, and to go into themselves: the NAS looks first
        // at whether this account may, and saying that there's one already, or that it can't go there, is a yes
        let isStuck = !keepsApart && (path == "Users" || path == p.own)
        if !without.contains("rename it"), await sheet.ask("rename it", ["its menu": inList?.renames], {
            try await nas.rename(folder: path, to: isStuck ? name : "\(name) renamed")
        }), !isStuck {
            try await owner.rename(folder: "\(above)/\(name) renamed", to: name)
        }
        if !without.contains("move it"), await sheet.count("move it", ["its menu": inList?.moves], {
            let r = try await nas.move(folders: [v.place.twin ?? path], to: isStuck ? path : aside)
            if isStuck, r.errors.contains(where: { $0.contains("into itself") }) { return (1, []) }
            return (r.moved, r.errors)
        }), v.place.twin == nil, !isStuck {
            try await owner.move(folders: ["\(aside)/\(name)"], to: above).checked()
        }
        if !without.contains("trash it"), await sheet.count("trash it", ["its menu": inList?.trashes], {
            let r = try await nas.trash(folders: [path])
            return (r.trashed, r.errors)
        }), isStuck {
            // The next account is asked about it too
            let entry = try await owner.trashList().items.first { $0.from == path && $0.folder }
            _ = try await owner.trash(folders: [path])                  // the new one, so that the old one gets its name back
            try await owner.restore([XCTUnwrap(entry, path).path])
        }
        return sheet.rows
    }

    /// The same of two files in it, as their pages and menus offer it, and the bars for several.
    private func asksOfFiles(_ v: Visit, _ page: BrowseResult?, _ world: World, _ sheet: Sheet) async throws -> Sheet {
        let p = v.person, me = p.me, nas = p.nas, path = v.place.path, mine = "\(p.key) \(tag)"
        var sheet = sheet
        let pdf = page?.files.first { $0.id == v.pdf }, picture = page?.files.first { $0.id == v.picture }
        func may(_ right: Right, _ file: Item?) -> Bool? { file.map { me.may(right, at: [$0.path]) } }
        func bar(_ files: Item?...) -> FilesExtra.FilePowers? { files.contains(nil) ? nil : FilesExtra.FilePowers(files.compactMap(\.self), me: me) }
        let photo = picture.map { ShotPowers([nas.shot($0)], me: me) }, leaves = (0..<2).map { PdfTools.Leaf(id: $0, item: v.pdf, page: $0, w: 200, h: 200) }

        await sheet.ask("open a file", ["its folder": pdf != nil]) { _ = try await nas.item(v.pdf) }
        await sheet.ask("change a file's details", ["its page": may(.organize, pdf), "the bar": bar(pdf)?.organizes]) { _ = try await nas.edit(item: v.pdf, ["title": "Made up"]) }
        await sheet.count("tag two files", ["the bar": bar(pdf, picture)?.organizes]) { (try await nas.bulkEdit([v.pdf, v.picture], .addTag("made up")), []) }
        await sheet.ask("set a reminder", ["its page": may(.organize, pdf)]) {
            for one in try await nas.addReminder(item: v.pdf, text: tag, on: .now.addingTimeInterval(864_000), before: nil) { try await nas.removeReminder(one.id) }
        }
        await sheet.ask("make a link to a file", ["its page": picture.map { me.mayLink(to: $0.path) }, "the bar in Photos": photo?.links]) {
            _ = try await nas.shareLink(to: .file(id: v.picture, name: tag), .init(note: tag))
        }
        await sheet.ask("fill in a PDF", ["its form": may(.organize, pdf)]) { _ = try await nas.pdfFill(v.pdf, values: [:], stamps: [:], lock: false, name: nil) }
        await sheet.ask("fill in a copy", ["its form": pdf.map { me.may(.add, at: [$0.folder]) }]) { _ = try await nas.pdfFill(v.pdf, values: [:], stamps: [:], lock: false, name: "copy \(mine)") }
        await sheet.ask("split a PDF", ["its pages": pdf.map { me.may(.add, at: [$0.folder]) }]) { _ = try await nas.pdfSplit(v.pdf, every: 1) }
        await sheet.ask("save over a PDF", ["its pages": may(.organize, pdf)]) { _ = try await nas.pdfReplace(v.pdf, with: leaves) }
        await sheet.ask("put an earlier version back", ["its page": may(.organize, pdf)]) {
            let saved = try? await nas.versions(of: v.pdf).first?.id
            try await nas.putBack(version: saved ?? Self.madeUp, of: v.pdf)
        }
        await sheet.ask("make a PDF of a picture", ["the bar": bar(picture)?.makes, "the bar in Photos": photo?.makes]) {
            _ = try await nas.pdfSave([PdfTools.Leaf(id: 0, item: v.picture, page: 0, w: 40, h: 40)], name: "made \(mine)", in: path)
        }
        await sheet.ask("mark a picture sensitive", ["its page": may(.organize, picture), "the bar in Photos": photo?.marks]) {
            for on in [true, false] { try await nas.markSensitive(item: v.picture, on: on) }
        }

        let album = try await nas.makeAlbum("Of \(mine)")
        await sheet.count("put a picture in an album of its own", ["the bar in Photos": photo?.files]) { (try await nas.bulkAdd([v.picture], toAlbum: album), []) }
        if let picture {
            await sheet.ask("share that album", ["its page": AlbumShareSheet.mayAdd(me, smart: false, isShared: false, othersAdd: false, paths: [picture.path])]) {
                try await nas.shareAlbum(album, with: [world.somebody.id])
            }
        }
        try await nas.deleteAlbum(album)
        await sheet.count("put it in one shared by others", ["the chooser": picture.map { me.mayGiveAlbum(of: [$0.path]) }]) { (try await nas.bulkAdd([v.picture], toAlbum: world.album), []) }

        await sheet.ask("rename a file", ["its page": may(.organize, pdf)]) { try await nas.rename(item: v.pdf, to: "renamed \(mine).pdf") }
        await sheet.count("rename files by a pattern", ["the bar": bar(picture)?.organizes, "the bar in Photos": photo?.organizes]) {
            let done = try await nas.renameApply(ids: [v.picture], pattern: "{name} again")
            return (done.done, done.skipped.map(\.reason))
        }
        // Taken back in History, what the owner did to it
        let renamed = try await move(to: owner.rename(item: v.picture, to: "by the owner \(mine).png").path, for: p)
        await sheet.ask("take back a file's new name", ["History": renamed.isUndone]) { try await nas.undoMoveRecord(renamed.id) }
        await sheet.count("move a file out", ["its page": may(.organize, picture), "the bar": bar(picture)?.organizes, "the bar in Photos": photo?.organizes]) {
            let r = try await nas.move(items: [v.picture], to: v.aside)
            return (r.moved, r.errors)
        }

        if !(await sheet.count("trash a file", ["its page": may(.delete, pdf), "the bar": bar(pdf)?.deletes], { let r = try await nas.trash(items: [v.pdf]); return (r.trashed, r.errors) })) {
            try await owner.trash(items: [v.pdf]).checked()
        }
        let from = try await owner.trashList().items.first { $0.from.hasPrefix("\(path)/") && !$0.folder }, inTrash = try XCTUnwrap(from, path).path
        let entry = Page.trash.isOpen(to: me) ? try await nas.trashList().items.first { $0.path == inTrash } : nil
        if await sheet.count("put it back from the Trash", ["the Trash": entry.map { me.may(.delete, at: [$0.from]) }], {
            let back = try await nas.bringBack([inTrash])
            return (back.paths?.count ?? 1, back.errors ?? [])
        }) { try await owner.trash(items: [v.pdf]).checked() }
        let trashed = try await move(to: inTrash, for: p)
        await sheet.ask("take back that it was trashed", ["History": trashed.isUndone]) { try await nas.undoMoveRecord(trashed.id) }
        return sheet
    }

    /// Files are changed by asking for it, as Ask does: first what it would be, and then those files.
    private func change(_ words: String, in folder: String, by nas: NasbyClient) async throws -> (done: Int, why: [String]) {
        guard let plan = try await nas.askPlan(words, folder: folder) else { return (0, ["it isn't taken for a change"]) }
        if plan.count == 0 { return (0, ["there are none"]) }
        let done = try await nas.askApply(words, plan: plan)
        return (done.done, done.errors)
    }

    /// Nothing on the NAS has this number.
    private static let madeUp = 900_000_001

    /// The newest move of a file, and whether this account is offered to take it back in History. Nil when that isn't shown there.
    private func move(to path: String, for p: Person) async throws -> (id: Int, isUndone: Bool?) {
        func its(_ moves: [Filing.Move]) -> Filing.Move? { moves.first { $0.toPath == path && $0.undoneAt == nil } }
        if Page.moves.isOpen(to: p.me), let move = its(try await p.nas.moveRecords(days: 1, limit: 100)) { return (move.id, Filing.Moved(move: move).isUndone(by: p.me)) }
        let all = try await owner.moveRecords(days: 1, limit: 200)
        return (try XCTUnwrap(its(all), path).id, nil)
    }

    // MARK: - What's asked without a place

    private func asksEverywhere(_ p: Person, _ world: World) async throws -> [Row] {
        let me = p.me, nas = p.nas, mine = "\(p.key) \(tag)", madeUp = Self.madeUp
        var sheet = Sheet(who: p.who, place: "everywhere")
        for page in Page.allCases {
            guard let first = Self.request(of: page) else { continue }
            await sheet.ask("open \(page.title)", ["the menu": page.isThere(on: config) && page.isOpen(to: me)]) { try await first(nas) }
        }
        // Beside those, on Home and in a search
        await sheet.ask("see how full it is", ["Home": !me.isLimited]) { _ = try await nas.sidebar() }
        await sheet.ask("see how the drives are", ["Home": me.runsIt]) { _ = try await (nas.drives(), nas.integrity()) }
        await sheet.ask("see how many files a filter has", ["a search": !me.isLimited]) { _ = try await nas.facets(SearchQuery()) }
        await sheet.ask("look through Immich", ["a search": !me.isLimited]) { _ = try await nas.photoSearch("hike") }
        await sheet.ask("ask a question", ["Ask": Page.ask.isOpen(to: me)]) { _ = try await nas.askQuestion([.init(role: "user", content: "Which bills are due?")], folder: "", detailed: false) { _ in } }
        await sheet.count("change files everywhere by asking", ["Ask": me.mayChangeByAsking(in: "")]) { try await change("Tag all \(mine) files as asked", in: "", by: nas) }
        let place = me.placeToAdd(p.inbox)
        await sheet.ask("add something from Home", ["Home's +": place != nil]) { try await nas.newFolder(in: place ?? p.inbox, name: "From Home by \(mine)", there: true) }

        // At the top are Nasby's own folders
        let top = try await FilesExtra.FolderPowers(page: "", showing: nas.browse().folders, me: me)
        await sheet.ask("add a file at the top", ["its page": top.adds]) { try await nas.upload(Data("made up".utf8), name: "at the top by \(mine).txt", to: "") }
        await sheet.ask("make a folder at the top", ["its page": top.adds]) { try await nas.newFolder(in: "", name: "At the top by \(mine)", there: true) }
        await sheet.ask("make a link to the top", ["its page": top.links]) { _ = try await nas.shareLink(to: .folder(""), .init(note: tag)) }
        await sheet.ask("get files at the top by a link", ["its page": top.gets]) { _ = try await nas.dropLink(into: "", .init(title: tag)) }
        await sheet.ask("share the top with somebody", ["its page": top.gives]) { try await nas.shareFolder("", with: [world.somebody.id]) }

        // What everybody has together
        let arranges = me.mayEverywhere(.organize)
        if let waiting = world.waiting[p.key] {
            await sheet.ask("answer Review", ["Review": arranges]) { try await nas.reject(waiting) }
            await sheet.ask("take back what Review was answered", ["Review": arranges]) { try await nas.undoDecision(waiting) }
        }
        await sheet.ask("keep a view of Review", ["Review": arranges]) { _ = try await nas.keepViews(world.views) }
        await sheet.ask("save a search", ["a search": arranges]) { try await nas.save(FullSearch(SearchQuery(text: tag)), as: mine) }
        let saved = me.isLimited ? nil : try? await nas.savedSearches().first { $0.name == mine }
        await sheet.ask("see the saved searches", ["the menu": !me.isLimited]) { _ = try await nas.savedSearches() }
        await sheet.ask("be told about a saved search", ["the menu": arranges], isMadeUp: true) { try await nas.watch(saved: madeUp, on: false) }
        await sheet.ask("delete a saved search", ["the menu": arranges]) { try await nas.deleteSaved(saved?.id ?? madeUp) }
        var playlist: Int?
        await sheet.ask("make a playlist", ["Music": arranges]) { playlist = try await nas.newPlaylist(mine) }
        await sheet.ask("delete a playlist", ["Music": arranges]) { try await nas.deletePlaylist(playlist ?? madeUp) }
        await sheet.ask("leave PDFs with a password as they are", ["Home": world.locked.isEmpty ? nil : arranges]) { _ = try await nas.skipLockedPdfs() }
        if let locked = world.locked[p.key] {
            await sheet.ask("type a PDF's password", ["its page": me.may(.organize, at: ["\(common)/Aside/locked \(mine).pdf"])]) { _ = try await nas.readLockedPdf(item: locked, password: "another one") }
        }
        await sheet.ask("name somebody in photos", ["People": arranges], isMadeUp: true) { _ = try await nas.name(person: madeUp, "Made Up") }
        await sheet.ask("make two people one", ["People": arranges], isMadeUp: true) { try await nas.merge(person: madeUp, into: madeUp + 1) }
        await sheet.ask("say whose face it is", ["People": arranges], isMadeUp: true) { try await nas.name(face: madeUp, "Made Up") }
        if let photo = world.photo {
            await sheet.ask("say that Immich's picture isn't sensitive", ["the bar in Photos": ShotPowers([nas.shot(photo)], me: me).marks]) { try await nas.markSensitive(asset: photo.id, on: false) }
        }
        // One that goes by a search has no files of its own
        let album = try await nas.makeAlbum("Smart, of \(mine)", rule: AlbumRule(["q": tag]))
        await sheet.ask("share a smart album", ["its page": AlbumShareSheet.mayAdd(me, smart: true, isShared: false, othersAdd: false, paths: [])]) { try await nas.shareAlbum(album, with: [world.somebody.id]) }
        try await nas.deleteAlbum(album)
        // For these the app looks at both files first, and there are none: this is what it sends then
        await sheet.ask("keep one of several copies", ["Duplicates": Page.dupes.isOpen(to: me)], isMadeUp: true) {
            try await nas.act("/api/duplicates/resolve", ["keep_id": .i(madeUp), "remove_ids": .ints([madeUp + 1])])
        }
        await sheet.ask("keep one of several like it", ["Similar photos": Page.similar.isOpen(to: me)], isMadeUp: true) {
            try await nas.act("/api/similar/keep", ["keep": .i(madeUp), "remove": .ints([madeUp + 1])])
        }
        // One that's kept to its folders gets the pages of a PDF there as the reader shows them
        var book: LibFile?
        if let its = try await nas.libraryList("books").items.first(where: { $0.title == "Field Guide to Tides" }) { book = try await nas.libraryOne("books", id: its.id).files.first }
        await sheet.ask("read a PDF book", ["its page": book.map { LibraryOneView.reads($0, for: me) }]) {
            guard let book else { throw Nothing(words: "it isn't shown") }
            _ = try await nas.pdfPages(book.id)
            try await nas.reading(book.id, position: 0.5, place: "1")
            try await nas.forgetPlace(book.id)
        }

        // What's for whoever runs Nasby, and for the owner alone
        let settings = await MainActor.run { SettingGroup.shown(to: me).map { (id: $0.id, keys: $0.parts.flatMap(\.blocks).flatMap(\.fields).map(\.key)) } }
        let accounts = settings.contains { ["accounts", "people"].contains($0.id) }     // with switches, and before them
        await sheet.ask("change the settings", ["NAS settings": !settings.isEmpty]) { _ = try await nas.save(settings: [:]) }
        // Its page sends all that it has: what's the same as before is nobody's to refuse
        let mail = "mail_folder", now = try await owner.nasSettings().values[mail] ?? .s("")
        if await sheet.ask("change where email comes from", ["NAS settings": settings.contains { $0.keys.contains(mail) }], { _ = try await nas.save(settings: [mail: me.owner ? now : .s(tag)]) }), !me.owner {
            _ = try await owner.save(settings: [mail: now])
        }
        await sheet.ask("add an account", ["Accounts": accounts]) { try await nas.act("/api/accounts") }
        await sheet.ask("change somebody's account", ["Accounts": accounts && AccountsView.mayChange(world.somebody, as: me)]) { try await nas.editAccount(world.somebody.id, [:]) }
        if let admin = world.admin {
            await sheet.ask("change an Admin's account", ["Accounts": accounts && AccountsView.mayChange(admin, as: me)]) { try await nas.editAccount(admin.id, [:]) }
        }
        await sheet.ask("see somebody's options", ["Accounts": accounts]) { _ = try await nas.options(of: world.somebody.id) }
        await sheet.ask("make a rule", ["Rules": Page.rules.isOpen(to: me)]) {
            var rule = Filing.Rule.blank
            (rule.name, rule.enabled, rule.pattern) = ("By \(mine)", false, tag)
            try await nas.deleteRule(nas.makeRule(rule).id)
        }
        await sheet.ask("look for new files", ["Browse": me.runsIt]) { try await nas.scanNow() }
        await sheet.ask("delete for good", ["the Trash": me.runsIt]) { try await nas.deleteForever(["_to_delete/\(mine)"]) }
        await sheet.ask("have the words in a PDF read", ["the bar": me.runsIt], isMadeUp: true) { try await nas.makeSearchable(item: madeUp) }
        // These have nothing in them, or are about what isn't there: the NAS says so to whoever may
        await sheet.ask("hold back the NAS's own work", ["Tasks": Page.tasks.isOpen(to: me)]) { try await nas.taskControl([:]) }
        await sheet.ask("make an automation", ["Automations": Page.automations.isOpen(to: me)]) { try await nas.act("/api/automations") }
        await sheet.ask("make a rule of an answer in Review", ["Review": arranges && Page.rules.isOpen(to: me)], isMadeUp: true) { try await nas.act("/api/suggestions/\(madeUp)/rule") }
        await sheet.ask("say that a changed file is fine", ["Status": Page.status.isOpen(to: me)], isMadeUp: true) { try await nas.acceptChange(madeUp) }
        await sheet.ask("put back what a file was converted from", ["its page": me.runsIt]) { try await nas.act("/api/conversions/\(madeUp)/restore") }
        await sheet.ask("add a cloud drive", ["NAS settings": !settings.isEmpty]) { try await nas.act("/api/cloud") }
        await sheet.ask("keep the settings in a file", ["NAS settings": Offsite.Shut.before(asking: me, alsoAdmins: true) == nil]) { _ = try await nas.settingsFile() }
        await sheet.ask("put settings back from a file", ["NAS settings": me.owner]) { _ = try await nas.settingsFilePlan("", replace: false) }
        await sheet.ask("put a folder back from the off-site copy", ["NAS settings": me.owner]) { try await nas.act("/api/offsite/files/restore") }
        await sheet.ask("see how a lost password is reset", ["Your account": me.owner]) { _ = try await nas.resetSetup() }
        await sheet.ask("see the security page", ["NAS settings": me.owner]) { _ = try await nas.security() }
        await sheet.ask("see which folders are locked", ["NAS settings": me.owner]) { _ = try await nas.lockedFolders() }
        await sheet.ask("move Nasby to another NAS", ["NAS settings": me.owner]) { _ = try await nas.moveState() }
        return sheet.rows
    }

    /// What a page asks the NAS for first. Nil for one that asks for nothing.
    private static func request(of page: Page) -> (@Sendable (NasbyClient) async throws -> Void)? {
        switch page {
        case .files: return { _ = try await $0.browse() }
        case .photos: return { _ = try await $0.photoTimeline() }
        case .library: return { _ = try await $0.libraryFront() }
        case .music: return { _ = try await $0.albums() }
        case .review: return { _ = try await $0.suggestionGroups() }
        case .due: return { _ = try await $0.deadlines() }
        case .albums: return { _ = try await $0.photoAlbums() }
        case .trash: return { _ = try await $0.trashList() }
        case .tasks: return { _ = try await $0.tasks() }
        case .status: return { _ = try await $0.selfCheck() }
        case .activity: return { _ = try await $0.activity(limit: 1) }
        case .rules: return { _ = try await $0.filingRules() }
        case .automations: return { _ = try await $0.automations() }
        case .moves: return { _ = try await $0.moveRecords(days: 1, limit: 1) }
        case .analytics: return { _ = try await $0.analytics() }
        case .pools: return { _ = try await $0.volumesLayout() }
        case .apps: return { _ = try await $0.appsInFull() }
        case .importing: return { let _: ImportView.Answer = try await $0.get("/api/import") }
        case .addons: return { _ = try await $0.addons() }
        case .shared: return { _ = try await $0.sharedPage() }
        case .dupes: return { _ = try await $0.duplicates(limit: 1) }
        case .similar: return { _ = try await $0.similarPhotos(limit: 1) }
        case .cleanup: return { _ = try await $0.cleanupPlan() }
        case .people: return { _ = try await $0.people() }
        case .map: return { _ = try await $0.mapPoints() }
        case .recycle: return { _ = try await $0.recycleBin() }
        case .ask, .offline, .settings, .menu: return nil          // Ask asks nothing until something's typed: that's further up
        }
    }

    // MARK: - What differs

    /// Something that the app says otherwise than the NAS, and that stays as it is: each of these things, for each of these accounts, in
    /// each of these places.
    struct Known: Sendable {
        var isThe: Fault, what: [String], who: [String]
        /// Nil is wherever it differs.
        var places: [String]?
        var why: String

        init(_ isThe: Fault, _ what: [String], for who: [String], in places: [String]? = nil, _ why: String) {
            (self.isThe, self.what, self.who, self.places, self.why) = (isThe, what, who, places, why)
        }
        func covers(_ row: Row, _ fault: Fault) -> Bool { isThe == fault && what.contains(row.what) && who.contains(row.who) && places?.contains(row.place) != false }
    }

    /// The document editor's "Edit" isn't asked here: the test server hasn't got that add-on. It goes by the switch for add-ons, as on the
    /// web, while the NAS keeps what's saved for whoever may organize at the file. Apple's Files has a test of its own.
    private var known: [Known] {
        if isOld { return knownBefore }
        let kept = ["a Contributor kept to folders", "an Editor kept to folders"], onlys = Right.allCases.map { "only \($0)" }
        let others = ["an Editor", "an Editor without Delete", "a Contributor", "a Viewer"] + onlys
        let takenBack = ["take back a file's new name", "take back that it was trashed"]
        return [
            Known(.offered, ["rename it", "move it"], for: ["the owner", "an Admin"], in: ["somebody's private folder itself"],
                  "It's called after its account and stays. The app can't tell which folders are private ones (the owner has none), and shows the NAS's words"),
            Known(.hidden, ["open Rules", "open Analytics", "open Manage add-ons"], for: others,
                  "For whoever runs Nasby, as in the web's menu, though the NAS lets an account that isn't kept to folders read them"),
            Known(.hidden, ["open Duplicates", "open Similar photos"], for: others.filter { $0 != "an Editor" },
                  "Those pages are for choosing what goes, which takes Organize and Delete, as in the web's menu"),
            Known(.hidden, ["open Review"], for: ["a Contributor", "a Viewer"] + onlys.filter { $0 != "only organize" }, "It takes Organize, as in the web's menu"),
            Known(.hidden, ["open People"], for: kept, "An account that's kept to folders has no People page, on the web neither"),
            Known(.hidden, ["change files everywhere by asking"], for: ["a Contributor", "a Viewer", "only ask", kept[0]],
                  "Without Organize Ask offers no changes over the whole NAS. The NAS would make them in the private folder"),
            Known(.hidden, ["change what's in it by asking"], for: ["an Editor", "an Editor without Delete", "a Contributor", "a Viewer", "only ask"] + kept,
                  in: ["the folder with all private ones"], "In the folder with everybody's private ones the NAS changes only one's own. That's asked for in one's own"),
            Known(.hidden, ["change what's in it by asking"], for: ["a Contributor", "a Viewer", "only ask", kept[0]], in: ["a folder with that one in it"],
                  "The same, for a folder that has one's own in it"),
            Known(.hidden, ["find it"], for: kept, in: ["somebody's private folder itself", "the folder with all private ones", "the way down to its own"],
                  "Only the way down to a folder of its own or one shared with it: there's nothing to choose it for"),
            Known(.hidden, takenBack, for: [kept[0]], in: ["in the private folder"], "An account that's kept to folders has no History, on the web neither"),
            Known(.hidden, takenBack, for: [kept[1]], in: ["in the private folder", "a folder everybody has", "one further down", "the folder it's kept to",
                                                          "a folder shared with it", "a folder in one shared with it"],
                  "An account that's kept to folders has no History, on the web neither"),
            Known(.hidden, ["move it", "trash it"], for: [kept[1]], in: ["a folder shared with it"],
                  "To decide. Browse can't tell a shared folder from the way down to its own, and offers neither. Apple's Files asks the NAS which it is, and offers the Trash"),
            Known(.hidden, ["add a file at the top", "make a folder at the top"], for: ["the owner", "an Admin", "an Editor", "an Editor without Delete", "a Contributor", "only add"],
                  "Nasby's top folders are its own: things are added inside them"),
        ]
    }

    /// The same on a NAS from before there were switches. The app goes by the role there, as it always has: what such a NAS turns down
    /// is shown in its words.
    private var knownBefore: [Known] {
        let kept = ["an editor kept to folders", "a viewer kept to folders"], both = ["an editor", "a viewer"]
        let locked = ["a locked folder"], theirsGiven = ["what somebody shared from theirs"], all = ["the folder with all private ones"]
        let passedOn = "What was shared with an account is for whoever's it is to pass on. Such a NAS doesn't say so beforehand"
        let others = "With everybody's private folders in it, it's the owner's to do that with all of it. Such a NAS doesn't say so beforehand"
        let apart = [
            Known(.offered, ["share it with somebody"], for: both + kept, in: theirsGiven, passedOn),
            Known(.offered, ["share it with somebody"], for: kept, in: ["a folder shared with it", "a folder in one shared with it"], passedOn),
            Known(.offered, ["make a link to it", "make a link to a file"], for: ["an editor"], in: theirsGiven, passedOn),
            Known(.offered, ["share it with somebody"], for: both, in: all, others),
            Known(.offered, ["add a file", "make a folder", "move a file there", "get files by a link", "have a phone send there", "make a link to it",
                             "rename it", "move it", "trash it"], for: ["an editor"], in: all, others),
            Known(.offered, ["rename it", "move it", "trash it"], for: ["an editor"], in: ["the private folder itself"],
                  "One's own private folder stays where it is. Such a NAS doesn't say so beforehand"),
        ]
        let together = [
            Known(.hidden, ["tag two files", "rename files by a pattern"], for: ["an editor"], in: ["somebody else's private folder"],
                  "Such a NAS changes these by their numbers, wherever they are. The app has no page there"),
            Known(.hidden, ["share it with somebody"], for: kept, in: ["a folder shared with it"],
                  "Browse can't tell a shared folder from the way down to its own, so its menu there offers no sharing. Its page does"),
        ]
        return [
            Known(.hidden, ["open Rules", "open Analytics", "open Manage add-ons"], for: both, "For whoever runs Nasby, as in the web's menu"),
            Known(.hidden, ["open Review", "open Trash", "open History", "open Duplicates", "open Similar photos"], for: ["a viewer"], "A viewer only looks, as in the web's menu"),
            Known(.hidden, ["open People"], for: kept, "An account that's kept to folders has no People page, on the web neither"),
            Known(.hidden, ["find it"], for: kept, in: ["a folder everybody has", "one further down", "in the private folder", "a folder shared with it",
                                                        "a folder in one shared with it", "what somebody shared from theirs", "somebody's private folder itself",
                                                        "the folder with all private ones", "the way down to its own"],
                  "Such a NAS has no list of folders for it: \"Find a folder\" has the ones it's kept to and no more"),
            Known(.offered, ["find it"], for: both, in: ["somebody else's private folder", "somebody's private folder itself"],
                  "Such a NAS lists other people's private folders by name, and says they aren't there when one is opened"),
            Known(.offered, ["find it"], for: ["the owner"] + both, in: locked, "Such a NAS still lists a locked folder"),
            Known(.hidden, ["share it with somebody"], for: ["the owner"] + both + kept, in: locked, "A locked folder has Open and nothing else. Such a NAS would share it"),
            Known(.hidden, ["change what's in it by asking"], for: ["an editor"], in: ["somebody's private folder itself"],
                  "The app has no page there, so there is nothing to ask from"),
        ] + (keepsApart ? apart : together)
    }

    /// A line for each that isn't known, and for what's known and doesn't differ any more.
    func faults(in rows: [Row]) -> [String] {
        let known = known
        var met = known.map { _ in Set<[String]>() }, lines: [String] = []
        for row in rows {
            for fault in row.faults {
                guard let n = known.firstIndex(where: { $0.covers(row, fault.is) }) else { lines.append(fault.line); continue }
                met[n].insert([row.who, row.what, known[n].places == nil ? "" : row.place])
            }
        }
        for (one, met) in zip(known, met) {
            for who in one.who { for what in one.what { for place in one.places ?? [""] where !met.contains([who, what, place]) {
                lines.append("\([who, what, place].filter { !$0.isEmpty }.joined(separator: " | ")) | it's in `known`, and doesn't differ any more: \(one.why)")
            } } }
        }
        return lines
    }

    // MARK: - Afterwards

    /// Takes away all that was made, by its name, also when the test stopped halfway. Says so if something is still there.
    func clear() async throws {
        // Where everybody's private folders are, the NAS goes by only while there are accounts
        for folder in try await owner.browse("Empty folder").folders.map({ "Empty folder/\($0.name)" }) where folder.contains("House") && folder.contains(tag) {
            if try await owner.browse(folder).folders.contains(where: { $0.name == "Users" }) { try await owner.move(folders: ["\(folder)/Users"], to: "").checked() }
        }
        for folder in try await owner.lockedFolders() where folder.contains(tag) { try await owner.stopLocking(folder, password: ServerTests.password) }
        for account in try await owner.accounts() where account.name.hasSuffix(tag) { try await owner.deleteAccount(account.id) }
        for link in try await owner.shares() where link.live && link.note == tag { try await owner.endShare(link.id) }
        for link in try await owner.uploadLinks() where link.live && link.title == tag { try await owner.endUploadLink(link.id) }
        for album in try await owner.photoAlbums() where album.name.hasSuffix(tag) { try await owner.deleteAlbum(album.id) }
        for rule in try await owner.filingRules() where rule.name.hasSuffix(tag) { try await owner.deleteRule(rule.id) }
        for search in try await owner.savedSearches() where search.name.hasSuffix(tag) { try await owner.deleteSaved(search.id) }
        for list in try await owner.playlists() where list.name.hasSuffix(tag) { try await owner.deletePlaylist(list.id) }
        for phone in try await owner.phones().devices where phone.name.hasSuffix(tag) { try await owner.removeDeviceKey(phone.id) }
        let made = try await left()
        if !made.folders.isEmpty || !made.files.isEmpty { try await owner.trash(items: made.files.map(\.id), folders: made.folders).checked() }
        // The Trash lists its newest only: what's further down comes up as those go
        for _ in 0..<10 where try await owner.trashList().items.contains(where: { $0.from.contains(tag) || $0.path.contains(tag) }) { await ServerTests.forget(tag, on: owner) }
        let still = try await left(), names = try await still.folders + still.files.map(\.path) + owner.trashList().items.map(\.path).filter { $0.contains(tag) }
        if !names.isEmpty { throw Nothing(words: "Still on the NAS: \(names)") }
    }

    /// What has the test's name on it, in each folder that it makes something in.
    private func left() async throws -> (folders: [String], files: [Item]) {
        var folders: [String] = [], files: [Item] = []
        for place in ["", "Documents", "Empty folder", "Users", "Inbox"] {
            let page = try await owner.browse(place)
            folders += page.folders.map(\.name).filter { $0.contains(tag) }.map { place.isEmpty ? $0 : "\(place)/\($0)" }
            files += page.files.filter { $0.name.contains(tag) }
        }
        return (folders, files)
    }
}

#if os(macOS)
/// What UIKit's renderers draw on an iPhone, drawn by hand: empty pages, and an orange square.
private func drawnPDF(_ page: CGRect, pages: Int, info: [String: String] = [:]) -> Data {
    let data = NSMutableData()
    var box = page
    guard let consumer = CGDataConsumer(data: data), let pdf = CGContext(consumer: consumer, mediaBox: &box, info as CFDictionary) else { return Data() }
    for _ in 0..<pages {
        pdf.beginPDFPage(nil)
        pdf.endPDFPage()
    }
    pdf.closePDF()
    return data as Data
}

private func drawnPicture(side: Int) -> Data {
    guard let paint = CGContext(data: nil, width: side, height: side, bitsPerComponent: 8, bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
                                bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return Data() }
    paint.setFillColor(red: 1, green: 0.5, blue: 0, alpha: 1)
    paint.fill(CGRect(x: 0, y: 0, width: side, height: side))
    let data = NSMutableData()
    guard let picture = paint.makeImage(), let file = CGImageDestinationCreateWithData(data, "public.png" as CFString, 1, nil) else { return Data() }
    CGImageDestinationAddImage(file, picture, nil)
    return CGImageDestinationFinalize(file) ? data as Data : Data()
}
#endif
