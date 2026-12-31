#if os(iOS)
import BackgroundTasks
#endif
import CryptoKit
import Network
import Photos
import SwiftUI
import UserNotifications

/// Copies the iPhone's photos to a folder on the NAS, as `<folder>/2026/2026-12/IMG_0001.HEIC`.
///
/// Each goes whole: as it was taken, with its Live Photo's clip, its RAW and its edit. The NAS is told what's in them and says
/// what it's missing (`send`), takes big ones in pieces, and shows a photo once all of it is there. One from before that gets
/// the photo as it was taken, by its name (`start`), and isn't offered more: see `isWhole`.
///
/// Uploads go through a background `URLSession`, so they carry on with the app closed; iOS starts
/// the app again as each one finishes and the next ones are lined up then. What has been sent is
/// remembered on the phone, and before sending anything the NAS's folder is looked at too, so a
/// reinstalled app doesn't send everything again.
///
/// Whether to back up, and where to, is one account's choice on one NAS. Somebody else who signs in
/// on this iPhone starts with it off: nobody's photos go where another sign-in happens to lead.
@MainActor @Observable
final class PhotoBackup {
    static let shared = PhotoBackup()
    nonisolated static let taskID = (Bundle.main.bundleIdentifier ?? "app.nasby.ios") + ".backup"

    enum Status: Equatable {
        case off
        case needsAccess
        case needsFolder
        /// Photos were sent to the folder, and it isn't on the NAS any more or has nothing in it. Nothing goes until
        /// somebody has said what's to be done.
        case gone
        case signedOut
        case checking
        case sending(left: Int)
        /// The NAS has had all it was asked about so far, and nothing is being sent.
        case comparing(left: Int)
        /// Lined up, and held back until the iPhone is on Wi-Fi.
        case waitingForWiFi(left: Int)
        case upToDate
        /// These couldn't be sent. All the others are there.
        case missed(Int, why: String)
        /// All is there but for an album that was chosen and isn't on this iPhone any more. So many others were chosen.
        case albumGone(others: Int)
        /// The NAS isn't answering. It goes on by itself when that's back.
        case away(String)
        case stopped(String)
    }

    private(set) var status: Status = .off { didSet { settled = Self.settled(status, after: settled) } }
    /// The last one that wasn't the looking. It looks again each time the app is opened, and what's said about it and can
    /// be done about it isn't to go and come back for that.
    private(set) var settled: Status = .off
    /// Sent since the library was last looked through.
    private(set) var sent = 0
    /// iOS lets the app see only the photos that were picked for it.
    private(set) var isLimited = false

    /// The NAS takes whole photos, in pieces. Where it doesn't, the pattern and the words about edits, clips and RAWs aren't for this
    /// one. Known from the last time it was asked, also before it answers.
    private(set) var isWhole = false

    /// How far it is.
    struct Progress: Equatable {
        /// On the NAS, and how many there are to be there. What's left out counts in neither.
        var there = 0, of = 0
        var now: Now?

        /// The photo that's being sent: all of it, with its clip and its edit.
        struct Now: Equatable {
            /// The iPhone's own number for it, by which its picture is found.
            var asset: String
            var name: String
            var bytes: Int64, of: Int64
        }
    }
    private(set) var progress = Progress()

    /// A photo that couldn't be sent, or that somebody has left out.
    struct Failure: Codable, Equatable, Identifiable {
        /// The iPhone's own number for the photo.
        var id: String
        var name: String
        var why: String
        var when: Date
    }
    /// The latest first. Each look tries them again, and one that arrives, or was deleted here, goes.
    private(set) var failures: [Failure] = []
    /// When the last one arrived on the NAS, of those that were sent to this folder.
    private(set) var lastArrived: Date?

    /// The NAS is being asked what's in a folder ("Compare with the NAS again" and its like). Kept here and not on the Settings
    /// page, which can be left and opened again meanwhile.
    private(set) var isComparing = false
    func comparing(_ ask: @escaping @MainActor () async -> String?) -> Task<String?, Never> {
        isComparing = true
        return Task {
            defer { isComparing = false }
            return await ask()
        }
    }

    /// The account that's signed in, and its NAS (`Session.account`). Nil until the NAS has said.
    private(set) var who: String?
    private var choice = Choice()
    @ObservationIgnored private var choices = Choices()

    var isOn: Bool {
        get {
            #if os(iOS)
            choice.isOn
            #else
            false
            #endif
        }
        set { choice.isOn = newValue; changed() }
    }
    var folder: String {
        get { choice.folder }
        set { choice.folder = newValue; changed() }
    }
    var videos: Bool {
        get { choice.videos }
        set { choice.videos = newValue; changed() }
    }
    var mobileData: Bool {
        get { choice.mobileData }
        set { choice.mobileData = newValue; changed() }
    }

    /// Only these albums, by the iPhone's own numbers for them. Nil: all photos.
    var albums: [String]? {
        get { choice.albums }
        set {
            // None at all isn't a choice: that's turning it off
            guard newValue?.isEmpty != true else { return }
            choice.albums = newValue
            changed()
        }
    }
    /// The folders in the backup's folder that a photo goes into (`place(of:in:by:)`). What's there stays where it is.
    var pattern: String {
        get { choice.pattern }
        set { choice.pattern = newValue; changed() }
    }
    /// What isn't to be sent, until it's taken back in.
    var leftOut: [Failure] { choice.leftOut }

    /// It may use mobile data until it has caught up, or is on Wi-Fi again.
    private(set) var isOnMobileDataOnce = false
    private var mayCost: Bool { choice.mobileData || isOnMobileDataOnce }

    /// "Use mobile data this time".
    func useMobileDataOnce() {
        guard isOn, !mayCost else { return }
        isOnMobileDataOnce = true
        // Those that are lined up were told to wait. They're lined up anew, with the pieces that are still missing
        session.getAllTasks { $0.forEach { $0.cancel() } }
        look()
    }

    /// Not sent yet, the next one first. Nil when the library is to be looked through (again).
    @ObservationIgnored private var pending: [String]?
    /// Their originals are in iCloud, and that waits for Wi-Fi.
    @ObservationIgnored private var held: [String] = []
    @ObservationIgnored private var setbacks = Setbacks()
    @ObservationIgnored private var listings: [String: [String: Listed]] = [:]
    @ObservationIgnored private var made: Set<String> = []
    /// Goes up when the list of what was sent is let go of.
    @ObservationIgnored private var round = 0
    @ObservationIgnored private var asking = false
    @ObservationIgnored private var pumping = false
    @ObservationIgnored private var again = false
    /// Photos of which some has been read or sent, and not all has arrived.
    @ObservationIgnored private var parcels: [String: BackupParcel] = [:]
    /// The NAS is still busy with these. Each is asked about again from then on, and waits longer every time.
    @ObservationIgnored private var waiting: [String: (until: ContinuousClock.Instant, times: Int)] = [:]
    /// Each time a photo's pieces are lined up is a turn. These were called off here: what becomes of the rest of them says nothing.
    @ObservationIgnored private var calledOff: Set<String> = []
    /// Turns of which a piece got lost.
    @ObservationIgnored private var lost: Set<String> = []
    /// On the list since the library was last looked through.
    @ObservationIgnored private var fresh: Set<String> = []
    /// What the library has and the NAS hasn't, as far as it's known.
    @ObservationIgnored private var open: Set<String> = []
    @ObservationIgnored private var lostAlbums = 0
    /// How big the NAS wants a piece. Until it has said: as it is today.
    @ObservationIgnored private var piece: Int64 = 64 << 20
    /// The one to begin with: somebody has said so.
    @ObservationIgnored private var first: String?
    /// How much has gone of each piece of the photo that's being sent.
    @ObservationIgnored private var gone: [String: Int64] = [:]
    @ObservationIgnored private var alarm: Task<Void, Never>?

    /// What it goes by besides the NAS. The tests put others in their place.
    @MainActor struct Outside {
        var library = BackupLibrary.photos
        var defaults = UserDefaults.standard
        var token: () -> String? = { Keychain().get(Session.tokenKey) }
        var client: (URL, String) -> NasbyClient = { NasbyClient(base: $0, token: $1) }
        var session: () -> URLSessionConfiguration = { .background(withIdentifier: PhotoBackup.taskID) }
        var copies = PhotoBackup.copies
    }
    @ObservationIgnored private let outside: Outside
    @ObservationIgnored private var defaults: UserDefaults { outside.defaults }
    @ObservationIgnored private let wire = BackupWire()
    @ObservationIgnored private lazy var session: URLSession = {
        let c = outside.session()
        c.sessionSendsLaunchEvents = true
        c.isDiscretionary = false
        c.httpCookieStorage = nil
        c.httpShouldSetCookies = false
        return URLSession(configuration: c, delegate: wire, delegateQueue: nil)
    }()
    /// On mobile data, or on somebody's hotspot.
    @ObservationIgnored private var costs = false
    @ObservationIgnored private let network = NWPathMonitor()
    #if os(iOS)
    /// The little while iOS lets the app run on after it was put away.
    @ObservationIgnored private var overtime = UIBackgroundTaskIdentifier.invalid
    #endif
    /// One connection for all of it, for as long as the address and the sign-in stay the same.
    @ObservationIgnored private var line: NasbyClient?
    /// Asks now and then whether the NAS is back.
    @ObservationIgnored private var knocking: Task<Void, Never>?

    init(_ outside: Outside? = nil) {
        let outside = outside ?? Outside()
        self.outside = outside
        (choices, setbacks) = (Choices(defaults: outside.defaults), Setbacks(in: outside.defaults))
        // As it was left: iOS starts the app for this with no screen, and nobody asks the NAS who it is
        who = choices.who
        choice = who.map { choices[$0] } ?? Choice()
        isWhole = isKnownWhole
        readFailures()
    }

    private static let wholeKey = "backup.whole", againKey = "backup.again", sentToKey = "backup.sentTo"
    private var isKnownWhole: Bool { who.map { defaults.string(forKey: Self.wholeKey) == Self.nas(of: $0) } ?? false }

    /// Asks a NAS whether it takes whole photos. While the backup is off nothing else does, and the page has rows that are for
    /// such a NAS only.
    func learnWhatItTakes(on client: NasbyClient) async {
        guard let who, let takes = try? await client.takesWholePhotos(), who == self.who else { return }
        isWhole = takes
        if takes { defaults.set(Self.nas(of: who), forKey: Self.wholeKey) } else if isKnownWhole { defaults.removeObject(forKey: Self.wholeKey) }
    }

    #if DEBUG
    /// For looking at the page, and testing it: the backup as it would be in some state.
    func show(_ status: Status, settled: Status? = nil, progress: Progress = .init(), isWhole: Bool = true, isLimited: Bool = false,
              failures: [Failure] = [], lastArrived: Date? = nil) {
        (self.status, self.progress, self.isWhole, self.isLimited, self.failures, self.lastArrived) = (status, progress, isWhole, isLimited, failures, lastArrived)
        if let settled { self.settled = settled }
    }
    #endif

    // ------------------------------------------------------------ whose, and what they chose

    /// Somebody has signed in, or out (nil). `token` tells an account that was given another name
    /// from another account, and `me` is what it may do, once the NAS has said.
    func belong(to account: String?, by token: String?, as me: Me? = nil) {
        let chosen = choices.belong(to: account, by: token, as: me), isNews = me != self.me
        self.me = me
        guard account != who else {
            // It stops at its folder now, or goes on with it again, and nobody has to do anything
            if isNews { isStuck ? look() : run() }
            return
        }
        who = account
        choice = chosen
        isWhole = isKnownWhole
        startOver()
        look()
    }

    /// Nil when iOS has started the app with no screen, or away from home. Nothing is held back then: the NAS says no itself.
    @ObservationIgnored private var me: Me?
    private var mayAdd: Bool { me.map { folder.isEmpty || $0.may(.add, at: [folder]) } ?? true }
    private var isStuck: Bool {
        switch status {
        case .gone, .stopped: true
        default: false
        }
    }
    nonisolated static let mayNotAdd = "Your account can't add files to that folder any more. Choose another."
    /// What the NAS's no comes to. To one photo it's the answer for all of them.
    nonisolated static func refused(_ me: Me?) -> String { me == nil ? "This account can't add files to the NAS." : mayNotAdd }

    /// The same NAS is at another address now: what's on its way goes to the old one.
    func moved() {
        startOver()
        look()
    }

    /// Two of the app's IDs are one NAS's, as somebody has said (`Session.handOn`): what an account chose under the `other`
    /// one is its choice here, unless it has the backup on here. The lists of what was sent come along, so that none of it is
    /// sent a second time.
    func handOn(from other: String, to nas: String) {
        for (was, chosen) in choices.all(on: other) {
            let now = nas + was.dropFirst(other.count)
            choices.forget(was)
            if chosen.isOn, !choices[now].isOn { choices[now] = chosen }
            guard let shelf = Self.shelf, !chosen.folder.isEmpty else { continue }
            let from = shelf.appendingPathComponent(Self.listName(nas: other, folder: chosen.folder))
            let to = shelf.appendingPathComponent(Self.listName(nas: nas, folder: chosen.folder))
            guard let sent = try? Data(contentsOf: from) else { continue }
            if let list = try? FileHandle(forWritingTo: to) {
                _ = try? list.seekToEnd()
                try? list.write(contentsOf: sent)
                try? list.close()
            } else {
                try? sent.write(to: to)
            }
            try? FileManager.default.removeItem(at: from)
        }
        guard let who, Self.nas(of: who) == nas else { return }
        // Whoever is signed in sees what they chose, and the list is read again
        doneList = nil
        guard choices[who] != choice else { return }
        choice = choices[who]
        startOver()
        look()
    }

    private func changed() {
        guard let who else { return }
        choices[who] = choice
        startOver()
        look()
    }

    /// "Try again now": with what was too large as well, which the looks the app makes by itself let be.
    func tryAgain() {
        TooLarge.forget(in: defaults)
        waiting = [:]
        look()
    }

    /// The same with one of the `failures`, before all others.
    func tryAgain(_ id: String) {
        if var tooLarge { tooLarge.remove(id, in: defaults) }
        waiting[id] = nil
        first = id
        look()
    }

    /// One that isn't to be sent, now or later. It's kept in `leftOut`.
    func leaveOut(_ id: String) {
        guard let who, !isLeftOut(id) else { return }
        choice.leftOut.insert(failures.first { $0.id == id } ?? Failure(id: id, name: parcels[id]?.name ?? "", why: "", when: .now), at: 0)
        choices[who] = choice
        failures.removeAll { $0.id == id }
        keepFailures()
        pending?.removeAll { $0 == id }
        held.removeAll { $0 == id }
        setbacks.forget(id)
        waiting[id] = nil
        if open.remove(id) != nil { progress.of -= 1 }
        callOff { $0.asset == id }
        if let send = parcels[id]?.send, let line { Task { try? await line.giveUp(send: send) } }
        forget(id)
        run()
    }

    /// It's sent like all the others again.
    func takeBack(_ id: String) {
        guard let who, isLeftOut(id) else { return }
        choice.leftOut.removeAll { $0.id == id }
        choices[who] = choice
        look()
    }

    private func isLeftOut(_ id: String) -> Bool { choice.leftOut.contains { $0.id == id } }

    /// Somebody has chosen where photos go. When the folder before was gone (`isGone`), it goes by what's in this one,
    /// and not by a list from earlier: it can be the same one made anew, and the NAS may be as it was long ago.
    /// When the account may not add to it any more, whoever took that away may have moved the photos to this one.
    func choose(_ place: String, isGone: Bool, on client: NasbyClient, months: Set<String>? = nil) async throws {
        if isGone { return try await compareAgain(in: place, isGone: true, on: client, months: months) }
        let before = list
        loadDone()
        if settled == .stopped(Self.mayNotAdd), !done.isEmpty, !hasList(of: place) {
            // Without the photos nobody knows which months to ask for, and it's no reason to send them nowhere
            let sent = if let months { months } else { (try? await Self.months(of: here, in: place, by: choice.pattern)) ?? [] }
            if let month = try await Self.unlisted(sent, on: client) { throw CantCompare.unlisted(month) }
            guard list == before else { return }
        }
        folder = place
    }

    /// Goes through all of it again by what's on the NAS, and not by the list of what was sent. What's there by name
    /// and size isn't sent twice. Where the NAS can't say what's there all of it would be: then this throws why, and
    /// nothing has changed. `months` is given only by the tests, which have no photos.
    func compareAgain(in place: String? = nil, isGone: Bool = false, on client: NasbyClient, months: Set<String>? = nil) async throws {
        let before = list, isGone = isGone || settled == .gone || saysGone, place = place ?? folder, isSame = place == folder
        loadDone()
        let hasSent = hasSentHere
        let sent = if let months { months } else { try await Self.months(of: here, in: place, by: choice.pattern) }
        if let month = try await Self.unlisted(sent, on: client) { throw CantCompare.unlisted(month) }
        if try await Self.isAway(place, on: client) { throw CantCompare.away(place) }
        // Signed out meanwhile, or another folder was chosen
        guard list == before else { return }
        if folder != place { folder = place }
        guard let list, let file = Self.shelf?.appendingPathComponent(list) else { return }
        // Emptied, not deleted: one that an earlier version has left would be taken up in its place
        try? Data().write(to: file)
        doneList = nil
        // Written down: the app may be closed before the NAS has heard it. Nasby knows what was sent to a folder, and takes no more
        // when that's gone, until it's told that somebody has said so. Another folder that was chosen is there: nothing is made
        if isGone, isSame { defaults.set(list, forKey: Self.againKey) }
        // An empty list no longer says that something is to be in the folder. When that goes later, it's to be noticed all the same
        let others = (defaults.stringArray(forKey: Self.sentToKey) ?? []).filter { $0 != list }
        defaults.set(others + (hasSent && !isGone ? [list] : []), forKey: Self.sentToKey)
        round += 1
        startOver()
        tryAgain()
    }

    /// Lets go of what's on its way and of what was known of the NAS's folders.
    private func startOver() {
        session.getAllTasks { $0.forEach { $0.cancel() } }
        (sent, status, setbacks) = (0, .off, .init(in: defaults))
        (waiting, open, isOnMobileDataOnce, progress, gone, saysGone) = ([:], [], false, .init(), [:], false)
        readFailures()
    }

    /// Turns it on, and asks for the photo library the first time. When that's refused it stays on
    /// all the same, so that its row can say what it needs. Returns whether the photos may be read.
    @discardableResult
    func turnOn() async -> Bool {
        #if os(macOS)
        return false
        #else
        asking = true
        isOn = true
        let access = await PHPhotoLibrary.requestAuthorization(for: .readWrite)
        asking = false
        look()
        return access == .authorized || access == .limited
        #endif
    }

    /// iOS asks for the library only once: after that it's a matter for the Settings app.
    var canAsk: Bool { outside.library.access() == .notDetermined }

    // ------------------------------------------------------------ what's been sent

    /// The list of what's been sent to the folder. It goes by the app's own ID for the NAS, so it
    /// still holds when that NAS is reached at another address.
    private var list: String? { who.map { Self.listName(nas: Self.nas(of: $0), folder: folder) } }
    @ObservationIgnored private var doneList: String?
    @ObservationIgnored private var done: [String: BackupSent] = [:]
    /// The list is there and can't be read, so it isn't known what was sent. That's not the same as nothing.
    @ObservationIgnored private var isUnread = false
    /// Something was sent to the folder, so it's to be there.
    private var hasSentHere: Bool { isUnread || done.contains(where: \.value.isHere) || list.map { defaults.stringArray(forKey: Self.sentToKey)?.contains($0) == true } == true }
    /// The NAS turned down everything because of what has become of the folder.
    @ObservationIgnored private var saysGone = false
    /// What went to the folder itself.
    private var here: Set<String> { Set(done.filter(\.value.isHere).keys) }

    /// What's too large for the NAS, as far as it was said for this list at this address.
    private var tooLarge: TooLarge? {
        guard let list, let address = defaults.string(forKey: Session.addressKey) else { return nil }
        return TooLarge(list: list, address: address, in: defaults)
    }

    private nonisolated static var shelf: URL? {
        try? FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: true)
    }

    /// Whether it's known here what was sent to a folder.
    private func hasList(of place: String) -> Bool {
        guard let who, let file = Self.shelf?.appendingPathComponent(Self.listName(nas: Self.nas(of: who), folder: place)) else { return false }
        return (try? Data(contentsOf: file))?.isEmpty == false
    }

    private func loadDone() {
        guard let list, list != doneList, let shelf = Self.shelf else { return }
        let file = shelf.appendingPathComponent(list)
        // Earlier versions named it by the address, and began a new one at every new address
        if let host = defaults.string(forKey: Session.addressKey).flatMap(URL.init(string:))?.host, !FileManager.default.fileExists(atPath: file.path) {
            try? FileManager.default.moveItem(at: shelf.appendingPathComponent(Self.oldListName(host: host, folder: folder)), to: file)
        }
        do {
            done = BackupSent.read(try Data(contentsOf: file))
            isUnread = false
        } catch {
            // One that was never begun, or one that iOS or a broken disk doesn't give. That one is tried again at the next look, and
            // nothing is written in its place. The NAS says until then what it has
            isUnread = (try? file.checkResourceIsReachable()) == true
            done = [:]
        }
        doneList = isUnread ? nil : list
    }

    private func markDone(_ id: String, _ sent: BackupSent = .init(), on list: String?) { note([id: sent], on: list) }

    /// Writes them on the list. Only ever added to: whatever happens meanwhile, what's on it stays.
    private func note(_ new: [String: BackupSent], on list: String?) {
        guard let list, !new.isEmpty, let file = Self.shelf?.appendingPathComponent(list) else { return }
        let isMine = list == self.list
        if isMine { fresh.formUnion(new.keys) }
        let news = list == doneList ? new.filter { done[$0.key] != $0.value } : new
        if list == doneList { done.merge(news) { $1 } }
        guard !news.isEmpty else { return }
        var lines = Data(news.map { $1.line($0) }.joined().utf8)
        if let h = try? FileHandle(forUpdating: file) {
            // Stopped in the middle of a line, by a power cut say: the next one isn't to be a part of it
            if let end = try? h.seekToEnd(), end > 0, (try? h.seek(toOffset: end - 1)) != nil, let last = try? h.read(upToCount: 1), last != Data("\n".utf8) {
                lines = Data("\n".utf8) + lines
            }
            _ = try? h.seekToEnd()
            try? h.write(contentsOf: lines)
            try? h.close()
        } else {
            // Never over one that's there and can't be opened
            try? lines.write(to: file, options: .withoutOverwriting)
        }
    }

    // ------------------------------------------------------------ what couldn't be sent

    private static let failuresKey = "backup.failures"
    private struct Failures: Codable {
        var list: String
        var all: [Failure]
    }
    /// Those of the folder that's chosen now: to another one it's all sent anew.
    private func readFailures() {
        let kept = defaults.data(forKey: Self.failuresKey).flatMap { try? JSONDecoder().decode(Failures.self, from: $0) }
        failures = kept?.list == list ? kept?.all ?? [] : []
        lastArrived = defaults.dictionary(forKey: Self.arrivedKey)?[list ?? ""] as? Date
    }
    private static let arrivedKey = "backup.arrived"
    /// One was sent, and the NAS has it.
    private func justArrived() {
        sent += 1
        guard let list else { return }
        lastArrived = .now
        var all = defaults.dictionary(forKey: Self.arrivedKey) ?? [:]
        all[list] = lastArrived
        defaults.set(all, forKey: Self.arrivedKey)
    }
    private func keepFailures() {
        guard let list else { return }
        defaults.set(try? JSONEncoder().encode(Failures(list: list, all: failures)), forKey: Self.failuresKey)
    }

    private func failed(_ id: String, _ name: String, _ why: String) {
        waiting[id] = nil
        failures.removeAll { $0.id == id }
        failures.insert(Failure(id: id, name: name, why: why, when: .now), at: 0)
        keepFailures()
        parcels[id]?.keep(only: [], in: outside.copies)         // what's known of it stays: it's asked about again without being read
        if progress.now?.asset == id { progress.now = nil }
    }

    /// It's on the NAS, all of it.
    private func arrived(_ id: String) {
        setbacks.arrived(id)
        waiting[id] = nil
        forget(id)
        if open.remove(id) != nil { progress.there += 1 }
        if progress.now?.asset == id { progress.now = nil }
        guard failures.contains(where: { $0.id == id }) else { return }
        failures.removeAll { $0.id == id }
        keepFailures()
    }

    /// Lets go of what was read of it.
    private func forget(_ id: String) {
        waiting[id] = nil
        guard let parcel = parcels.removeValue(forKey: id) else { return }
        try? FileManager.default.removeItem(at: parcel.folder(in: outside.copies))
    }

    private func callOff(_ which: @escaping @Sendable (Ticket) -> Bool) {
        session.getAllTasks { all in
            for task in all where task.taskDescription.flatMap(Ticket.init).map(which) == true { task.cancel() }
        }
    }

    private func callOff(turn: String) {
        calledOff.insert(turn)
        callOff { $0.piece?.turn == turn }
    }

    // ------------------------------------------------------------ running

    /// Call at launch, so uploads that finished while the app was closed are heard.
    func wake() {
        wire.onFinished.value = { [weak self] what, outcome in
            Task { @MainActor in self?.finished(what, outcome) }
        }
        wire.onGoing.value = { [weak self] what, bytes in
            Task { @MainActor in self?.going(what, bytes) }
        }
        _ = session
        if network.pathUpdateHandler == nil {
            network.pathUpdateHandler = { @Sendable [weak self] path in
                let costs = path.isExpensive
                Task { @MainActor in self?.nowOn(costly: costs) }
            }
            network.start(queue: .global(qos: .utility))
        }
        if isOn { run() }
    }

    func nowOn(costly: Bool) {
        guard costly != costs else { return }
        costs = costly
        if !costly { isOnMobileDataOnce = false }
        if isOn { run() }
    }

    /// Looks through the library for what isn't on the NAS yet, and sends it: each time the app is
    /// opened, each night, and when something else was chosen.
    func look() {
        if !isBusy { sent = 0 }
        pending = nil
        run()
    }

    /// Lines up the next ones.
    func run() {
        if pumping { again = true; return }
        pumping = true
        Task {
            repeat {
                again = false
                await pump()
            } while again
            pumping = false
        }
    }

    /// Something is being looked for or sent right now.
    private var isBusy: Bool {
        if pumping { return true }
        return switch status {
        case .checking, .sending, .comparing: true
        default: false
        }
    }

    /// Who the photos are sent for, and where to. When any of it changes, what was begun is over.
    private struct Aim: Equatable {
        var who: String
        var base: URL
        var token: String
        var choice: Choice
        var mayCost: Bool
        var round: Int
    }

    /// The app's own sign-in is read where `Session` keeps it: this also runs when iOS starts the
    /// app in the background with no screen.
    private var aim: Aim? {
        guard let who, isOn, let text = defaults.string(forKey: Session.addressKey), let base = URL(string: text),
              let token = outside.token() else { return nil }
        // One that's left out is no reason to begin again
        var choice = choice
        choice.leftOut = []
        return Aim(who: who, base: base, token: token, choice: choice, mayCost: mayCost, round: round)
    }

    /// Whether it's still for the same account, NAS and folder. If not, it's begun again for the new ones.
    private func stands(_ mine: Aim) -> Bool {
        if aim == mine { return true }
        again = true
        return false
    }

    private func pump() async {
        guard isOn else { return status = .off }
        guard mayAdd else { return status = .stopped(Self.mayNotAdd) }
        let access = outside.library.access()
        isLimited = access == .limited
        guard access == .authorized || access == .limited else { return status = asking ? .checking : .needsAccess }
        guard !folder.isEmpty else { return status = .needsFolder }
        guard let mine = aim else { return status = .signedOut }
        let client = connection(for: mine)
        if pending == nil { status = .checking }
        // Away from home something else may be at the NAS's address: the sign-in is only for a Nasby
        let there = (try? await Session.within(8) { try await client.health() }) != nil
        guard stands(mine) else { return }
        guard there else { return wait(for: mine, with: client, "Your Nasby isn't answering.") }
        loadDone()

        if pending == nil {
            // It may have been updated since
            do {
                let takesWhole = try await client.takesWholePhotos()
                guard stands(mine) else { return }
                if isWhole != takesWhole { isWhole = takesWhole }
                if takesWhole { defaults.set(Self.nas(of: mine.who), forKey: Self.wholeKey) } else if isKnownWhole { defaults.removeObject(forKey: Self.wholeKey) }
            } catch {
                guard stands(mine) else { return }
                if error as? APIError == .notSignedIn { return status = .signedOut }
                return wait(for: mine, with: client, error.localizedDescription)
            }
            // By the list all of it is there, also on a NAS that has lost the folder or was set up anew
            if hasSentHere {
                let trouble = await Self.trouble(with: mine.choice.folder, for: me, on: client)
                guard stands(mine) else { return }
                if let trouble { return status = trouble }
            }
            // Nasby knows by itself what was sent there. It's asked about no photo first: there may be none to send
            if isWhole {
                do {
                    let answer = try await ask([], for: mine, with: client)
                    if answer.piece > 0 { piece = answer.piece }
                } catch {
                    guard stands(mine) else { return }
                    if case APIError.unreachable(let words) = error { return wait(for: mine, with: client, words) }
                    return status = (error as? Halt)?.status ?? (error as? APIError == .notSignedIn ? .signedOut : .stopped(error.localizedDescription))
                }
                guard stands(mine) else { return }
            }
            (held, listings, made, fresh) = ([], [:], [], [])
            let look = await Self.looked(in: outside.library, for: choice, without: done, isWhole: isWhole)
            guard stands(mine) else { return }
            note(look.settled.filter { !fresh.contains($0.key) }, on: list)
            let missing = look.missing.filter { !fresh.contains($0) }, tickets = await session.allTasks.compactMap { $0.taskDescription.flatMap(Ticket.init) }
            guard stands(mine) else { return }
            unpack(missing, on: tickets)
            pending = setbacks.lookAgain(missing, tooLarge: tooLarge)
            if let first, pending?.contains(first) == true { pending = [first] + (pending ?? []).filter { $0 != first } }
            first = nil
            lostAlbums = look.lostAlbums
            open = Set(missing)
            (progress.there, progress.of) = (look.count - missing.count, look.count)
            if failures.contains(where: { !open.contains($0.id) }) {
                failures.removeAll { !open.contains($0.id) }
                keepFailures()
            }
        }
        if !costs || mine.mayCost, !held.isEmpty {
            pending = held + (pending ?? [])
            held = []
        }
        guard !setbacks.areEnough else { return status = .stopped(setbacks.why) }

        let tasks = await session.allTasks
        guard stands(mine) else { return }
        let tickets = tasks.compactMap { $0.taskDescription.flatMap(Ticket.init) }
        let busy = Set(tickets.map(\.asset))
        if let now = progress.now, !busy.contains(now.asset) { progress.now = nil }
        // What was begun and has nothing on its way: the NAS says what's still missing of it
        let known = busy.union(setbacks.skipped).union(held)
        let begun = parcels.keys.filter { !known.contains($0) && open.contains($0) && pending?.contains($0) == false }.sorted()
        if !begun.isEmpty { pending = begun + (pending ?? []) }
        let now = ContinuousClock.now
        let waits = Set(waiting.filter { $0.value.until > now }.keys)
        pending?.removeAll { busy.contains($0) || waits.contains($0) }
        // A photo is one of them, however many pieces it's in: its copies are all on this iPhone already
        var flying = busy.count
        var bytes = tickets.reduce(0) { $0 + $1.size }
        var alike = 0

        while Self.isRoom(flying, bytes: bytes, putAway: Self.isPutAway), let next = pending?.first {
            pending?.removeFirst()
            guard !fresh.contains(next), !isLeftOut(next) else { continue }        // heard of only now
            do {
                if let size = try await isWhole ? send(next, for: mine, with: client) : start(next, for: mine, with: client) {
                    (flying, bytes) = (flying + 1, bytes + size)
                } else if fresh.contains(next) {
                    alike += 1
                }
                setbacks.hasRoom()
            } catch is CancellationError {
                pending?.insert(next, at: 0)
                return
            } catch is Gone {
                pending = nil
                return status = .gone
            } catch let halt as Halt {
                pending?.insert(next, at: 0)
                return status = halt.status
            } catch APIError.notSignedIn {
                pending = nil
                return status = .signedOut
            } catch APIError.unreachable(let words) {
                pending?.insert(next, at: 0)
                return wait(for: mine, with: client, words)
            } catch APIError.notAllowed,
                    APIError.notFound where me != nil {
                // An account that may only look, or not even that (see `trouble`): one refusal is the answer for every photo
                pending?.insert(next, at: 0)
                return status = .stopped(Self.refused(me))
            } catch let e as PHPhotosError where e.code == .networkAccessRequired {
                held.append(next)
            } catch let e as APIError {
                turnedDown(next, named(next), e.localizedDescription)
            } catch let e as Changed {
                turnedDown(next, named(next), e.localizedDescription)
            } catch where Self.isNoRoom(error) {
                if setbacks.noRoom(for: next, beside: flying) {
                    pending?.insert(next, at: 0)
                    break
                }
                failed(next, named(next), setbacks.why)
            } catch {
                skip(next, named(next), "This \(ThisDevice.name) couldn't read it from the library, or fetch it from iCloud.")
            }
            guard stands(mine) else { return }
            guard !setbacks.areEnough else { return status = .stopped(setbacks.why) }
            // Tens of thousands can be there already, and it takes hours to go through them
            if alike > 0, flying == 0, let left = pending?.count, left > 0 { status = .comparing(left: left + held.count + waiting.count) }
        }
        // Something was called off meanwhile, and what's missing isn't known any more: that's not nothing
        guard pending != nil else { return again = true }
        let left = (pending?.count ?? 0) + held.count + flying + waiting.keys.filter { !busy.contains($0) && pending?.contains($0) != true }.count
        if left > 0 {
            status = costs && !mine.mayCost ? .waitingForWiFi(left: left) : flying == 0 && !waiting.isEmpty ? .comparing(left: left) : .sending(left: left)
            wakeForWaiting()
        } else {
            isOnMobileDataOnce = false
            status = if !setbacks.skipped.isEmpty { .missed(setbacks.skipped.count, why: setbacks.why) }
                else if lostAlbums > 0 { .albumGone(others: (choice.albums?.count ?? 0) - lostAlbums) }
                else { .upToDate }
        }
    }

    /// The NAS has said that it's still busy with some of them, and nothing else will wake the backup.
    private func wakeForWaiting() {
        alarm?.cancel()
        // One that waits for room is lined up when there is some
        guard let next = waiting.filter({ pending?.contains($0.key) != true }).values.map(\.until).min() else { return }
        alarm = Task {
            try? await Task.sleep(until: max(next, .now + .milliseconds(20)))
            if !Task.isCancelled { run() }
        }
    }

    /// Finds what an app that was closed had begun, and clears away the copies nobody will send any more.
    private func unpack(_ missing: [String], on tickets: [Ticket]) {
        let wanted = Set(missing), busy = Set(tickets.compactMap(\.place))
        parcels = [:]
        for name in Self.sweep(outside.copies, except: tickets) {
            let folder = outside.copies.appendingPathComponent(name, isDirectory: true), parcel = BackupParcel(in: folder)
            if let parcel, parcel.list == list, wanted.contains(parcel.id), parcels[parcel.id] == nil { parcels[parcel.id] = parcel }
            else if !busy.contains(name) { try? FileManager.default.removeItem(at: folder) }
        }
    }

    /// For a photo of which nothing was read.
    private func named(_ id: String) -> String { parcels[id]?.name ?? outside.library.photo(id)?.name ?? "" }

    private func connection(for mine: Aim) -> NasbyClient {
        if let line, line.base == mine.base, line.token == mine.token { return line }
        let new = outside.client(mine.base, mine.token)
        line = new
        return new
    }

    private static var isPutAway: Bool {
        #if os(iOS)
        UIApplication.shared.applicationState == .background
        #else
        false
        #endif
    }

    /// The NAS isn't answering. While the app is open it's asked now and then, as the pages do, and
    /// the backup goes on by itself when it's back.
    private func wait(for mine: Aim, with client: NasbyClient, _ words: String) {
        status = .away(words)
        knocking?.cancel()
        knocking = Task {
            while !Self.isPutAway {
                try? await Task.sleep(for: .seconds(10))
                guard !Task.isCancelled, case .away = status, aim == mine else { return }
                if (try? await Session.within(8) { try await client.health() }) != nil, !Task.isCancelled { return run() }
            }
        }
    }

    /// The NAS didn't take one. It's tried once more, after the others.
    private func turnedDown(_ id: String, _ name: String, _ words: String) {
        waiting[id] = nil
        if !setbacks.turnedDown(id, words) { failed(id, name, words) } else if pending?.contains(id) == false { pending?.append(id) }
    }

    private func skip(_ id: String, _ name: String, _ words: String) {
        setbacks.skip(id, words)
        failed(id, name, words)
    }

    /// What a look through the library has found.
    struct Looked: Equatable {
        /// The newest first.
        var missing: [String] = []
        /// All there are to be on the NAS, with those that are.
        var count = 0
        /// On the list, and to be noted as they are now.
        var settled: [String: BackupSent] = [:]
        var lostAlbums = 0
    }

    /// Every photo in the library of which something isn't on the list. Not on the main actor: there can be tens of thousands.
    nonisolated static func looked(in library: BackupLibrary, for choice: Choice, without done: [String: BackupSent], isWhole: Bool) async -> Looked {
        var found = Looked()
        let leftOut = Set(choice.leftOut.map(\.id))
        found.lostAlbums = library.each(choice.albums, choice.videos) { photo in
            guard !leftOut.contains(photo.id) else { return }
            found.count += 1
            switch BackupSent.todo(photo, done[photo.id], isWhole: isWhole) {
            case .nothing: break
            case .ask: found.missing.append(photo.id)
            case .note(let sent): found.settled[photo.id] = sent
            }
        }
        return found
    }

    /// The folders these photos were sent to, one for each month, as far as they're still in the library.
    private nonisolated static func months(of sent: Set<String>, in folder: String, by pattern: String) async throws -> Set<String> {
        guard [.authorized, .limited].contains(PHPhotoLibrary.authorizationStatus(for: .readWrite)) else { throw CantCompare.noAccess }
        var months: Set<String> = []
        PHAsset.fetchAssets(with: nil).enumerateObjects { asset, _, _ in
            if sent.contains(asset.localIdentifier), let date = asset.creationDate { months.insert(place(of: date, in: folder, by: pattern)) }
        }
        return months
    }

    /// Two at a time while the app is open. More are lined up while it's put away, because iOS lets
    /// it run only now and then; but each is a copy on this iPhone until it's sent, and a few videos
    /// are gigabytes.
    nonisolated static func isRoom(_ flying: Int, bytes: Int64, putAway: Bool) -> Bool {
        flying < 2 || (putAway && flying < 20 && bytes < 300_000_000)
    }

    /// What the NAS has said about the folder, and not about one photo: it's the same for all of them.
    private struct Halt: Error { var status: Status }

    /// Somebody is at it right now, in Photos.
    private struct Changed: LocalizedError {
        var errorDescription: String? { "It was changed on this \(ThisDevice.name) while it was being read." }
    }

    private func ask(_ photos: [BackupQuestion.Photo], for mine: Aim, with client: NasbyClient) async throws -> BackupAnswer {
        let list = Self.listName(nas: Self.nas(of: mine.who), folder: mine.choice.folder), isAgain = defaults.string(forKey: Self.againKey) == list
        do {
            let answer = try await client.ask(.init(folder: mine.choice.folder, pattern: mine.choice.pattern, device: ThisDevice.name, again: isAgain, photos: photos))
            saysGone = false
            if isAgain, defaults.string(forKey: Self.againKey) == list { defaults.removeObject(forKey: Self.againKey) }
            return answer
        } catch APIError.notAllowed, APIError.notFound {
            throw Halt(status: .stopped(Self.refused(me)))
        } catch APIError.backupFolder(let isGone, let words) {
            // A drive that isn't there just now comes back by itself: it's waited for, as for the NAS
            saysGone = isGone
            if !isGone { throw APIError.unreachable(words) }
            throw Halt(status: .gone)
        } catch APIError.server(status: 409, let words) {
            // A NAS of 0.48.0 says only why. The photos that were sent there are gone, or it's a drive that isn't connected
            let isGone = (try? await Self.isGone(mine.choice.folder, for: me, on: client)) == true
            saysGone = true
            throw Halt(status: isGone ? .gone : .stopped(words))
        } catch APIError.server(let status, let words) where (400..<500).contains(status) {
            throw Halt(status: .stopped(words))
        } catch APIError.notNasby {
            throw APIError.unreachable(APIError.notNasby.localizedDescription)
        }
    }

    /// Asks the NAS what it's missing of one photo, and lines that up. Answers how much that is, and nil when there's nothing to send now.
    private func send(_ id: String, for mine: Aim, with client: NasbyClient) async throws -> Int64? {
        guard let photo = outside.library.photo(id) else {
            forget(id)                  // deleted from the phone since, or not one of those iOS lets the app see
            if open.remove(id) != nil { progress.of -= 1 }
            return nil
        }
        let list = Self.listName(nas: Self.nas(of: mine.who), folder: mine.choice.folder)
        // One that was edited since it was read is another one
        if let kept = parcels[id], kept.state != photo.state || kept.list != list { forget(id) }
        var parcel: BackupParcel
        if let kept = parcels[id] { parcel = kept } else { parcel = try await read(photo, for: mine, on: list) }

        for _ in 0..<3 {
            guard stands(mine) else { throw CancellationError() }
            let answer = try await ask([parcel.asked], for: mine, with: client)
            guard stands(mine) else { throw CancellationError() }
            guard !isLeftOut(id) else { return nil }
            guard let said = answer.photos.first(where: { $0.id == id }), answer.piece > 0 else { throw APIError.notNasby }
            if parcel.piece != answer.piece {
                parcel.keep(only: [], in: outside.copies)       // cut to another size: what's missing is read again
                (piece, parcel.piece) = (answer.piece, answer.piece)
            }
            let missing = Dictionary((said.parts ?? []).map { ($0.kind, Set($0.missing)) }) { $0.union($1) }.filter { !$0.value.isEmpty }
            switch said.state {
            case "there":
                note([id: .init(state: parcel.state, isHere: done[id]?.isHere == true)], on: list)
                arrived(id)
                return nil
            case "send" where said.send != nil && !missing.isEmpty:
                guard missing.allSatisfy({ kind, all in all.allSatisfy { parcel.size(of: kind, $0) != nil } }) else { throw APIError.notNasby }
                parcel.send = said.send
                let folder = parcel.folder(in: outside.copies)
                let files = Set(missing.flatMap { kind, all in all.map { BackupParcel.file(kind, $0) } })
                parcel.keep(only: files, in: outside.copies)
                try parcel.write(in: outside.copies)
                parcels[id] = parcel
                let there = BackupParcel.copies(in: folder)
                if !missing.allSatisfy({ kind, all in all.allSatisfy { there[BackupParcel.file(kind, $0)] == parcel.size(of: kind, $0) } }) {
                    guard try await readAgain(photo, parcel, missing, for: mine) else {
                        forget(id)      // it isn't what it was, though iOS says so
                        parcel = try await read(photo, for: mine, on: list)
                        continue
                    }
                    guard stands(mine) else { throw CancellationError() }
                    guard !isLeftOut(id) else { return nil }
                }
                return lineUp(parcel, missing, for: mine, with: client)
            case "no":
                let words = said.why ?? "Your Nasby didn't take it."
                parcel.keep(only: [], in: outside.copies)
                // That's about this one, and three of them in a row say nothing about the others
                if parcel.parts.contains(where: { $0.size > Self.mostOfOne }) { skip(id, parcel.name, words) } else { turnedDown(id, parcel.name, words) }
                return nil
            default:
                parcel.keep(only: [], in: outside.copies)       // most often it's there. If it isn't, it's read once more
                letWait(id)
                return nil
            }
        }
        throw Changed()
    }

    /// The most that the NAS takes of one file.
    private static let mostOfOne: Int64 = 20 << 30

    private func letWait(_ id: String) {
        let times = (waiting[id]?.times ?? 0) + 1
        waiting[id] = (.now + .seconds(min(60, 2 << min(times, 5))), times)
    }

    /// Copies all of a photo, in pieces.
    private func read(_ photo: BackupLibrary.Photo, for mine: Aim, on list: String) async throws -> BackupParcel {
        guard !photo.sources.isEmpty else { throw CocoaError(.fileNoSuchFile) }
        var parcel = BackupParcel(id: photo.id, state: photo.state, list: list, name: photo.name, taken: photo.taken.flatMap { Self.moment($0) }, piece: piece)
        let folder = parcel.folder(in: outside.copies)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        var isWhole = false
        defer { if !isWhole { try? FileManager.default.removeItem(at: folder) } }
        for source in photo.sources {
            parcel.parts.append(try await Self.copy(source, into: folder, piece: piece, network: mine.mayCost || !costs))
            guard stands(mine) else { throw CancellationError() }
        }
        guard outside.library.photo(photo.id)?.state == photo.state else { throw Changed() }        // a part of it can be from before the edit
        try parcel.write(in: outside.copies)
        parcels[photo.id] = parcel
        isWhole = true
        return parcel
    }

    /// Copies the pieces that are missing, of a photo that was read before. Answers whether it's still the same.
    private func readAgain(_ photo: BackupLibrary.Photo, _ parcel: BackupParcel, _ missing: [PhotoPart: Set<Int>], for mine: Aim) async throws -> Bool {
        let folder = parcel.folder(in: outside.copies)
        var isWhole = false
        defer { if !isWhole { parcel.keep(only: [], in: outside.copies) } }
        for (kind, pieces) in missing {
            guard let source = photo.sources.first(where: { $0.kind == kind }), let known = parcel.parts.first(where: { $0.kind == kind }) else { return false }
            guard try await Self.copy(source, into: folder, piece: parcel.piece, network: mine.mayCost || !costs, only: pieces, known: known) == known else { return false }
        }
        isWhole = true
        return true
    }

    /// Not on the main actor: it's all of the file, and that's worked through as it comes.
    private nonisolated static func copy(_ source: BackupLibrary.Source, into folder: URL, piece: Int64, network: Bool,
                                         only: Set<Int>? = nil, known: BackupQuestion.Part? = nil) async throws -> BackupQuestion.Part {
        let cutter = BackupCutter(source.kind, name: source.name, into: folder, piece: piece, only: only)
        try await source.read(network) { try cutter.take($0) }
        return try cutter.finish(known: known)
    }

    /// All of it at once: the copies are there anyway, and iOS then sends them with the app closed.
    private func lineUp(_ parcel: BackupParcel, _ missing: [PhotoPart: Set<Int>], for mine: Aim, with client: NasbyClient) -> Int64 {
        let folder = parcel.folder(in: outside.copies), turn = UUID().uuidString
        var bytes: Int64 = 0
        for part in parcel.parts {
            for n in (missing[part.kind] ?? []).sorted() {
                let file = BackupParcel.file(part.kind, n), size = parcel.size(of: part.kind, n) ?? 0
                var req = client.pieceRequest(n, of: part.kind, send: parcel.send ?? "")
                req.allowsCellularAccess = mine.mayCost
                req.allowsExpensiveNetworkAccess = mine.mayCost
                let task = session.uploadTask(with: req, fromFile: folder.appendingPathComponent(file))
                task.taskDescription = Ticket(asset: parcel.id, file: file, folder: mine.choice.folder, name: parcel.name, size: size, list: parcel.list,
                                              piece: .init(place: parcel.place, turn: turn, state: parcel.state, whole: parcel.size)).text
                task.resume()
                bytes += size
            }
        }
        waiting[parcel.id] = nil
        return bytes
    }

    /// What became of one piece.
    private func finished(_ ticket: Ticket, _ piece: Ticket.Piece, _ outcome: BackupWire.Outcome) {
        let id = ticket.asset, isMine = ticket.list == list
        switch outcome {
        case .took(let left, let isDone, let path):
            if let place = ticket.place { try? FileManager.default.removeItem(at: outside.copies.appendingPathComponent(place).appendingPathComponent((ticket.file as NSString).lastPathComponent)) }
            if progress.now?.asset == id { gone[ticket.file] = nil }
            if isDone {
                note([id: .init(state: piece.state, isHere: path.map { $0.hasPrefix(ticket.folder + "/") } ?? true)], on: ticket.list)
                if let place = ticket.place { try? FileManager.default.removeItem(at: outside.copies.appendingPathComponent(place)) }
                guard isMine else { return }
                pending?.removeAll { $0 == id }
                arrived(id)
                justArrived()
            } else if isMine {
                setbacks.arrived(id)            // it's getting on
                if left == 0 { letWait(id) }    // the NAS is still checking it, a big one takes a while
            }
        case _ where !isMine || calledOff.contains(piece.turn) || isLeftOut(id):
            break
        case .cancelled:
            pending = nil                       // as with a whole file. What had arrived of it the NAS still has
        case .refused(.notSignedIn):
            callOff(turn: piece.turn)
            pending = nil
        case .refused(.notAllowed):
            callOff(turn: piece.turn)
            setbacks.stop(Self.refused(me))
            if pending?.contains(id) == false { pending?.insert(id, at: 0) }
        case .refused(.server(status: 413, let words)):
            callOff(turn: piece.turn)
            skip(id, ticket.name, words)
            if var tooLarge { tooLarge.add(id, words, in: defaults) }
        case .refused(.notFound) where setbacks.mayAskAgain(id), .refused(.server(status: 409, _)) where setbacks.mayAskAgain(id):
            // Nobody waits for it any more, it came twice, or its folder is gone. That's not about the photo: the NAS is asked what's
            // missing, and says it if it's the folder
            callOff(turn: piece.turn)
            letWait(id)
        case .refused(let e):
            callOff(turn: piece.turn)
            turnedDown(id, ticket.name, e.localizedDescription)
        case .lost(let words):
            // The others may get through. It's asked about again once they're done
            if lost.insert(piece.turn).inserted { turnedDown(id, ticket.name, words) }
        case .sent:
            break
        }
    }

    /// Some more of one has gone.
    func going(_ what: String, _ bytes: Int64) {
        guard let ticket = Ticket(what), ticket.list == list, !fresh.contains(ticket.asset) else { return }
        // Two are on their way at once: it stays with the one until that's there
        if let now = progress.now, now.asset != ticket.asset { return }
        if progress.now == nil { gone = [:] }
        gone[ticket.file] = min(bytes, ticket.size)
        var there: Int64 = 0
        if let piece = ticket.piece, let place = ticket.place {
            let copies = BackupParcel.copies(in: outside.copies.appendingPathComponent(place))
            guard copies[ticket.file] != nil else { return }            // it has arrived meanwhile
            there = piece.whole - copies.values.reduce(0, +)
        }
        let whole = ticket.piece?.whole ?? ticket.size
        progress.now = .init(asset: ticket.asset, name: ticket.name, bytes: min(whole, there + gone.values.reduce(0, +)), of: whole)
    }

    /// The same for a NAS that takes only the photo as it was taken, all of it at once and by its name.
    private func start(_ id: String, for mine: Aim, with client: NasbyClient) async throws -> Int64? {
        // Deleted from the phone since, or not one of those iOS lets the app see
        guard let photo = outside.library.photo(id) else {
            if open.remove(id) != nil { progress.of -= 1 }
            return nil
        }
        // One file for each, as it was taken: what that leaves out is said in `about`
        guard let source = photo.sources.first else { throw CocoaError(.fileNoSuchFile) }
        let name = Self.nameOnNAS(source.name)
        let to = Self.month(of: photo.taken ?? .now, in: mine.choice.folder)
        let list = Self.listName(nas: Self.nas(of: mine.who), folder: mine.choice.folder)

        if listings[to] == nil {
            listings[to] = try await Self.listing(of: to, in: mine.choice.folder, hasSent: isUnread || !done.isEmpty, on: client)
        }

        try FileManager.default.createDirectory(at: outside.copies, withIntermediateDirectories: true)
        let file = outside.copies.appendingPathComponent(UUID().uuidString)
        var isSent = false
        defer { if !isSent { try? FileManager.default.removeItem(at: file) } }      // nothing will send it: don't leave the copy behind
        try Data().write(to: file)
        let copy = try FileHandle(forWritingTo: file)
        defer { try? copy.close() }
        try await source.read(mine.mayCost || !costs) { try copy.write(contentsOf: $0) }        // a photo kept in iCloud is fetched first
        let size = (try? file.resourceValues(forKeys: [.fileSizeKey]).fileSize).map(Int64.init) ?? 0

        let listed = Self.alike(listings[to] ?? [:], name, size)
        if try await Self.isThere(listed, on: client) {
            markDone(id, on: list)
            arrived(id)
            return nil
        }
        if !made.contains(to) {
            if !listed.isEmpty, try await Self.isAway(mine.choice.folder, on: client) {
                throw APIError.server(status: 409, message: Self.away(mine.choice.folder) + " If they were deleted, the backup goes on once Nasby has looked through its folders.")
            }
            try await client.ensureFolder(to)
            made.insert(to)
        }
        guard stands(mine) else { throw CancellationError() }
        var req = client.uploadRequest(name: name, to: to, key: UploadKey.of("photo", id, to, name, String(size)))
        req.allowsCellularAccess = mine.mayCost
        req.allowsExpensiveNetworkAccess = mine.mayCost
        let task = session.uploadTask(with: req, fromFile: file)
        task.taskDescription = Ticket(asset: id, file: file.lastPathComponent, folder: to, name: name, size: size, list: list).text
        task.resume()
        isSent = true
        return size
    }

    func finished(_ what: String, _ outcome: BackupWire.Outcome) {
        guard let ticket = Ticket(what) else { return }
        if let piece = ticket.piece {
            setbacks.hasRoom()
            loadDone()
            finished(ticket, piece, outcome)
            return run()
        }
        try? FileManager.default.removeItem(at: outside.copies.appendingPathComponent((ticket.file as NSString).lastPathComponent))
        setbacks.hasRoom()
        loadDone()
        // One lined up by an earlier version doesn't say which list: it had only the one
        let on = ticket.list ?? list
        switch outcome {
        case .sent(let bytes) where bytes != ticket.size:
            turnedDown(ticket.asset, ticket.name, "It didn't arrive whole.")
        case .took:
            break
        case .sent:
            markDone(ticket.asset, on: on)
            guard on == list else { break }
            listings[ticket.folder] = listings[ticket.folder].map { Self.adding(ticket.name, ticket.size, to: $0) }
            arrived(ticket.asset)
            justArrived()
        case _ where on != list:
            break                       // somebody else's: it isn't sent for whoever is signed in now
        case .cancelled:
            pending = nil               // by `startOver`, or by iOS when the app was swiped away
        case .refused(.notSignedIn):
            // The session ended, or it's a new one since the password was changed. The next question
            // to the NAS tells which.
            (pending, listings) = (nil, [:])
        case .refused(.notAllowed):
            setbacks.stop(Self.refused(me))
            pending?.insert(ticket.asset, at: 0)
        case .refused(.server(status: 413, let words)):
            skip(ticket.asset, ticket.name, words)
            if var tooLarge { tooLarge.add(ticket.asset, words, in: defaults) }
        case .refused(let e):
            // The month's folder may have been moved or renamed on the NAS meanwhile: it's made again
            made.remove(ticket.folder)
            listings[ticket.folder] = nil
            turnedDown(ticket.asset, ticket.name, e.localizedDescription)
        case .lost(let words):
            turnedDown(ticket.asset, ticket.name, words)
        }
        run()
    }

    // ------------------------------------------------------------ in the background

    /// iOS hands this over when it starts the app for finished uploads; calling it says "all heard".
    func backgroundEvents(_ done: @escaping @Sendable () -> Void) {
        wire.onAllHeard.value = { [weak self] in
            Task { @MainActor in
                await self?.linedUp(within: 20)
                done()
            }
        }
        wake()
    }

#if os(iOS)
    /// The app is put away. iOS lets it run for a little while yet: long enough to line up a good few,
    /// which then go with the app closed.
    func putAway() {
        Self.scheduleNudge()
        guard isOn, isBusy, overtime == .invalid else { return }
        overtime = UIApplication.shared.beginBackgroundTask(withName: "photo backup") { [weak self] in self?.timeIsUp() }
        run()
        Task {
            await linedUp(within: 25)
            timeIsUp()
        }
    }

    private func timeIsUp() {
        guard overtime != .invalid else { return }
        UIApplication.shared.endBackgroundTask(overtime)
        overtime = .invalid
    }
#endif

    /// Waits until the next ones are lined up, but no longer than that.
    private func linedUp(within seconds: Double) async {
        let end = ContinuousClock.now + .seconds(seconds)
        while pumping, .now < end { try? await Task.sleep(for: .milliseconds(200)) }
    }

#if os(iOS)
    /// A nightly nudge from iOS (charging, on Wi-Fi) to look for new photos. Heard on the main queue:
    /// this belongs to the main actor, and Swift ends an app that calls it from anywhere else.
    static func registerNudge() {
        BGTaskScheduler.shared.register(forTaskWithIdentifier: taskID, using: .main) { task in shared.nudged(by: task) }
    }

    private func nudged(by task: BGTask) {
        Self.scheduleNudge()
        wake()
        look()
        nonisolated(unsafe) let task = task
        // For as long as iOS allows: as the ones before them arrive, the next are lined up
        let work = Task {
            while isBusy, !Task.isCancelled { try? await Task.sleep(for: .seconds(1)) }
            task.setTaskCompleted(success: !Task.isCancelled)
        }
        task.expirationHandler = { @Sendable in work.cancel() }
    }

    static func scheduleNudge() {
        guard shared.isOn else { return }
        let r = BGProcessingTaskRequest(identifier: taskID)
        r.requiresNetworkConnectivity = true
        r.earliestBeginDate = Date(timeIntervalSinceNow: 4 * 3600)
        try? BGTaskScheduler.shared.submit(r)
    }
#endif

    /// What it copies and what it doesn't, under its switch: somebody may delete photos here on the strength of it.
    /// `isWhole`: as the property of that name.
    nonisolated static func about(videos: Bool, isWhole: Bool = false) -> String {
        if isWhole {
            return "Copies your photos\(videos ? " and videos" : "") whole: as they were taken, with their edits, RAW files and the motion of Live Photos. "
                + "Not copied: hidden photos and extra burst shots. Nothing is removed here, and a copy stays on the NAS if you delete its photo."
        }
        return "Copies your photos\(videos ? " and videos" : "") as they were taken. "
            + "Not copied: edits, hidden photos, extra burst shots and the motion of Live Photos. Nothing is removed here, "
            + "and a copy stays on the NAS if you delete its photo."
    }

    var words: String { Self.words(status, isLimited: isLimited, sent: sent, isWhole: isWhole, ofAlbums: choice.albums != nil) }

    nonisolated static func words(_ status: Status, isLimited: Bool = false, sent: Int = 0, isWhole: Bool = false, ofAlbums: Bool = false) -> String {
        let its = isLimited ? "the photos you've picked for Nasby" : ofAlbums ? "the albums you've picked" : "your photos"
        return switch status {
        case .off: "Off"
        case .needsAccess: "Nasby isn't allowed to see your photos."
        case .needsFolder: "Choose a folder on the NAS first."
        case .gone: "The folder isn't on your NAS any more, or it's empty. No photos are sent until you choose a folder or send everything again."
        case .signedOut: "Waiting for you to sign in again."
        case .checking: "Looking for new photos…"
        case .sending(let left): left == 1 ? "Sending 1 photo…" : "Sending \(left.formatted()) photos…"
        case .comparing(let left): left == 1 ? "Comparing 1 photo with your NAS…" : "Comparing \(left.formatted()) photos with your NAS…"
        case .waitingForWiFi(let left): left == 1 ? "1 photo is waiting for Wi-Fi." : "\(left.formatted()) photos are waiting for Wi-Fi."
        case .upToDate:
            (isWhole ? "Up to date with \(its). What isn't copied is named below."
                : "Up to date with \(its)\(isLimited || ofAlbums ? "," : "") as they were taken. What isn't copied is named below.")
                + (sent > 0 ? " Sent \(sent.formatted()) just now." : "")
        case .missed(let n, let why): "\(unsent(n)) \(sentence(why))"
        case .albumGone(let others):
            (isLimited ? "Nasby can't see an album you chose, because it's only allowed to see some photos." : "An album you chose isn't on this \(ThisDevice.name) any more.")
                + (others > 0 ? " The others are up to date." : " Nothing is being backed up.") + " Choose again what to back up."
        case .away(let why): "Waiting: \(sentence(why))"
        case .stopped(let why): "Stopped: \(sentence(why))"
        }
    }

    nonisolated static func settled(_ now: Status, after before: Status) -> Status { now == .checking ? before : now }

    /// What Home says while the backup needs somebody. Nil while it's at it, and when it goes on by itself.
    nonisolated static func notice(_ status: Status) -> String? {
        switch status {
        case .needsAccess: "Photo backup isn't allowed to see your photos."
        case .needsFolder: "Photo backup needs a folder on your NAS."
        case .gone: "Photo backup has stopped. Its folder isn't on your NAS any more, or it's empty."
        case .missed(let n, _): "Photo backup: \(unsent(n))"
        case .stopped(let why): "Photo backup has stopped. \(sentence(why))"
        case .albumGone: "Photo backup: an album you chose isn't on this \(ThisDevice.name) any more."
        case .off, .signedOut, .checking, .sending, .comparing, .waitingForWiFi, .upToDate, .away: nil
        }
    }

    /// Most often it's a video: too large for the NAS, or for this iPhone.
    private nonisolated static func unsent(_ n: Int) -> String {
        (n == 1 ? "1 photo or video" : "\(n.formatted()) photos or videos") + " couldn't be sent."
    }

    /// The NAS's own words often come without a full stop.
    private nonisolated static func sentence(_ words: String) -> String { words + (words.last.map { ".!?".contains($0) } == true ? "" : ".") }
}

// ---------------------------------------------------------------- what's kept, and how things are named

extension PhotoBackup {
    /// What an account has chosen for its backup.
    struct Choice: Codable, Equatable {
        var isOn = false
        var folder = ""
        var videos = true
        var mobileData = false
        /// Nil: all photos. Else the numbers that iOS has for albums.
        var albums: [String]?
        var pattern = PhotoBackup.usualPattern
        var leftOut: [Failure] = []
    }

    /// Every account's choice, as it's kept on this iPhone, and which of them is signed in.
    struct Choices {
        var defaults = UserDefaults.standard
        private static let key = "backup.choices", whoKey = "backup.who", signInKey = "backup.signIn"
        /// Where earlier versions kept the one choice there was for the whole app.
        private static let old = ["backup.on", "backup.folder", "backup.videos", "backup.cellular"]

        init(defaults: UserDefaults = .standard) { self.defaults = defaults }

        var who: String? { defaults.string(forKey: Self.whoKey) }

        private var all: [String: Choice] {
            get { defaults.data(forKey: Self.key).flatMap { try? JSONDecoder().decode([String: Choice].self, from: $0) } ?? [:] }
            nonmutating set { defaults.set(try? JSONEncoder().encode(newValue), forKey: Self.key) }
        }

        subscript(account: String) -> Choice {
            get { all[account] ?? Choice() }
            nonmutating set { all[account] = newValue }
        }

        /// Whether an account on this NAS has it on.
        func isOn(on nas: String) -> Bool { all.contains { $0.value.isOn && PhotoBackup.nas(of: $0.key) == nas } }

        /// What each account has chosen on this NAS.
        func all(on nas: String) -> [String: Choice] { all.filter { PhotoBackup.nas(of: $0.key) == nas } }

        func forget(_ account: String) { all[account] = nil }

        /// What `account` was called before, when it's the same sign-in under another name: whoever runs Nasby has renamed it. That's
        /// known until the sign-in has been said to `belong` to the new one, also when the app was closed meanwhile.
        func former(_ account: String, by token: String?) -> String? {
            guard let was = who, was != account, let token, Offline.mark(token) == defaults.string(forKey: Self.signInKey) else { return nil }
            return was
        }

        /// Somebody has signed in, or out (nil). Answers what they've chosen.
        func belong(to account: String?, by token: String?, as me: Me? = nil) -> Choice {
            let was = account.flatMap { former($0, by: token) }
            defaults.set(account, forKey: Self.whoKey)
            defaults.set(account == nil ? nil : token.map(Offline.mark), forKey: Self.signInKey)
            guard let account else { return Choice() }
            if let was {
                var every = all, its = every.removeValue(forKey: was)
                if let folder = its?.folder { its?.folder = PhotoBackup.place(of: folder, for: was, now: me) }
                every[account] = its
                all = every
            } else if defaults.object(forKey: Self.old[0]) != nil {
                // It was the app's, and nobody's in particular: it goes to the first to be signed in
                if all[account] == nil {
                    self[account] = Choice(isOn: defaults.bool(forKey: Self.old[0]), folder: defaults.string(forKey: Self.old[1]) ?? "",
                                           videos: defaults.object(forKey: Self.old[2]) as? Bool ?? true, mobileData: defaults.bool(forKey: Self.old[3]))
                }
                Self.old.forEach(defaults.removeObject)
            }
            return self[account]
        }
    }

    /// What couldn't be sent, and what comes of that for the others.
    struct Setbacks {
        /// They're let be until the next look through the library.
        private(set) var skipped: [String] = []
        /// What was said to the last one.
        private(set) var why = ""
        private var tries: [String: Int] = [:]
        /// How often in a row a piece of it was turned away.
        private var asked: [String: Int] = [:]
        /// In a row: how many the NAS didn't take, and how many there was no room for on this iPhone.
        private var refused = 0, unfit = 0
        /// Couldn't be sent at an earlier look, the latest of them last. Written down: iOS closes the app between two
        /// nights, and it would begin with the same ones each time, and stop at them.
        private var late: [String] { didSet { defaults.set(late, forKey: Self.key) } }
        private let defaults: UserDefaults
        private static let key = "backup.late"

        init(in defaults: UserDefaults = .standard) {
            self.defaults = defaults
            late = defaults.stringArray(forKey: Self.key) ?? []
        }

        /// One can be about that one photo. This many in a row are about the NAS, or the iPhone.
        var areEnough: Bool { refused >= 3 || unfit >= 3 }

        /// The library is looked through anew. Answers what's to be sent, the next one first. What couldn't be sent
        /// before goes after the others, and what failed only now after that: the same few would hold up the rest
        /// every time. What's known to be too large stays among those that couldn't be sent.
        mutating func lookAgain(_ missing: [String], tooLarge: TooLarge? = nil) -> [String] {
            let large = tooLarge?.ids ?? [], failed = Set(skipped).union(tries.keys)
            let wanted = missing.filter { !large.contains($0) }, all = Set(wanted)
            late = late.filter { all.contains($0) && !failed.contains($0) } + wanted.filter(failed.contains)
            (skipped, tries, refused, unfit) = (missing.filter(large.contains), [:], 0, 0)
            if let tooLarge, !skipped.isEmpty { why = tooLarge.why }
            let last = Set(late)
            return wanted.filter { !last.contains($0) } + late
        }

        /// The NAS didn't take it. Answers whether to try it once more, after the others.
        mutating func turnedDown(_ id: String, _ words: String) -> Bool {
            why = words
            refused += 1
            goesLast(id)
            tries[id, default: 0] += 1
            if tries[id] == 1 { return true }
            skipped.append(id)
            return false
        }

        mutating func skip(_ id: String, _ words: String) {
            skipped.append(id)
            why = words
        }

        /// Another may fit: a long video can be bigger than all the room there is. `flying` are on their way, and each has
        /// a copy here until it has arrived. Answers whether it's to wait for that.
        mutating func noRoom(for id: String, beside flying: Int) -> Bool {
            guard flying == 0 else { return true }
            skip(id, "This \(ThisDevice.name) has no room left for the copy that's sent.")
            unfit += 1
            goesLast(id)
            return false
        }

        /// Three of these in a row stop the backup, so it's known at once, whatever becomes of the app until the next look.
        private mutating func goesLast(_ id: String) { late = late.filter { $0 != id } + [id] }

        /// One could be copied, or a copy is gone again.
        mutating func hasRoom() { unfit = 0 }

        /// It isn't to be sent any more.
        mutating func forget(_ id: String) {
            skipped.removeAll { $0 == id }
            (tries[id], asked[id]) = (nil, nil)
        }

        mutating func arrived(_ id: String) { (tries[id], asked[id], refused) = (nil, nil, 0) }

        /// The NAS wanted something else than was sent. That's put right by asking, but not without end.
        mutating func mayAskAgain(_ id: String) -> Bool {
            asked[id, default: 0] += 1
            return asked[id, default: 0] <= 5
        }

        /// Whatever comes next would hear the same.
        mutating func stop(_ words: String) { (why, refused) = (words, 3) }
    }

    /// What was turned down as too large, written down on this iPhone. That's only said once it was fetched, copied
    /// and sent, gigabytes of it, and it would be the same at every look. In another folder, or on another way to
    /// the NAS, it may go through: it's for one list at one address, and forgotten when there's another.
    struct TooLarge: Codable, Equatable {
        private var list, address: String
        private(set) var ids: Set<String> = []
        /// What was said to the last one.
        private(set) var why = ""
        private static let key = "backup.tooLarge"

        init(list: String, address: String, in defaults: UserDefaults) {
            if let kept = defaults.data(forKey: Self.key).flatMap({ try? JSONDecoder().decode(Self.self, from: $0) }), kept.list == list, kept.address == address {
                self = kept
            } else {
                Self.forget(in: defaults)
                (self.list, self.address) = (list, address)
            }
        }

        mutating func add(_ id: String, _ words: String, in defaults: UserDefaults) {
            ids.insert(id)
            why = words
            defaults.set(try? JSONEncoder().encode(self), forKey: Self.key)
        }

        mutating func remove(_ id: String, in defaults: UserDefaults) {
            guard ids.remove(id) != nil else { return }
            defaults.set(try? JSONEncoder().encode(self), forKey: Self.key)
        }

        static func forget(in defaults: UserDefaults) { defaults.removeObject(forKey: key) }
    }

    /// Whether something couldn't be written for lack of room on this iPhone. The photo library puts an error of its
    /// own around what went wrong.
    nonisolated static func isNoRoom(_ error: Error) -> Bool {
        (error as? CocoaError)?.code == .fileWriteOutOfSpace || (error as? PHPhotosError)?.code == .notEnoughSpace || (error as? POSIXError)?.code == .ENOSPC
            || ((error as NSError).userInfo[NSUnderlyingErrorKey] as? Error).map(isNoRoom) == true
    }

    /// What an upload carries with it, so it can be finished off by an app that was started again.
    struct Ticket: Codable, Equatable {
        /// The photo, and the copy of it that's being sent.
        var asset, file: String
        var folder, name: String
        var size: Int64
        /// The list it goes on once it's there. Earlier versions didn't say.
        var list: String?
        /// It's a piece of a photo, and `file` one of its copies.
        var piece: Piece?

        struct Piece: Codable, Equatable {
            /// The folder of its copies, and which time they were lined up.
            var place, turn: String
            /// How the photo was when it was read: that's what is there once this has arrived.
            var state: BackupLibrary.State
            /// How big the photo is with all that belongs to it.
            var whole: Int64
        }
        var place: String? { piece.map { ($0.place as NSString).lastPathComponent } }

        var text: String { (try? JSONEncoder().encode(self)).map { String(decoding: $0, as: UTF8.self) } ?? "" }
    }

    /// The NAS an account is on: the first part of its name (`Session.account`).
    nonisolated static func nas(of account: String) -> String { String(account.prefix { $0 != " " }) }

    /// Where the backup of an account goes on that was called something else (`was`, as in `who`). The NAS calls a private folder after
    /// its account, and has renamed the two together: what was sent there is in the new one, so the list goes along.
    nonisolated static func place(of folder: String, for was: String, now me: Me?) -> String {
        guard let me, let home = me.home, let homes = me.homes, let name = was.range(of: " account ")?.upperBound,
              let end = folder.range(of: "\(homes)/" + was[name...].trimmingCharacters(in: [" ", "."]), options: [.anchored, .caseInsensitive])?.upperBound
        else { return folder }
        let rest = folder[end...], new = home + rest
        guard rest.isEmpty || rest.hasPrefix("/"), new.onDisk != folder.onDisk, let shelf else { return folder }
        let lists = [folder, new].map { shelf.appendingPathComponent(listName(nas: nas(of: was), folder: $0)) }
        try? FileManager.default.removeItem(at: lists[1])           // from another account that once was called this
        try? FileManager.default.moveItem(at: lists[0], to: lists[1])
        return new
    }

    /// The list of what's been sent to a folder on a NAS, one photo a line.
    nonisolated static func listName(nas: String, folder: String) -> String {
        "backup-" + SHA256.hash(data: Data("\(nas)|\(folder)".utf8)).prefix(12).map { String(format: "%02x", $0) }.joined() + ".txt"
    }

    nonisolated static func oldListName(host: String, folder: String) -> String {
        "backup-" + "\(host)|\(folder)".unicodeScalars.map { CharacterSet.alphanumerics.contains($0) ? String($0) : "_" }.joined() + ".txt"
    }

    /// Where a photo goes: `<folder>/2026/2026-12`, by the calendar the NAS's folders are named in,
    /// whatever calendar the iPhone shows.
    nonisolated static func month(of date: Date, in folder: String) -> String {
        let day = Dates.dayText(date)
        return "\(folder)/\(day.prefix(4))/\(day.prefix(7))"
    }

    nonisolated static let usualPattern = "{year}/{year}-{month}"

    /// Where a photo goes on a NAS that goes by a pattern (`_folders` in photo_backup.py), to show what one comes to.
    nonisolated static func place(of date: Date, in folder: String, by pattern: String) -> String {
        let day = Dates.dayText(date), its = ["{year}": day.prefix(4), "{month}": day.dropFirst(5).prefix(2), "{day}": day.suffix(2), "{device}": ThisDevice.name[...]]
        let parts = pattern.split(separator: "/").map { its.reduce(String($0)) { $0.replacingOccurrences(of: $1.key, with: $1.value) }.trimmingCharacters(in: .whitespaces) }
        return ([folder] + parts).joined(separator: "/")
    }

    /// Why the NAS won't have a pattern. Nil when it will, but for the few names that it keeps for itself.
    nonisolated static func trouble(withPattern pattern: String) -> String? {
        if pattern.count > 200 { return "That's too long. Use 200 characters at most." }
        let parts = pattern.trimmingCharacters(in: ["/", " "]).split(separator: "/", omittingEmptySubsequences: false)
        if parts.count > 6 { return "Photos can go 6 folders deep at most." }
        guard parts != [""] else { return nil }
        for part in parts {
            let plain = ["{year}", "{month}", "{day}", "{device}"].reduce(String(part)) { $0.replacingOccurrences(of: $1, with: "x") }.trimmingCharacters(in: .whitespaces)
            if plain.contains(where: { "{}".contains($0) }) { return "Use {year}, {month}, {day}, {device} and plain words." }
            if plain.isEmpty { return "A folder needs a name between two slashes." }
            if plain.hasPrefix(".") || plain.hasSuffix(".") || plain.contains(where: { "\\:*?\"<>|\n\r".contains($0) }) { return "A folder can't be called \u{201C}\(part)\u{201D}." }
        }
        return nil
    }

    /// When a photo was taken, by this iPhone's clock and with how far that is from the world's: "2026-12-24T18:03:11+01:00".
    /// Nil for a date that can't be right. The NAS makes nothing of one, and would turn down the question for it.
    nonisolated static func moment(_ date: Date, in zone: TimeZone = .current) -> String? {
        guard date > Date(timeIntervalSince1970: -4_000_000_000), date < Date(timeIntervalSince1970: 250_000_000_000) else { return nil }        // 1843 to 9892
        return date.formatted(Date.ISO8601FormatStyle(timeZoneSeparator: .colon, timeZone: zone))
    }

    /// The photo's own name, less what the NAS doesn't take in one. A picture saved from another app
    /// can be called anything.
    nonisolated static func nameOnNAS(_ name: String) -> String {
        let plain = String(name.map { "\\/:*?\"<>|\n\r".contains($0) ? "-" : $0 }).trimmingCharacters(in: .whitespaces)
        let ending = (plain as NSString).pathExtension, stem = (plain as NSString).deletingPathExtension
        let room = 180 - ending.count
        if stem.isEmpty || plain.hasPrefix(".") { return "Photo" + (ending.isEmpty ? "" : ".\(ending)") }
        return stem.count <= room ? plain : String(stem.prefix(max(1, room))) + (ending.isEmpty ? "" : ".\(ending)")
    }

    /// A file that the NAS lists in a month's folder. One that has only just been sent has no number here yet.
    struct Listed: Equatable, Sendable {
        var size: Int64
        var id: Int?
    }

    /// The files in a folder on the NAS that can be this one: under its own name, or as the "IMG_0001 (2).HEIC"
    /// the NAS made of it because another photo had the name already.
    nonisolated static func alike(_ listing: [String: Listed], _ name: String, _ size: Int64) -> [Listed] {
        let ending = (name as NSString).pathExtension, front = (name as NSString).deletingPathExtension + " (", back = ending.isEmpty ? ")" : ").\(ending)"
        return listing.filter { other, file in
            file.size == size && (other == name || other.count > front.count + back.count && other.hasPrefix(front) && other.hasSuffix(back)
                && other.dropFirst(front.count).dropLast(back.count).allSatisfy { $0.isASCII && $0.isNumber })
        }.map(\.value)
    }

    /// Whether one of these is on the NAS's drives. What was deleted there, but not in Nasby, stays listed until it next goes
    /// through its folders. Counted as sent, it would never be sent again.
    nonisolated static func isThere(_ listed: [Listed], on client: NasbyClient) async throws -> Bool {
        for file in listed {
            guard let id = file.id else { return true }
            do {
                if !Tidy.hasChanged(.init(id: id, path: "", size: file.size), by: try await client.fileItself(id)) { return true }
            } catch APIError.notFound {
            } catch APIError.notAllowed, APIError.server { return true }        // no word on whether it's there, so the list holds
        }
        return false
    }

    /// Whether nothing is there of all that Nasby lists in this folder. It goes on listing what's on a drive that isn't connected,
    /// and the NAS takes nothing into the empty folder that the drive has left.
    nonisolated static func isAway(_ folder: String, on client: NasbyClient) async throws -> Bool {
        do {
            let years = try await client.browse(folder).folders.map { "\(folder)/\($0.name)" }
            for year in years.sorted(by: >) {
                if try await client.way(into: year) != .missing { return false }
            }
            return !years.isEmpty
        } catch APIError.notFound {
            return false        // for this account there's none (any more)
        }
    }
    nonisolated static func away(_ folder: String) -> String {
        "Nasby lists photos in \(folder), but none of them are there right now. They may be on a drive that isn't connected."
    }

    /// The listing of a folder with a photo that was just sent there. Where another one has the name the NAS gives it a number.
    nonisolated static func adding(_ name: String, _ size: Int64, to listing: [String: Listed]) -> [String: Listed] {
        let ending = (name as NSString).pathExtension, front = (name as NSString).deletingPathExtension
        var free = name, n = 2
        while listing[free] != nil { (free, n) = ("\(front) (\(n))" + (ending.isEmpty ? "" : ".\(ending)"), n + 1) }
        return listing.merging([free: Listed(size: size)]) { $1 }
    }

    /// Whether a folder that photos were sent to isn't on the NAS any more, or has nothing in it at all: there would be
    /// a folder for each year. One that's locked only looks empty. Where the NAS says "not found" for another reason than
    /// that (`trouble`), this throws it.
    nonisolated static func isGone(_ folder: String, for me: Me? = nil, on client: NasbyClient) async throws -> Bool {
        do {
            let there = try await client.browse(folder)
            return there.missing == true || (there.folders.isEmpty && there.files.isEmpty && there.locked != true)
        } catch APIError.notFound where me == nil {
            return true         // for this account there's none (any more)
        }
    }

    /// What stands in the way of sending more to a folder that photos were sent to. Once the app knows who's signed in, "not found"
    /// is what the NAS says of one that this account may not open (any more). "Send everything again" would lead nowhere there.
    nonisolated static func trouble(with folder: String, for me: Me?, on client: NasbyClient) async -> Status? {
        do {
            return try await isGone(folder, for: me, on: client) ? .gone : nil
        } catch APIError.notFound {
            return .stopped(mayNotAdd)
        } catch {
            return nil          // it has said nothing about the folder
        }
    }

    /// The latest of these months' folders that's there and has no file listed: Nasby doesn't index it, or hasn't looked
    /// through it yet, or it's locked. That one takes nothing now, but once it's unlocked it's a while until all of it is
    /// listed. A year that isn't there is asked about once, and not each of its months.
    nonisolated static func unlisted(_ months: Set<String>, on client: NasbyClient) async throws -> String? {
        var unseen: [(year: String, months: [String], isYearSeen: Bool)] = [], listsSome = false
        for (year, months) in Dictionary(grouping: months, by: Upkeep.folder).sorted(by: { $0.key > $1.key }) {
            var seen: Set<String> = []
            do {
                let there = try await client.browse(year), empty = Set(there.folders.filter { $0.files == 0 }.map(\.name))
                if let month = months.filter({ there.locked == true || empty.contains(Upkeep.name($0)) }).max() { return month }
                seen = Set(there.folders.map(\.name))
            } catch APIError.notFound {}            // for this account there's none (any more)
            let rest = months.filter { !seen.contains(Upkeep.name($0)) }
            if rest.count < months.count { listsSome = true }
            if !rest.isEmpty { unseen.append((year, rest, !seen.isEmpty)) }
        }
        // It lists what it has come to so far, so one of these can have a part of its photos
        if listsSome, try await client.isScanning() { throw CantCompare.looking }
        // Only the owner is told that a folder is locked. For anybody else it isn't there, nor is what's in it
        for (year, months, isYearSeen) in unseen {
            if !isYearSeen {
                let way = try await client.way(into: year)
                if way == .locked { return months.max() }
                if way == .missing { continue }
            }
            for month in months.sorted(by: >) {
                if try await client.way(into: month) == .locked { return month }
            }
        }
        return nil
    }

    /// Why what was sent can't be compared with what's on the NAS.
    enum CantCompare: LocalizedError {
        case unlisted(String)
        case noAccess
        case looking
        case away(String)

        var errorDescription: String? {
            switch self {
            case .unlisted(let folder): "Nasby doesn't list any files in \(folder). It may not have looked through that folder yet, or the folder is locked, or set not to be indexed. Photos that are there could be sent twice, so nothing was changed. If the folder is empty, try again once it has been deleted."
            case .noAccess: PhotoBackup.words(.needsAccess)
            case .looking: "Nasby is looking through its folders right now, and may not list everything that's there yet. Photos that are there could be sent twice, so nothing was changed. Try again in a few minutes."
            case .away(let folder): PhotoBackup.away(folder) + " They could be sent twice, so nothing was changed. If they were deleted, try again once Nasby has looked through its folders."
            }
        }
    }

    /// `what` comparing does, on the rows that lead to it. The NAS lists nothing that this account hides.
    nonisolated static func aboutComparing(_ what: String, hiding: Bool) -> String {
        what + (hiding ? " This account hides what's marked sensitive, so those photos may be sent once more." : "")
    }

    /// The folder that photos were sent to isn't there any more, or is empty.
    struct Gone: Error {}

    /// What the NAS has in a month's folder, by name and size. One that has nothing is new as a rule, and is made. But
    /// the whole folder can have been moved or deleted while photos are being sent (`Gone`): made again, it would have
    /// only the rest of them, and look as if all were there.
    nonisolated static func listing(of month: String, in folder: String, hasSent: Bool, on client: NasbyClient) async throws -> [String: Listed] {
        let there = try await client.browse(month)
        if hasSent, there.files.isEmpty, try await isGone(folder, on: client) { throw Gone() }
        var files = there.files
        // In another order it lists others of them
        if there.mayBeCut { for sort in [BrowseSort.newest, .oldest, .largest] { files += try await client.browse(month, sort: sort).files } }
        return Dictionary(files.map { ($0.name, Listed(size: $0.size ?? -1, id: $0.id)) }, uniquingKeysWith: { a, _ in a })
    }

    /// The copies being sent.
    nonisolated static var copies: URL { FileManager.default.temporaryDirectory.appendingPathComponent("backup", isDirectory: true) }

    /// Deletes the copies no upload carries: iOS stopped the app between making one and sending it. Answers the folders among
    /// them, which are photos in pieces.
    nonisolated static func sweep(_ copies: URL, except tickets: [Ticket]) -> [String] {
        let wanted = Set(tickets.map { ($0.file as NSString).lastPathComponent })
        return ((try? FileManager.default.contentsOfDirectory(at: copies, includingPropertiesForKeys: [.isDirectoryKey])) ?? []).compactMap { file in
            if (try? file.resourceValues(forKeys: [.isDirectoryKey]))?.isDirectory == true { return file.lastPathComponent }
            if !wanted.contains(file.lastPathComponent) { try? FileManager.default.removeItem(at: file) }
            return nil
        }
    }
}

extension PhotoBackup.Choice {
    /// An earlier version wrote down less. Without this none of what anybody chose could be read.
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.init()
        isOn = try c.decodeIfPresent(Bool.self, forKey: .isOn) ?? isOn
        folder = try c.decodeIfPresent(String.self, forKey: .folder) ?? folder
        videos = try c.decodeIfPresent(Bool.self, forKey: .videos) ?? videos
        mobileData = try c.decodeIfPresent(Bool.self, forKey: .mobileData) ?? mobileData
        albums = try c.decodeIfPresent([String].self, forKey: .albums)
        pattern = try c.decodeIfPresent(String.self, forKey: .pattern) ?? pattern
        leftOut = try c.decodeIfPresent([PhotoBackup.Failure].self, forKey: .leftOut) ?? leftOut
    }
}

extension PhotoBackup.Ticket {
    init?(_ text: String) {
        if let ticket = try? JSONDecoder().decode(Self.self, from: Data(text.utf8)) {
            self = ticket
            return
        }
        // One lined up by an earlier version
        let p = text.components(separatedBy: "\n")
        guard p.count == 5, let size = Int64(p[4]) else { return nil }
        self.init(asset: p[0], file: p[1], folder: p[2], name: p[3], size: size)
    }
}

/// Hears from the background session. Not on the main actor: iOS calls it on a queue of its own.
final class BackupWire: NSObject, URLSessionDataDelegate, Sendable {
    enum Outcome: Sendable, Equatable {
        /// The NAS has it, this many bytes of it.
        case sent(Int64)
        /// The NAS has this piece of a photo, and how many it's still missing. `done`: the photo is in its place, at `path`.
        case took(left: Int, done: Bool, path: String?)
        case cancelled
        /// The NAS said no, and why.
        case refused(APIError)
        /// It never got an answer.
        case lost(String)
    }

    /// What the NAS answers when it has put an upload where it goes.
    private struct Landed: Decodable { var bytes: Int64 }

    let onFinished = Locked<(@Sendable (String, Outcome) -> Void)?>(nil)
    /// How much of an upload has gone.
    let onGoing = Locked<(@Sendable (String, Int64) -> Void)?>(nil)
    /// When that was last said of each: iOS tells it many times a second.
    private let told = Locked<[Int: ContinuousClock.Instant]>([:])
    let onAllHeard = Locked<(@Sendable () -> Void)?>(nil)
    /// What the NAS says to each upload, by the upload's number. Only this session's own queue is here.
    private let said = Locked<[Int: Data]>([:])

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
        guard said.value[dataTask.taskIdentifier, default: Data()].count < 65_536 else { return }
        said.value[dataTask.taskIdentifier, default: Data()].append(data)
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        let body = said.value.removeValue(forKey: task.taskIdentifier) ?? Data()
        told.value[task.taskIdentifier] = nil
        guard let what = task.taskDescription else { return }
        onFinished.value?(what, Self.outcome(task.response as? HTTPURLResponse, body, error, isPiece: PhotoBackup.Ticket(what)?.piece != nil))
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didSendBodyData bytesSent: Int64, totalBytesSent: Int64, totalBytesExpectedToSend: Int64) {
        let now = ContinuousClock.now
        if let last = told.value[task.taskIdentifier], now - last < .milliseconds(300) { return }
        told.value[task.taskIdentifier] = now
        if let what = task.taskDescription { onGoing.value?(what, totalBytesSent) }
    }

    /// What the NAS answers to a piece of a photo.
    private struct Piece: Decodable {
        var left: Int
        var done: Bool
        var path: String?
    }

    static func outcome(_ answer: HTTPURLResponse?, _ body: Data, _ error: Error?, isPiece: Bool = false) -> Outcome {
        if let error { return (error as? URLError)?.code == .cancelled ? .cancelled : .lost(error.localizedDescription) }
        guard let answer else { return .lost("Your Nasby didn't answer.") }
        do {
            try NasbyClient.check(answer, body)
            if isPiece {
                let piece: Piece = try NasbyClient.decode(body)
                return .took(left: piece.left, done: piece.done, path: piece.path)
            }
            // It goes when iOS lets it, on whatever network the iPhone is on by then, and the sign-in
            // page of a hotel's Wi-Fi says "200" too
            return .sent(try (NasbyClient.decode(body) as Landed).bytes)
        } catch {
            return .refused(error as? APIError ?? .notNasby)
        }
    }

    func urlSessionDidFinishEvents(forBackgroundURLSession session: URLSession) {
        let done = onAllHeard.value
        onAllHeard.value = nil
        done?()
    }
}

#if os(iOS)
final class AppDelegate: NSObject, UIApplicationDelegate {
    func application(_ application: UIApplication, didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool {
        PhotoBackup.registerNudge()
        PhotoBackup.shared.wake()
        ExactWords.shared.begin()
        // Before the launch is over, or a tap that started the app is lost
        UNUserNotificationCenter.current().delegate = self
        return true
    }

    func application(_ application: UIApplication, handleEventsForBackgroundURLSession identifier: String, completionHandler: @escaping @Sendable () -> Void) {
        PhotoBackup.shared.backgroundEvents(completionHandler)
    }
}
#endif
