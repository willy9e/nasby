import SwiftUI

/// The sidebar's rows, as the web app's menu has them (router.ts): pages that share an item stand in one row, with
/// the others under it while one of them is open. What the web reaches from inside a page has no row of its own.
enum MacNav {
    struct Sub: Equatable {
        var place: SidePlace
        var title: String
    }

    struct Row: Identifiable, Equatable {
        /// The web app's name for the page it leads to.
        var name: String
        var place: SidePlace
        var title: String
        /// The web app's icon, and the system's where there's none.
        var icon: String?
        var symbol: String
        /// The pages that share the row. None where it's the page's own.
        var subs: [Sub] = []
        /// Where its heading comes from.
        var group: Page.Group
        var id: String { name }

        /// The row is lit while its page, or one that shares it, is open.
        func holds(_ open: SidePlace) -> Bool { place == open || subs.contains { $0.place == open } }
    }

    struct Part: Identifiable, Equatable {
        var group: Page.Group?
        var rows: [Row]
        var id: String { group?.rawValue ?? "" }
        var heading: Page.Group? { group == .main || group == .system && rows.count == 1 ? nil : group }
    }

    /// The web app's menu, in its order. Add-ons' own pages come before the page they're managed on.
    private static let before = ["home", "ask", "deadlines", "review", "rules", "automations", "browse", "shared", "offline", "scan",
                                 "dupes", "similar", "cleanup", "trash", "recycle", "history", "changes",
                                 "photos", "videos", "map", "people", "albums", "music", "library"]
    private static let after = ["addons", "status", "tasks", "apps", "analytics"]
    private static let mergeIcons = ["menu.merge_files": "folder", "menu.merge_photos": "photo", "menu.merge_cleanup": "dupes",
                                     "menu.merge_history": "history", "menu.merge_system": "status", "menu.merge_review": "review"]

    /// The rows for an account. `merged` says whether it has pages share an item, by the option's name.
    static func parts(_ plan: MenuPlan, on config: ServerConfig?, added: [WebPages.Entry]?, merged: (String) -> Bool,
                      showsHidden: Bool = false) -> [Part] {
        let me = config?.me
        let items = MenuItem.offered(on: config, added: added)
        var listed: [String: Row] = [:]
        for item in items {
            let icon: String? = switch item {
            case .page(let page): WebIcon.name(of: page)
            case .addon(let entry): entry.icon
            }
            listed[item.name] = Row(name: item.name, place: SidePlace(item), title: item.title, icon: icon, symbol: item.icon, group: plan.group(of: item))
        }
        // Pages of the web app's that aren't pages of the iPhone's menu
        func put(_ name: String, _ place: SidePlace, _ title: String, _ icon: String, _ symbol: String, _ group: Page.Group) {
            let group = plan.groupOf[name].flatMap(Page.Group.init(saved:)) ?? group
            listed[name] = Row(name: name, place: place, title: title, icon: icon, symbol: symbol, group: group)
        }
        if me?.isLimited != true {
            put("home", .home, "Home", "home", "house", .main)
            if config?.mediaTabs != "together", listed["photos"] != nil { put("videos", .videos, "Videos", "video", "video", .library) }
        }
        if me?.maySomewhere(.add) != false { put("scan", .addon(route: "scan", title: "Scan"), "Scan", "camera", "camera", .organize) }

        let addonPages = items.filter(\.isAddon).map(\.name)
        var rows = (before + addonPages + after).compactMap { listed[$0] }
        if !showsHidden { rows.removeAll { plan.hidden.contains($0.name) } }

        for merge in WebMenu.merges(on: config) where merged(merge.key) {
            let have = merge.names.compactMap { name in rows.first { $0.name == name } }
            // One left on its own keeps its name
            guard have.count > 1, let at = rows.firstIndex(where: { have.contains($0) }) else { continue }
            var one = have[0]
            one.title = merge.title
            one.icon = mergeIcons[merge.key]
            one.subs = have.map { Sub(place: $0.place, title: $0.name == "browse" ? "Browse" : $0.name == "changes" ? "What changed" : $0.title) }
            rows[at] = one
            rows.removeAll { row in row.name != one.name && have.contains { $0.name == row.name } }
        }

        if !plan.order.isEmpty {
            let place = Dictionary(plan.order.enumerated().map { ($1, $0) }) { first, _ in first }
            rows = rows.enumerated().sorted { a, b in
                (place[a.element.name] ?? 1000, a.offset) < (place[b.element.name] ?? 1000, b.offset)
            }.map(\.element)
        }

        let ofAddons: (Row) -> Bool = { addonPages.contains($0.name) || $0.name == "addons" }
        let parts: [Part] = if plan.headings {
            Page.Group.allCases.map { group in Part(group: group, rows: rows.filter { $0.group == group }) }
        } else if plan.addonsApart {
            [Part(rows: rows.filter { !ofAddons($0) }), Part(group: .addons, rows: rows.filter(ofAddons))]
        } else {
            [Part(rows: rows)]
        }
        return parts.filter { !$0.rows.isEmpty }
    }

    /// What's open may be walked through with the arrow keys: each row, and the pages under the lit one.
    static func walk(_ parts: [Part], from open: SidePlace, folded: [String], by step: Int) -> SidePlace? {
        let shown = parts.flatMap { part in
            part.heading.map { folded.contains($0.saved) } == true && !part.rows.contains(where: { $0.holds(open) }) ? [] : part.rows
        }
        let places = shown.flatMap { row in row.holds(open) && !row.subs.isEmpty ? row.subs.map(\.place) : [row.place] }
        guard let at = places.firstIndex(of: open) else { return places.first }
        return places.indices.contains(at + step) ? places[at + step] : nil
    }
}
