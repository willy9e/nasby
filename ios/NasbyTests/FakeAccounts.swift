import Foundation
@testable import Nasby

// Apart from the tests that use it: the Mac's tests use it too.
extension FakeNAS.NAS {
    /// What whoever runs Nasby asks about the accounts and has done with them, by the rules of accounts.py. `path` is what follows "/api/accounts".
    mutating func manage(_ method: String, _ path: [String], _ body: J, isOwners: Bool) -> (status: Int, text: String) {
        typealias Row = [String: J]
        func json(_ what: some Encodable) -> String { String(decoding: (try? JSONEncoder().encode(what)) ?? Data(), as: UTF8.self) }
        func no(_ status: Int, _ why: String) -> (Int, String) { (status, json(["detail": why])) }
        var all = (try? JSONDecoder().decode([Row].self, from: Data(accounts.utf8))) ?? []
        defer { accounts = json(all) }
        guard case .o(let told) = body == .null ? [:] : body else { return no(400, "bad body") }
        let onlyOwners = no(403, "Only the owner can make an Admin, or change one")

        /// Why it can't be like this.
        func trouble(_ row: Row, new: Bool) -> (Int, String)? {
            if told["name"] != nil || new, !(1...40).contains(row["name"]?.text.count ?? 0) { return no(400, "Use a name of 1 to 40 letters, numbers, spaces, dots or dashes") }
            if all.contains(where: { $0["id"] != row["id"] && $0["name"]?.text.lowercased() == row["name"]?.text.lowercased() }) { return no(409, "There's already an account with that name") }
            if let secret = told["password"]?.text, secret.count < 12 { return no(400, "Use at least 12 characters") }
            if new, told["level"] != nil, told["folders"]?.list.isEmpty != false, told["everything"] != true { return no(400, "Say what the account may see: everything, or some folders") }
            if told["folders"]?.list.contains("Nowhere") == true { return no(400, "not a folder in Nasby: Nowhere") }
            return row["level"] == "admin" && !isOwners ? onlyOwners : nil
        }
        /// With what's sent of it. An older app sends the role and the newer the level.
        func with(_ changes: Row, _ row: Row) -> Row {
            var row = row.merging(changes.filter { !["password", "everything"].contains($0.key) }) { $1 }
            if row["display"] == row["name"] { row["display"] = "" }
            return row
        }

        guard let id = path.first.flatMap(Int.init) else {
            guard method == "POST" else { return (200, json(all)) }
            let empty: Row = ["display": "", "role": "viewer", "folders": [], "disabled": false, "ends_on": .null, "ended": false, "twofa": false, "signed_in": 0, "last_login": .null]
            var made = with(told, empty.merging(["id": .i((all.compactMap { $0["id"].map { Int($0.number) } }.max() ?? 1) + 1)]) { $1 })
            if let why = trouble(made, new: true) { return why }
            if makesAsBefore { (made["level"], made["rights"]) = (nil, nil) }
            all.append(made)
            return (200, json(made))
        }
        guard let at = all.firstIndex(where: { $0["id"] == .i(id) }) else { return method == "DELETE" ? (200, #"{"ok": true}"#) : no(404, "no such account") }
        guard isOwners || all[at]["level"] != "admin" else { return onlyOwners }
        let shown = all[at]["display"]?.text, name = all[at]["name"]?.text ?? ""
        switch (method, path.dropFirst().first) {
        case ("GET", "sessions"):
            let count = Int(all[at]["signed_in"]?.number ?? 0)
            return (200, json((0..<count).map { ["id": .s("\($0)"), "ip": "192.168.1.20", "agent": "Safari on Mac", "current": false] as Row }))
        case ("POST", "signout"):
            let count = all[at]["signed_in"] ?? 0
            all[at]["signed_in"] = 0
            return (200, json(["ended": count]))
        case (_, "prefs"):
            var fixed: Row = [:]
            if case .o(let now) = all[at]["fixed"] { fixed = now }
            if method == "PUT", case .o(let new) = told["locked"] {
                fixed = fixed.merging(new) { $1 }.filter { $0.value != .null }
                all[at]["fixed"] = .o(fixed)
            }
            return (200, json(["prefs": .o([:]), "defaults": .o([:]), "locked": .o(fixed), "name": .s(shown?.isEmpty == false ? shown ?? "" : name)] as Row))
        case ("DELETE", nil):
            all.remove(at: at)
            return (200, #"{"ok": true}"#)
        case ("PUT", nil):
            let changed = with(told, all[at])
            if let why = trouble(changed, new: false) { return why }
            all[at] = changed
            if let new = told["name"]?.text, new != name, isStuck {
                return no(409, "The account is \(new) now, but its folder \(homes)/\(name) couldn't be renamed on the NAS yet (Permission denied). Nasby goes on trying.")
            }
            return (200, json(changed))
        default: return no(404, "Not Found")
        }
    }
}
