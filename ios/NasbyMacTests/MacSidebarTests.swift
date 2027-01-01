import Foundation
import Testing
@testable import Nasby

/// The sidebar lists the rows of the web app's menu: what that reaches from inside a page has no row of its own.
@MainActor
struct MacSidebarTests {
    private func config(_ me: String, version: String = "0.42.0") throws -> ServerConfig {
        try NasbyClient.decoder.decode(ServerConfig.self, from: Data(#"{"version": "\#(version)", "inbox": "Inbox", "immich": false, "addons": [], "categories": [], "thumb_exts": [], "me": \#(me)}"#.utf8))
    }

    private func owner() throws -> ServerConfig { try config(#"{"name": "Sam", "role": "owner", "owner": true}"#) }

    private func rows(_ config: ServerConfig, _ plan: MenuPlan = MenuPlan(), merged: Bool = true, hidden: Bool = false) -> [MacNav.Row] {
        MacNav.parts(plan, on: config, added: nil, merged: { _ in merged }, showsHidden: hidden).flatMap(\.rows)
    }

    /// Every page a row or a line under it leads to.
    private func places(_ rows: [MacNav.Row]) -> [SidePlace] {
        rows.flatMap { $0.subs.isEmpty ? [$0.place] : $0.subs.map(\.place) }
    }

    @Test func theRowsAreTheWebMenus() throws {
        var plan = MenuPlan()
        plan.headings = true
        let parts = MacNav.parts(plan, on: try owner(), added: nil, merged: { _ in true })
        let titles = Dictionary(uniqueKeysWithValues: parts.map { ($0.id, $0.rows.map(\.title)) })
        #expect(titles["main"] == ["Home", "Coming up", "Review"])
        #expect(titles["organize"] == ["Browse", "Scan", "Clean up", "History"])
        #expect(titles["library"] == ["Photos", "Music", "Movies & books"])
        #expect(titles["addons"] == ["Manage add-ons"])
        #expect(titles["system"] == ["System"])
    }

    @Test func nothingBecomesUnreachable() throws {
        let owner = try owner()
        let reached = places(rows(owner))
        for page: Page in [.rules, .automations, .shared, .offline, .dupes, .similar, .cleanup, .trash, .recycle, .activity, .map, .people, .albums,
                           .tasks, .apps, .analytics, .status] {
            #expect(reached.contains(.page(page)), "\(page)")
        }
        let cleanUp = try #require(rows(owner).first { $0.title == "Clean up" })
        #expect(cleanUp.subs.map(\.title) == ["Duplicates", "Similar photos", "Clean up", "Trash", "Recycle bin"])
        // Lit while any page of its own is open
        #expect(cleanUp.holds(.page(.trash)) && !cleanUp.holds(.home))
    }

    /// Videos are on the Photos page, as on the web, whichever way the NAS's owner has them.
    @Test(arguments: ["together", "separate"]) func thereIsNoVideosRow(_ tabs: String) throws {
        let config = try NasbyClient.decoder.decode(ServerConfig.self, from: Data(#"{"version": "0.53.0", "inbox": "Inbox", "immich": false, "addons": [], "categories": [], "thumb_exts": [], "media_tabs": "\#(tabs)", "me": {"name": "Sam", "role": "owner", "owner": true}}"#.utf8))
        for merged in [true, false] {
            let shown = rows(config, merged: merged)
            #expect(shown.contains { $0.holds(.page(.photos)) })
            #expect(!shown.contains { $0.title == "Videos" || $0.subs.contains { $0.title == "Videos" } })
        }
    }

    /// The menu of the button at the top right: the web's rows, in its order.
    @Test func theAccountsMenuIsTheWebs() throws {
        func titles(_ config: ServerConfig?, _ sends: Bool) -> [String] { MacAccountRow.rows(for: config?.me, sendsToDevices: sends).map(\.title) }
        #expect(titles(try owner(), true) == ["Settings", "Your account", "Appearance", "Sign out"])
        let mira = try config(#"{"name": "Mira", "role": "editor", "owner": false, "folders": ["Photos"], "rights": ["add"], "level": "contributor"}"#)
        #expect(titles(mira, true) == ["Your account", "Notifications", "Appearance", "Sign out"])
        // A NAS that sends nothing to devices has no such page in the Mac's Settings
        #expect(titles(mira, false) == ["Your account", "Appearance", "Sign out"])
        #expect(titles(nil, false) == ["Settings", "Your account", "Appearance", "Sign out"])
    }

    @Test(arguments: [
        #"{"name": "Tax helper", "role": "viewer", "owner": false, "folders": ["Documents"], "rights": [], "level": "viewer"}"#,
        #"{"name": "Mira", "role": "editor", "owner": false, "folders": ["Photos", "House"], "rights": ["add", "organize"], "level": "contributor"}"#,
    ])
    func somebodyKeptToFoldersGetsNoPageOfWhoeverRunsIt(_ me: String) throws {
        let config = try config(me)
        let reached = places(rows(config))
        #expect(!reached.contains(.home))
        for place in reached {
            guard case .page(let page) = place else { continue }
            #expect(page.isOpen(to: config.me), "\(page)")
            #expect(![.photos, .map, .people, .music, .due, .cleanup, .tasks, .status, .analytics, .pools, .apps, .importing, .addons].contains(page), "\(page)")
        }
    }

    @Test func orderHidingHeadingsAndSharingAreTheMenus() throws {
        let owner = try owner()
        var plan = MenuPlan()
        plan.headings = false
        plan.order = ["history", "browse"]
        plan.hidden = ["review"]
        let shown = rows(owner, plan)
        #expect(Array(shown.prefix(2).map(\.title)) == ["History", "Browse"])
        // With Review hidden, the two it shared its row with still share one
        #expect(places(shown).contains(.page(.rules)) && !places(shown).contains(.page(.review)))
        #expect(places(rows(owner, plan, hidden: true)).contains(.page(.review)))
        #expect(rows(owner, merged: false).allSatisfy { $0.subs.isEmpty })
        #expect(rows(owner, merged: false).contains { $0.place == .page(.dupes) })
    }

    @Test func theArrowKeysWalkTheRowsAndWhatIsUnderTheLitOne() throws {
        var plan = MenuPlan()
        plan.headings = true
        let parts = MacNav.parts(plan, on: try owner(), added: nil, merged: { _ in true })
        #expect(MacNav.walk(parts, from: .home, folded: [], by: 1) == .page(.due))
        #expect(MacNav.walk(parts, from: .page(.files), folded: [], by: 1) == .page(.shared))
        #expect(MacNav.walk(parts, from: .home, folded: [], by: -1) == nil)
    }

    @Test func settingsListsTheNASsPagesToWhoeverRunsItAlone() throws {
        let mira = try config(#"{"name": "Mira", "role": "editor", "owner": false, "folders": ["Photos"], "rights": ["add"], "level": "contributor"}"#)
        #expect(MacSettingsPage.list(for: mira.me).flatMap(\.rows).map(\.spot) == [.personalize, .account])
        // Notifications is everybody's where the NAS sends to devices, and whoever runs an older one has its alerts there
        #expect(MacSettingsPage.list(for: mira.me, sendsToDevices: true).flatMap(\.rows).map(\.spot) == [.personalize, .notifications, .account])
        let all = MacSettingsPage.list(for: try owner().me).flatMap(\.rows).map(\.spot)
        #expect(all.contains(.notifications))
        #expect(all.contains(.group("drives")) && all.contains(.group("updates")) && all.contains(.addons))
    }

    @Test func theSettingsWordStillOpensItsPart() {
        #expect(MacSettingsSpot(named: "account") == .account)
        #expect(MacSettingsSpot(named: "options") == .personalize)
        #expect(MacSettingsSpot(named: "nas") == .group("drives"))
    }

    @Test func homeHasTheAccountsCardsAsTheWebDoes() {
        #expect(MacHomeCards.shown(order: ["recent", "storage", "photos"], hidden: ["due"]) == [.recent, .storage, .review, .addons])
    }
}
