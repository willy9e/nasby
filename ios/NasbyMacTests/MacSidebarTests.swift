import Foundation
import Testing
@testable import Nasby

/// The sidebar lists the account's menu: no page too many, and none of the iPhone's ways round it.
@MainActor
struct MacSidebarTests {
    private func config(_ me: String, version: String = "0.41.0") throws -> ServerConfig {
        try NasbyClient.decoder.decode(ServerConfig.self, from: Data(#"{"version": "\#(version)", "inbox": "Inbox", "immich": false, "categories": [], "thumb_exts": [], "me": \#(me)}"#.utf8))
    }

    private func pages(_ config: ServerConfig, _ plan: MenuPlan = MenuPlan()) -> [MenuItem] {
        MacSidebar.parts(plan, of: MenuItem.offered(on: config, added: nil)).flatMap(\.items)
    }

    private let runsIt: Set<Page> = [.cleanup, .tasks, .status, .activity, .rules, .automations, .analytics, .pools, .apps, .importing, .addons, .recycle]

    @Test func itHasNoMenuAndNoSettingsAmongItsPages() throws {
        let all = pages(try config(#"{"name": "Sam", "role": "owner", "owner": true}"#))
        #expect(!all.contains(.page(.menu)))
        #expect(!all.contains(.page(.settings)))
        #expect(all.contains(.page(.files)))
    }

    @Test(arguments: [
        #"{"name": "Tax helper", "role": "viewer", "owner": false, "folders": ["Documents"], "rights": [], "level": "viewer"}"#,
        #"{"name": "Mira", "role": "editor", "owner": false, "folders": ["Photos", "House"], "rights": ["add", "organize"], "level": "contributor"}"#,
        #"{"name": "Old", "role": "viewer", "owner": false, "folders": ["Documents"]}"#,
    ])
    func somebodyKeptToFoldersGetsNoPageOfWhoeverRunsIt(_ me: String) throws {
        let config = try config(me, version: me.contains("rights") ? "0.41.0" : "0.26.0")
        for item in pages(config) {
            guard case .page(let page) = item else { continue }
            #expect(!runsIt.contains(page), "\(page)")
            #expect(page.isOpen(to: config.me), "\(page)")
            #expect(![.photos, .map, .people, .music, .due].contains(page), "\(page)")
        }
    }

    @Test func orderHidingAndHeadingsAreTheMenus() throws {
        let owner = try config(#"{"name": "Sam", "role": "owner", "owner": true}"#)
        var plan = MenuPlan()
        plan.headings = false
        plan.addonsApart = false
        plan.order = ["trash", "browse"]
        plan.hidden = ["review"]
        let all = pages(owner, plan)
        // The recycle bin stays behind the Trash it usually follows
        #expect(Array(all.prefix(3)) == [.page(.trash), .page(.recycle), .page(.files)])
        #expect(!all.contains(.page(.review)))
        let shown = MacSidebar.parts(plan, of: MenuItem.offered(on: owner, added: nil), showsHidden: true).flatMap(\.items)
        #expect(shown.contains(.page(.review)))
        var headed = MenuPlan()
        headed.headings = true
        #expect(MacSidebar.parts(headed, of: MenuItem.offered(on: owner, added: nil)).allSatisfy { $0.group != nil })
    }
}
