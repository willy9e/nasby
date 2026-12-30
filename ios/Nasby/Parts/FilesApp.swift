import FileProvider

/// The NAS as a place in the Files app. The work is done by the Files extension; this only says
/// that the place exists, whose it is, and when to look again. The tests have one that's only on paper.
@MainActor
class FilesApp {
    static let shared = FilesApp()
    private static let whoKey = "files.who"
    private let defaults: UserDefaults
    private let store: SharedStore
    /// One thing after another: a place that goes and the next one that comes must not cross.
    private(set) var last: Task<Void, Never>?
    /// Somebody has signed out, and iOS is about to take the place away.
    private var isGoing = false

    init(defaults: UserDefaults = .standard, store: SharedStore = SharedStore()) { (self.defaults, self.store) = (defaults, store) }

    private func then(_ step: @escaping @MainActor () async -> Void) {
        let before = last
        last = Task {
            await before?.value
            await step()
        }
    }

    /// Puts it there under the NAS's name, for whoever is signed in now (`who`) and with their sign-in.
    func show(name: String, for who: String, with account: SharedStore.Account) {
        then { [self] in
            if isAnothers(than: who, by: account.token) {
                guard await clear() else { return }
            }
            defaults.set(who, forKey: Self.whoKey)
            store.account = account
            await put(name)
        }
    }

    /// Whether the place is somebody else's: what they left there to be sent isn't to go with this sign-in. If
    /// that's the same as before it's nobody else, but an account the owner has given another name.
    private func isAnothers(than who: String, by token: String) -> Bool {
        guard let was = defaults.string(forKey: Self.whoKey), store.account?.token != token else { return false }
        return was.caseInsensitiveCompare(who) != .orderedSame          // as the NAS goes by names
    }

    /// Whether something may wait there that goes when `who` signs in.
    func mayLose(to who: String, by token: String) async -> Bool {
        guard isAnothers(than: who, by: token) else { return false }
        return await mayWait()
    }

    /// The session is over. The place stays, and says that nobody is signed in: files can be waiting in
    /// it to be sent, and iOS keeps those nowhere else.
    func lock() {
        store.account = nil
        then { [store] in store.account = nil }     // after a `show` that's still on its way, too
    }

    /// Takes the place away, with what waits in it.
    func hide() {
        isGoing = true
        then { [self] in
            _ = await clear()
            isGoing = false
        }
    }

    private func clear() async -> Bool {
        guard await takeAway() else { return false }
        defaults.removeObject(forKey: Self.whoKey)
        return true
    }

    // ------------------------------------------------------------ what's asked of iOS

#if os(iOS)
    func put(_ name: String) async {
        let place = NSFileProviderDomain(identifier: NSFileProviderDomainIdentifier("nasby"), displayName: name)
        try? await NSFileProviderManager.add(place)
        Self.look(at: place)
    }

    func takeAway() async -> Bool {
        guard (try? await NSFileProviderManager.removeAllDomains()) != nil else { return false }
        FilesMemory.forget()
        return true
    }
#else
    // There's no place in Finder yet, so there is nothing to put there and nothing can wait in one
    func put(_ name: String) async {}

    func takeAway() async -> Bool {
        FilesMemory.forget()
        return true
    }
#endif

    /// What to say before somebody signs out, which takes the place away: that something added there may
    /// not have been sent yet. Nil when all of it has.
    func unsent() async -> String? { await mayWait() ? Self.goesWithSigningOut : nil }
    nonisolated static let goesWithSigningOut = "Something you added in the Files app may still be waiting to be sent. Signing out deletes it."

    /// For the sign-in page: whether something may wait that whoever was signed in before has left there. Where nobody
    /// was, nothing does, also when iOS doesn't say so in time.
    func mayWaitForSomebody() async -> Bool { defaults.string(forKey: Self.whoKey) != nil ? await mayWait() : false }

    func mayWait() async -> Bool {
        guard !isGoing else { return false }        // what goes with a sign-out was said yes to
        return await Self.mayWait { [self, last] in
            await last?.value
            return await waits()
        }
    }

    /// iOS answers once all of it has gone, however long that takes, and may not answer at all: when it hasn't
    /// after `seconds`, something may wait.
    nonisolated static func mayWait(atMost seconds: Double = 4, _ ask: @escaping @Sendable () async -> Bool) async -> Bool {
        let (answers, answer) = AsyncStream.makeStream(of: Bool.self)
        // Each on its own: a question to iOS can't be called off, and nobody is to wait for it to end
        Task { answer.yield(await ask()) }
        Task {
            try? await Task.sleep(for: .seconds(seconds))
            answer.yield(true)
        }
        for await waits in answers { return waits }
        return true
    }

#if os(iOS)
    func waits() async -> Bool {
        // A folder that waits for its name isn't among what iOS has still to send, nor is what's in it. So that goes on first
        FoldersUnnamed().nobodyTypes()
        guard let place = try? await NSFileProviderManager.domains().first, let manager = NSFileProviderManager(for: place) else { return false }
        try? await manager.signalErrorResolved(NSFileProviderError(.excludedFromSync))
        do {
            try await manager.waitForChanges(below: .rootContainer)
            return false
        } catch {
            return [.cannotSynchronize, .serverUnreachable, .notAuthenticated].contains((error as? NSFileProviderError)?.code)
        }
    }

    /// Asks Files to check the folders it has shown for changes, and to go on with what had to wait. For when the app is in front.
    nonisolated static func refresh() {
        FoldersUnnamed().nobodyTypes()
        NSFileProviderManager.getDomainsWithCompletionHandler { places, _ in places.forEach(look) }
    }

    private nonisolated static func look(at place: NSFileProviderDomain) {
        let manager = NSFileProviderManager(for: place)
        // iOS waits longer each time before it tries again. Now somebody is signed in, or the NAS may be back. And a folder may still
        // wait for a name that nobody gives it (`FoldersUnnamed`)
        for trouble in [NSFileProviderError.notAuthenticated, .serverUnreachable, .excludedFromSync] {
            manager?.signalErrorResolved(NSFileProviderError(trouble)) { _ in }
        }
        manager?.signalEnumerator(for: .workingSet) { _ in }
    }
#else
    func waits() async -> Bool { false }

    nonisolated static func refresh() {}
#endif
}
