import Foundation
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
}
