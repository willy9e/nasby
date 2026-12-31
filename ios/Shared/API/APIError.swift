import Foundation

/// Why a request to Nasby didn't work, with words fit to show.
enum APIError: Error, Equatable, LocalizedError {
    /// 401: the session ended, or there never was one.
    case notSignedIn
    /// 401 from sign-in: the password or name is wrong.
    case wrongPassword(String)
    /// 401 from sign-in: the password is right, and the two-step code is missing or wrong.
    case needsCode(String)
    /// 429: too many wrong passwords from this address.
    case lockedOut(String)
    /// 403: this account may not.
    case notAllowed(String)
    case notFound(String)
    /// Any other reply that isn't a yes.
    case server(status: Int, message: String)
    /// 409 to what the photo backup asks: its folder isn't there any more or is empty (`isGone`), or else
    /// it's on a drive that isn't there just now. A NAS of 0.48.0 doesn't say which, and is `server`.
    case backupFolder(isGone: Bool, message: String)
    /// Nothing answered at that address, or the connection dropped.
    case unreachable(String)
    /// Something answered, and it isn't Nasby (or its reply couldn't be read).
    case notNasby
    /// A Nasby that's older than the app works with (`ServerConfig.oldest`).
    case tooOld

    var errorDescription: String? {
        switch self {
        case .notSignedIn: "Please sign in again."
        case .wrongPassword(let m), .needsCode(let m), .lockedOut(let m), .notAllowed(let m), .notFound(let m): m
        case .server(_, let m), .backupFolder(_, let m): m
        case .unreachable(let m): m
        case .notNasby: "That address answered, but it isn't Nasby."
        case .tooOld: "This Nasby is too old for this app, which needs \(ServerConfig.oldest) or later. Update Nasby on the NAS."
        }
    }
}
