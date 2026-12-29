import SwiftUI
import UniformTypeIdentifiers

// What Review and its History are built from, on top of the pieces Rules and History share: the web
// app's words for a filter, a question and what came of it, a suggestion on its card with the place
// it goes to, and what stands in that card's place while a rule is offered. And what History and
// the Trash share with them: ticking several things on a page, and a filter that's typed.

extension Filing.Grouping: OptionValue {}

// MARK: - Words

extension Filing.Grouping {
    /// The web app's names for them.
    var title: String {
        switch self {
        case .to: "Where they'd go"
        case .from: "Where they are now"
        case .category: "Category"
        }
    }

    /// "12 folders", "1 category"
    func count(_ n: Int) -> String {
        self == .category ? Upkeep.count(n, "category", "categories") : Upkeep.count(n, "folder", "folders")
    }

    /// A group's name: the top folder has none of its own.
    func label(_ key: String?) -> String {
        guard let key, !key.isEmpty else { return self == .category ? "(no category)" : "(top folder)" }
        return key
    }
}

extension Filing.Filter {
    /// The group a suggestion is in, under the name the NAS has for it.
    func group(of row: QueueRow) -> String {
        switch by {
        case .to: Upkeep.folder(row.toPath)
        case .from: Upkeep.folder(row.fromPath)
        case .category: row.category.flatMap { $0.isEmpty ? nil : $0 } ?? "(no category)"
        }
    }
}

extension QueueRow {
    /// It stays in its folder, and only gets another name.
    var isRename: Bool { folder != true && Upkeep.folder(fromPath).onDisk == Upkeep.folder(toPath).onDisk }
}

extension SuggestionGroup {
    /// What its Approve would do, in the web app's words. Nil where that's moving files and nothing else: the row says how many
    /// there are, and the card's heading that they go.
    func plan(by grouping: Filing.Grouping) -> String? {
        let whole = folders ?? 0, renames = renames ?? 0, files = n - whole - renames
        guard whole + renames > 0 else { return nil }
        let moves = [whole > 0 ? Upkeep.count(whole, "whole folder", "whole folders") : nil, files > 0 ? Upkeep.count(files, "file", "files") : nil]
            .compactMap { $0 }.joined(separator: " and ")
        let go = moves.isEmpty ? nil : "Move \(moves) \(grouping == .to ? "into this folder" : "to another folder")"
        let stay = renames == 0 ? nil : "\(go == nil ? "Rename" : "rename") \(Upkeep.count(renames, "file", "files")) where \(renames == 1 ? "it is" : "they are")"
        return [go, stay].compactMap { $0 }.joined(separator: ", ")
    }
}

extension FoundFilms {
    /// "12 folders with movies"
    var name: String { "\(Upkeep.count(n, "folder", "folders")) with \(kind == "show" ? "TV shows" : "movies")" }

    func has(_ row: QueueRow) -> Bool { row.folder == true && row.found == kind && Upkeep.folder(row.toPath).onDisk == to.onDisk }

    /// The web app's questions about all of them.
    func question(approve: Bool) -> String {
        approve ? "Move \(name) to “\(to)”? You can undo each move in History."
                : "Leave \(name) where \(n == 1 ? "it is" : "they are")? Nasby won't suggest \(n == 1 ? "it" : "them") again."
    }
}

extension SuggestionGroups {
    /// As many as are on the list, for when that has all there are. What's in other people's own folders isn't on it.
    func kept(to rows: [QueueRow], by filter: Filing.Filter = Filing.Filter()) -> SuggestionGroups {
        let listed = Dictionary(grouping: rows) { filter.group(of: $0).onDisk }
        let left = groups.compactMap { one in
            listed[(one.key ?? "").onDisk].map { its in
                SuggestionGroup(key: one.key, n: its.count, avgConf: one.avgConf, examples: one.examples,
                                folders: its.filter { $0.folder == true }.count, renames: one.renames.map { _ in its.filter(\.isRename).count })
            }
        }
        let lying = found?.compactMap { one in
            var now = one
            now.n = rows.filter(one.has).count
            return now.n > 0 ? now : nil
        }
        return SuggestionGroups(total: rows.count, groups: left.sorted { ($1.n, $0.key ?? "") < ($0.n, $1.key ?? "") }, found: lying)
    }
}

extension Filing.Filter {
    /// Whether a file of this kind is of the type that's chosen, by the NAS's own groups (`KIND_GROUPS` in
    /// routes/review.py).
    func takes(kind of: String?) -> Bool {
        guard !kind.isEmpty else { return true }
        let type = switch of ?? "" {
        case "pdf", "document", "spreadsheet", "presentation", "finance", "ebook", "email", "calendar", "contact": "document"
        case "image", "design": "image"
        case "video": "video"
        default: "other"
        }
        return type == kind
    }
}

extension Filing {
    /// Where files go that were given another place by hand, by the number of the suggestion. Each with what the
    /// list said of its file: not every list that is approved from has it.
    typealias Places = [Int: Placed]

    struct Placed: Equatable {
        var row: QueueRow
        var to: String
    }
}

extension Filing.Lot {
    /// Whether a suggestion on a list can be one of them. What the list doesn't say, whether a file counts
    /// as a document, isn't held against it.
    func mayHave(_ row: QueueRow) -> Bool {
        if let upto, row.id > upto { return false }
        if let found, row.folder != true || row.found != found { return false }
        if let group, filter.group(of: row).onDisk != group.onDisk { return false }
        func has(_ words: String, in text: String) -> Bool { words.isEmpty || text.range(of: words, options: .caseInsensitive) != nil }
        // The NAS keeps 0.9 as something just under it
        return row.confidence >= filter.sure.least - 1e-6 && (filter.sure.most >= 1 || row.confidence < filter.sure.most - 1e-6)
            && has(filter.folder, in: Upkeep.folder(row.fromPath)) && has(filter.words, in: Upkeep.name(row.fromPath))
    }
}

extension Filing {
    /// The web app's choices for how sure Nasby is. One that isn't among them, from a view that was
    /// saved with it, is kept among them.
    static func sures(with chosen: Filter.Sure) -> [(value: Filter.Sure, label: String)] {
        let usual: [(value: Filter.Sure, label: String)] = [
            (.init(), "Any confidence"), (.init(least: 0.7), "70%+ sure"), (.init(least: 0.8), "80%+ sure"), (.init(least: 0.9), "90%+ sure"),
            (.init(most: 0.7), "Under 70% sure"), (.init(most: 0.5), "Under 50% sure"),
        ]
        guard !usual.contains(where: { $0.value == chosen }) else { return usual }
        let words = chosen.most >= 1 ? "\(percent(chosen.least))+ sure"
            : chosen.least <= 0 ? "Under \(percent(chosen.most)) sure" : "\(percent(chosen.least)) to \(percent(chosen.most)) sure"
        return usual + [(chosen, words)]
    }

    private static func percent(_ share: Double) -> String { "\(Int((share * 100).rounded()))%" }

    /// The web app's choices for the type of file.
    static let kinds: [(value: String, label: String)] = [
        ("", "All types"), ("document", "Documents"), ("image", "Photos"), ("video", "Videos"), ("other", "Other"),
    ]

    /// The name a view is offered as it's saved: what it's kept to, in the web app's words.
    static func name(for filter: Filter) -> String {
        let parts: [String?] = [
            filter.kind.isEmpty ? nil : kinds.first { $0.value == filter.kind }?.label,
            filter.folder.isEmpty ? nil : "in \(filter.folder)",
            filter.sure.most < 1 ? "under \(percent(filter.sure.most))" : nil,
            filter.sure.least > 0 ? "\(percent(filter.sure.least))+" : nil,
            filter.words.isEmpty ? nil : "“\(filter.words)”",
        ]
        let words = parts.compactMap { $0 }.joined(separator: " ")
        return words.isEmpty ? "My view" : words
    }

    /// What's decided on: files, or whole folders too.
    static func things(_ n: Int, folders: Int = 0) -> String {
        [folders > 0 ? Upkeep.count(folders, "folder", "folders") : nil, folders < max(n, 1) ? Upkeep.count(n - folders, "file", "files") : nil]
            .compactMap { $0 }.joined(separator: " and ")
    }

    /// How many of `n` files one press decides, in the web app's words: "all 40", "the 5,000 surest of 12,345".
    static func allOf(_ n: Int) -> String { n > Lot.most ? "the \(Lot.most.formatted()) surest of \(n.formatted())" : "all \(n.formatted())" }

    /// The web app's questions before many are decided at once, word for word but for the quotes and
    /// for a single file. `group` is one group's name; `all` when it's every one there is, and `orMore`
    /// when there may be more than were counted: then it goes without a number.
    static func question(approve: Bool, _ n: Int, folders: Int = 0, in group: String? = nil, all: Bool = false, orMore: Bool = false,
                         filtered: Bool = false) -> String {
        let one = n == 1 && !orMore
        let count = orMore ? "all files" : !one && (all || n > Lot.most) ? "\(allOf(n)) files" : things(n, folders: folders)
        let files = "\(count)\(group.map { " in “\($0)”" } ?? "")\(filtered ? " (matching your filters)" : "")"
        return approve ? "Move \(files) to \(one ? "its suggested location" : "their suggested locations")? You can undo \(one ? "the" : "each") move in History."
                       : "Reject the suggestion\(one ? "" : "s") for \(files)?"
    }

    /// The web app's words once they're decided: "Moved 12".
    static func decided(_ n: Int, approve: Bool) -> String { "\(approve ? "Moved" : "Rejected") \(n.formatted())" }

    /// The web app's question that offers a rule: "Always file files from Acme Energy in Bills?"
    /// `moved` when the file went there just now.
    static func question(_ offer: RuleOffer, moved: Bool) -> [Phrase] {
        (moved ? [Phrase("Moved.", strong: true), Phrase(" ")] : [])
            + [Phrase("Always file "), Phrase(offer.describe, strong: true), Phrase(" in "), Phrase(offer.folder, strong: true), Phrase("?")]
    }

    /// What such a rule does besides, and where to change one's mind.
    static func consequence(_ offer: RuleOffer) -> String {
        (offer.waiting > 0 ? "\(offer.waiting.formatted()) more waiting in Review would go there too. " : "") + "You can change or delete it in Rules."
    }

    static func made(_ rule: RuleMade) -> String {
        "Rule made: \(rule.name)." + (rule.retargeted > 0 ? " \(rule.retargeted.formatted()) waiting now \(rule.retargeted == 1 ? "goes" : "go") there too." : "")
    }

    /// What the NAS takes back at once, the newest first.
    static let undoneAtOnce = 5000

    /// The button that takes all of them back, or as many as go at once.
    static func undoesAll(_ n: Int) -> String {
        n > undoneAtOnce ? "Undo newest \(undoneAtOnce.formatted())" : "Undo all \(n.formatted())"
    }

    /// The web app's question before many decisions are taken back. `moves` is how many files go back
    /// where they were for it; nil when that isn't known, only that some may.
    static func undoQuestion(decisions n: Int, moves: Int?) -> String {
        let most = undoneAtOnce.formatted(), isCut = n > undoneAtOnce
        let what = isCut ? "the newest \(most) of \(n.formatted()) decisions" : Upkeep.count(n, "decision", "decisions")
        switch moves {
        case nil: return "Undo \(what)? Approved files move back where they were, and \(isCut ? "those \(most) go" : "everything goes") back in Review."
        case 0: return "Put \(what) back in Review?"
        case 1: return "Undo \(what)? 1 file will move back where it was, and everything goes back in Review."
        case .some(let moves): return "Undo \(what)? \(moves.formatted()) files will move back where they were, and everything goes back in Review."
        }
    }

    /// The web app's words once they have been: "12 back in Review, 3 moved back. 1 skipped (why)."
    static func reopened(_ result: Reopened) -> String {
        "\(result.done.formatted()) back in Review" + (result.movedBack > 0 ? ", \(result.movedBack.formatted()) moved back" : "")
            + (result.skipped > 0 ? ". \(result.skipped.formatted()) skipped" + (result.why.first.map { " (\($0.reason))" } ?? "") : "") + "."
    }

    /// What went wrong with several, to go on after a colon: one reason on the same line, more of them
    /// each once and on a line of its own. After a few it's only how many more there are.
    static func reasons(_ all: [String]) -> String {
        var once: [String] = []
        for why in all where !once.contains(why) { once.append(why) }
        guard once.count > 1 else { return " " + (once.first ?? "") }
        let more = once.count - 5
        return "\n" + once.prefix(5).joined(separator: "\n") + (more > 0 ? "\nand \(more.formatted()) more" : "")
    }

    /// Where a file goes when `typed` stands on its card in place of the path that was suggested.
    /// Emptied, the suggestion holds. A path that ends in a slash, or was cut back to a folder the
    /// file was on its way through, is a folder: the file keeps its name in it. A name that lost the
    /// file's ending gets it back, or no app could tell any more what's in the file.
    static func path(_ typed: String, insteadOf suggested: String) -> String {
        let words = typed.trimmingCharacters(in: .whitespacesAndNewlines)
        // Dots alone aren't a name: they stand for this folder and the one above, which the NAS refuses
        var parts = words.split(separator: "/").map { $0.trimmingCharacters(in: .whitespaces) }.filter { !["", ".", ".."].contains($0) }
        guard words != suggested, let last = parts.last else { return suggested }
        let name = Upkeep.name(suggested), whole = parts.joined(separator: "/")
        if words.hasSuffix("/") || (Upkeep.folder(suggested) + "/").hasPrefix(whole + "/") { return whole + "/" + name }
        let ending = (name as NSString).pathExtension, its = (last as NSString).pathExtension
        // "Report v1.2" has none, whatever stands after its dot
        let isEnding = its.lowercased() == ending.lowercased() || UTType(filenameExtension: its)?.isDynamic == false
        if !ending.isEmpty, its.isEmpty || !isEnding { parts[parts.count - 1] = last + "." + ending }
        return parts.joined(separator: "/")
    }
}

// MARK: - A rule in a suggestion's place

extension Filing {
    /// A rule that's offered where a suggestion's card stands, or stood until its file moved.
    struct Offered: Identifiable, Hashable, Sendable {
        /// The suggestion it would be made from.
        var id: Int
        var offer: RuleOffer
        /// The file has gone where the rule would send others like it.
        var moved = false
        /// How far down the list the card stood.
        var place: Int
    }

    /// What stands on Review's list: a suggestion, or the rule that's offered in its place.
    enum Entry: Identifiable, Sendable {
        case suggestion(QueueRow), offer(Offered)

        var id: Int {
            switch self {
            case .suggestion(let row): row.id
            case .offer(let offered): offered.id
            }
        }
    }

    /// The list with what's offered in it. A file that has moved is off the NAS's list, and what's
    /// left of its card stays where it was. An offer for one that's gone some other way goes with it.
    static func entries(_ rows: [QueueRow], offers: [Offered]) -> [Entry] {
        var all: [Entry] = rows.map { row in
            if let offered = offers.first(where: { $0.id == row.id }) { .offer(offered) } else { .suggestion(row) }
        }
        let there = Set(rows.map(\.id))
        for offered in offers.filter({ $0.moved && !there.contains($0.id) }).sorted(by: { $0.place < $1.place }) {
            all.insert(.offer(offered), at: min(offered.place, all.count))
        }
        return all
    }
}

// MARK: - One after another

extension Filing {
    /// What came of deciding on many: those that went well and those that didn't, and why it ended
    /// before all of them had their turn, if it did.
    typealias Outcome = (result: BulkResult, stopped: String?)

    /// Has the NAS see to one thing after another, where it can't be asked for them together: files
    /// that each go to a place of their own, moves that are undone. One that can't be is passed over.
    /// When the NAS isn't heard of any more it ends there, and what was done until then counts. The
    /// iPhone stays awake for it, or it would end halfway too.
    @MainActor
    static func inTurn(_ ids: [Int], _ work: (Int) async throws -> Void) async throws -> Outcome {
        let reason = "filing \(UUID().uuidString)"
        Awake.stay(true, for: reason)
        defer { Awake.stay(false, for: reason) }
        var result = BulkResult(done: [], failed: [])
        for id in ids {
            do {
                try await work(id)
                result.done.append(id)
            } catch APIError.unreachable(let why) {
                return (result, why)
            } catch let why as APIError where why != .notSignedIn {
                result.failed.append(.init(id: id, error: why.localizedDescription))
            }
        }
        return (result, nil)
    }

    /// What's said of a file that's to go where it is, in Files' words. The NAS isn't asked for that: it
    /// would find the name taken, by the file itself, and give it a "(2)".
    static let thereAlready = "It's in this folder already"

    /// Approves or rejects many. Those that `paths` has another place for go there first, each by
    /// itself: the NAS sends what it's asked for together where it suggested. Then the rest. `old` is
    /// where those files are now. `byNumber` asks for each one that's listed, for a NAS that takes "all of
    /// them" to be other people's files as well.
    @MainActor
    static func decide(_ which: Underway.Many, approve: Bool, sendingTo paths: [Int: String], from old: [Int: String] = [:],
                       byNumber: Bool = false, on client: NasbyClient) async throws -> Outcome {
        var all = BulkResult(done: [], failed: [])
        if approve, !paths.isEmpty {
            let some = try await inTurn(paths.keys.sorted()) { id in
                guard let path = paths[id] else { return }
                guard path.onDisk != old[id]?.onDisk else { throw APIError.notAllowed(thereAlready) }
                try await client.approve(id, to: path)
            }
            if some.stopped != nil { return some }
            all = some.result
        }
        let action = approve ? "approve" : "reject"
        var rest = BulkResult(done: [], failed: [])
        do {
            // One that couldn't go to its own place still waits, unless somebody decided it meanwhile. Asked for
            // all of them, the NAS would send it where it was suggested after all: so it's asked for the others
            // by number
            let still = all.failed.contains { $0.error != notWaiting }
            let which = try await still || byNumber ? which.byNumber(on: client) : which
            switch which {
            case .these(let ids):
                let left = approve ? ids.filter { paths[$0] == nil } : ids
                if !left.isEmpty { rest = try await client.bulk(action, ids: left) }
            case .folder(let folder): rest = try await client.bulk(action, group: folder)
            case .everything: rest = try await client.bulkAll(action)
            case .lot(let lot): rest = try await client.bulk(action, lot: lot)
            case .decided: break
            }
        } catch let why as APIError where why != .notSignedIn && !all.done.isEmpty {
            return (all, why.localizedDescription)
        }
        return (BulkResult(done: all.done + rest.done, failed: all.failed + rest.failed), nil)
    }
}

private extension Filing.Underway.Many {
    /// The same by number, as they wait now: the first thousand, which is as many as the NAS lists.
    func byNumber(on client: NasbyClient) async throws -> Self {
        let lot: Filing.Lot
        switch self {
        case .everything: lot = .init(filter: .init())
        case .folder(let folder): lot = .init(filter: .init(), group: folder)
        case .lot(let one): lot = one
        case .these, .decided: return self
        }
        return .these(try await client.waiting(lot.filter, in: lot.group, limit: 1000).filter(has).map(\.id))
    }
}

extension Filing {
    /// Why a page's buttons wait while the NAS is at many files: with a thousand that can be many minutes.
    struct TakesLong: View {
        var underway: Underway
        var words = "Going through the files you decided on."

        var body: some View {
            if underway.takesLong {
                Text("\(words) With many or big ones this takes a while, and it goes on if you leave this page.")
                    .font(.footnote).foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }
}

// MARK: - What stands over the list

extension Filing {
    /// How many wait, what the page is kept to, and the yes to all of it. They're the same views however an iPhone is held and only
    /// stand elsewhere: made anew as it's turned, the field that's typed in would lose the keyboard, and the question that's being
    /// asked would close.
    struct Head: Layout {
        enum Part { case number, words, views, chips, fields, all }
        fileprivate struct Role: LayoutValueKey { static let defaultValue = Part.number }

        /// Where room counts they take as few lines as they can: the fields stand at the end of one, as long as it has room for what's typed.
        var isTight: Bool
        /// The room between the parts of the page.
        var gap: CGFloat
        /// How wide the fields are together at least to stand beside the rest.
        var least: CGFloat = 320
        /// And at most, in a line of their own.
        var most: CGFloat = 560

        /// Where each part stands on a page this wide, and how high they are together.
        private func places(of parts: Subviews, in width: CGFloat) -> (frames: [CGRect], height: CGFloat) {
            var frames = [CGRect](repeating: .zero, count: parts.count), y: CGFloat = 0
            func at(_ part: Part) -> Int? { parts.indices.first { parts[$0][Role.self] == part } }
            /// In a line of its own. One that has nothing in it takes no room either.
            func stack(_ part: Part, after gap: CGFloat, most: CGFloat = .infinity) {
                guard let i = at(part) else { return }
                let size = CGSize(width: min(width, most), height: parts[i].sizeThatFits(.init(width: min(width, most), height: nil)).height)
                guard size.height > 0 else { return }
                if y > 0 { y += gap }
                frames[i] = CGRect(origin: CGPoint(x: 0, y: y), size: size)
                y += size.height
            }
            guard isTight else {
                stack(.number, after: 0)
                stack(.words, after: 10)
                let first = [Part.views, .chips, .fields].first { at($0) != nil }
                for part in [Part.views, .chips, .fields] { stack(part, after: part == first ? gap + 4 : 12, most: part == .fields ? most : .infinity) }
                stack(.all, after: gap)
                return (frames, y)
            }
            stack(.words, after: 0)
            stack(.views, after: 8)
            if y > 0 { y += 8 }
            var line: [(at: Int, size: CGSize)] = [], used: CGFloat = 0
            /// On one middle line, and with them what's as high as it likes.
            func end(with tall: CGFloat = 0) {
                let height = max(tall, line.map(\.size.height).max() ?? 0)
                var x: CGFloat = 0
                for (i, size) in line {
                    frames[i] = CGRect(origin: CGPoint(x: x, y: y + (height - size.height) / 2), size: size)
                    x += size.width + 8
                }
                y += height
                (line, used) = ([], 0)
            }
            for i in [Part.number, .chips, .all].compactMap(at) {
                var size = parts[i].sizeThatFits(.unspecified)
                if size.width > width { size = parts[i].sizeThatFits(.init(width: width, height: nil)) }
                guard size.width > 0, size.height > 0 else { continue }
                if !line.isEmpty, used + 8 + size.width > width {
                    end()
                    y += 8
                }
                used += (line.isEmpty ? 0 : 8) + size.width
                line.append((i, size))
            }
            if let i = at(.fields), case let room = width - used - 10, room >= least {
                let size = CGSize(width: room, height: parts[i].sizeThatFits(.init(width: room, height: nil)).height)
                let height = max(size.height, line.map(\.size.height).max() ?? 0)
                frames[i] = CGRect(origin: CGPoint(x: used + 10, y: y + (height - size.height) / 2), size: size)
                end(with: height)
            } else {
                end()
                stack(.fields, after: 8, most: most)
            }
            return (frames, y)
        }

        func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
            let width = proposal.width.flatMap { $0.isFinite ? $0 : nil } ?? 320
            return CGSize(width: width, height: places(of: subviews, in: width).height)
        }

        func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
            for (view, frame) in zip(subviews, places(of: subviews, in: bounds.width).frames) {
                view.place(at: CGPoint(x: bounds.minX + frame.minX, y: bounds.minY + frame.minY), proposal: .init(frame.size))
            }
        }
    }
}

extension View {
    /// Which part of the head over Review's list this is.
    func headPart(_ part: Filing.Head.Part) -> some View { layoutValue(key: Filing.Head.Role.self, value: part) }
}

// MARK: - Ticking several

extension Upkeep {
    /// What's ticked on a page where several things can be picked at once.
    struct Picks<ID: Hashable & Sendable>: Equatable, Sendable {
        /// The page is for ticking now: nothing else on it can be tapped.
        private(set) var isOn = false
        private(set) var ids: Set<ID> = []

        var isEmpty: Bool { ids.isEmpty }
        var count: Int { ids.count }
        func has(_ id: ID) -> Bool { ids.contains(id) }
        func hasAll(_ all: [ID]) -> Bool { !all.isEmpty && all.allSatisfy(ids.contains) }

        mutating func start() { (isOn, ids) = (true, []) }
        mutating func stop() { (isOn, ids) = (false, []) }
        mutating func tap(_ id: ID) { if ids.remove(id) == nil { ids.insert(id) } }
        /// All of them, or none when that's what is ticked already.
        mutating func tapAll(_ all: [ID]) { ids = hasAll(all) ? [] : Set(all) }
        /// What isn't on the page any more can't stay ticked.
        mutating func keep(_ there: [ID]) { ids.formIntersection(there) }
    }

    /// A button that asks first, unless the account has said it needn't be asked. A yes is to the question
    /// as it was put: the page may be read again while it stands, and list more than it was about.
    struct MayAskButton<Label: View>: View {
        var asks: Bool
        var question: String
        var detail: String?
        var yes: String
        var role: ButtonRole?
        var action: () -> Void
        @ViewBuilder var label: Label
        @State private var asking = false
        /// What was asked last. It's kept after the answer: the question still shows it as it closes.
        @State private var asked: (question: String, detail: String?, yes: String, action: () -> Void)?

        var body: some View {
            Button(role: role) {
                guard asks else { return action() }
                asked = (question, detail, yes, action)
                asking = true
            } label: {
                label
            }
            .confirmationDialog(asked?.question ?? question, isPresented: $asking, titleVisibility: .visible) {
                Button(asked?.yes ?? yes, role: role) { (asked?.action ?? action)() }
            } message: {
                if let detail = asked?.detail { Text(detail) }
            }
        }
    }

    fileprivate struct Picking<ID: Hashable & Sendable, Bar: View>: ViewModifier {
        @Binding var picks: Picks<ID>
        var all: [ID]
        var title: String
        /// What the buttons' accessibilityIdentifiers start with.
        var id: String
        @ViewBuilder var bar: Bar

        func body(content: Content) -> some View {
            content
                // Above the tab bar, and above the playing song's strip when there is one
                .footBar {
                    VStack(spacing: 0) {
                        if picks.isOn { FilesExtra.BulkBar { bar }.transition(.opacity) }
                    }
                    .animation(.easeOut(duration: 0.2), value: picks.isOn)
                }
                .navigationTitle(picks.isOn ? (picks.isEmpty ? "Select" : "\(picks.count.formatted()) selected") : title)
                // While things are being picked the way back is Done, as in the system's own lists
                .hidesBack(picks.isOn)
                .toolbar {
                    if picks.isOn {
                        ToolbarItem(placement: .topBarLeading) {
                            BarButton(picks.hasAll(all) ? "Deselect all" : "Select all") { picks.tapAll(all) }
                                .disabled(all.isEmpty)
                                .accessibilityIdentifier(id + "SelectAll")
                        }
                        ToolbarItem(placement: .topBarTrailing) {
                            BarButton("Done") { picks.stop() }
                                .fontWeight(.semibold)
                                .accessibilityIdentifier(id + "SelectDone")
                        }
                    }
                }
        }
    }
}

extension Upkeep.MayAskButton where Label == Text {
    init(_ title: String, asks: Bool, question: String, detail: String? = nil, yes: String, role: ButtonRole? = nil, action: @escaping () -> Void) {
        self.init(asks: asks, question: question, detail: detail, yes: yes, role: role, action: action) { Text(title) }
    }
}

extension View {
    /// For a page where several things can be picked. While they are, its title counts them, "Select
    /// all" and "Done" stand where the way back and the page's own buttons were (the page takes those
    /// away itself), and `bar` has what can be done with them. `all` is what there is to pick.
    func picking<ID: Hashable & Sendable>(_ picks: Binding<Upkeep.Picks<ID>>, from all: [ID], title: String, id: String,
                                          @ViewBuilder bar: () -> some View) -> some View {
        modifier(Upkeep.Picking(picks: picks, all: all, title: title, id: id, bar: bar))
    }

    /// What can't be used for now steps back until it can: a page's other parts while things on it are
    /// being picked, and what the NAS is at.
    func stepsBack(while away: Bool) -> some View { disabled(away).opacity(away ? 0.45 : 1) }
}

// MARK: - A filter that's typed

extension Filing {
    /// Words a list is kept to. One the NAS has to look through goes by them once the typing is over and
    /// not at every letter, as on the web: `apply` is called when Search is pressed, when another field
    /// or a scroll takes the keyboard away, and when the field is emptied, by its cross or by hand. A
    /// list that's here already can go by `typed` as it comes.
    struct WordsField: View {
        /// What stands in it while it's empty.
        var prompt: String
        /// Its name for VoiceOver.
        var name: String
        var icon = "magnifyingglass"
        @Binding var typed: String
        /// The most letters the NAS takes.
        var most = 200
        /// The field's accessibilityIdentifier.
        var id = ""
        var apply: () -> Void = {}
        @FocusState private var typing: Bool

        var body: some View {
            HStack(spacing: 8) {
                Image(systemName: icon).foregroundStyle(Theme.muted).accessibilityHidden(true)
                TextField(name, text: $typed, prompt: .standIn(prompt))
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .submitLabel(.search)
                    .focused($typing)
                    .foregroundStyle(Theme.ink)
                    .accessibilityLabel(name)
                    .accessibilityIdentifier(id)
                    .onChange(of: typed) { _, now in
                        if now.count > most { typed = String(now.prefix(most)) }
                        if now.isEmpty { apply() }
                    }
                    .onChange(of: typing) { if !typing { apply() } }
                if !typed.isEmpty { Upkeep.Cross("Clear the filter") { typed = "" } }
            }
            .font(.subheadline)
            .padding(.vertical, 8)      // for the largest type: other words leave that much by themselves
            .typingWell(on: typing) { typing = true }
        }
    }
}

// MARK: - One suggestion

extension Filing {
    /// A file Nasby would move: what it is, where it would go and why, and the answers. While
    /// several are being picked, the whole card is for ticking.
    struct SuggestionCard: View {
        /// What was tapped on it.
        enum Answer {
            case approve, elsewhere, reject
            /// Another folder for the place that stands on the card.
            case folder
            case rule, pick
        }

        @Environment(Session.self) private var session
        var row: QueueRow
        /// Where it goes: the path that was suggested, or what was put in its place here.
        @Binding var to: String
        var canEdit: Bool
        var showsReasons: Bool
        /// Its answer is on its way to the NAS.
        var busy: Bool
        /// It's one of many the NAS is at.
        var waits: Bool
        /// Whether it's ticked. Nil while nothing is being picked.
        var picked: Bool?
        var answer: (Answer) -> Void

        /// It was given another place here.
        private var isChanged: Bool { place != row.toPath }
        /// Where it goes as things stand on the card.
        private var place: String { Filing.path(to, insteadOf: row.toPath) }

        var body: some View {
            if let picked {
                Button { answer(.pick) } label: {
                    face
                        .overlay {
                            if picked { RoundedRectangle(cornerRadius: Theme.corner, style: .continuous).strokeBorder(Theme.shared.accent, lineWidth: 1.5) }
                        }
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .stepsBack(while: busy || waits)
                .accessibilityAddTraits(picked ? .isSelected : [])
            } else {
                face
            }
        }

        private var face: some View {
            VStack(alignment: .leading, spacing: 12) {
                if picked == nil {
                    NavigationLink(value: Route.item(item)) { head }.buttonStyle(.plain)
                } else {
                    head
                }
                if let summary = row.summary, !summary.isEmpty {
                    Text(summary).font(.footnote).foregroundStyle(Theme.ink).lineLimit(3, large: nil).multilineTextAlignment(.leading)
                }
                if canEdit, picked == nil {
                    Destination(suggested: row.toPath, to: $to, changed: isChanged) { answer(.folder) }
                        .disabled(busy || waits)
                } else {
                    goesTo
                }
                why
                if canEdit, picked == nil { answers }
            }
            .card()
        }

        private var item: Item {
            Item(id: row.itemId, path: row.fromPath, name: Upkeep.name(row.fromPath), ext: row.ext, kind: row.kind, size: row.size, sensitive: row.sensitive)
        }

        private var head: some View {
            let folder = Upkeep.folder(row.fromPath)
            return HStack(spacing: 12) {
                if let picked { PickMark(picked: picked ? .yes : .no) }
                ItemThumb(item: item, size: 48, asksMark: true)
                VStack(alignment: .leading, spacing: 2) {
                    Text(Upkeep.name(row.fromPath)).foregroundStyle(Theme.ink).lineLimit(2, large: nil)
                    Text("\(row.folder == true ? "Whole folder, from" : "From") \(folder.isEmpty ? "the top folder" : folder)").font(.footnote).foregroundStyle(Theme.muted)
                        .lineLimit(1, large: nil).truncationMode(.middle)
                }
                .multilineTextAlignment(.leading)
                Spacer(minLength: 0)
                // A big file can take the NAS minutes. The spinner stands in for the arrow, so nothing shifts.
                Chevron().opacity(busy || picked != nil ? 0 : 1)
                    .overlay { if busy { ProgressView().controlSize(.small) } }
            }
            .contentShape(Rectangle())
            .accessibilityElement(children: .combine)
        }

        /// Where it would go, for reading only: set into the card as the web app's field is.
        private var goesTo: some View {
            Upkeep.SideBySide {
                Text("To").font(.footnote).foregroundStyle(Theme.muted)
                Text(place).font(.subheadline).foregroundStyle(Theme.ink)
                    .lineLimit(2, large: nil).truncationMode(.middle).multilineTextAlignment(.leading)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 12)
            .padding(.vertical, 9)
            .background(Theme.field, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
            .accessibilityElement(children: .combine)
        }

        private var answers: some View {
            // The plain words keep a finger's room around them, the last one's in the card's edge:
            // so all three fit on one line of a small iPhone. Approve dims by itself.
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 4) { answers("Somewhere else") }
                HStack(spacing: 4) { answers("Elsewhere") }
                Flow(spacing: 4, lineSpacing: 0) { answers("Somewhere else") }
            }
            .buttonStyle(.doorLink)
            .disabled(busy || waits)
            .padding(.trailing, -10)
        }

        @ViewBuilder private func answers(_ elsewhere: String) -> some View {
            Button("Approve") { answer(.approve) }.buttonStyle(.primary)
                .accessibilityIdentifier("reviewApprove")
            Group {
                Button(elsewhere) { answer(.elsewhere) }.accessibilityLabel("Somewhere else")
                Button("Reject") { answer(.reject) }
            }
            .opacity(busy || waits ? 0.45 : 1)
        }

        // ------------------------------------------------------------ why

        /// A filing rule's suggestion leads to the rules, for whoever may see them.
        private var leadsToRules: Bool {
            showsReasons && picked == nil && Self.source(row.reason) == "Rule" && runsIt
        }

        /// Rules are for whoever runs Nasby to make and change.
        private var runsIt: Bool { Page.rules.isOpen(to: session.config?.me) }

        /// A rule can be made of it: they file into folders, not into the top one. Where a rule put it
        /// there already, there's nothing to make until it's to go somewhere else. Rules are for files, not for whole folders.
        private var offersRule: Bool {
            canEdit && picked == nil && row.folder != true && runsIt && !Upkeep.folder(place).isEmpty && (Self.source(row.reason) != "Rule" || isChanged)
        }

        @ViewBuilder private var why: some View {
            VStack(alignment: .leading, spacing: 6) {
                if leadsToRules {
                    NavigationLink(value: Page.rules.route) {
                        reasons.frame(minHeight: 32).padding(.vertical, 6).contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .padding(.vertical, -6)
                    .accessibilityHint("Opens the rules")
                } else {
                    reasons
                }
                if offersRule {
                    TextButton("Make a rule", small: true) { answer(.rule) }
                        .disabled(busy || waits)
                        .accessibilityHint("Always files files like this one there")
                        .accessibilityIdentifier("reviewMakeRule")
                }
            }
        }

        /// Why Nasby thinks so, and how sure it is: under 70% is said in the warning color, as on the
        /// web. The account can do without the words: what it goes by and how sure it is stay.
        private var reasons: some View {
            NameAndAmount(spacing: 22) {
                Upkeep.SideBySide {
                    let said = Self.source(row.reason), source = said == "Rule" || said == "Assistant" ? said : row.found.map { $0 == "show" ? "TV show" : "Movie" } ?? said
                    if source == "Rule" { Chip(text: "Rule") } else { ToneChip(text: source ?? (session.has(addon: "ai") ? "AI" : "Read")) }
                    if showsReasons { reason.font(.footnote).lineLimit(4, large: nil).multilineTextAlignment(.leading) }
                }
            } amount: {
                // A connected assistant's has no certainty: a number it made up would mean nothing
                if Self.source(row.reason) != "Assistant" {
                    Text("\(Int((row.confidence * 100).rounded()))% sure")
                        .font(.footnote.weight(.medium))
                        .foregroundStyle(row.confidence < 0.7 ? Theme.warn : Theme.muted)
                        .lineLimit(1)
                }
            }
            .accessibilityElement(children: .combine)
        }

        /// The reason, with who the document is from and what it is after it, quieter.
        private var reason: Text {
            if leadsToRules {
                return Text("Matched rule \(Text(Self.words(row.reason).dropFirst("Matched rule ".count)).foregroundStyle(Theme.shared.accent))")
                    .foregroundStyle(Theme.ink)
            }
            let words = Text(Self.words(row.reason)).foregroundStyle(Theme.ink)
            let facts = [row.correspondent, row.docType.map(DocTypes.name)].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · ")
            guard !facts.isEmpty, Self.source(row.reason) != "Rule" else { return words }
            return Text("\(words) \(Text("(\(facts))").foregroundStyle(Theme.muted))")
        }

        /// Where a suggestion came from, when its reason says so: a filing rule, an assistant connected on the web,
        /// or where files like it are.
        nonisolated static func source(_ reason: String?) -> String? {
            guard let reason else { return nil }
            if reason.hasPrefix("Rule: ") { return "Rule" }
            if assistant(reason) != nil { return "Assistant" }
            if reason.contains("files like this one are in") { return "Match" }
            return nil
        }

        /// What the list goes by. The server puts an assistant's first: somebody has just asked for it in a chat.
        nonisolated static func order(_ first: String?) -> String {
            assistant(first) == nil ? "Most confident first" : "Assistants’ first, then the most confident"
        }

        /// "Assistant (Claude on my Mac): why", taken apart as the web does. The why is missing for an account that
        /// doesn't run Nasby, as it may name files that account can't see.
        nonisolated static func assistant(_ reason: String?) -> (name: String, why: String)? {
            guard let reason, reason.hasPrefix("Assistant ("), let end = reason.range(of: "):") else { return nil }
            let name = reason[reason.index(reason.startIndex, offsetBy: 11)..<end.lowerBound]
            return name.isEmpty ? nil : (String(name), reason[end.upperBound...].trimmingCharacters(in: .whitespacesAndNewlines))
        }

        nonisolated static func words(_ reason: String?) -> String {
            guard let reason, !reason.isEmpty else { return "No reason given" }
            if let (name, why) = assistant(reason) { return why.isEmpty ? "(\(name))" : "\(why) (\(name))" }
            return reason.hasPrefix("Rule: ") ? "Matched rule " + reason.dropFirst(6) : reason
        }
    }

    /// The place a suggestion's file goes to, to be changed on the card as in the web's field: typed,
    /// or with another folder picked for it. Until it's tapped it's words. A page of fields is slow to
    /// scroll, and a thumb on its way past would start the typing.
    private struct Destination: View {
        var suggested: String
        @Binding var to: String
        var changed: Bool
        /// Opens the folder picker.
        var choose: () -> Void
        @State private var typing = false
        @FocusState private var focused: Bool
        @Environment(\.dynamicTypeSize) private var typeSize

        var body: some View {
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 4) {
                    if typing { field } else { words }
                    Button(action: choose) {
                        Image(systemName: "folder").font(.subheadline.weight(.medium)).foregroundStyle(Theme.shared.accent)
                            .frame(minWidth: 44, minHeight: 44)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    // The well's own edge is part of it
                    .padding(.trailing, -12)
                    .accessibilityLabel("Choose a folder")
                    .accessibilityIdentifier("reviewFolder")
                }
                .typingWell(on: focused)
                // Once it's typed: the card would grow under the cursor
                if changed, !typing {
                    TextButton("Back to the suggested place", small: true) { to = suggested }
                        .accessibilityIdentifier("reviewToSuggested")
                }
            }
        }

        private var words: some View {
            let place = Filing.path(to, insteadOf: suggested)
            return Button { typing = true } label: {
                Upkeep.SideBySide {
                    Text("To").font(.footnote).foregroundStyle(Theme.muted)
                    Text(place).font(.subheadline).foregroundStyle(Theme.ink).lineLimit(3, large: nil).truncationMode(.middle)
                        .multilineTextAlignment(.leading)
                }
                .padding(.vertical, 9)
                .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("To")
            .accessibilityValue(place)
            .accessibilityHint("Changes where it goes")
            .accessibilityIdentifier("reviewTo")
        }

        private var field: some View {
            // On as many lines as the path takes: on one, its end would be out of sight
            TextField("To", text: $to, prompt: .standIn(suggested), axis: .vertical)
                .lineLimit(1...(typeSize.isAccessibilitySize ? 8 : 4))
                .font(.subheadline)
                .foregroundStyle(Theme.ink)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .submitLabel(.done)
                .focused($focused)
                .padding(.vertical, 9)
                .accessibilityLabel("To")
                .accessibilityIdentifier("reviewToField")
                .onAppear { focused = true }
                .onChange(of: to) { _, now in
                    // A field that grows takes Return for a new line, which no path has
                    guard now.contains(where: \.isNewline) else { return }
                    to = now.filter { !$0.isNewline }
                    focused = false
                }
                .onChange(of: focused) {
                    guard !focused else { return }
                    to = Filing.path(to, insteadOf: suggested)
                    typing = false
                }
        }
    }

    /// In a suggestion's place while a rule is offered: whether files like it always go there. Its own
    /// "Make a rule" asks for it, and so does sending a file somewhere other than was suggested.
    struct RuleOfferCard: View {
        var offer: RuleOffer
        /// The file has gone there already, and this is what's left of its card.
        var moved: Bool
        var busy: Bool
        var make: () -> Void
        var close: () -> Void

        var body: some View {
            VStack(alignment: .leading, spacing: 12) {
                HStack(alignment: .top, spacing: 12) {
                    IconTile(icon: moved ? "checkmark" : "list.bullet.rectangle")
                    VStack(alignment: .leading, spacing: 4) {
                        Sentence(phrases: Filing.question(offer, moved: moved))
                        Text(Filing.consequence(offer)).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
                    }
                    .wordsColumn()
                    Spacer(minLength: 0)
                    if busy { ProgressView().controlSize(.small) }
                }
                .accessibilityElement(children: .combine)
                Flow(spacing: 4, lineSpacing: 0) {
                    Button("Make a rule", action: make).buttonStyle(.primary)
                        .accessibilityIdentifier("reviewRuleYes")
                    Button(moved ? "No thanks" : "Cancel", action: close).buttonStyle(.doorLink)
                        .opacity(busy ? 0.45 : 1)
                        .accessibilityIdentifier("reviewRuleNo")
                }
                .disabled(busy)
            }
            .card()
        }
    }
}
