import Foundation
import Testing
@testable import Nasby

/// Import from Immich on the Mac: it's the iPhone's code, read and offered the same.
@MainActor
struct MacImmichImportTests {
    private func status(_ state: String) throws -> ImmichImport {
        try NasbyClient.decoder.decode(ImmichImport.self, from: Data(#"""
        {"connected": "http://nas.local:2283", "accounts": [{"who": "owner", "name": "Owner", "into": "Photos/Imported/Immich"}], "busy": false,
         "status": {"state": "\#(state)", "reason": "you", "who": "owner", "url": "http://192.168.1.20:2283", "total": 3, "copied": 1, "found": 1, "people_here": 2,
                    "key_kept": true, "can_go_on": true, "unknown": 1}}
        """#.utf8))
    }

    @Test func aStoppedOneIsReadAndOffered() throws {
        let now = try status("stopped")
        let said = try #require(now.status)
        #expect(said.canGoOn)
        #expect(said.peopleHere == 2)
        #expect(ImmichImportView.screen(said, showsForm: false) == .stopped)
        #expect(ImmichImportView.title(stopped: said.reason) == "Paused")
        #expect(ImmichImportView.connection(who: "owner", status: said, connected: now.connected, another: false) == .kept("http://192.168.1.20:2283"))
        #expect(ImmichImportView.here(said) == "2 of 3 are here and checked. Nothing is lost, and Nasby goes on where it stopped.")
    }

    @Test func theKeyIsGoneOnceItIsSent() {
        var form = ImmichForm()
        (form.address, form.key) = ("nas.local:2283", "Made-Up-Key")
        #expect(form.take(for: .typed, who: "owner", into: "Photos")["key"] == "Made-Up-Key")
        #expect(form.key == "")
    }
}
