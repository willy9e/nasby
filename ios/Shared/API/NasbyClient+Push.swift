import Foundation

/// The phones and browsers of this account that get the NAS's notifications (GET /api/push).
struct PushDevices: Decodable, Sendable, Equatable {
    struct Row: Decodable, Sendable, Identifiable, Equatable {
        var id: Int
        /// "web" or "apns".
        var kind: String
        var name: String
        var createdAt: Date?
        var lastOk: Date?
        var lastError: String?
        /// The one this sign-in registered.
        var here: Bool
    }
    /// Whether the NAS can send to apps at all: its relay may be turned off.
    var relay: Bool
    var devices: [Row]
}

struct PushTest: Decodable, Sendable {
    var ok: Bool
    var message: String
}

extension NasbyClient {
    func push() async throws -> PushDevices { try await get("/api/push") }

    /// The new device's number. `env` is Apple's: "sandbox" for a build made to be worked on.
    func registerPush(token: String, key: String, env: String) async throws -> Int {
        struct Made: Decodable { var id: Int }
        let made: Made = try await call("/api/push", method: "POST", json: ["kind": "apns", "token": token, "key": key, "env": env])
        return made.id
    }

    /// One that's gone already is as good as removed.
    func removePush(_ id: Int) async throws {
        do {
            try await act("/api/push/\(id)", method: "DELETE")
        } catch APIError.notFound {}
    }

    /// The NAS sends to every one of them before it answers.
    func testPush() async throws -> PushTest { try await call("/api/push/test", method: "POST", json: [String: String](), within: 60) }
}
