import Foundation

// What Photos is filtered by besides All, Photos and Videos: stars, place, camera and lens (app/nasby/routes/photos.py).

extension ServerConfig {
    /// The NAS can filter its own photos. One from before this offers none of it.
    var filtersPhotos: Bool { photoFilters == true }
}

struct PhotoFilter: Hashable, Sendable {
    /// That many stars and up; 0 is any.
    var rating = 0
    var camera = ""
    var lens = ""
    /// What the NAS is sent for a place, which isn't what it's called.
    var place = ""
    var placeName = ""

    var isOn: Bool { rating > 0 || !camera.isEmpty || !lens.isEmpty || !place.isEmpty }

    var params: [String: String] {
        var out: [String: String] = [:]
        if rating > 0 { out["rating"] = String(rating) }
        if !camera.isEmpty { out["camera"] = camera }
        if !lens.isEmpty { out["lens"] = lens }
        if !place.isEmpty { out["place"] = place }
        return out
    }

    /// Each one that's on, as it's called.
    var words: [String] {
        var out: [String] = []
        if rating > 0 { out.append("\(rating)\(rating < 5 ? "+" : "") star\(rating == 1 ? "" : "s")") }
        if !place.isEmpty { out.append(placeName.isEmpty ? place : placeName) }
        out += [camera, lens].filter { !$0.isEmpty }
        return out
    }

    /// For the one line under a page's name, which has no room for a list.
    var inShort: String { inShort(tight: false) }

    /// `tight`: beside a folded Duo's clock a word longer than the month's name pushes the switch under the menu.
    func inShort(tight: Bool) -> String {
        let words = words
        guard words.count == 1, let one = words.first, !(tight && one.count > 9) else {
            return words.isEmpty ? "" : "\(words.count) filter\(words.count == 1 ? "" : "s")"
        }
        return one.count > 16 ? "\(one.prefix(15))…" : one
    }

    /// Without the one that's called this.
    func without(_ word: Int) -> PhotoFilter {
        var out = self
        var on: [WritableKeyPath<PhotoFilter, String>] = []
        if !place.isEmpty { on.append(\.place) }
        if !camera.isEmpty { on.append(\.camera) }
        if !lens.isEmpty { on.append(\.lens) }
        let first = rating > 0 ? 1 : 0
        if word < first {
            out.rating = 0
        } else if on.indices.contains(word - first) {
            out[keyPath: on[word - first]] = ""
        }
        return out
    }
}

/// What there is to choose from among the photos that are shown, most frequent first.
struct PhotoChoices: Decodable, Sendable, Hashable {
    struct Named: Decodable, Sendable, Hashable {
        var name: String
        var count: Int
    }
    struct Place: Decodable, Sendable, Hashable {
        var name: String
        var value: String
        var count: Int
    }
    var ratings: [String: Int]
    var places: [Place]
    var cameras: [Named]
    var lenses: [Named]

    var rated: Bool { ratings.values.contains { $0 > 0 } }
    var isAny: Bool { rated || !places.isEmpty || !cameras.isEmpty || !lenses.isEmpty }
}

extension NasbyClient {
    func photoChoices(_ feed: PhotoFeed) async throws -> PhotoChoices {
        var params = feed.filter.params
        params["screenshots"] = feed.screenshots ? "1" : "0"
        if !feed.exclude.isEmpty { params["exclude"] = feed.exclude.joined(separator: ",") }
        if !feed.kind.isEmpty { params["kind"] = feed.kind }
        if feed.favorites { params["favorites"] = "1" }
        if feed.archived { params["archived"] = "1" }
        return try await get("/api/photos/filters", params)
    }
}
