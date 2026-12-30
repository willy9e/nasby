import CryptoKit
import Foundation
import Security

/// What the app and its notification extension need to read an alert. The NAS encrypts it for this
/// one phone, so neither the relay nor Apple can read it (AES-256-GCM, see the NAS's push.py).
enum Push {
    struct Alert: Decodable, Sendable, Equatable {
        var title: String
        var body: String
        /// The web app's page it's about, "#/status", or nothing.
        var path: String?
        var event: String?
    }

    private static let keyName = "push.key"

    /// Where the key is: under the app group, so the extension has it too, and never taken along to another phone.
    static func keychain(service: String = "app.nasby") -> Keychain { Keychain(service: service, group: SharedStore.group, staysHere: true) }

    /// This phone's key, in base64 as the NAS takes it: 32 random bytes, made the first time.
    static func key(in keychain: Keychain) -> String {
        if let kept = keychain.get(keyName) { return kept }
        let made = SymmetricKey(size: .bits256).withUnsafeBytes { Data($0).base64EncodedString() }
        keychain.set(made, for: keyName)
        return made
    }

    static func forgetKey(in keychain: Keychain) { keychain.set(nil, for: keyName) }

    /// What the NAS sent: base64 of the nonce (12 bytes), what's encrypted, and the tag (16). Nil for anything
    /// that isn't that, was changed on the way, or was made for another key.
    static func open(_ data: String, in keychain: Keychain = keychain()) -> Alert? {
        guard let text = keychain.get(keyName), let key = Data(base64Encoded: text), key.count == 32,
              let sealed = Data(base64Encoded: data), let box = try? AES.GCM.SealedBox(combined: sealed),
              let plain = try? AES.GCM.open(box, using: SymmetricKey(data: key)) else { return nil }
        return try? JSONDecoder().decode(Alert.self, from: plain)
    }
}
