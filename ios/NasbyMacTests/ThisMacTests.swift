import Testing
@testable import Nasby

/// What the app calls what it runs on, to the person and to the NAS.
struct ThisMacTests {
    @Test func itIsAMac() {
        #expect(ThisDevice.name == "Mac")
        #expect(NasbyClient.userAgent.hasPrefix("Nasby-iOS/"))
        #expect(NasbyClient.userAgent.hasSuffix(" (Mac)"))
        #expect(SecurityView.device(NasbyClient.userAgent) == "Nasby on a Mac")
    }
}
