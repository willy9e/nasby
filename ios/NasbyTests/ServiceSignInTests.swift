import AuthenticationServices
import XCTest
@testable import Nasby

/// Signing in with another service: what the app shows, asks and makes of the answer.
final class ServiceSignInTests: XCTestCase {
    /// The example of RFC 7636, appendix B.
    func testTheChallengeIsTheProofsSHA256() {
        XCTAssertEqual(ServiceSignIn.challenge(for: "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"), "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM")
    }

    func testAProofIsNewEachTimeAndAsTheNASTakesIt() {
        let proofs = (0..<20).map { _ in ServiceSignIn.proof() }
        XCTAssertEqual(Set(proofs).count, 20)
        for proof in proofs {
            XCTAssertNotNil(proof.wholeMatch(of: /[A-Za-z0-9_-]{43}/))
        }
    }

    func testTheSheetOpensTheNASWithTheChallengeAndNeverTheProof() {
        let nas = NasbyClient(base: URL(string: "http://home.lan:8484")!, token: "abc")
        let proof = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
        let page = ServiceSignIn.page(at: nas, proof: proof).absoluteString
        XCTAssertEqual(page, "http://home.lan:8484/api/signin/go?app=E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM")
        XCTAssertFalse(page.contains(proof))
        XCTAssertFalse(page.contains("abc"), "No session in an address")
    }

    private func word(of back: String) -> String? {
        do {
            _ = try ServiceSignIn.code(in: URL(string: back)!)
            return nil
        } catch { return (error as? ServiceRefusal)?.word }
    }

    func testTheCodeOrTheWordIsReadFromTheAppsOwnAddress() throws {
        XCTAssertEqual(try ServiceSignIn.code(in: URL(string: "nasby://signin?code=a-b_C9")!), "a-b_C9")
        for word in ["unknown", "away", "refused", "cancelled", "old", "wait", "off", "in"] {
            XCTAssertEqual(self.word(of: "nasby://signin?error=\(word)"), word)
        }
    }

    func testAnythingElseIsNoAnswer() {
        for back in ["https://signin?code=x", "other://signin?code=x", "nasby://elsewhere?code=x", "nasby://signin/more?code=x", "nasby:signin?code=x",
                     "nasby://signin?code=x&error=off", "nasby://signin?code=x&code=y", "nasby://signin", "nasby://signin?code=", "nasby://signin?session=x"] {
            XCTAssertEqual(word(of: back), "refused", back)
        }
    }

    func testEveryWordHasTheWebsSentence() {
        let said = ["unknown": "This Google account isn't connected to anybody here. Sign in with your password, then connect it under Your account.",
                    "away": "Google isn't answering. Your password works as always.",
                    "refused": "Google's answer couldn't be used. Your password works as always.",
                    "cancelled": "It was cancelled. Your password works as always.",
                    "old": "That took too long, or was begun in another browser. Start again.",
                    "wait": "Too many tries. Wait a few minutes, then try again.",
                    "off": "Signing in with another service is off. Your password works as always.",
                    "in": "Nasby couldn't keep you signed in here. Try again, or use your password."]
        for (word, sentence) in said { XCTAssertEqual(ServiceSignIn.said(word, "Google"), sentence) }
        XCTAssertEqual(ServiceSignIn.said("a word of tomorrow", "Google"), said["refused"])
    }

    func testThereIsAButtonOnlyWhereTheNASSaysThereIsAService() throws {
        func door(_ json: String) throws -> AuthState { try NasbyClient.decode(Data(json.utf8)) }
        XCTAssertNil(ServiceSignIn.offered(by: nil))
        XCTAssertNil(ServiceSignIn.offered(by: try door(#"{"needs_password": false, "accounts": true}"#)), "A NAS that's too old for it")
        XCTAssertNil(ServiceSignIn.offered(by: try door(#"{"needs_password": false, "service": null}"#)))
        XCTAssertNil(ServiceSignIn.offered(by: try door(#"{"needs_password": false, "service": ""}"#)))
        XCTAssertNil(ServiceSignIn.offered(by: try door(#"{"needs_password": true, "service": "Google"}"#)))
        XCTAssertEqual(ServiceSignIn.offered(by: try door(#"{"needs_password": false, "service": "Our door"}"#)), "Our door")
    }

    func testClosingTheSheetIsNoTroubleAndTheRestIs() throws {
        XCTAssertNil(try ServiceSignIn.closed(by: ASWebAuthenticationSessionError(.canceledLogin)))
        XCTAssertNil(try ServiceSignIn.closed(by: CancellationError()))
        XCTAssertThrowsError(try ServiceSignIn.closed(by: ASWebAuthenticationSessionError(.presentationContextInvalid))) {
            XCTAssertEqual($0.localizedDescription, "The sign-in page couldn't be opened. Your password works as always.")
        }
    }
}

/// From the button to the app, against a made-up NAS.
@MainActor
final class ServiceSignInSessionTests: XCTestCase {
    private func atTheDoor(_ app: FakeApp, _ change: (inout FakeNAS.NAS) -> Void = { _ in }) async -> Session {
        var nas = FakeNAS.NAS(people: ["new": FakeNAS.kim], door: #"{"needs_password": false, "accounts": true, "service": "Google"}"#)
        nas.appCodes = ["good": "new"]
        change(&nas)
        FakeNAS.there.value = ["http://home.lan": nas]
        let session = await app.opened(with: nil)
        XCTAssertEqual(session.phase, .signIn)
        await session.refreshAuth()
        FakeNAS.asked.value = []
        return session
    }

    /// The sheet as it goes when somebody says yes: the NAS keeps what was shown of the proof, and sends back a code.
    private func yes(_ code: String = "good") -> @MainActor (URL) async throws -> URL? {
        { page in
            let shown = URLComponents(url: page, resolvingAgainstBaseURL: false)?.queryItems?.first { $0.name == "app" }?.value
            FakeNAS.there.value["http://home.lan"]?.challenge = shown ?? ""
            return URL(string: "nasby://signin?code=\(code)")
        }
    }

    private func nobodyIsIn(_ session: Session, _ app: FakeApp, line: UInt = #line) {
        XCTAssertEqual(session.phase, .signIn, line: line)
        XCTAssertNil(session.client?.token, line: line)
        XCTAssertNil(app.keychain.get(Session.tokenKey), line: line)
    }

    private func refused(_ work: () async throws -> Void) async -> String? {
        do {
            try await work()
            return nil
        } catch { return error.localizedDescription }
    }

    func testTheCodeBecomesASignInAsAfterAPassword() async throws {
        let app = FakeApp(for: self), session = await atTheDoor(app)
        XCTAssertEqual(session.auth?.service, "Google")
        try await session.signIn(with: "Google", browser: yes())
        XCTAssertEqual(session.phase, .signedIn)
        XCTAssertEqual(session.config?.me.name, "Kim")
        XCTAssertEqual(app.keychain.get(Session.tokenKey), "new")
        #if os(iOS)     // the Mac has no place in a Files app
        await app.files.last?.value         // it's told a moment later
        XCTAssertEqual(app.store.account?.token, "new", "The Files app and the share sheet have it too")
        #endif
        XCTAssertTrue(FakeNAS.asked.value.contains("POST http://home.lan/api/signin/app"))
        XCTAssertFalse(FakeNAS.asked.value.contains { $0.contains("good") || $0.contains("verifier") }, "Neither the code nor the proof is in an address")
    }

    func testClosingTheSheetSaysAndDoesNothing() async throws {
        let app = FakeApp(for: self), session = await atTheDoor(app)
        try await session.signIn(with: "Google") { _ in nil }
        nobodyIsIn(session, app)
        XCTAssertNil(session.notice)
        XCTAssertFalse(FakeNAS.asked.value.contains { $0.contains("/api/signin/app") })
    }

    func testAnErrorWordIsSaidAndNoCodeIsHandedIn() async {
        let app = FakeApp(for: self), session = await atTheDoor(app)
        let said = await refused { try await session.signIn(with: "Google") { _ in URL(string: "nasby://signin?error=unknown") } }
        XCTAssertEqual(said, ServiceSignIn.said("unknown", "Google"))
        nobodyIsIn(session, app)
        XCTAssertFalse(FakeNAS.asked.value.contains { $0.contains("/api/signin/app") })
    }

    /// A code from an earlier try doesn't go with this try's proof, and the NAS says so.
    func testAnAnswerThatBelongsToAnEarlierTryLetsNobodyIn() async {
        let app = FakeApp(for: self), session = await atTheDoor(app)
        let said = await refused { try await session.signIn(with: "Google") { _ in URL(string: "nasby://signin?code=good") } }
        XCTAssertEqual(said, ServiceSignIn.said("old", "Google"))
        nobodyIsIn(session, app)
    }

    func testANASThatStopsAnsweringLetsNobodyInAndSaysSo() async {
        for path in ["/api/signin/app", "/api/config"] {
            let app = FakeApp(for: self), session = await atTheDoor(app) { $0.loses = [path] }
            let said = await refused { try await session.signIn(with: "Google", browser: yes()) }
            XCTAssertNotNil(said, path)
            nobodyIsIn(session, app)
        }
    }

    func testANASThatIsAwayOpensNoSheet() async {
        let app = FakeApp(for: self), session = await atTheDoor(app)
        FakeNAS.there.value = [:]
        var opened = false
        let said = await refused { try await session.signIn(with: "Google") { _ in opened = true; return nil } }
        XCTAssertNotNil(said)
        XCTAssertFalse(opened)
        nobodyIsIn(session, app)
    }

    func testWhoeverWentToTypeAnotherAddressIsNotSignedIn() async throws {
        let app = FakeApp(for: self), session = await atTheDoor(app)
        let go = yes()
        try await session.signIn(with: "Google") { page in
            let back = try await go(page)
            session.changeServer()
            return back
        }
        XCTAssertEqual(session.phase, .connect)
        XCTAssertNil(app.keychain.get(Session.tokenKey))
        XCTAssertFalse(FakeNAS.asked.value.contains { $0.contains("/api/signin/app") })
    }

    /// What waits in the Files app for somebody else is asked about, by the same path as after a password.
    func testWhatWaitsInFilesIsAskedAboutFirst() async {
        var nas = FakeNAS.NAS(people: ["abc": FakeNAS.owner, "new": FakeNAS.kim], door: #"{"needs_password": false, "accounts": true, "service": "Google"}"#)
        nas.appCodes = ["good": "new"]
        FakeNAS.there.value = ["http://home.lan": nas]
        let app = FakeApp(for: self), session = await app.opened()
        XCTAssertEqual(session.phase, .signedIn)
        app.files.somethingWaits = true
        session.ended()
        var guest: Session.Guest?
        do { try await session.signIn(with: "Google", browser: yes()) } catch { guest = error as? Session.Guest }
        XCTAssertNotNil(guest)
        nobodyIsIn(session, app)
        if let guest { await session.goIn(guest) }
        XCTAssertEqual(session.phase, .signedIn)
        XCTAssertEqual(session.config?.me.name, "Kim")
    }
}
