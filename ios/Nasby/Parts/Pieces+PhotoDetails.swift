import MapKit
import SwiftUI

// When and where a photo was taken, and its stars: the changing of them, what's said of it with Undo, and the sheets
// it's asked on. The web app's details.ts, with the system's own date picker and Apple's map.

/// What's to be asked about some photos.
struct DetailsAsk: Identifiable {
    var field: PhotoChange.Field
    var shots: [Shot]
    /// How many were picked with them that this account may not change.
    var left = 0

    var id: PhotoChange.Field { field }
}

extension Shot {
    /// Whether its date, place and stars are this account's to change: a photo or video in the NAS's own
    /// folders, where it may organize. Not one in Immich, and not one that an album only lends.
    func editsDetails(_ config: ServerConfig?) -> Bool {
        guard config?.editsPhotos == true, number != nil, inAlbum == nil, let path = file?.path, !path.isEmpty else { return false }
        return config?.me.may(.organize, at: [path]) ?? true
    }

    /// When it was taken, by the camera's clock.
    var wallClock: Date? { taken.map(WallClock.date(moment:)) }
}

/// The places chosen for photos lately, kept on this iPhone as the recent searches are, and forgotten with them.
enum RecentPlaces {
    static let key = "recentPlaces"
    static let most = 5

    static func kept(in defaults: UserDefaults = .standard) -> [Town] {
        defaults.data(forKey: key).flatMap { try? JSONDecoder().decode([Town].self, from: $0) } ?? []
    }

    static func keep(_ town: Town, in defaults: UserDefaults = .standard) {
        let list = [town] + kept(in: defaults).filter { $0.name != town.name }
        defaults.set(try? JSONEncoder().encode(Array(list.prefix(most))), forKey: key)
    }

    static func forget(in defaults: UserDefaults = .standard) { defaults.removeObject(forKey: key) }
}

extension ShotDeeds {
    /// The files whose date, place or stars are on their way: pressed again meanwhile, nothing more is sent.
    private static var sending: Set<String> = []

    /// "4 photos", "1 video", "3 items".
    nonisolated static func counted(_ shots: [Shot]) -> String {
        let videos = shots.filter(\.isVideo).count
        let noun = videos == 0 ? "photo" : videos == shots.count ? "video" : "item"
        return "\(shots.count.formatted()) \(noun)\(shots.count == 1 ? "" : "s")"
    }

    /// The web's words.
    nonisolated static func words(_ change: PhotoChange, place: String?, of shots: [Shot]) -> String {
        let n = counted(shots)
        switch change.field {
        case .taken: return change.taken == .camera ? "\(n) back to the camera's date" : "Date changed for \(n)"
        case .place:
            if change.place == PhotoChange.Place.none { return "Place removed from \(n)" }
            if change.place == .camera { return "\(n) back to the camera's place" }
            return place.map { "\(n): \($0)" } ?? "Place changed for \(n)"
        case .rating:
            let stars = change.rating ?? 0
            return stars > 0 ? "\(n): \(stars) star\(stars == 1 ? "" : "s")" : "Stars taken off \(n)"
        }
    }

    /// Changes them and says so, with Undo. Nil when something was done (what wasn't is in the words), else why
    /// nothing was: then all is as it was.
    func setDetails(_ ask: DetailsAsk, _ change: PhotoChange, place: String? = nil, with session: Session, _ tell: @escaping Teller) async -> String? {
        let field = change.field.rawValue
        let shots = ask.shots.filter { shot in shot.number.map { !Self.sending.contains("\(field) \($0)") } == true }
        guard !shots.isEmpty, let client = session.client else { return nil }
        let ids = shots.compactMap(\.number), keys = ids.map { "\(field) \($0)" }
        Self.sending.formUnion(keys)
        var done: Set<Int> = [], undo: [J] = []
        let why = await session.attempt { c in
            for start in stride(from: 0, to: ids.count, by: NasbyClient.mostChanged) {
                let got = try await c.changePhotos(Array(ids[start..<min(ids.count, start + NasbyClient.mostChanged)]), change)
                done.formUnion(got.ids)
                undo += got.undo ?? []
            }
        }
        Self.sending.subtract(keys)
        guard session.client === client else { return nil }
        let went = shots.filter { $0.number.map(done.contains) == true }
        guard !went.isEmpty else {
            // Signed out, or called off: there's nobody to tell
            if why == nil, session.phase != .signedIn { return nil }
            return why ?? "Nothing was changed: they aren't there any more"
        }
        var words = Self.words(change, place: place, of: went)
        let missed = shots.count - went.count
        if missed > 0 {
            // "Nothing was changed" is said of one piece of the asking, and others were
            let because = why.map { ": " + $0.replacing(/\.? *Nothing was changed\.?$/, with: "") } ?? ""
            words += "; \(missed.formatted()) couldn't be changed\(because)"
        }
        if ask.left > 0 { words += "; \(ask.left.formatted()) of the selected stay as they were" }
        let names = Set(went.map(\.id))
        let act = Said.Act(title: "Undo") { [weak self] in
            Task { await self?.undoDetails(undo, of: names, change.field, with: session, tell) }
        }
        let news = Said(words, act: act)
        said = news
        tell(News(what: .edited(change.field), ids: names, said: news))
        return nil
    }

    private func undoDetails(_ undo: [J], of names: Set<String>, _ field: PhotoChange.Field, with session: Session, _ tell: @escaping Teller) async {
        var back = 0
        let failed = await session.attempt { c in
            for start in stride(from: 0, to: undo.count, by: NasbyClient.mostChanged) {
                let part = Array(undo[start..<min(undo.count, start + NasbyClient.mostChanged)])
                try await c.undoPhotos(part)
                back += part.count
            }
        }
        if let failed { problem = "Couldn't undo all of it: \(failed)" }
        if back > 0 { tell(News(what: .edited(field), ids: names)) }
    }
}

// MARK: - Stars

/// One to five. Who can't change them sees them, and can't press them.
struct StarRow: View {
    var stars: Int
    var can = true
    var pick: (Int) -> Void = { _ in }

    var body: some View {
        HStack(spacing: 0) {
            ForEach(1...5, id: \.self) { i in
                if can {
                    Button { pick(i) } label: { star(i) }
                        .buttonStyle(.plain)
                        .accessibilityLabel("\(i) star\(i == 1 ? "" : "s")")
                        .accessibilityAddTraits(i == stars ? .isSelected : [])
                        .accessibilityIdentifier("star\(i)")
                } else {
                    star(i)
                }
            }
        }
        // Stars don't grow past their 44 points, or five no longer stand in a row
        .dynamicTypeSize(...DynamicTypeSize.accessibility1)
        .modifier(PlainStars(isPlain: !can, stars: stars))
    }

    private func star(_ i: Int) -> some View {
        Image(systemName: i <= stars ? "star.fill" : "star")
            .font(.title3)
            .foregroundStyle(Theme.shared.accent)
            .frame(width: 44, height: 44)
            .contentShape(Rectangle())
    }

    private struct PlainStars: ViewModifier {
        var isPlain: Bool
        var stars: Int

        func body(content: Content) -> some View {
            if isPlain {
                content.accessibilityElement(children: .ignore)
                    .accessibilityLabel(stars == 0 ? "No stars" : "\(stars) star\(stars == 1 ? "" : "s")")
            } else {
                content
            }
        }
    }
}

// MARK: - The sheets

/// What the three sheets share: a title, Cancel and Save, and one column.
private struct EditSheet<Content: View>: View {
    @Environment(\.dismiss) private var dismiss
    var title: String
    var busy: Bool
    var why: String?
    var save: (() -> Void)?
    @ViewBuilder var content: Content

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    content
                    if let why {
                        Label(why, systemImage: "exclamationmark.triangle")
                            .font(.footnote)
                            .foregroundStyle(Theme.warn)
                            .fixedSize(horizontal: false, vertical: true)
                            .aloud(why)
                            .accessibilityIdentifier("editWhy")
                    }
                }
                .disabled(busy)
                .padding(.horizontal, 16)
                .padding(.top, 8)
                .padding(.bottom, 20)
                .pageWidth(520)
            }
            .background(Theme.bg.ignoresSafeArea())
            .navigationTitle(title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { BarButton("Cancel") { dismiss() } }
                if let save {
                    ToolbarItem(placement: .confirmationAction) {
                        if busy { ProgressView() } else { BarButton("Save", action: save).fontWeight(.semibold) }
                    }
                }
            }
        }
        .sheetAcross(isWhole: false)
        .presentationBackground(Theme.bg)
        .presentationDragIndicator(.visible)
    }
}

/// A quiet line under a sheet's title, and the like.
private struct EditNote: View {
    var words: String

    var body: some View {
        Text(words).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
    }
}

struct DetailsSheet: View {
    var ask: DetailsAsk
    var deeds: ShotDeeds
    var tell: ShotDeeds.Teller

    var body: some View {
        switch ask.field {
        case .taken: DateSheet(ask: ask, deeds: deeds, tell: tell).presentationDetents([.medium, .large])
        case .place: PlaceSheet(ask: ask, deeds: deeds, tell: tell).presentationDetents([.large])
        case .rating: RatingSheet(ask: ask, deeds: deeds, tell: tell).presentationDetents([.medium])
        }
    }
}

/// The count in a sheet's title: "4 photos".
private func of(_ word: String, _ ask: DetailsAsk) -> String {
    ask.shots.count == 1 ? word : "\(word) of \(ShotDeeds.counted(ask.shots))"
}

private struct DateSheet: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    var ask: DetailsAsk
    var deeds: ShotDeeds
    var tell: ShotDeeds.Teller
    /// Of the one photo: what's set by hand, and what the camera said.
    @State private var facts: PhotoFacts?
    @State private var moves = true
    @State private var date = Date()
    /// What the fields showed when they were filled.
    @State private var started = ""
    @State private var days = 0
    @State private var hours = 0
    @State private var busy = false
    @State private var why: String?

    private var one: Shot? { ask.shots.count == 1 ? ask.shots.first : nil }
    private var byHand: Bool { facts?.photoDetails?.set.contains("taken") == true }
    private var isReady: Bool { one == nil || facts != nil }
    /// The first and the last of them by the camera's clock, as they stand.
    private var ends: [(String, Date)] {
        let all = ask.shots.compactMap(\.wallClock).sorted()
        guard let first = all.first, let last = all.last else { return [] }
        return [("First", first), ("Last", last)]
    }

    var body: some View {
        let saving: (() -> Void)? = isReady ? { save() } : nil
        EditSheet(title: one == nil ? of("Date and time", ask) : "Date and time", busy: busy, why: why, save: saving) { fields }
            .task { await load() }
    }

    @ViewBuilder private var fields: some View {
        if !isReady {
            if why == nil { ProgressView().frame(maxWidth: .infinity).padding(30) }
        } else {
            EditNote(words: note)
            if one == nil {
                Picker("How", selection: $moves) {
                    Text("Move them all").tag(true)
                    Text("One date for all").tag(false)
                }
                .pickerStyle(.segmented)
                .labelsHidden()
            }
            if one == nil, moves {
                HStack(spacing: 10) {
                    stepper($days, "days", "A day")
                    stepper($hours, "hours", "An hour")
                }
                if !ends.isEmpty { preview }
            } else {
                VStack(spacing: 0) {
                    picker("Date", .date).cardRow()
                    CardDivider(inset: 14)
                    picker("Time", .hourAndMinute).cardRow()
                }
                .card(padding: 0)
            }
            if one == nil || byHand {
                TextButton("Back to the camera's") { run(PhotoChange(taken: .camera)) }
                    .accessibilityIdentifier("editBack")
            }
        }
    }

    private var note: String {
        guard one != nil else { return "The originals stay as they are." }
        let camera = WallClock.date(facts?.photoDetails?.file.taken)
        if byHand { return camera.map { "The camera says \(Self.say($0))" } ?? "The camera wrote down no date" }
        return camera != nil ? "As the camera wrote it down" : "The date of the file: the camera wrote down none"
    }

    static func say(_ wall: Date) -> String {
        let here = WallClock.here(wall)
        return "\(here.formatted(.dateTime.weekday(.abbreviated))), \(here.asMoment)"
    }

    private func picker(_ title: String, _ parts: DatePickerComponents) -> some View {
        let years = WallClock.calendar.date(from: DateComponents(year: 1800))!...WallClock.calendar.date(from: DateComponents(
            year: WallClock.calendar.component(.year, from: Date()) + 1, month: 12, day: 31, hour: 23, minute: 59))!
        return DatePicker(title, selection: $date, in: years, displayedComponents: parts)
            // The camera's clock, not this phone's: see `WallClock`
            .environment(\.timeZone, WallClock.utc)
    }

    private func stepper(_ value: Binding<Int>, _ unit: String, _ what: String) -> some View {
        HStack(spacing: 0) {
            step(value, -1, "minus", "\(what) earlier")
            VStack(spacing: 0) {
                Text(value.wrappedValue > 0 ? "+\(value.wrappedValue)" : "\(value.wrappedValue)").font(.headline).monospacedDigit()
                Text(unit).font(.caption).foregroundStyle(Theme.muted)
            }
            .frame(maxWidth: .infinity)
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("edit-\(unit)")
            step(value, 1, "plus", "\(what) later")
        }
        .padding(.vertical, 2)
        .background(Theme.card, in: RoundedRectangle(cornerRadius: Theme.corner, style: .continuous))
        .dynamicTypeSize(...DynamicTypeSize.accessibility1)
    }

    private func step(_ value: Binding<Int>, _ by: Int, _ icon: String, _ says: String) -> some View {
        Button { value.wrappedValue += by } label: {
            Image(systemName: icon).font(.headline).foregroundStyle(Theme.shared.accent).frame(width: 44, height: 44).contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .buttonRepeatBehavior(.enabled)
        .accessibilityLabel(says)
    }

    private var shift: Int { days * 1440 + hours * 60 }

    private var preview: some View {
        VStack(spacing: 0) {
            ForEach(Array(ends.enumerated()), id: \.offset) { i, end in
                if i > 0 { CardDivider(inset: 14) }
                HStack(alignment: .firstTextBaseline, spacing: 12) {
                    Text(end.0).font(.footnote).foregroundStyle(Theme.muted).frame(minWidth: 34, alignment: .leading)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(Self.say(end.1)).font(.footnote).foregroundStyle(Theme.muted)
                        Text(Self.say(end.1.addingTimeInterval(Double(shift) * 60))).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                    }
                    .fixedSize(horizontal: false, vertical: true)
                }
                .cardRow()
                .accessibilityElement(children: .combine)
            }
        }
        .card(padding: 0)
    }

    private func load() async {
        guard let one else {
            date = ends.first?.1 ?? WallClock.date(moment: Date())
            return
        }
        guard let id = one.number else { return }
        var got: PhotoFacts?
        if let failed = await session.attempt({ got = try await $0.photoFacts(id) }) { return why = failed }
        date = got?.wallClock ?? one.wallClock ?? WallClock.date(moment: Date())
        started = WallClock.text(date)
        facts = got
    }

    private func save() {
        if one == nil, moves {
            guard shift != 0 else { return dismiss() }
            run(PhotoChange(taken: .shift(shift)))
        } else {
            if one != nil, WallClock.text(date) == started { return dismiss() }
            run(PhotoChange(taken: .at(date)))
        }
    }

    private func run(_ change: PhotoChange) {
        guard !busy else { return }
        busy = true
        why = nil
        Task {
            why = await deeds.setDetails(ask, change, with: session, tell)
            busy = false
            if why == nil { dismiss() }
        }
    }
}

private struct PlaceSheet: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    var ask: DetailsAsk
    var deeds: ShotDeeds
    var tell: ShotDeeds.Teller
    @State private var facts: PhotoFacts?
    @State private var picked: (spot: Spot, name: String?)?
    @State private var typed = ""
    /// What the NAS found for what's typed; nil while nothing is typed.
    @State private var found: [Town]?
    @State private var lately = RecentPlaces.kept()
    /// The NAS has its list of town names.
    @State private var ready = true
    @State private var searchFailed: String?
    @State private var camera: MapCameraPosition = .automatic
    /// What the map shows now.
    @State private var shown: MKCoordinateRegion?
    @State private var busy = false
    @State private var why: String?

    private var one: Shot? { ask.shots.count == 1 ? ask.shots.first : nil }
    private var isReady: Bool { one == nil || facts != nil }
    private var byHand: Bool { facts?.photoDetails?.set.contains("place") == true }
    private var pin: Spot? { picked?.spot ?? facts?.spot }

    var body: some View {
        let saving: (() -> Void)? = isReady ? { save() } : nil
        EditSheet(title: one == nil ? of("Place", ask) : "Place", busy: busy, why: why, save: saving) { fields }
            .task { await load() }
            .task(id: typed) { await search() }
    }

    @ViewBuilder private var fields: some View {
        if !isReady {
            if why == nil { ProgressView().frame(maxWidth: .infinity).padding(30) }
        } else {
            EditNote(words: note).accessibilityIdentifier("editPlaceNote")
            if ready {
                HStack(spacing: 8) {
                    Image(systemName: "magnifyingglass").foregroundStyle(Theme.muted).accessibilityHidden(true)
                    TextField("Search for a town", text: $typed)
                        .textFieldStyle(.plain)
                        .autocorrectionDisabled()
                        .submitLabel(.search)
                        .accessibilityIdentifier("editTown")
                }
                .padding(.horizontal, 12)
                .frame(minHeight: 44)
                .background(Theme.field, in: RoundedRectangle(cornerRadius: Theme.corner, style: .continuous))
            } else {
                EditNote(words: "The list of towns isn't on the NAS yet, so tap the map.")
            }
            chips
            map
            EditNote(words: "Only Nasby's place changes. A file you share or download keeps the camera's.")
            // Words alone, each taking taps 12 points above and below: any closer, and the lower one takes the upper one's
            VStack(alignment: .leading, spacing: 24) {
                if one == nil || (!byHand && facts?.spot != nil) {
                    TextButton("Remove the place") { run(PhotoChange(place: PhotoChange.Place.none)) }
                        .accessibilityIdentifier("editNone")
                }
                if one == nil || byHand {
                    TextButton("Back to the camera's") { run(PhotoChange(place: .camera)) }
                        .accessibilityIdentifier("editBack")
                }
            }
        }
    }

    private var note: String {
        if let picked { return picked.name ?? picked.spot.words }
        guard one != nil else { return "The originals stay as they are." }
        guard let spot = facts?.spot else { return "No place yet" }
        return facts?.named ?? spot.words
    }

    @ViewBuilder private var chips: some View {
        let typing = !typed.trimmingCharacters(in: .whitespaces).isEmpty
        let shown = typing ? found ?? [] : lately
        if !shown.isEmpty {
            Flow(spacing: 8, lineSpacing: 8) {
                ForEach(shown, id: \.self) { town in
                    let two = typing || shown.contains { $0 != town && $0.name == town.name }
                    Button { choose(town) } label: {
                        SearchChip(text: two && !town.whereabouts.isEmpty ? "\(town.name), \(town.whereabouts)" : town.name, on: picked?.spot == town.spot)
                    }
                    .buttonStyle(.plain)
                    .accessibilityAddTraits(picked?.spot == town.spot ? .isSelected : [])
                }
            }
        }
        if typing, let searchFailed {
            EditNote(words: "The towns couldn't be searched: \(searchFailed)")
        } else if typing, ready, found?.isEmpty == true {
            EditNote(words: "No town like that. Tap the map instead.")
        }
    }

    private var map: some View {
        MapReader { proxy in
            Map(position: $camera) {
                if let pin { Marker("", coordinate: CLLocationCoordinate2D(latitude: pin.lat, longitude: pin.lon)).tint(Theme.shared.accent) }
            }
            .onTapGesture { point in
                if let at = proxy.convert(point, from: .local) { tap(at) }
            }
            .onMapCameraChange { shown = $0.region }
        }
        // As much of the sheet as the rest leaves room for. A Mac's sheet is low, and what's under a taller map
        // would be out of sight with no bar to say so
        #if os(macOS)
        .frame(height: 170)
        #else
        .containerRelativeFrame(.vertical) { height, _ in max(220, height * 0.68) }
        #endif
        .clipShape(RoundedRectangle(cornerRadius: Theme.corner, style: .continuous))
        .accessibilityLabel("Map: tap to set the place")
        .accessibilityAction(named: "Set the place at the middle") { if let shown { tap(shown.center) } }
        .accessibilityIdentifier("editMap")
    }

    private func look(at spot: Spot) {
        camera = .region(MKCoordinateRegion(center: CLLocationCoordinate2D(latitude: spot.lat, longitude: spot.lon), latitudinalMeters: 12_000, longitudinalMeters: 12_000))
    }

    private func choose(_ town: Town) {
        Keyboard.away()
        picked = (town.spot, town.name)
        look(at: town.spot)
    }

    private func tap(_ at: CLLocationCoordinate2D) {
        Keyboard.away()
        // Five places are a meter, and a map that went round the world gives its longitude again from the start
        var lon = (at.longitude + 180).truncatingRemainder(dividingBy: 360)
        if lon < 0 { lon += 360 }
        let spot = Spot(lat: (at.latitude * 100_000).rounded() / 100_000, lon: ((lon - 180) * 100_000).rounded() / 100_000)
        // Left to itself the map would close right in on the new pin
        if let shown { camera = .region(shown) }
        picked = (spot, nil)
        guard let client = session.client else { return }
        Task {
            if let name = await client.placeName(spot), picked?.spot == spot { picked?.name = name }
        }
    }

    private func load() async {
        guard let one, let id = one.number else { return }
        var got: PhotoFacts?
        if let failed = await session.attempt({ got = try await $0.photoFacts(id) }) { return why = failed }
        if let spot = got?.spot { look(at: spot) }
        facts = got
    }

    private func search() async {
        let q = typed.trimmingCharacters(in: .whitespaces)
        searchFailed = nil
        // Not with every letter
        if !q.isEmpty, (try? await Task.sleep(for: .milliseconds(200))) == nil { return }
        guard let client = session.client else { return }
        do {
            let got = try await client.towns(q)
            guard !Task.isCancelled else { return }
            ready = got.ready
            found = q.isEmpty ? nil : got.towns
        } catch is CancellationError {
        } catch {
            // Said when somebody searches, not on opening
            if !q.isEmpty, !Task.isCancelled { (found, searchFailed) = ([], error.localizedDescription) }
        }
    }

    private func save() {
        guard let picked else { return dismiss() }
        run(PhotoChange(place: .at(picked.spot)), at: picked.spot, name: picked.name)
    }

    private func run(_ change: PhotoChange, at spot: Spot? = nil, name: String? = nil) {
        guard !busy else { return }
        busy = true
        why = nil
        Task {
            var name = name
            if name == nil, let spot { name = await session.client?.placeName(spot) }
            why = await deeds.setDetails(ask, change, place: name, with: session, tell)
            busy = false
            guard why == nil else { return }
            if let spot, let name { RecentPlaces.keep(Town(name: name, lat: spot.lat, lon: spot.lon)) }
            dismiss()
        }
    }
}

private struct RatingSheet: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    var ask: DetailsAsk
    var deeds: ShotDeeds
    var tell: ShotDeeds.Teller
    @State private var busy = false
    @State private var why: String?

    var body: some View {
        EditSheet(title: "Rating for \(ShotDeeds.counted(ask.shots))", busy: busy, why: why) {
            EditNote(words: "Everybody who sees the photo sees its stars.")
            StarRow(stars: 0) { run($0) }.frame(maxWidth: .infinity)
            TextButton("No stars") { run(0) }.frame(maxWidth: .infinity).accessibilityIdentifier("editNone")
        }
    }

    private func run(_ stars: Int) {
        guard !busy else { return }
        busy = true
        why = nil
        Task {
            why = await deeds.setDetails(ask, PhotoChange(rating: stars), with: session, tell)
            busy = false
            if why == nil { dismiss() }
        }
    }
}

/// A person's birthday, which their page asks for.
struct BirthdaySheet: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    var person: Int
    var birthday: String?
    /// Told what it is now, once the NAS has taken it.
    var done: (String?) -> Void
    @State private var day = Date()
    @State private var busy = false
    @State private var why: String?

    var body: some View {
        EditSheet(title: "Birthday", busy: busy, why: why, save: { save(Dates.dayText(day, in: WallClock.utc)) }) {
            VStack(spacing: 0) {
                DatePicker("Birthday", selection: $day, in: WallClock.calendar.date(from: DateComponents(year: 1800))!...WallClock.date(moment: Date()),
                           displayedComponents: .date)
                    .environment(\.timeZone, WallClock.utc)
                    .cardRow()
            }
            .card(padding: 0)
            EditNote(words: "Their photos then show how old they were.")
            if birthday != nil {
                TextButton("Remove the birthday") { save(nil) }.accessibilityIdentifier("birthdayNone")
            }
        }
        .presentationDetents([.medium])
        .onAppear {
            day = birthday.flatMap { Dates.day($0, in: WallClock.utc) } ?? WallClock.date(moment: Date())
        }
    }

    private func save(_ text: String?) {
        guard !busy else { return }
        busy = true
        why = nil
        let person = person
        Task {
            why = await session.attempt { try await $0.setBirthday(person: person, text) }
            busy = false
            guard why == nil else { return }
            done(text)
            dismiss()
        }
    }
}
