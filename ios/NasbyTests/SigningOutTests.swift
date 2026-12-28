import SwiftUI
import XCTest
@testable import Nasby

/// What's looked for before somebody signs out, and before the place in the Files app is taken away.
@MainActor
final class SigningOutTests: XCTestCase {
    private func until(_ line: UInt = #line, _ isSo: () -> Bool) async {
        for _ in 0..<500 where !isSo() { try? await Task.sleep(for: .milliseconds(20)) }
        XCTAssertTrue(isSo(), "It never came to that", line: line)
    }

    /// A file may have been added in the Files app since the last time, or since the page was opened.
    func testWhatWaitsIsLookedForAtEachTap() async {
        let signingOut = SigningOut()
        var files = 0
        for expected in [nil, "1 waits", "2 wait"] as [String?] {
            signingOut.ask {
                defer { files += 1 }
                return files == 0 ? nil : files == 1 ? "1 waits" : "2 wait"
            }
            await until { signingOut.isAsking }
            XCTAssertEqual(signingOut.found, expected)
            signingOut.isAsking = false
        }
    }

    func testTheQuestionOpensOnceItIsKnownWhatWaits() async {
        let signingOut = SigningOut(), (answers, answer) = AsyncStream.makeStream(of: String.self)
        var looks = 0
        func tap() {
            signingOut.ask {
                looks += 1
                for await said in answers { return said }
                return nil
            }
        }
        tap()
        await until { looks == 1 }
        XCTAssertTrue(signingOut.isLooking)
        XCTAssertFalse(signingOut.isAsking, "There's nothing to say yet")
        XCTAssertTrue(signingOut.isOpen, "The page has to stay for it")
        tap()
        try? await Task.sleep(for: .milliseconds(50))
        XCTAssertEqual(looks, 1, "A second tap looks no second time")
        answer.yield("A file waits.")
        await until { signingOut.isAsking && !signingOut.isLooking }
        XCTAssertEqual(signingOut.found, "A file waits.")
        XCTAssertTrue(signingOut.isOpen)
        signingOut.isAsking = false
        XCTAssertFalse(signingOut.isOpen)
    }

    /// The page was left meanwhile: no question comes up over the next one.
    func testLeavingThePageCallsItOff() async {
        let signingOut = SigningOut(), (answers, answer) = AsyncStream.makeStream(of: String.self)
        signingOut.ask {
            for await said in answers { return said }
            return nil
        }
        signingOut.callOff()
        XCTAssertFalse(signingOut.isOpen)
        answer.yield("A file waits.")
        try? await Task.sleep(for: .milliseconds(100))
        XCTAssertFalse(signingOut.isOpen)
        XCTAssertNil(signingOut.found)
        signingOut.ask { nil }
        await until { signingOut.isAsking }
    }

    /// The wheel takes no room from the words. In the largest text they'd have gone on two lines beside it, short of a letter.
    func testNothingMovesOnTheRowWhileItLooks() async throws {
        for type in [DynamicTypeSize.large, .accessibility5] {
            let signingOut = SigningOut(), session = FakeApp(for: self).closed(at: nil, with: nil)
            let window = try show(UIHostingController(rootView: List { SignOutRow(signingOut: signingOut) }.environment(session).dynamicTypeSize(type)))
            window.frame.size = CGSize(width: 390, height: 844)
            func list(_ view: UIView) -> UICollectionView? { view as? UICollectionView ?? view.subviews.lazy.compactMap(list).first }
            func height() async throws -> CGFloat {
                try await Task.sleep(for: .milliseconds(500))
                return try XCTUnwrap(list(window)?.visibleCells.first).frame.height
            }
            let before = try await height()
            signingOut.ask {
                try? await Task.sleep(for: .seconds(30))
                return nil
            }
            let now = try await height()
            XCTAssertTrue(signingOut.isLooking)
            XCTAssertEqual(now, before, accuracy: 1, "\(type)")
            signingOut.callOff()
        }
    }

    /// Something may be added in the Files app then, and the question only knows what waited before.
    func testNoQuestionStaysOpenWhileTheAppIsPutAway() async throws {
        let signingOut = SigningOut(), session = FakeApp(for: self).closed(at: nil, with: nil)
        func page(_ phase: ScenePhase) -> some View {
            SignOutButton(signingOut: signingOut) { _ in Text("Sign out") }.environment(session).environment(\.scenePhase, phase)
        }
        let host = UIHostingController(rootView: page(.active))
        _ = try show(host)
        for isSlow in [false, true] {
            host.rootView = page(.active)
            signingOut.ask {
                if isSlow { try? await Task.sleep(for: .seconds(30)) }
                return nil
            }
            await until { isSlow ? signingOut.isLooking : signingOut.isAsking }
            host.rootView = page(.inactive)
            try await Task.sleep(for: .milliseconds(200))
            XCTAssertTrue(signingOut.isOpen, "Something has only slid over the app")
            host.rootView = page(.background)
            await until { !signingOut.isOpen }
        }
    }

    /// iOS says when all of it has gone, and may not say anything. Nobody waits for that longer than a few seconds.
    func testNoAnswerFromFilesMeansSomethingMayWait() async {
        var waits = await FilesApp.mayWait(atMost: 5) { false }
        XCTAssertFalse(waits)
        waits = await FilesApp.mayWait(atMost: 5) { true }
        XCTAssertTrue(waits)

        let told = expectation(description: "It's taken for a yes")
        Task {
            // Nothing calls this off either, as with iOS
            let waits = await FilesApp.mayWait(atMost: 0.2) { await withUnsafeContinuation { (_: UnsafeContinuation<Bool, Never>) in } }
            XCTAssertTrue(waits)
            told.fulfill()
        }
        await fulfillment(of: [told], timeout: 2)
    }

    /// While the NAS hasn't answered since the app was opened, nothing has taken up what was kept before.
    func testScansFromBeforeTheAppWasOpenedCountToo() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
        addTeardownBlock { try? FileManager.default.removeItem(at: root) }
        let scans = Scans(root: root), pdf = FileManager.default.temporaryDirectory.appendingPathComponent("\(UUID().uuidString).pdf")
        try Data("scan".utf8).write(to: pdf)
        try scans.keep(pdf, as: Scans.Scan(name: "Lease.pdf", who: "nas owner", signIn: Offline.mark("abc")))
        try scans.keep(Scans.Scan(name: "Draft.pdf", who: "nas owner", signIn: Offline.mark("abc"), draft: ScanDraft(pages: [.init()])))
        let uploads = Uploads(scans: scans)
        XCTAssertEqual(uploads.staying(of: "nas owner", by: "abc"), Uploads.staying(2))
        XCTAssertNil(uploads.staying(of: "nas account Kim", by: "def"), "Somebody else's")
        XCTAssertNil(uploads.staying(of: nil, by: nil))
    }
}
