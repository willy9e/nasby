import AuthenticationServices
import CryptoKit
import Foundation

/// Signing in with another service (Google, Authentik…). The app opens the NAS's page for it in the system's own sheet, so it
/// never sees that password, and gets back a code that only it can use: whoever began has a proof that never left the app,
/// and only its SHA-256 was shown (RFC 7636). The NAS's side is oidc.py.
enum ServiceSignIn {
    /// The apps' own address, "nasby://signin". The sheet hands it back to whoever opened it: none is declared.
    static let scheme = "nasby"

    /// Why it didn't work, in words fit to show.
    struct Trouble: LocalizedError, Equatable {
        var words: String
        var errorDescription: String? { words }
    }

    /// What the button is called after. Nil without one: then there's no button. A Nasby without a password wants that first.
    static func offered(by auth: AuthState?) -> String? {
        guard let auth, !auth.needsPassword, let name = auth.service, !name.isEmpty else { return nil }
        return name
    }

    /// 43 characters that nobody can guess.
    static func proof() -> String {
        var random = SystemRandomNumberGenerator()
        return text(Data((0..<32).map { _ in UInt8.random(in: .min ... .max, using: &random) }))
    }

    static func challenge(for proof: String) -> String { text(Data(SHA256.hash(data: Data(proof.utf8)))) }

    /// base64url without padding.
    private static func text(_ data: Data) -> String {
        data.base64EncodedString().replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_").replacingOccurrences(of: "=", with: "")
    }

    /// Where the sheet begins. The NAS sends on to the address it was set up with, and from there to the service.
    static func page(at nas: NasbyClient, proof: String) -> URL { nas.url("/api/signin/go", ["app": challenge(for: proof)]) }

    /// The code in the address the sheet ended at. Anything but the app's own address with one code is no answer.
    static func code(in back: URL) throws -> String {
        let parts = URLComponents(url: back, resolvingAgainstBaseURL: false)
        let asked = parts?.queryItems ?? []
        guard parts?.scheme?.lowercased() == scheme, parts?.host == "signin", parts?.path.isEmpty == true, asked.count == 1,
              let value = asked[0].value, !value.isEmpty else { throw ServiceRefusal(word: "refused") }
        if asked[0].name == "error" { throw ServiceRefusal(word: value) }
        guard asked[0].name == "code" else { throw ServiceRefusal(word: "refused") }
        return value
    }

    /// The web's sentence for each word (login.ts). One that isn't known gets the one for an answer that can't be used.
    static func said(_ word: String, _ name: String) -> String {
        switch word {
        case "unknown": "This \(name) account isn't connected to anybody here. Sign in with your password, then connect it under Your account."
        case "away": "\(name) isn't answering. Your password works as always."
        case "cancelled": "It was cancelled at \(name). Your password works as always."
        case "old": "That took too long, or was begun in another browser. Start again."
        case "wait": "Too many tries. Wait a few minutes, then try again."
        case "off": "Signing in with another service is off. Your password works as always."
        case "in": "Nasby couldn't keep you signed in here. Try again, or use your password."
        default: "\(name)'s answer couldn't be used. Your password works as always."
        }
    }

    /// The sheet gave no address. Closed by the person is no trouble and nothing is said; the rest is.
    static func closed(by error: Error) throws -> URL? {
        if (error as? ASWebAuthenticationSessionError)?.code == .canceledLogin || error is CancellationError { return nil }
        throw Trouble(words: "The sign-in page couldn't be opened. Your password works as always.")
    }
}
