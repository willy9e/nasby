import Foundation

/// What the photo backup's page says of how it's going, and which buttons stand under it. Kept apart from the page, so that the
/// words for every state can be looked at and tested.
struct BackupCard: Equatable {
    enum Mark: Equatable { case done, warn, wifi }
    /// What can be pressed.
    enum Press: Equatable { case mobileOnce, tryNow, allowAll, allowAccess, openSettings, chooseFolder, sendAgain, chooseAlbums }

    var mark: Mark?
    var title: String
    var detail: String
    /// From 0 to 1, where it's known how far it is.
    var bar: Double?
    /// It's at something and doesn't know how far it is.
    var isSpinning = false
    var presses: [Press] = []

    /// What the page knows.
    struct Facts {
        var isOn: Bool
        var status: PhotoBackup.Status
        /// The last status that wasn't the looking: it looks again each time the app is opened, and what was said isn't to go and come back.
        var settled: PhotoBackup.Status
        var progress = PhotoBackup.Progress()
        var lastArrived: Date?
        var isLimited = false
        var isWhole = false
        /// Only what's in some albums goes.
        var ofAlbums = false
        var folder = ""
        /// The account hides what's marked sensitive: those may be sent once more.
        var hiding = false
        /// iOS hasn't asked about the photos yet.
        var canAsk = false
    }

    static func of(_ f: Facts) -> BackupCard {
        guard f.isOn else { return .init(title: "Back up your photos", detail: "To your own NAS, in the background, also with the app closed.") }
        let status: PhotoBackup.Status = switch f.status {
        case .checking where f.settled != .off: f.settled
        case .off: .checking                      // turned on, and not looked yet
        default: f.status
        }
        let p = f.progress
        let onNAS = "\(p.there.formatted()) of \(p.of.formatted()) are on your NAS"
        let bar = p.of > 0 ? Double(p.there) / Double(p.of) : nil
        let last = f.lastArrived.map { " The last one arrived \(moment($0))." } ?? ""
        let choose = " If it was moved or renamed, choose it where it is now."
        func full(_ words: String) -> String { words + (words.last.map { ".!?".contains($0) } == true ? "" : ".") }

        switch status {
        case .off, .checking:
            return .init(title: "Looking at what\u{2019}s there", detail: "Looking for new photos\u{2026}", isSpinning: true)
        case .sending(let left):
            return .init(title: "\(left.formatted()) to go", detail: onNAS, bar: bar, isSpinning: bar == nil)
        case .comparing(let left):
            let done = max(0, p.of - left)
            return .init(title: "Looking at what\u{2019}s there", detail: p.of > 0 ? "\(done.formatted()) of \(p.of.formatted()) compared" : "\(left.formatted()) to compare",
                         bar: p.of > 0 ? Double(done) / Double(p.of) : nil, isSpinning: p.of == 0)
        case .waitingForWiFi(let left):
            return .init(mark: .wifi, title: "\(left.formatted()) \(left == 1 ? "waits" : "wait") for Wi-Fi", detail: onNAS, bar: bar, presses: [.mobileOnce])
        case .away(let why):
            // Its own words are said where they're more than that the NAS isn't answering
            let its = why.contains("isn't answering") || why.isEmpty ? "" : full(why) + " "
            let left = p.of - p.there
            return .init(mark: .warn, title: "Your NAS isn\u{2019}t answering",
                         detail: its + (left > 0 ? "\(left.formatted()) \(left == 1 ? "is" : "are") left. " : "") + "It goes on by itself when the NAS is back.",
                         presses: [.tryNow])
        case .missed(let n, let why):
            guard p.of > 0 else { return .init(mark: .warn, title: "\(n.formatted()) couldn\u{2019}t be sent", detail: full(why)) }
            return .init(title: "\(p.there.formatted()) of \(p.of.formatted())", detail: "are on your NAS." + last, bar: bar)
        case .upToDate:
            if f.isLimited {
                return .init(mark: .done, title: p.of == 1 ? "The one you picked is there" : "All \(p.of.formatted()) you picked are there",
                             detail: "iOS shows Nasby only the photos you picked. The others aren\u{2019}t backed up.", presses: [.allowAll])
            }
            guard p.of > 0 else { return .init(mark: .done, title: "Nothing to copy yet", detail: f.ofAlbums ? "Photos go once they\u{2019}re in an album you picked." : "New photos go as you take them.") }
            let how = f.isWhole ? "Each one confirmed by your NAS." : "As they were taken. What isn\u{2019}t copied is named below."
            return .init(mark: .done, title: p.of == 1 ? "1 of 1 is there" : "All \(p.of.formatted()) are there", detail: how + last)
        case .needsAccess:
            return .init(mark: .warn, title: "Nasby can\u{2019}t see your photos",
                         detail: f.canAsk ? "Allow it, so they can be sent." : "Allow it in the Settings app, under Photos.",
                         presses: [f.canAsk ? .allowAccess : .openSettings])
        case .needsFolder:
            return .init(mark: .warn, title: "Choose a folder on the NAS", detail: "Photos go there. Nothing is sent until you choose.", presses: [.chooseFolder])
        case .gone:
            return .init(mark: .warn, title: "The folder isn\u{2019}t there",
                         detail: PhotoBackup.aboutComparing("\u{201C}\(f.folder)\u{201D} is gone from your NAS, or it\u{2019}s empty. Nothing is sent until you choose." + choose, hiding: f.hiding),
                         presses: [.chooseFolder, .sendAgain])
        case .signedOut:
            return .init(title: "Waiting for you to sign in", detail: "It goes on once you\u{2019}ve signed in again.")
        case .albumGone:
            return .init(mark: .warn, title: "An album is gone", detail: PhotoBackup.words(status, isLimited: f.isLimited), presses: [.chooseAlbums])
        case .stopped(PhotoBackup.mayNotAdd):
            return .init(mark: .warn, title: "Stopped", detail: PhotoBackup.aboutComparing(PhotoBackup.mayNotAdd + choose, hiding: f.hiding), presses: [.chooseFolder])
        case .stopped(let why):
            return .init(mark: .warn, title: "Stopped", detail: full(why), presses: [.tryNow])
        }
    }

    /// "at 9:32 AM", or with the day where it wasn't today.
    static func moment(_ date: Date, now: Date = .now) -> String {
        let time = date.formatted(date: .omitted, time: .shortened)
        return Calendar.current.isDate(date, inSameDayAs: now) ? "at \(time)" : "on \(date.formatted(.dateTime.month(.abbreviated).day())) at \(time)"
    }

    /// The short state at the end of Settings' row.
    static func word(_ f: Facts) -> String {
        guard f.isOn else { return "Off" }
        let status: PhotoBackup.Status = f.status == .checking && f.settled != .off ? f.settled : f.status
        return switch status {
        case .off, .checking, .comparing: "Looking"
        case .sending(let left): "\(left.formatted()) to go"
        case .waitingForWiFi: "Waiting for Wi-Fi"
        case .away, .signedOut: "Waiting"
        case .missed(let n, _): "\(n.formatted()) failed"
        case .upToDate: f.isLimited ? "\(f.progress.of.formatted()) there" : "All there"
        case .needsAccess: "No access"
        case .needsFolder: "No folder"
        case .albumGone: "Album gone"
        case .gone, .stopped: "Stopped"
        }
    }

    /// The rows of what can be chosen. A NAS from before whole photos sorts by month, and nothing else.
    enum Choice: Equatable { case albums, videos, folder, sorted, mobileData }
    static func choices(isWhole: Bool) -> [Choice] { [.albums, .videos, .folder] + (isWhole ? [.sorted] : []) + [.mobileData] }

    /// The small grey texts under them: what's copied and what isn't.
    static func footnotes(videos: Bool, isWhole: Bool, device: String, immich: Bool) -> [String] {
        var all = isWhole
            ? ["Each photo goes with everything that belongs to it: the original, your edit, the RAW and a Live Photo\u{2019}s motion. Nasby shows them as one.",
               "Hidden photos and the other shots of a burst aren\u{2019}t copied. Nothing is removed from this \(device), and a copy stays on the NAS if you delete its photo here."]
            : [PhotoBackup.about(videos: videos, isWhole: false)]
        if immich { all[all.count - 1] += " If the Immich app backs them up, you don\u{2019}t need this." }
        return all
    }

    /// The ways to sort, as the page names them, with their patterns. "My own" is the one more.
    static let sorts: [(name: String, pattern: String)] = [
        ("Year and month", PhotoBackup.usualPattern), ("Year", "{year}"), ("Year, month, day", "{year}/{month}/{day}"), ("One folder", ""),
    ]
    static func sortName(_ pattern: String) -> String { sorts.first { $0.pattern == pattern }?.name ?? "My own" }
    static let own = "{year}/{month} {device}"

    /// Where a photo of this day would go.
    static func example(_ pattern: String, in folder: String, on date: Date = .now) -> String {
        PhotoBackup.place(of: date, in: folder.isEmpty ? "Photos" : folder, by: pattern) + "/IMG_0001.HEIC"
    }

    /// How many albums there are chosen.
    static func albumsWord(_ albums: [String]?) -> String {
        guard let albums else { return "All photos" }
        return albums.count == 1 ? "1 album" : "\(albums.count.formatted()) albums"
    }
}
