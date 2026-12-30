import Testing
@testable import Nasby

/// A book's place is kept in the NAS's words, so one left on an iPhone opens on the same page here.
struct MacBookTests {
    @Test func aPlaceSavedElsewhereOpensTheSamePage() {
        #expect(Reading.page(place: "12", position: 0.9, done: false, of: 40) == 12)
        #expect(Reading.page(place: nil, position: 0.5, done: false, of: 40) == 20)
        #expect(Reading.page(place: "12", position: 0.3, done: true, of: 40) == 0)
        let spot = Reading.spot(Reading.words(chapter: 3, part: 0.421), chapters: 10)
        #expect(spot.chapter == 3 && spot.part == 0.421)
    }
}
