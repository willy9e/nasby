import Foundation
import Testing
@testable import Nasby

/// The card at the foot of the menu says only what the NAS told: an older one gets no blank lines.
struct MacSideFootTests {
    private func side(_ json: String) throws -> Sidebar {
        try NasbyClient.decoder.decode(Sidebar.self, from: Data(json.utf8))
    }

    @Test func anOlderServerHasNoLineForWhatItDoesNotTell() throws {
        let older = try side(#"{"ai_ok": true, "version": "0.26.0", "backup": {"state": "ok", "label": "Backed up"}}"#)
        let lines = SideFootLines.of(side: older, now: nil, version: "0.26.0", isAway: false)
        #expect(lines.disk == nil)
        #expect(lines.busy == nil)
        #expect(lines.backup == SideFootLines.Backup(words: "Backed up", ago: "", isWarn: false, needsSetUp: false))
        #expect(lines.status == "Online")
        #expect(lines.version == "0.26.0")
    }

    @Test func withoutAnAnswerOnlyOnlineAndTheVersionStand() {
        let lines = SideFootLines.of(side: nil, now: nil, version: "0.26.0", isAway: false)
        #expect(lines == SideFootLines(status: "Online", dot: .online, version: "0.26.0"))
    }

    @Test func whatTheNASIsBusyWithAndWhetherItAnswers() throws {
        let now = TasksNow(jobs: [.init(name: "Reading", left: 12)], cpu: nil, mem: nil)
        let off = try side(#"{"ai_ok": false, "version": "0.42.0", "disk": {"used": 5, "total": 10}, "backup": {"state": "off", "label": "Not backed up"}}"#)
        let lines = SideFootLines.of(side: off, now: now, version: nil, isAway: false)
        #expect(lines.disk?.share == 0.5)
        #expect(lines.busy?.words == "Reading · 12 left")
        #expect(lines.backup?.needsSetUp == true)
        #expect(lines.dot == .aiOff)
        #expect(SideFootLines.of(side: off, now: now, version: "0.42.0", isAway: true) == SideFootLines(status: "Can't reach Nasby", dot: .away))
        let hidden = SideFootLines.of(side: off, now: nil, version: nil, isAway: false, showsCard: false)
        #expect(hidden.disk == nil && hidden.backup == nil)
    }
}
