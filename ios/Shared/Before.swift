import Foundation

/// The names from before Nasby was called Nasby. Servers before 0.40.0 know only these, and files made then keep them: the app uses
/// them to talk to such a server and to read such a file, and nowhere else.
enum Before {
    /// The first server that knows the new names.
    static let renamed = "0.40.0"

    static let name = "OneNAS"
    /// In the names of its containers.
    static let containers = "onenas"
    static let userAgent = "OneNAS-iOS"
    /// Sent along with the new name: a NAS reads the one it knows.
    static let cookieName = "onenas_session"
    static let byItself = "X-OneNAS-By-Itself"
    /// Read when the new one isn't there.
    static let state = "X-OneNAS-State"
    /// What the web page's own storage keys start with.
    static let storage = "onenas"
    static let settingsFormat = "onenas-settings"

    /// The new name and the old one.
    static let settings = ["nasby_url": "onenas_url"]
    static let options = ["apps.hide_nasby": "apps.hide_onenas"]

    static func versionsFolder(on version: String?) -> String { isOlder(version) ? ".onenas-versions" : ".nasby-versions" }

    static func resetCommand(on version: String?) -> String {
        "docker compose exec web python -m \(isOlder(version) ? "onenas" : "nasby").reset_password"
    }

    /// A NAS whose version isn't known is taken for a new one.
    private static func isOlder(_ version: String?) -> Bool { version.map { !ServerConfig.isAtLeast($0, renamed) } ?? false }

    /// The file's version, as a settings file made before has it. See `SettingsFilePlan.nasby`.
    struct Made: Decodable {
        var version: J?
        private enum CodingKeys: String, CodingKey { case version = "onenas" }
    }

    /// What the NAS or this iPhone has under old names, under the new ones. Where both are there the new one holds.
    static func renaming<Value>(_ values: [String: Value], _ names: [String: String]) -> [String: Value] {
        var all = values
        for (new, old) in names {
            guard let value = all.removeValue(forKey: old) else { continue }
            if all[new] == nil { all[new] = value }
        }
        return all
    }

    /// The other way, for a NAS that sent the old names.
    static func asOlder<Value>(_ values: [String: Value], _ names: [String: String]) -> [String: Value] {
        Dictionary(uniqueKeysWithValues: values.map { (names[$0.key] ?? $0.key, $0.value) })
    }

    /// Which names the NAS goes by, as it last showed: nil when what it sent has neither.
    static func isOld<Value>(_ values: [String: Value], _ names: [String: String]) -> Bool? {
        if names.values.contains(where: { values[$0] != nil }) { return true }
        return names.keys.contains { values[$0] != nil } ? false : nil
    }
}
