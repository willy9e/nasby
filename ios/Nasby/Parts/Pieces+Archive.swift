import QuickLook
import SwiftUI

// Compressed files, as the web app's details have them: look inside, show or save one file without unpacking,
// and unpack all of it or what's ticked. The NAS does the work, and says in its own words why it won't.

enum Archives {
    /// Whether this NAS can look inside this file.
    static func isOne(_ item: Item, _ config: ServerConfig?) -> Bool {
        guard let ext = item.ext?.lowercased() else { return false }
        return config?.archiveExts?.contains(ext) == true
    }

    /// Pictures, PDFs and plain text are shown. Everything else, web pages and drawings too, is only ever saved.
    static func shows(_ name: String) -> Bool {
        ["jpg", "jpeg", "png", "gif", "webp", "pdf", "txt", "md", "csv", "log", "json", "xml", "ini", "yml", "yaml", "srt", "nfo"]
            .contains((name as NSString).pathExtension.lowercased())
    }

    /// The name a file out of an archive is kept by here: never one that leads anywhere else, nor too long for the iPhone.
    static func safeName(_ name: String) -> String {
        var safe = String(name.map { $0 == "/" || $0 == "\0" ? "_" : $0 })
        let ending = (safe as NSString).pathExtension
        let tail = ending.isEmpty || ending.utf8.count > 20 ? "" : ".\(ending)"
        var stem = String(safe.dropLast(tail.count))
        while stem.utf8.count + tail.utf8.count > 200 { stem.removeLast() }
        safe = stem + tail
        return ["", ".", ".."].contains(safe) ? "file" : safe
    }

    /// What's said of an unpacking. Nil where the password field says it instead.
    static func words(_ job: UnpackJob) -> String? {
        switch job.state {
        case "waiting": return "Waiting to unpack…"
        case "running":
            let of = job.total.flatMap { $0 > 0 ? Words.size($0) : nil }.map { " of \($0)" } ?? ""
            return "Unpacking… \(Words.size(job.written) ?? "")\(of)"
        case "done":
            var words = "Unpacked"
            if let path = job.path { words = "\(job.isFolder ? "Unpacked into" : "Unpacked:") \(Upkeep.name(path))" }
            if job.leftOut == 1 { words += ". A link in it was left out." }
            if job.leftOut > 1 { words += ". \(job.leftOut.formatted()) links in it were left out." }
            return words
        case "cancelled": return "Unpacking was cancelled"
        default: return job.password ? nil : job.error ?? "It couldn't be unpacked"
        }
    }

    static let lost = "Nasby lost track of this unpacking. Look in the folder to see what's there."

    /// The unpackings started on this iPhone. Each is asked after until it ends, whatever is on the screen.
    @MainActor @Observable
    final class Jobs {
        static let shared = Jobs()

        struct Key: Hashable {
            var nas: ObjectIdentifier
            var item: Int
        }

        struct Tracked: Equatable {
            var job: UnpackJob
            var paths: [String]?
        }

        private(set) var all: [Key: Tracked] = [:]
        /// How often one is asked after.
        @ObservationIgnored var every: Duration = .seconds(1)

        func of(_ item: Int, _ client: NasbyClient?) -> Tracked? {
            client.flatMap { all[Key(nas: ObjectIdentifier($0), item: item)] }
        }

        /// A finished one that's been seen is let go.
        func forget(_ item: Int, _ client: NasbyClient) {
            let key = Key(nas: ObjectIdentifier(client), item: item)
            if let state = all[key]?.job.state, state == "done" || state == "cancelled" { all[key] = nil }
        }

        /// All of them, at a sign-out: they're known by where the client is in memory, and the next one can be at the same place.
        func forgetAll() { all = [:] }

        func track(_ job: UnpackJob, paths: [String]?, item: Int, client: NasbyClient, session: Session) {
            let key = Key(nas: ObjectIdentifier(client), item: item)
            all[key] = Tracked(job: job, paths: paths)
            guard job.running else { return }
            Task { await follow(job.id, key: key, client: client, session: session) }
        }

        private func follow(_ id: String, key: Key, client: NasbyClient, session: Session) async {
            var failed = 0
            while let now = all[key]?.job, now.id == id, now.running {
                try? await Task.sleep(for: every)
                do {
                    let job = try await client.unpacking(id)
                    failed = 0
                    // Cancel may have answered meanwhile
                    if all[key]?.job.id == id, all[key]?.job.running == true { all[key]?.job = job }
                } catch APIError.notSignedIn {
                    all[key] = nil
                    return session.ended(for: client)
                } catch {
                    failed += 1
                    guard failed >= 30, all[key]?.job.id == id else { continue }
                    all[key]?.job.state = "failed"
                    all[key]?.job.password = false
                    all[key]?.job.error = Archives.lost
                }
            }
            // The folder it landed in has something new
            if all[key]?.job.id == id, all[key]?.job.state == "done", session.client === client { session.lookAfresh() }
        }

        /// Why it couldn't be cancelled, when it couldn't.
        func cancel(_ item: Int, client: NasbyClient, session: Session) async -> String? {
            let key = Key(nas: ObjectIdentifier(client), item: item)
            guard let id = all[key]?.job.id else { return nil }
            do {
                let job = try await client.cancelUnpacking(id)
                if all[key]?.job.id == id, all[key]?.job.running == true { all[key]?.job = job }
            } catch APIError.notSignedIn {
                session.ended(for: client)
            } catch {
                return error.localizedDescription
            }
            return nil
        }
    }

    /// What's kept while one archive's page is open. The password is only ever here: never stored.
    @MainActor @Observable
    final class Look {
        /// What waits for the password.
        enum Wanted: Equatable {
            case list
            case file(ArchiveInside.File, toShare: Bool)
            case unpack([String]?)
        }

        private(set) var inside: ArchiveInside?
        private(set) var password: String?
        private(set) var wanted: Wanted?
        /// Why the password that was given didn't do.
        private(set) var wrong = ""
        var problem: String?
        /// The list, or an unpacking, is being asked for.
        private(set) var busy = false
        /// The ticked ones, by their place in the list.
        var picked: Set<Int> = []
        var filter = ""
        /// One file on its way out of the archive.
        private(set) var fetching: ArchiveInside.File?
        private(set) var progress: Double?
        var preview: URL?
        var sharing: URL?
        @ObservationIgnored private var fetch: Task<Void, Never>?
        @ObservationIgnored private var folder: URL?
        /// The unpacking whose need of a password has been heard.
        @ObservationIgnored private var heardOf: String?

        /// The ticked files, in the archive's order. Nil: all of them.
        var paths: [String]? {
            guard let files = inside?.files, !picked.isEmpty else { return nil }
            return picked.sorted().filter { $0 < files.count }.map { files[$0].path }
        }

        var unpackLabel: String { picked.isEmpty ? "Unpack all" : "Unpack \(Upkeep.count(picked.count, "file", "files"))" }

        func list(_ item: Int, session: Session) async {
            guard !busy, let client = session.client else { return }
            busy = true
            problem = nil
            defer { busy = false }
            do {
                let found = try await client.archiveInside(item: item, password: password)
                picked = []
                filter = ""
                if found.needsPassword {
                    inside = nil
                    ask(.list, "")
                } else {
                    inside = found
                    settled()
                }
            } catch {
                failed(error, wanting: .list, client: client, session: session)
            }
        }

        func unpack(_ item: Int, paths: [String]?, session: Session, jobs: Jobs = .shared) async {
            guard !busy, jobs.of(item, session.client)?.job.running != true, let client = session.client else { return }
            busy = true
            problem = nil
            defer { busy = false }
            do {
                let job = try await client.unpack(item: item, password: password, paths: paths)
                settled()
                jobs.track(job, paths: paths, item: item, client: client, session: session)
                heard(jobs.of(item, client))
            } catch {
                failed(error, wanting: .unpack(paths), client: client, session: session)
            }
        }

        /// An unpacking that ended for want of the password, or with a wrong one, asks for it.
        func heard(_ tracked: Jobs.Tracked?) {
            guard let tracked, tracked.job.state == "failed", tracked.job.password, heardOf != tracked.job.id else { return }
            heardOf = tracked.job.id
            ask(.unpack(tracked.paths), password == nil ? "" : tracked.job.error ?? "")
        }

        /// Shows or saves one file.
        func open(_ file: ArchiveInside.File, of item: Int, toShare: Bool, session: Session) {
            guard let client = session.client else { return }
            if file.locked, password == nil { return ask(.file(file, toShare: toShare), "") }
            stopFetching()
            problem = nil
            fetching = file
            fetch = Task { [weak self] in
                do {
                    guard let self else { return }
                    let url = try await self.bring(file, of: item, from: client)
                    try Task.checkCancellation()
                    self.settled()
                    if toShare || !Archives.shows(file.name) { self.sharing = url } else { self.preview = url }
                } catch {
                    guard !Task.isCancelled else { return }
                    self?.failed(error, wanting: .file(file, toShare: toShare), client: client, session: session)
                }
                if !Task.isCancelled { self?.fetching = nil }
            }
        }

        /// For a test: until the file that was asked for is here, or isn't coming.
        func fetched() async { await fetch?.value }

        private func bring(_ file: ArchiveInside.File, of item: Int, from client: NasbyClient) async throws -> URL {
            let request = try client.archiveFileRequest(item: item, path: file.path, password: password)
            let here = try await client.download(request.url!, expecting: file.size, progress: { [weak self] in self?.progress = $0 }, asking: request)
            removeFiles()
            let own = FileManager.default.temporaryDirectory.appendingPathComponent("archive-\(UUID().uuidString)")
            try FileManager.default.createDirectory(at: own, withIntermediateDirectories: true)
            folder = own
            let url = own.appendingPathComponent(Archives.safeName(file.name))
            try FileManager.default.moveItem(at: here, to: url)
            return url
        }

        func stopFetching() {
            fetch?.cancel()
            fetching = nil
            progress = nil
        }

        /// The password was typed: what waited for it is done again.
        func use(_ typed: String, of item: Int, session: Session, jobs: Jobs = .shared) async {
            guard !typed.isEmpty, let wanted else { return }
            password = typed
            switch wanted {
            case .list: await list(item, session: session)
            case .file(let file, let toShare): open(file, of: item, toShare: toShare, session: session)
            case .unpack(let paths): await unpack(item, paths: paths, session: session, jobs: jobs)
            }
        }

        func dontUse() { (wanted, wrong) = (nil, "") }

        /// The list is closed: what was shown of it is let go. The password stays while the page is open.
        func close() {
            stopFetching()
            removeFiles()
            picked = []
            (preview, sharing) = (nil, nil)
        }

        private func removeFiles() {
            if let folder { try? FileManager.default.removeItem(at: folder) }
            folder = nil
        }

        private func ask(_ what: Wanted, _ why: String) {
            password = nil
            (wanted, wrong) = (what, why)
        }

        private func settled() { (wanted, wrong) = (nil, "") }

        private func failed(_ error: any Error, wanting: Wanted, client: NasbyClient, session: Session) {
            switch error {
            case is CancellationError:
                break
            case APIError.notSignedIn:
                session.ended(for: client)
            default:
                if case APIError.unreachable = error, session.client === client { session.wentQuiet() }
                let words = error.localizedDescription
                if words.localizedCaseInsensitiveContains("password") {
                    ask(wanting, password == nil ? "" : words)
                } else {
                    problem = words
                }
            }
        }
    }

    // ---------------------------------------------------------------- on the file's page

    /// What an archive's page has in place of Open: Look inside and Unpack, and how an unpacking is going.
    struct Actions: View {
        @Environment(Session.self) private var session
        @Environment(Router.self) private var router: Router?
        var item: Item
        @State private var look = Look()
        @State private var looking = false
        /// Where "Show it" was tapped in the list: gone to once that's closed.
        @State private var goingTo: String?

        private var mayAdd: Bool { session.may(.add, at: [item.folder]) }

        var body: some View {
            let tracked = Jobs.shared.of(item.id, session.client)
            VStack(spacing: 10) {
                Button { looking = true } label: { Label("Look inside", systemImage: "eye").frame(maxWidth: .infinity) }
                    .buttonStyle(.primary)
                    .accessibilityIdentifier("lookInside")
                if mayAdd {
                    Button {
                        Task {
                            guard await session.isBack() else { return look.problem = "Your Nasby isn't answering." }
                            await look.unpack(item.id, paths: nil, session: session)
                        }
                    } label: { Label("Unpack", systemImage: "shippingbox").frame(maxWidth: .infinity) }
                        .buttonStyle(.quiet)
                        .disabled(look.busy || tracked?.job.running == true)
                        .accessibilityIdentifier("unpack")
                }
                if look.busy, !looking { ProgressView().accessibilityLabel("Starting to unpack") }
                if !looking {
                    if look.wanted != nil { PasswordFields(look: look, item: item.id) }
                    if let problem = look.problem { Trouble(words: problem) }
                }
                if let tracked { Progress(look: look, item: item.id, job: tracked.job) { show($0) } }
            }
            .onChange(of: tracked.map { "\($0.job.id) \($0.job.state)" }, initial: true) { look.heard(Jobs.shared.of(item.id, session.client)) }
            .onDisappear { if let c = session.client, !looking { Jobs.shared.forget(item.id, c) } }
            .bareSheet(isPresented: $looking, onDismiss: {
                look.close()
                if let goingTo { router?.push(.folder(goingTo)) }
                goingTo = nil
            }) {
                InsideList(look: look, item: item, mayAdd: mayAdd) { goingTo = $0; looking = false }
            }
        }

        private func show(_ folder: String) { router?.push(.folder(folder)) }
    }

    private struct Trouble: View {
        var words: String
        var body: some View {
            SoftNote(icon: "exclamationmark.circle", warn: true) { Text(words) }
        }
    }

    private struct PasswordFields: View {
        @Environment(Session.self) private var session
        var look: Look
        var item: Int
        @State private var typed = ""
        @FocusState private var typing: Bool

        var body: some View {
            VStack(alignment: .leading, spacing: 8) {
                Label("This file needs a password.", systemImage: "lock").font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                SecureField("Its password", text: $typed)
                    .textInputAutocapitalization(.never).autocorrectionDisabled()
                    .focused($typing)
                    .onSubmit(use)
                    .padding(10)
                    .background(Theme.field, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                if !look.wrong.isEmpty { Text(look.wrong).font(.footnote).foregroundStyle(Theme.warn) }
                HStack {
                    TextButton("Use it", small: true, action: use).disabled(typed.isEmpty || look.busy)
                    Spacer()
                    TextButton("Cancel", small: true) { look.dontUse() }
                }
                Text("The password is used to open it and isn't saved.").font(.footnote).foregroundStyle(Theme.muted)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .onAppear { typing = true }
        }

        private func use() {
            let word = typed
            guard !word.isEmpty, !look.busy else { return }
            typed = ""
            Task { await look.use(word, of: item, session: session) }
        }
    }

    private struct Progress: View {
        @Environment(Session.self) private var session
        var look: Look
        var item: Int
        var job: UnpackJob
        var show: (String) -> Void

        var body: some View {
            if let words = Archives.words(job) {
                VStack(alignment: .leading, spacing: 8) {
                    Text(words).font(.footnote).foregroundStyle(job.state == "failed" ? Theme.warn : Theme.ink)
                        .fixedSize(horizontal: false, vertical: true)
                    if job.running {
                        if let total = job.total, total > 0 { ProgressView(value: min(1, Double(job.written) / Double(total))).tint(Theme.shared.fill) }
                        TextButton("Cancel unpacking", small: true) {
                            guard let c = session.client else { return }
                            Task { if let why = await Jobs.shared.cancel(item, client: c, session: session) { look.problem = why } }
                        }
                    } else if job.state == "done", let path = job.path {
                        TextButton("Show it", small: true) { show(job.isFolder ? path : Item(id: 0, path: path, name: "").folder) }
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }

    // ---------------------------------------------------------------- what's inside

    private struct InsideList: View {
        @Environment(Session.self) private var session
        @Environment(\.dismiss) private var dismiss
        @Bindable var look: Look
        var item: Item
        var mayAdd: Bool
        var show: (String) -> Void

        var body: some View {
            let tracked = Jobs.shared.of(item.id, session.client)
            NavigationStack {
                List {
                    if look.wanted != nil { PasswordFields(look: look, item: item.id).listRowBackground(Theme.card) }
                    if let problem = look.problem { Trouble(words: problem).listRowBackground(Theme.card) }
                    if let tracked { Progress(look: look, item: item.id, job: tracked.job, show: show).listRowBackground(Theme.card) }
                    if let inside = look.inside {
                        contents(inside)
                    } else if look.busy {
                        HStack(spacing: 10) { ProgressView(); Text("Looking inside…").foregroundStyle(Theme.muted) }.listRowBackground(Theme.card)
                    } else if look.wanted == nil {
                        TextButton("Try again") { Task { await look.list(item.id, session: session) } }.listRowBackground(Theme.card)
                    }
                }
                .scrollContentBackground(.hidden)
                .background(Theme.bg)
                .navigationTitle("Inside")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar { ToolbarItem(placement: .confirmationAction) { BarButton("Done") { dismiss() } } }
                .safeAreaInset(edge: .bottom) { if mayAdd, look.inside?.count ?? 0 > 0 { foot(running: tracked?.job.running == true) } }
                .quickLookPreview($look.preview)
                .bareSheet(item: Binding(get: { look.sharing.map(ItemView.Shared.init) }, set: { look.sharing = $0?.url })) { ShareSheet(file: $0.url) }
            }
            .task {
                guard look.inside == nil, look.wanted == nil else { return }
                guard await session.isBack() else { return look.problem = "Your Nasby isn't answering." }
                await look.list(item.id, session: session)
            }
        }

        @ViewBuilder private func contents(_ inside: ArchiveInside) -> some View {
            let wanted = look.filter.trimmingCharacters(in: .whitespaces)
            Section {
                if inside.files.count > 12 {
                    TextField("Filter", text: $look.filter).autocorrectionDisabled().textInputAutocapitalization(.never)
                        .accessibilityLabel("Filter the files inside")
                }
                ForEach(Array(inside.files.enumerated()).filter { wanted.isEmpty || $0.element.path.localizedCaseInsensitiveContains(wanted) },
                        id: \.offset) { i, file in
                    row(i, file)
                }
            } header: {
                Text([Upkeep.count(inside.count, "file", "files"), Words.size(inside.size), inside.locked ? "needs a password" : nil]
                    .compactMap(\.self).joined(separator: " · "))
            } footer: {
                if inside.cut { Text("The first \(inside.files.count.formatted()) are shown") }
            }
            .listRowBackground(Theme.card)
        }

        private func row(_ i: Int, _ file: ArchiveInside.File) -> some View {
            HStack(spacing: 10) {
                if mayAdd {
                    let on = look.picked.contains(i)
                    Button { if on { look.picked.remove(i) } else { look.picked.insert(i) } } label: {
                        Image(systemName: on ? "checkmark.circle.fill" : "circle").font(.title3)
                            .foregroundStyle(on ? Theme.shared.accent : Theme.muted)
                    }
                    .buttonStyle(.borderless)
                    .accessibilityLabel("Unpack \(file.path)")
                    .accessibilityAddTraits(on ? .isSelected : [])
                }
                Button { look.open(file, of: item.id, toShare: false, session: session) } label: {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(file.name).font(.subheadline).foregroundStyle(Theme.ink).lineLimit(2).truncationMode(.middle)
                        if !file.folder.isEmpty { Text(file.folder).font(.caption).foregroundStyle(Theme.muted).lineLimit(1).truncationMode(.head) }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.borderless)
                if look.fetching?.path == file.path {
                    if let progress = look.progress { ProgressView(value: progress).progressViewStyle(.circular) } else { ProgressView() }
                    Button("Stop", systemImage: "xmark.circle.fill") { look.stopFetching() }.labelStyle(.iconOnly).buttonStyle(.borderless)
                } else {
                    if file.locked { Image(systemName: "lock").font(.caption).foregroundStyle(Theme.muted).accessibilityLabel("Needs a password") }
                    if let size = Words.size(file.size) { Text(size).font(.caption).foregroundStyle(Theme.muted).monospacedDigit() }
                    Menu {
                        if Archives.shows(file.name) { Button("Show", systemImage: "eye") { look.open(file, of: item.id, toShare: false, session: session) } }
                        Button("Save or share", systemImage: "square.and.arrow.up") { look.open(file, of: item.id, toShare: true, session: session) }
                    } label: {
                        Image(systemName: "ellipsis").frame(width: 32, height: 32).contentShape(Rectangle())
                    }
                    .ownShape()
                    .accessibilityLabel("Actions for \(file.name)")
                }
            }
        }

        private func foot(running: Bool) -> some View {
            VStack(spacing: 6) {
                Button { Task { await look.unpack(item.id, paths: look.paths, session: session) } } label: {
                    Text(look.unpackLabel).frame(maxWidth: .infinity)
                }
                .buttonStyle(.primary)
                .disabled(look.busy || running)
                Text("Goes into \(Upkeep.place(item.folder)). The archive stays as it is.").font(.footnote).foregroundStyle(Theme.muted)
                    .multilineTextAlignment(.center)
            }
            .padding(Space.edge)
            .background(.bar)
        }
    }
}
