import XCTest
@testable import Nasby

final class LockedTests: XCTestCase {
    /// A change reads what's there and puts something else in its place. Another one in between would be lost.
    func testOfTwoChangesAtOnceNoneIsLost() {
        let counts = Locked<[String: Int]>([:])
        DispatchQueue.concurrentPerform(iterations: 20_000) { n in counts.value[n % 2 == 0 ? "even" : "odd", default: 0] += 1 }
        XCTAssertEqual(counts.value, ["even": 10_000, "odd": 10_000])
    }
}
