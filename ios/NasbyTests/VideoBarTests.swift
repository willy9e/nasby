import SwiftUI
import XCTest
@testable import Nasby

/// A video that goes on while the app is used: who holds the player while it's in the video bar, what ends it, and
/// that the bar stands where Music's does. No server needed: nothing is played.
@MainActor
final class VideoBarTests: XCTestCase {
    private var now: Watching.Now { Watching.Now.shared }
    private let film = Playable.file(Item(id: 7, path: "Movies/a.mp4", name: "a.mp4", kind: "video"))
    private let other = Playable.file(Item(id: 8, path: "Movies/b.mp4", name: "b.mp4", kind: "video"))

    override func setUp() async throws { reset() }
    override func tearDown() async throws { reset() }

    private func reset() {
        now.close()
        now.trouble = nil
        MusicPlayer.shared.stop()
        MusicPlayer.shared.standAside(false)
    }

    /// A NAS that refuses everything, so nothing goes out.
    private final class Refuses: URLProtocol {
        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}
        override func startLoading() {
            guard let url = request.url, let reply = HTTPURLResponse(url: url, statusCode: 404, httpVersion: "HTTP/1.1", headerFields: nil) else { return }
            client?.urlProtocol(self, didReceive: reply, cacheStoragePolicy: .notAllowed)
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    private func nas() -> NasbyClient {
        let setup = NasbyClient.configuration()
        setup.protocolClasses = [Refuses.self]
        return NasbyClient(base: URL(string: "http://nas:8484")!, token: "abc", session: URLSession(configuration: setup))
    }

    private func song() -> Item { Item(id: 9201, path: "Music/9201.mp3", name: "9201.mp3", kind: "audio") }

    func testShrunkTheVideoGoesOnAndGrownItIsBack() {
        let deck = Watching.Deck()
        now.take(deck, for: film)
        XCTAssertTrue(now.isFull)
        XCTAssertFalse(now.inBar)
        now.shrink()
        XCTAssertFalse(deck.closed)
        XCTAssertTrue(now.inBar)
        XCTAssertNil(now.grown)
        now.grow()
        XCTAssertTrue(now.isFull)
        XCTAssertIdentical(now.grown?.deck, deck)
        XCTAssertEqual(now.grown?.what, film)
    }

    func testAScreenThatGoesEndsTheVideoUnlessItShrank() {
        let deck = Watching.Deck()
        now.take(deck, for: film)
        now.shrink()
        now.left(deck, shrunk: true)
        XCTAssertFalse(deck.closed)
        // Grown again before the screen that shrank had gone: it still ends nothing
        now.grow()
        now.left(deck, shrunk: true)
        XCTAssertFalse(deck.closed)
        now.left(deck, shrunk: false)
        XCTAssertTrue(deck.closed)
        XCTAssertNil(now.deck)
    }

    func testCloseEndsItAndLeavesNothing() {
        let deck = Watching.Deck()
        now.take(deck, for: film)
        now.shrink()
        now.close()
        XCTAssertTrue(deck.closed)
        XCTAssertNil(now.deck)
        XCTAssertNil(now.what)
        XCTAssertNil(now.grown)
        XCTAssertFalse(now.inBar)
        now.close()
    }

    func testAnotherVideoEndsTheFirst() {
        let first = Watching.Deck(), second = Watching.Deck()
        now.take(first, for: film)
        now.shrink()
        now.take(second, for: other)
        XCTAssertTrue(first.closed)
        XCTAssertFalse(second.closed)
        XCTAssertIdentical(now.deck, second)
        // The first one's screen going away is nothing to the second
        now.left(first, shrunk: false)
        XCTAssertFalse(second.closed)
    }

    func testTheSameVideoIsNotBegunTwice() {
        let deck = Watching.Deck()
        now.take(deck, for: film)
        now.shrink()
        XCTAssertIdentical(now.playing(film), deck)
        XCTAssertNil(now.playing(other))
    }

    func testStartingMusicEndsIt() {
        let deck = Watching.Deck()
        now.take(deck, for: film)
        now.shrink()
        MusicPlayer.shared.play([song()], at: 0, from: nas())
        XCTAssertTrue(deck.closed)
        XCTAssertNil(now.deck)
    }

    func testSigningOutEndsIt() async throws {
        let store = try XCTUnwrap(UserDefaults(suiteName: "videobar-tests"))
        store.removePersistentDomain(forName: "videobar-tests")
        let session = Session(signedInTo: nas(), defaults: store)
        let deck = Watching.Deck()
        now.take(deck, for: film)
        now.shrink()
        await session.signOut()
        XCTAssertTrue(deck.closed)
        XCTAssertNil(now.deck)
    }

    /// The NAS goes away, or the video is over: in the bar nothing would say so, so it ends and the app does.
    func testWhatStopsItInTheBarEndsItAndSaysWhy() {
        let deck = Watching.Deck()
        now.take(deck, for: film)
        deck.whenDone?("Your Nasby isn't answering.")
        XCTAssertFalse(deck.closed, "At full size the player says it itself")
        now.shrink()
        deck.whenDone?("Your Nasby isn't answering.")
        XCTAssertTrue(deck.closed)
        XCTAssertEqual(now.trouble, "Your Nasby isn't answering.")
    }
}
