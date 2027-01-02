import XCTest
@testable import Nasby

/// A shared link's numbers: what the NAS sends, and what the app says of it. No server needed.
final class LinkNumbersTests: XCTestCase {
    private let english = Locale(identifier: "en_GB")

    private var calendar: Calendar {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "UTC")!
        return calendar
    }

    private func date(_ text: String) -> Date { Dates.parse(text)! }

    private func stats(last: String, previews: Int = 6) throws -> ShareStats {
        try NasbyClient.decoder.decode(ShareStats.self, from: Data("""
            {"days": [{"day": "2026-12-19", "opens": 2, "downloads": 0}, {"day": "2026-12-20", "opens": 9, "downloads": 4}],
             "sent": 431000000,
             "where": [{"name": "", "n": 22, "code": "DE"}, {"name": "Munich", "n": 3, "code": "DE"}, {"name": "", "n": 6, "rest": true}],
             "came": [{"name": "A link in a mail", "n": 19}], "device": [{"name": "iPhone", "n": 23}],
             "files": [{"name": "Beach day.mov", "n": 5}], "previews": \(previews), "last": \(last), "kept_days": 90}
            """.utf8))
    }

    private func link(_ json: String) throws -> SharedLink { try NasbyClient.decoder.decode(SharedLink.self, from: Data(json.utf8)) }

    func testTheNumbersAreRead() throws {
        let read = try stats(last: #"{"at": "2027-01-01T09:12:00+00:00", "code": "DE", "name": ""}"#)
        XCTAssertEqual(read.days, [.init(day: "2026-12-19", opens: 2, downloads: 0), .init(day: "2026-12-20", opens: 9, downloads: 4)])
        XCTAssertEqual(read.sent, 431_000_000)
        XCTAssertEqual(read.where.last, .init(name: "", n: 6, code: nil, rest: true))
        XCTAssertNil(read.came[0].code)
        XCTAssertNil(read.came[0].rest)
        XCTAssertEqual(read.last?.at, date("2027-01-01T09:12:00+00:00"))
        XCTAssertEqual(read.keptDays, 90)
        XCTAssertNil(try stats(last: "null").last)
    }

    func testLinksAreReadFromOldAndNewNASes() throws {
        let old = try link(#"{"id": 1, "path": "a.pdf", "views": 2, "live": true}"#)
        XCTAssertNil(old.visitors)
        XCTAssertFalse(LinksView.counted([old]))
        XCTAssertNil(LinkWords.summary([old]))
        let new = try link(#"{"id": 1, "path": "a.pdf", "views": 48, "downloads": 14, "visitors": 21, "opens30": 40, "downloads30": 12, "live": true}"#)
        XCTAssertEqual([new.downloads, new.visitors, new.opens30, new.downloads30], [14, 21, 40, 12])
        // From before downloads were counted
        let before = try link(#"{"id": 1, "path": "a.pdf", "views": 48, "downloads": null, "visitors": 21, "live": true}"#)
        XCTAssertNil(before.downloads)
        XCTAssertTrue(LinksView.counted([before]))
        XCTAssertEqual(LinksView.detail(before), "opened 48 times · a.pdf")
    }

    func testARowSaysOpensDownloadsAndVisitors() {
        var link = SharedLink(id: 1, path: "Trip", views: 48, live: true, downloads: 14, visitors: 21)
        XCTAssertEqual(LinksView.detail(link), "48 opens · 14 downloads · 21 visitors · Trip")
        (link.views, link.downloads, link.visitors) = (1, 1, 1)
        XCTAssertEqual(LinksView.detail(link), "1 open · 1 download · 1 visitor · Trip")
        (link.views, link.downloads, link.visitors) = (4, 0, 2)
        XCTAssertEqual(LinksView.detail(link), "4 opens · never downloaded · 2 visitors · Trip")
        link.download = false
        XCTAssertEqual(LinksView.detail(link), "4 opens · 2 visitors · view only · Trip")
        // An older NAS
        XCTAssertEqual(LinksView.detail(SharedLink(id: 2, path: "Trip", views: 4, live: true)), "opened 4 times · Trip")
        // A link from before its downloads and visitors were counted
        XCTAssertEqual(LinksView.detail(SharedLink(id: 3, path: "Trip", views: 7, live: true, visitors: 0)), "opened 7 times · Trip")
    }

    func testTheLineOverTheList() {
        let links = [SharedLink(id: 1, path: "a", live: true, downloads: 3, visitors: 2, opens30: 70, downloads30: 19),
                     SharedLink(id: 2, path: "b", live: true, visitors: 1, opens30: 1, downloads30: 0),
                     SharedLink(id: 3, path: "c", live: false, visitors: 0, opens30: 0, downloads30: 0)]
        XCTAssertEqual(LinkWords.summary(links), "2 on · 71 opens and 19 downloads in the last 30 days")
        XCTAssertEqual(LinkWords.summary([SharedLink(id: 1, path: "a", live: true, visitors: 1, opens30: 1, downloads30: 1)]),
                       "1 on · 1 open and 1 download in the last 30 days")
    }

    func testPlacesAreNamed() throws {
        XCTAssertEqual(LinkWords.place(code: "DE", name: "", locale: english), "Germany")
        XCTAssertEqual(LinkWords.place(code: "DE", name: "Munich", locale: english), "Munich, Germany")
        XCTAssertEqual(LinkWords.place(code: "-", name: "", locale: english), "Your own network")
        XCTAssertEqual(LinkWords.place(code: "", name: "", locale: english), "Not known")
        let read = try stats(last: "null")
        XCTAssertEqual(read.where.map { LinkWords.name($0, isPlace: true, locale: english) }, ["Germany", "Munich, Germany", "Elsewhere"])
        XCTAssertEqual(LinkWords.name(.init(name: "", n: 2, rest: true), isPlace: false), "Others")
        XCTAssertEqual(LinkWords.name(read.came[0], isPlace: false), "A link in a mail")
    }

    func testTheLineUnderTheLists() throws {
        let link = SharedLink(id: 1, path: "a", views: 48, live: true, downloads: 14, visitors: 3)
        let now = date("2027-01-01T20:00:00+00:00")
        func said(_ stats: ShareStats, _ link: SharedLink) -> String {
            LinkWords.footnote(stats, link: link, now: now, calendar: calendar, locale: english)
        }
        XCTAssertEqual(said(try stats(last: #"{"at": "2027-01-01T09:12:00+00:00", "code": "DE", "name": ""}"#), link),
                       "Last opened today at 9:12 from Germany. 6 previews made by chat apps aren't counted.")
        XCTAssertEqual(said(try stats(last: #"{"at": "2026-12-31T18:40:00+00:00", "code": "-", "name": ""}"#, previews: 1), link),
                       "Last opened yesterday at 18:40 from your own network. 1 preview made by a chat app isn't counted.")
        XCTAssertEqual(said(try stats(last: #"{"at": "2027-01-01T09:12:00+00:00", "code": "", "name": ""}"#, previews: 0), link),
                       "Last opened today at 9:12.")
        // The details are gone, the totals aren't: it was opened all the same
        XCTAssertEqual(said(try stats(last: "null", previews: 0), link), "")
        XCTAssertEqual(said(try stats(last: "null", previews: 0), SharedLink(id: 2, path: "b", views: 0, live: true, visitors: 0)),
                       "Nobody has opened it yet.")
    }
}
