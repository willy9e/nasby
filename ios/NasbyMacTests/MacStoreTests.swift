import Foundation
import XCTest
@testable import Nasby

/// Where the Mac app keeps what must stay.
@MainActor
final class MacStoreTests: XCTestCase {
    /// macOS empties Caches when the disk fills.
    func testNothingThatMustStayIsInCaches() {
        let caches = FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0].path
        XCTAssertNil(SharedStore.group)
        XCTAssertFalse(SharedStore.container.path.hasPrefix(caches))
        let support = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].path
        XCTAssertTrue(SharedStore.container.path.hasPrefix(support))
    }

    /// There's no place in the Finder to take away first, and signing out mustn't stand waiting for one.
    func testSigningOutDoesntWait() async {
        let app = FakeApp(for: self)
        let session = await app.opened()
        let start = Date()
        await session.signOut()
        XCTAssertEqual(session.phase, .signIn)
        XCTAssertNil(app.keychain.get(Session.tokenKey))
        XCTAssertLessThan(Date().timeIntervalSince(start), 5)
    }
}
