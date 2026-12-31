#if os(iOS)
import Photos
import SwiftUI

/// The photo backup's own page: how it's going with its switch, and what to back up and where. On a wide screen the two stand
/// side by side.
struct PhotoBackupView: View {
    var backup = PhotoBackup.shared
    @Environment(Session.self) private var session
    @Environment(\.openURL) private var openURL
    @State private var choosing = false
    @State private var choosingAlbums = false
    @State private var problem: String?

    var body: some View {
        CardForm {
            Section {
                going
                trouble
                Toggle(isOn: Binding(get: { backup.isOn }, set: { on in
                    guard on else { return backup.isOn = false }
                    Task { if await backup.turnOn(), backup.folder.isEmpty { choosing = true } }
                })) {
                    SettingsLabel(title: "Back up photos", icon: "photo.on.rectangle.angled")
                }
                .disabled(backup.who == nil)        // whose it would be: the NAS hasn't said yet
                .accessibilityIdentifier("backupSwitch")
            }
            Section {
                ForEach(BackupCard.choices(isWhole: backup.isWhole), id: \.self) { row($0) }
            } footer: {
                VStack(alignment: .leading, spacing: 12) {
                    ForEach(BackupCard.footnotes(videos: backup.videos, isWhole: backup.isWhole, device: ThisDevice.name, immich: session.config?.immich == true), id: \.self) {
                        Text($0).fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
        }
        .navigationTitle("Photo backup")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if offersComparing {
                ToolbarItem(placement: .topBarTrailing) { more }
            }
        }
        .navigationDestination(isPresented: $choosingAlbums) { BackupAlbumsView(backup: backup) }
        .bareSheet(isPresented: $choosing) {
            FolderPicker(title: "Where photos go", needs: .add) { place in
                let isGone = backup.settled == .gone
                compare { try await backup.choose(place, isGone: isGone, on: $0) }
            }
        }
        .problem($problem)
        // While it's off nothing asks the NAS what it takes, and the rows depend on that
        .task { if !backup.isOn, let client = session.client { await backup.learnWhatItTakes(on: client) } }
    }

    private var facts: BackupCard.Facts { Self.facts(backup, session) }

    static func facts(_ backup: PhotoBackup, _ session: Session) -> BackupCard.Facts {
        .init(isOn: backup.isOn, status: backup.status, settled: backup.settled, progress: backup.progress, lastArrived: backup.lastArrived,
              isLimited: backup.isLimited, isWhole: backup.isWhole, ofAlbums: backup.albums != nil, folder: backup.folder, hiding: session.config?.sensitiveMode == .hide, canAsk: backup.canAsk)
    }

    // ---------------------------------------------------------------- how it's going

    private var going: some View {
        let card = BackupCard.of(facts)
        return VStack(alignment: .leading, spacing: 14) {
            VStack(alignment: .leading, spacing: 6) {
                HStack(alignment: .firstTextBaseline, spacing: 10) {
                    if let mark = card.mark { symbol(mark) }
                    Text(card.title).font(.title2.weight(.semibold)).foregroundStyle(Theme.ink).fixedSize(horizontal: false, vertical: true)
                    if card.isSpinning { ProgressView() }
                }
                Text(card.detail).font(.subheadline).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
                if backup.isComparing {
                    HStack(spacing: 8) {
                        ProgressView()
                        Text("Comparing with your NAS\u{2026}").font(.footnote).foregroundStyle(Theme.muted)
                    }
                }
            }
            .accessibilityElement(children: .combine)
            .accessibilityAddTraits(.updatesFrequently)
            .accessibilityIdentifier("backupStatus")
            if let bar = card.bar { Meter(share: bar, warns: false) }
            if !card.presses.isEmpty {
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: 10) { ForEach(card.presses, id: \.self) { button($0) } }
                    VStack(alignment: .leading, spacing: 10) { ForEach(card.presses, id: \.self) { button($0) } }
                }
            }
            if case .sending = backup.status, let now = backup.progress.now { sending(now) }
        }
        .padding(.vertical, 8)
    }

    @ViewBuilder private func symbol(_ mark: BackupCard.Mark) -> some View {
        let (name, color): (String, Color) = switch mark {
        case .done: ("checkmark.circle", Theme.good)
        case .warn: ("exclamationmark.triangle", Theme.caution)
        case .wifi: ("wifi", Theme.ink)
        }
        Image(systemName: name).font(.title2.weight(.semibold)).foregroundStyle(color).accessibilityHidden(true)
    }

    @ViewBuilder private func button(_ press: BackupCard.Press) -> some View {
        switch press {
        case .mobileOnce: Button("Use mobile data this time") { backup.useMobileDataOnce() }.buttonStyle(.quiet)
        case .tryNow: Button("Try now") { backup.tryAgain() }.buttonStyle(.quiet)
        case .allowAll: Button("Allow all photos") { settingsApp() }.buttonStyle(.quiet)
        case .allowAccess: Button("Allow it") { Task { await backup.turnOn() } }.buttonStyle(.primary)
        case .openSettings: Button("Open Settings") { settingsApp() }.buttonStyle(.primary)
        case .chooseFolder:
            Button { choosing = true } label: {
                HStack(spacing: 8) {
                    Text("Choose a folder")
                    if asksFirst { ProgressView() }
                }
            }
            .buttonStyle(.primary).disabled(asksFirst)
        case .sendAgain:
            Button("Send everything again") { compare { try await backup.compareAgain(on: $0) } }
                .buttonStyle(.quiet).disabled(backup.isComparing)
                .accessibilityHint("The folder is made again if it isn't there.")
                .accessibilityIdentifier("backupSendAgain")
        case .chooseAlbums: Button("Choose again") { choosingAlbums = true }.buttonStyle(.primary)
        }
    }

    /// The photo that's going up: its picture, its name and how much of it has gone.
    private func sending(_ now: PhotoBackup.Progress.Now) -> some View {
        PictureRow {
            BackupPicture(asset: now.asset)
        } words: {
            VStack(alignment: .leading, spacing: 3) {
                Text(now.name).font(.subheadline).foregroundStyle(Theme.ink).lineLimit(2)
                Text("\(Words.size(now.bytes) ?? "") of \(Words.size(now.of) ?? "")").font(.footnote).foregroundStyle(Theme.muted)
                Meter(share: now.of > 0 ? Double(now.bytes) / Double(now.of) : 0, warns: false).padding(.top, 3)
            }
        } after: {
            EmptyView()
        }
        .accessibilityElement(children: .combine)
    }

    /// The row that leads to what couldn't be sent, or to what was left out.
    @ViewBuilder private var trouble: some View {
        let failed = backup.failures.count, out = backup.leftOut.count
        if failed > 0 || out > 0 {
            PageLink { BackupFailuresView(backup: backup) } label: {
                Label {
                    Text(failed > 0 ? "\(failed.formatted()) couldn\u{2019}t be sent" : "\(out.formatted()) left out").foregroundStyle(Theme.ink)
                } icon: {
                    Image(systemName: failed > 0 ? "exclamationmark.triangle" : "nosign").foregroundStyle(failed > 0 ? Theme.caution : Theme.ink.opacity(0.62))
                }
            }
            .accessibilityIdentifier("backupFailures")
        }
    }

    // ---------------------------------------------------------------- what can be chosen

    @ViewBuilder private func row(_ choice: BackupCard.Choice) -> some View {
        @Bindable var backup = backup
        switch choice {
        case .albums:
            PageLink { BackupAlbumsView(backup: backup) } label: {
                SettingsValue(title: "What to back up", icon: "rectangle.stack", value: BackupCard.albumsWord(backup.albums))
            }
            .accessibilityIdentifier("backupAlbums")
        case .videos:
            Toggle(isOn: $backup.videos) { SettingsLabel(title: "Videos", icon: "video") }.disabled(backup.who == nil)
        case .folder:
            Button { choosing = true } label: {
                SettingsValue(title: "Folder on the NAS", icon: "folder", value: backup.folder.isEmpty ? "Choose" : backup.folder, leads: true)
            }
            .disabled(asksFirst || backup.who == nil)
            .accessibilityIdentifier("backupFolder")
        case .sorted:
            PageLink { BackupSortView(backup: backup) } label: {
                SettingsValue(title: "Sorted into", icon: "square.grid.2x2", value: BackupCard.sortName(backup.pattern))
            }
            .accessibilityIdentifier("backupSort")
        case .mobileData:
            Toggle(isOn: $backup.mobileData) { SettingsLabel(title: "Use mobile data", icon: "antenna.radiowaves.left.and.right") }.disabled(backup.who == nil)
        }
    }

    // ---------------------------------------------------------------- the menu

    /// To compare is to forget what was sent, which is of use only where more can be sent.
    private var offersComparing: Bool { Self.offersComparing(isOn: backup.isOn, folder: backup.folder, settled: backup.settled) }
    nonisolated static func offersComparing(isOn: Bool, folder: String, settled: PhotoBackup.Status) -> Bool {
        isOn && !folder.isEmpty && settled != .stopped(PhotoBackup.mayNotAdd)
    }

    private var more: some View {
        Menu {
            Button { compare { try await backup.compareAgain(on: $0) } } label: {
                Text("Compare with the NAS again")
                Text(PhotoBackup.aboutComparing("Sends again whatever is missing there, for example after the NAS was restored from a backup.",
                                                hiding: session.config?.sensitiveMode == .hide))
                Image(systemName: "arrow.triangle.2.circlepath")
            }
            .disabled(backup.isComparing)
            .accessibilityIdentifier("backupCompare")
        } label: {
            Image(systemName: "ellipsis")
        }
        .accessibilityLabel("More")
    }

    /// The account may not add to its folder any more, another one was chosen, and the NAS is asked what's in that before it's taken. The page has the one
    /// before on it until then, and a third one chosen meanwhile would be dropped. (Where the folder is gone, the card says that it's comparing.)
    nonisolated static func asksFirst(_ settled: PhotoBackup.Status, isComparing: Bool) -> Bool { isComparing && settled == .stopped(PhotoBackup.mayNotAdd) }
    private var asksFirst: Bool { Self.asksFirst(backup.settled, isComparing: backup.isComparing) }

    /// The NAS is asked first whether it can say what's there.
    private func compare(_ work: @escaping (NasbyClient) async throws -> Void) {
        let asked = backup.comparing { await session.attempt(work) }
        Task { problem = await asked.value }
    }

    private func settingsApp() {
        URL(string: UIApplication.openSettingsURLString).map { openURL($0) }
    }
}

// ---------------------------------------------------------------- what to back up

/// All photos, or only some albums.
struct BackupAlbumsView: View {
    var backup: PhotoBackup
    /// "Only some albums" was tapped. Until one is ticked it's all photos all the same.
    @State private var some = false
    @State private var albums: [BackupLibrary.Album]?

    private var isSome: Bool { some || backup.albums != nil }

    var body: some View {
        CardForm {
            Section {
                choice("All photos", "Also those in no album", on: !isSome) {
                    some = false
                    backup.albums = nil
                }
                choice("Only some albums", "New photos go once they\u{2019}re in one of them", on: isSome) { some = true }
            }
            if isSome {
                Section {
                    if let albums {
                        ForEach(albums) { album in row(album) }
                        if albums.isEmpty {
                            Text("There are no albums that Nasby can see.").font(.footnote).foregroundStyle(Theme.muted)
                        }
                    } else {
                        ProgressView().frame(maxWidth: .infinity)
                    }
                } footer: {
                    Text(backup.albums == nil ? "Until you tick one, all photos are backed up."
                        : "What was already copied stays on the NAS when you take an album out. To stop backing up, turn the switch off.")
                }
            }
        }
        .navigationTitle("What to back up")
        .navigationBarTitleDisplayMode(.inline)
        .task {
            // To name the albums iOS has to let the app see the photos
            if backup.canAsk { _ = await PHPhotoLibrary.requestAuthorization(for: .readWrite) }
            albums = await BackupLibrary.albums()
        }
    }

    private func choice(_ title: String, _ detail: String, on: Bool, pick: @escaping () -> Void) -> some View {
        Button(action: pick) {
            HStack(spacing: 13) {
                BackupTick(on: on)
                VStack(alignment: .leading, spacing: 2) {
                    Text(title).foregroundStyle(Theme.ink)
                    Text(detail).font(.footnote).foregroundStyle(Theme.muted)
                }
                .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 0)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    private func row(_ album: BackupLibrary.Album) -> some View {
        let isOn = backup.albums?.contains(album.id) == true
        return Button { toggle(album.id) } label: {
            HStack(spacing: 13) {
                BackupPicture(album: album.id)
                VStack(alignment: .leading, spacing: 2) {
                    Text(album.name).foregroundStyle(Theme.ink)
                    Text(album.count.formatted()).font(.footnote).foregroundStyle(Theme.muted)
                }
                .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 8)
                BackupTick(on: isOn)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(isOn ? .isSelected : [])
    }

    /// Those that aren't there any more are dropped with it.
    private func toggle(_ id: String) {
        let there = Set((albums ?? []).map(\.id))
        var chosen = (backup.albums ?? []).filter(there.contains)
        if let at = chosen.firstIndex(of: id) { chosen.remove(at: at) } else { chosen.append(id) }
        backup.albums = chosen
    }
}

// ---------------------------------------------------------------- sorted into

/// The folders a photo goes into.
struct BackupSortView: View {
    var backup: PhotoBackup
    /// Somebody's own pattern is what's picked, and what's written there.
    @State private var isOwn: Bool
    @State private var text: String
    @FocusState private var typing: Bool

    init(backup: PhotoBackup) {
        self.backup = backup
        let isPreset = BackupCard.sorts.contains { $0.pattern == backup.pattern }
        _isOwn = State(initialValue: !isPreset)
        _text = State(initialValue: isPreset ? BackupCard.own : backup.pattern)
    }

    var body: some View {
        CardForm {
            Section {
                ForEach(BackupCard.sorts, id: \.pattern) { sort in
                    row(sort.name, sort.pattern, on: !isOwn && backup.pattern == sort.pattern) {
                        isOwn = false
                        typing = false
                        backup.pattern = sort.pattern
                    }
                }
                row("My own", text, on: isOwn) {
                    isOwn = true
                    keep()
                }
            } footer: {
                if !isOwn { note }
            }
            if isOwn {
                Section {
                    TextField("My own pattern", text: $text)
                        .font(.body.monospaced())
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .focused($typing)
                        .onSubmit(keep)
                        .accessibilityLabel("My own pattern")
                        .accessibilityIdentifier("backupPattern")
                    // Side by side where they fit, two by two in large type
                    ViewThatFits(in: .horizontal) {
                        HStack(spacing: 8) { ForEach(Self.words, id: \.self) { add($0) } }
                        LazyVGrid(columns: [GridItem(.flexible(), spacing: 8), GridItem(.flexible())], spacing: 8) { ForEach(Self.words, id: \.self) { add($0) } }
                    }
                    if let trouble = PhotoBackup.trouble(withPattern: text) {
                        SettingsWarning(text: trouble + " The one before stays until this works.")
                    }
                } footer: {
                    note
                }
            }
        }
        .navigationTitle("Sorted into")
        .navigationBarTitleDisplayMode(.inline)
        .onChange(of: typing) { if !typing { keep() } }
        .onDisappear(perform: keep)
    }

    private static let words = ["year", "month", "day", "device"]

    private func add(_ word: String) -> some View {
        Button(word.capitalized) { text += "{\(word)}" }.buttonStyle(.quiet).fixedSize()
    }

    private var note: some View { Text("For new photos. What\u{2019}s on your NAS stays where it is.") }

    /// Not at every letter: each change starts the backup over.
    private func keep() {
        guard isOwn, PhotoBackup.trouble(withPattern: text) == nil, backup.pattern != text else { return }
        backup.pattern = text
    }

    private func row(_ name: String, _ pattern: String, on: Bool, pick: @escaping () -> Void) -> some View {
        Button(action: pick) {
            HStack(spacing: 13) {
                BackupTick(on: on)
                VStack(alignment: .leading, spacing: 2) {
                    Text(name).foregroundStyle(Theme.ink)
                    Text(BackupCard.example(pattern, in: backup.folder)).font(.footnote).foregroundStyle(Theme.muted)
                }
                .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 0)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(on ? .isSelected : [])
    }
}

// ---------------------------------------------------------------- what couldn't be sent

struct BackupFailuresView: View {
    var backup: PhotoBackup
    @Environment(\.dismiss) private var dismiss
    /// Those that are being tried again, with when they had failed: a new failure says so anew.
    @State private var trying: [String: Date] = [:]

    var body: some View {
        CardForm {
            if backup.failures.isEmpty && backup.leftOut.isEmpty {
                Section {} footer: { Text("Nothing is left to do here.") }
            }
            if !backup.failures.isEmpty {
                Section {
                    ForEach(backup.failures) { row($0) }
                } footer: {
                    // Under its card, also where a wide screen has two columns: a section of its own would stand beside it
                    VStack(alignment: .leading, spacing: 14) {
                        Text(Self.note(backup.settled, device: ThisDevice.name)).fixedSize(horizontal: false, vertical: true)
                        Button("Try all again") {
                            backup.tryAgain()
                            dismiss()
                        }
                        .buttonStyle(.primary)
                    }
                }
            }
            if !backup.leftOut.isEmpty {
                Section {
                    ForEach(backup.leftOut) { one in
                        PictureRow {
                            BackupPicture(asset: one.id)
                        } words: {
                            Text(one.name).foregroundStyle(Theme.ink).fixedSize(horizontal: false, vertical: true)
                        } after: {
                            Button("Take it back") { backup.takeBack(one.id) }
                                .buttonStyle(.quiet)
                                .accessibilityLabel("Take \(one.name) back in")
                        }
                    }
                } header: {
                    Text("Left out")
                }
            }
        }
        .navigationTitle("Couldn\u{2019}t be sent")
        .navigationBarTitleDisplayMode(.inline)
    }

    /// "Everything else is there" only where it's so.
    nonisolated static func note(_ settled: PhotoBackup.Status, device: String) -> String {
        let rest = if case .missed = settled { "Everything else is on your NAS. " } else { "" }
        return rest + "These are tried again each night, and stay on this \(device) either way."
    }

    private func row(_ one: PhotoBackup.Failure) -> some View {
        PictureRow {
            BackupPicture(asset: one.id)
        } words: {
            VStack(alignment: .leading, spacing: 2) {
                Text(one.name).foregroundStyle(Theme.ink)
                Text(trying[one.id] == one.when ? "Trying again\u{2026}" : one.why).font(.footnote).foregroundStyle(Theme.muted)
            }
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityElement(children: .combine)
        } after: {
            Menu {
                Button("Try again", systemImage: "arrow.clockwise") {
                    trying[one.id] = one.when
                    backup.tryAgain(one.id)
                }
                Button("Leave it out", systemImage: "nosign") { backup.leaveOut(one.id) }
            } label: {
                Image(systemName: "ellipsis")
                    .font(.body.weight(.semibold))
                    .frame(width: 44, height: 44)
                    .contentShape(Rectangle())
            }
            .accessibilityLabel("What to do with \(one.name)")
        }
    }
}

// ---------------------------------------------------------------- small pieces

/// A picture, the words beside it and what stands after them. In large type a file's name wouldn't fit between the two without
/// being cut in the middle: the words go under them then.
private struct PictureRow<Picture: View, Words: View, After: View>: View {
    @ViewBuilder var picture: Picture
    @ViewBuilder var words: Words
    @ViewBuilder var after: After
    @Environment(\.dynamicTypeSize) private var type

    var body: some View {
        if type.isAccessibilitySize {
            VStack(alignment: .leading, spacing: 8) {
                HStack(spacing: 13) {
                    picture
                    Spacer(minLength: 8)
                    after
                }
                words
            }
        } else {
            HStack(spacing: 13) {
                picture
                words.frame(maxWidth: .infinity, alignment: .leading)
                after
            }
        }
    }
}

/// A round tick, as on the pages where one of a few is picked.
private struct BackupTick: View {
    var on: Bool

    var body: some View {
        Image(systemName: on ? "checkmark.circle.fill" : "circle")
            .font(.title2)
            .foregroundStyle(on ? Theme.shared.accent : Theme.muted.opacity(0.5))
            .accessibilityHidden(true)
    }
}

/// A small picture of one of the iPhone's photos, or of an album's newest.
struct BackupPicture: View {
    var asset: String?
    var album: String?
    @State private var image: UIImage?
    @Environment(\.displayScale) private var scale

    init(asset: String) { self.asset = asset }
    init(album: String) { self.album = album }

    var body: some View {
        Color.clear
            .frame(width: 46, height: 46)
            .overlay {
                if let image {
                    Image(uiImage: image).resizable().scaledToFill()
                } else {
                    Image(systemName: "photo").foregroundStyle(Theme.muted)
                }
            }
            .background(Theme.field)
            .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
            .accessibilityHidden(true)
            .task(id: (asset ?? "") + (album ?? "")) { load() }
    }

    private func load() {
        // Without leave nothing is asked for: iOS would put its question up
        guard [.authorized, .limited].contains(PHPhotoLibrary.authorizationStatus(for: .readWrite)) else { return }
        let found: PHAsset?
        if let asset {
            found = PHAsset.fetchAssets(withLocalIdentifiers: [asset], options: nil).firstObject
        } else if let one = PHAssetCollection.fetchAssetCollections(withLocalIdentifiers: [album ?? ""], options: nil).firstObject {
            let newest = PHFetchOptions()
            newest.sortDescriptors = [NSSortDescriptor(key: "creationDate", ascending: false)]
            newest.fetchLimit = 1
            found = PHAsset.fetchAssets(in: one, options: newest).firstObject
        } else {
            found = nil
        }
        guard let found else { return }
        let options = PHImageRequestOptions()
        options.deliveryMode = .opportunistic
        PHImageManager.default().requestImage(for: found, targetSize: CGSize(width: 46 * scale, height: 46 * scale), contentMode: .aspectFill, options: options) { got, _ in
            if let got { Task { @MainActor in image = got } }
        }
    }
}
#endif
