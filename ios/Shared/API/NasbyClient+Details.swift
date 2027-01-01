import Foundation

// When and where a photo was taken, its stars and who's how old in it, as they're set by hand (app/nasby/photo_details.py).

extension ServerConfig {
    /// The NAS can change them. One from before this offers none of it.
    var editsPhotos: Bool { photoDetails == true }
}

/// A camera's clock has no zone, so what it read is held and counted in UTC: the same numbers come out on a
/// phone in any zone, and an hour that a zone skips in spring is there like any other.
enum WallClock {
    static let utc = TimeZone(identifier: "UTC")!

    static var calendar: Calendar {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = utc
        return calendar
    }

    private static var local: Calendar {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = .current
        return calendar
    }

    /// What the NAS or a camera wrote: "2024-05-01T10:20:00", or "2024:05:01 10:20:00". One that ends in Z is
    /// a file's date, which is a moment: that's read by this phone's clock.
    static func date(_ text: String?) -> Date? {
        guard var text, text.count >= 16 else { return nil }
        text = text.prefix(10).replacing(":", with: "-") + String(text.dropFirst(10))
        if text.hasSuffix("Z") { return Dates.parse(text).map { Self.date(moment: $0) } }
        if text.count == 16 { text += ":00" }
        return Dates.clock(String(text.prefix(19)), in: utc)
    }

    /// A moment, as the clocks here showed it then. A list's date of a camera's photo is one of these too:
    /// it was read as this phone's time, and gives its numbers back that way.
    static func date(moment: Date) -> Date {
        calendar.date(from: local.dateComponents([.year, .month, .day, .hour, .minute, .second], from: moment)) ?? moment
    }

    /// As the NAS takes it: "2024-05-01T10:20".
    static func text(_ date: Date) -> String {
        let c = calendar.dateComponents([.year, .month, .day, .hour, .minute], from: date)
        return String(format: "%04d-%02d-%02dT%02d:%02d", c.year ?? 0, c.month ?? 0, c.day ?? 0, c.hour ?? 0, c.minute ?? 0)
    }

    /// The same numbers on this phone's clock, for the ways the app writes a day and a time.
    static func here(_ date: Date) -> Date {
        return local.date(from: calendar.dateComponents([.year, .month, .day, .hour, .minute, .second], from: date)) ?? date
    }

    /// How old somebody was on that day: nil without a birthday ("2019-05-04"), or before it.
    static func age(born birthday: String?, at day: Date?) -> Int? {
        guard let birthday, let day else { return nil }
        let b = birthday.split(separator: "-").compactMap { Int($0) }
        guard b.count == 3 else { return nil }
        let d = calendar.dateComponents([.year, .month, .day], from: day)
        let age = (d.year ?? 0) - b[0] - ((d.month ?? 0, d.day ?? 0) < (b[1], b[2]) ? 1 : 0)
        return age >= 0 ? age : nil
    }
}

/// A place on the ground.
struct Spot: Codable, Sendable, Hashable {
    var lat: Double
    var lon: Double

    var words: String { String(format: "%.4f, %.4f", lat, lon) }
}

/// A town from the NAS's own list of names.
struct Town: Codable, Sendable, Hashable {
    var name: String
    var region: String?
    var country: String?
    var lat: Double
    var lon: Double

    var spot: Spot { Spot(lat: lat, lon: lon) }
    /// Which of two with one name it is.
    var whereabouts: String { [region, country].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: ", ") }
}

/// In a photo's details: what somebody set by hand, and what the file says itself.
struct SetByHand: Decodable, Sendable, Equatable {
    struct Own: Decodable, Sendable, Equatable {
        var taken: String?
        var place: Spot?
        var rating: Int?
    }

    var set: [String]
    var file: Own
}

/// What's asked of some photos. Only what's named changes.
struct PhotoChange: Sendable, Equatable {
    enum Taken: Sendable, Equatable {
        /// The same time for all.
        case at(Date)
        /// Each by so many minutes.
        case shift(Int)
        case camera
    }
    enum Place: Sendable, Equatable {
        case at(Spot)
        case none
        case camera
    }

    enum Field: String, Sendable { case taken, place, rating }

    var taken: Taken?
    var place: Place?
    var rating: Int?

    var field: Field { taken != nil ? .taken : place != nil ? .place : .rating }

    var body: [String: J] {
        var out: [String: J] = [:]
        switch taken {
        case .at(let date): out["taken"] = .s(WallClock.text(date))
        case .shift(let minutes): out["shift"] = .i(minutes)
        case .camera: out["taken"] = .null
        case nil: break
        }
        switch place {
        case .at(let spot): out["place"] = .o(["lat": .d(spot.lat), "lon": .d(spot.lon)])
        case PhotoChange.Place.none?: out["place"] = .b(false)
        case .camera: out["place"] = .null
        case nil: break
        }
        if let rating { out["rating"] = .i(rating) }
        return out
    }
}

/// What a change did. The undo list is sent back as it came: what's absent and what's null mean different things there.
struct PhotosChanged: Decodable, Sendable {
    var ids: [Int]
    var undo: [J]?
}

/// The towns whose names begin so. Not `ready`: the NAS hasn't got its list of towns.
struct Towns: Decodable, Sendable, Equatable {
    var ready: Bool
    var towns: [Town]
}

extension NasbyClient {
    /// The most the NAS takes in one request.
    static let mostChanged = 5000

    func changePhotos(_ ids: [Int], _ change: PhotoChange) async throws -> PhotosChanged {
        var body = change.body
        body["ids"] = .ints(ids)
        return try await ask("/api/photos/details", .o(body))
    }

    func undoPhotos(_ undo: [J]) async throws {
        let _: PhotosChanged = try await ask("/api/photos/details/undo", ["undo": .a(undo)])
    }

    /// A NAS that doesn't know the address yet answers as one whose list isn't there.
    func towns(_ q: String) async throws -> Towns {
        do {
            return try await get("/api/places/towns", ["q": q])
        } catch APIError.notFound, APIError.notAllowed {
            return Towns(ready: false, towns: [])
        }
    }

    /// What the place there is called; nil when the NAS can't say, and the numbers are shown.
    func placeName(_ spot: Spot) async -> String? {
        struct Called: Decodable { var name: String? }
        let said: Called? = try? await get("/api/places/at", ["lat": String(spot.lat), "lon": String(spot.lon)])
        return said?.name
    }

    /// Their birthday ("2019-05-04"), or none.
    func setBirthday(person id: Int, _ day: String?) async throws {
        try await act("/api/people/\(id)", method: "PUT", ["birthday": day.map { .s($0) } ?? .null])
    }
}
