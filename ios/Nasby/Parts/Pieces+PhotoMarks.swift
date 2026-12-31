import Foundation

// Favorites and the archive: what can be marked, the marking itself and what's said of it, with Undo.

/// One of the two marks.
enum PhotoMark: Equatable {
    case favorite, archived

    func news(_ on: Bool) -> ShotDeeds.News.What { self == .favorite ? .favorite(on) : .archived(on) }
}

extension Shot {
    /// The number of a file on the NAS.
    var number: Int? { if case .nas(let id) = home { id } else { nil } }

    /// Whether this account can make it a favorite or archive it. The NAS says of each how it's marked, and
    /// says nothing of one it wouldn't take a mark for: a file in an album that this account can't open.
    func markable(on config: ServerConfig?) -> Bool { config?.marksPhotos == true && number != nil && favorite != nil }

    func has(_ mark: PhotoMark) -> Bool { (mark == .favorite ? favorite : archived) == true }

    mutating func set(_ mark: PhotoMark, _ on: Bool) {
        if mark == .favorite { favorite = on } else { archived = on }
    }
}

/// What was done, kept for saying it and for undoing it.
struct Marking {
    var mark: PhotoMark
    var on: Bool
    /// Those that changed, as they are now. What was so already isn't undone.
    var shots: [Shot]
    var words: String?
}

extension ShotDeeds {
    /// How much is said of it.
    enum MarkWords {
        /// The viewer's own heart, a tile's, and Undo itself.
        case nothing
        /// One picture: "Archived". A heart needs no words.
        case one
        /// What was picked: "3 photos archived".
        case counted
    }

    /// The web's words.
    nonisolated static func words(_ mark: PhotoMark, _ on: Bool, of shots: [Shot], say: MarkWords) -> String? {
        switch say {
        case .nothing: return nil
        case .one:
            guard mark == .archived else { return nil }
            return on ? "Archived" : "Back in Photos"
        case .counted:
            let videos = shots.filter(\.isVideo).count
            let noun = videos == 0 ? "photo" : videos == shots.count ? "video" : "item"
            let what = "\(shots.count.formatted()) \(noun)\(shots.count == 1 ? "" : "s")"
            return switch mark {
            case .favorite: on ? "\(what) added to Favorites" : "\(what) taken out of Favorites"
            case .archived: on ? "\(what) archived" : "\(what) back in Photos"
            }
        }
    }

    /// Makes these favorites or not, archived or not. A heart alone shows at once and goes back when the NAS
    /// won't have it; the rest shows when the NAS has done it. One that's still on its way is left to that.
    func set(_ mark: PhotoMark, _ on: Bool, of shots: [Shot], say: MarkWords, with session: Session, _ tell: @escaping Teller) {
        let so = shots.filter { $0.number != nil && $0.has(mark) == on }
        let change = shots.filter { shot in shot.number.map { !marking.contains($0) } == true && shot.has(mark) != on }
        guard !change.isEmpty, let client = session.client else { return }
        let ids = change.compactMap(\.number), names = Set(change.map(\.id))
        let atOnce = mark == .favorite && say == .nothing
        marking.formUnion(ids)
        if atOnce { tell(News(what: mark.news(on), ids: names)) }
        Task {
            var done: Set<Int> = []
            let failed = await session.attempt { c in
                for start in stride(from: 0, to: ids.count, by: NasbyClient.mostMarked) {
                    let lot = Array(ids[start..<min(ids.count, start + NasbyClient.mostMarked)])
                    done.formUnion(try await c.markPhotos(lot, favorite: mark == .favorite ? on : nil, archived: mark == .archived ? on : nil))
                }
            }
            marking.subtract(ids)
            guard session.client === client else { return }
            var went = change.filter { $0.number.map(done.contains) == true }
            if atOnce, went.count < change.count { tell(News(what: mark.news(!on), ids: names.subtracting(went.map(\.id)))) }
            if !went.isEmpty {
                for i in went.indices { went[i].set(mark, on) }
                let marked = Marking(mark: mark, on: on, shots: went, words: Self.words(mark, on, of: went + so, say: say))
                self.say(marked, with: session, tell)
                tell(News(what: mark.news(on), ids: Set((went + so).map(\.id)), said: marked.words == nil ? nil : said, marked: marked))
            }
            if let failed {
                problem = failed
            } else if went.count < change.count {
                // Gone meanwhile, or no longer this account's: the page is out of date
                tell(News(what: .partly, ids: []))
            }
        }
    }

    /// Says what was done, with the way to put each back as it was.
    func say(_ done: Marking, with session: Session, _ tell: @escaping Teller) {
        guard let words = done.words else { return }
        said = Said(words, act: Said.Act(title: "Undo") { [weak self] in
            self?.set(done.mark, !done.on, of: done.shots, say: .nothing, with: session, tell)
        })
    }
}
