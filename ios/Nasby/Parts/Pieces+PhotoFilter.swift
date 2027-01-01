import SwiftUI

// Photos' filter: the sheet it's chosen in, and on a Mac the chips above the photos, as the web has them.

/// The filter of one page of Photos, with what the sheet shows beside it. A class, so that the sheet follows
/// along while the page behind it is read anew.
@Observable @MainActor final class PhotoFiltering {
    var filter = PhotoFilter()
    var choices: PhotoChoices?
    /// How many are shown, as "28 photos"; empty while that isn't known.
    var shown = ""
    var open = false
    /// Why what can be chosen couldn't be asked for.
    var failed: String?

    /// No entry where there's nothing to filter by, unless a filter is on.
    var offered: Bool { filter.isOn || choices?.isAny == true }

    nonisolated static func count(_ n: Int, kind: String) -> String {
        "\(n.formatted()) \(kind == "videos" ? "video" : "photo")\(n == 1 ? "" : "s")"
    }
}

/// Every choice is applied at once, behind the sheet.
struct PhotoFilterSheet: View {
    @Environment(\.dismiss) private var dismiss
    var model: PhotoFiltering

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) { fields }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, Space.edge)
                    .padding(.vertical, 8)
            }
            .safeAreaInset(edge: .bottom) { foot }
            .background(Theme.bg.ignoresSafeArea())
            .navigationTitle("Filter")
            .navigationBarTitleDisplayMode(.inline)
        }
        // Beside a folded Duo's clock half a sheet showed the stars and places, and little else
        .presentationDetents(Space.shared.isTight ? [.large] : [.medium, .large])
    }

    @ViewBuilder private var fields: some View {
        let filter = model.filter
        if let choices = model.choices {
            if filter.rating > 0 || choices.rated {
                section("Rating") {
                    // Pressed again, it's taken off
                    StarRow(stars: filter.rating) { n in model.filter.rating = model.filter.rating == n ? 0 : n }
                }
            }
            places(choices)
            gear("Camera", choices.cameras, \.camera)
            gear("Lens", choices.lenses, \.lens)
        } else if let failed = model.failed {
            Text("What can be chosen couldn't be asked for: \(failed)").font(.footnote).foregroundStyle(Theme.muted)
        } else {
            ProgressView().frame(maxWidth: .infinity).padding(30)
        }
    }

    /// The six there are most of, and the one that's chosen, also when nothing has it any more.
    private func offered(_ places: [PhotoChoices.Place]) -> [PhotoChoices.Place] {
        var list = Array(places.prefix(6))
        let chosen = model.filter.place
        if !chosen.isEmpty, !list.contains(where: { $0.value == chosen }) {
            list.append(places.first { $0.value == chosen } ?? .init(name: model.filter.placeName, value: chosen, count: 0))
        }
        return list
    }

    @ViewBuilder private func places(_ choices: PhotoChoices) -> some View {
        let list = offered(choices.places)
        if !list.isEmpty {
            section("Place") {
                Flow(spacing: 8, lineSpacing: 8) {
                    ForEach(list, id: \.value) { place in
                        let on = model.filter.place == place.value
                        chip(place.name, on: on) { (model.filter.place, model.filter.placeName) = on ? ("", "") : (place.value, place.name) }
                    }
                }
            }
        }
    }

    @ViewBuilder private func gear(_ title: String, _ all: [PhotoChoices.Named], _ key: WritableKeyPath<PhotoFilter, String>) -> some View {
        let chosen = model.filter[keyPath: key]
        let list = all.map(\.name) + (chosen.isEmpty || all.contains { $0.name == chosen } ? [] : [chosen])
        if !list.isEmpty {
            section(title) {
                Flow(spacing: 8, lineSpacing: 8) {
                    ForEach(list, id: \.self) { name in
                        chip(name, on: chosen == name) { model.filter[keyPath: key] = chosen == name ? "" : name }
                    }
                }
            }
        }
    }

    private func section(_ title: String, @ViewBuilder _ content: () -> some View) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title).font(.footnote.weight(.semibold)).foregroundStyle(Theme.muted).accessibilityAddTraits(.isHeader)
            content()
        }
    }

    private func chip(_ text: String, on: Bool, _ tap: @escaping () -> Void) -> some View {
        Button(action: tap) { SearchChip(text: text, on: on) }
            .buttonStyle(.plain)
            .accessibilityAddTraits(on ? .isSelected : [])
    }

    private var foot: some View {
        HStack {
            if model.filter.isOn {
                TextButton("Clear") { model.filter = PhotoFilter() }.accessibilityIdentifier("filterClear")
            }
            Spacer()
            Button(model.filter.isOn && !model.shown.isEmpty ? "Show \(model.shown)" : "Done") { dismiss() }
                .buttonStyle(.primary)
                .fixedSize()
                .accessibilityIdentifier("filterShow")
        }
        .padding(.horizontal, Space.edge)
        .padding(.vertical, 10)
        .background(Theme.bg)
    }
}

#if os(macOS)
/// What's on, above the photos, each with its cross.
struct PhotoFilterChips: View {
    var model: PhotoFiltering

    var body: some View {
        Flow(spacing: 8, lineSpacing: 8) {
            ForEach(Array(model.filter.words.enumerated()), id: \.offset) { at, word in
                Button { model.filter = model.filter.without(at) } label: { SearchChip(text: word, removes: true) }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Without \(word)")
            }
        }
        .padding(.vertical, 6)
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}
#endif
