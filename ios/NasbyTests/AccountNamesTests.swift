import XCTest
@testable import Nasby

/// From 0.27.0 on somebody is shown by a name of their own choosing. What this iPhone keeps for them stays theirs whatever they
/// choose, and doesn't become somebody else's who chooses it.
@MainActor
final class AccountNamesTests: XCTestCase {
    private func me(_ json: String) throws -> Me {
        try NasbyClient.decoder.decode(Me.self, from: Data(#"{"role": "editor", "folders": [], \#(json)}"#.utf8))
    }

    func testAPersonIsKnownByTheNameTheySignInWith() throws {
        let mira = try me(#""name": "mira", "login": "mira", "owner": false"#)
        XCTAssertEqual(mira.key, "account mira")
        XCTAssertEqual(try me(#""name": "Mira Vale", "login": "mira", "owner": false"#).key, mira.key, "she's shown by another name now")
        XCTAssertEqual(try me(#""name": "mira", "owner": false"#).key, mira.key, "as a NAS up to 0.26.0 tells it")
        XCTAssertNotEqual(try me(#""name": "mira", "login": "ben", "owner": false"#).key, mira.key, "Ben calls himself what she signs in with")
    }

    /// The NAS calls its owner "Owner" until they've said who they are, and an account can be called that as well.
    func testTheOwnerIsTheOwnerWhateverTheirName() throws {
        let owner = try me(#""name": "Owner", "owner": true"#)
        XCTAssertEqual(try me(#""name": "Mira Vale", "login": "mira", "owner": true, "needs_profile": false"#).key, owner.key)
        for name in ["Owner", "owner"] {
            XCTAssertNotEqual(try me(#""name": "\#(name)", "owner": false"#).key, owner.key)
            XCTAssertNotEqual(try me(#""name": "\#(name)", "login": "ben", "owner": false"#).key, owner.key)
        }
    }

    /// Signed out, shown by another name since, and back in: with a sign-in that's new there's only the name to go by.
    func testKeptFilesAreThereAfterANewNameAndANewSignIn() throws {
        let base = FileManager.default.temporaryDirectory.appendingPathComponent("names-" + UUID().uuidString)
        addTeardownBlock { try? FileManager.default.removeItem(at: base) }
        let shelf = base.appendingPathComponent("nas-1"), place = shelf.appendingPathComponent("1-1")
        try FileManager.default.createDirectory(at: place, withIntermediateDirectories: true)
        try Data("abc".utf8).write(to: place.appendingPathComponent("Lease.pdf"))
        let item = try NasbyClient.decoder.decode(Item.self, from: Data(#"{"id": 1, "path": "Lease.pdf", "name": "Lease.pdf", "ext": "pdf", "kind": "document", "size": 3}"#.utf8))
        try JSONEncoder().encode(Offline.Shelf(who: "account mira", signIn: Offline.mark("one"),
                                               files: [Offline.Kept(item: item, name: "Lease.pdf", keeper: "account mira", place: "1-1")]))
            .write(to: shelf.appendingPathComponent("index.json"))
        let offline = Offline(base: base)
        offline.use(shelf: "nas-1", oldName: "")
        XCTAssertEqual(offline.items.map(\.id), [1])

        offline.belong(to: nil, by: nil)
        offline.belong(to: try me(#""name": "Mira Vale", "login": "mira", "owner": false"#), by: "two")
        XCTAssertEqual(offline.items.map(\.id), [1])
        XCTAssertTrue(offline.others.isEmpty, "they'd be offered to be removed as somebody else's")

        offline.belong(to: nil, by: nil)
        offline.belong(to: try me(#""name": "mira", "login": "ben", "owner": false"#), by: "three")
        XCTAssertTrue(offline.items.isEmpty, "Ben calls himself what she signs in with")

        offline.use(shelf: "nas-2", oldName: "")
        XCTAssertEqual(["nas-1", "nas-2"].map(offline.hasFiles), [true, false], "Hers are still there, whoever is signed in and wherever")
    }
}
