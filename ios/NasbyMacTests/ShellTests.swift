import AppKit
import Testing
@testable import Nasby

/// The Mac app itself: what it's called and that it's shut in.
@MainActor
struct ShellTests {
    @Test func itsName() {
        #expect(Bundle.main.object(forInfoDictionaryKey: "CFBundleName") as? String == "Nasby")
    }

    @Test func itRunsInTheSandbox() {
        #expect(ProcessInfo.processInfo.environment["APP_SANDBOX_CONTAINER_ID"] != nil)
    }

    /// Staying signed in rests on this.
    @Test func thePasswordStaysInTheKeychain() {
        let keychain = Keychain(service: "app.nasby.tests")
        keychain.set("kept", for: "test")
        #expect(keychain.get("test") == "kept")
        keychain.set(nil, for: "test")
        #expect(keychain.get("test") == nil)
    }

    /// Words go to the NAS as typed.
    @Test func quotesStayStraight() {
        ExactWords.shared.begin()
        let field = NSTextView(frame: NSRect(x: 0, y: 0, width: 100, height: 20))
        field.isAutomaticQuoteSubstitutionEnabled = true
        field.isAutomaticDashSubstitutionEnabled = true
        field.string = "a"
        field.setSelectedRange(NSRange(location: 1, length: 0))
        #expect(!field.isAutomaticQuoteSubstitutionEnabled)
        #expect(!field.isAutomaticDashSubstitutionEnabled)
    }
}
