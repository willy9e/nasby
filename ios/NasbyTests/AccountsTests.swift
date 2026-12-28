import SwiftUI
import XCTest
@testable import Nasby

/// Who gets which pages and settings on a NAS where an account has switches and some are Admins, and what stays the
/// owner's. No server needed.
@MainActor
final class AccountsTests: XCTestCase {
    let every = Right.allCases.map(\.rawValue)
    let owner = Me(name: "Sam", role: "owner", owner: true, home: nil, folders: [], level: "owner", rights: Right.allCases.map(\.rawValue), admin: true)
    let admin = Me(name: "Alex", role: "editor", owner: false, home: "Users/alex", folders: [], level: "admin", rights: Right.allCases.map(\.rawValue), admin: true)
    /// As a NAS without switches tells of an account
    private let older = Me(name: "Ana", role: "editor", owner: false, home: "Users/Ana", folders: [])
    private let olderOwner = Me(name: "Sam", role: "owner", owner: true, home: nil, folders: [])

    private func mira(_ rights: [String], folders: [String] = []) -> Me {
        Me(name: "Mira", role: "viewer", owner: false, home: "Users/mira", folders: folders, level: "viewer", rights: rights, admin: false)
    }

    private func config(_ me: Me, version: String = "0.26.0", addons: String = "[]") throws -> ServerConfig {
        var config = try NasbyClient.decoder.decode(ServerConfig.self, from: Data(#"""
            {"immich": false, "inbox": "Inbox", "categories": [], "thumb_exts": [], "version": "\#(version)", "addons": \#(addons), "me": {"name": "x", "role": "viewer", "owner": false}}
            """#.utf8))
        config.me = me
        return config
    }

    // ---------------------------------------------------------------- the add-ons

    /// An add-on's page takes `addons` and no folder limit. The list's "editor" is one that may organize.
    func testAnAddonsPageTakesItsSwitch() throws {
        // A NAS with switches goes by its own word, whatever it calls itself
        for version in ["0.26.0", "0.27.0"] {
            let nas = try config(admin, version: version)
            for page in ["recipes/12", "properties", "vehicles", "upkeep", "taxes", "trips"] {
                XCTAssertTrue(WebPages.isOpen(page, to: mira(["addons"]), on: nas), page)
                XCTAssertFalse(WebPages.isOpen(page, to: mira(["organize", "ask"]), on: nas), page)
                XCTAssertFalse(WebPages.isOpen(page, to: mira(every, folders: ["House"]), on: nas), page)
                XCTAssertTrue(WebPages.isOpen(page, to: admin, on: nas), page)
            }
            for page in ["bank", "business", "ai", "remote", "binder"] {
                XCTAssertFalse(WebPages.isOpen(page, to: mira(every), on: nas), page)
                XCTAssertTrue(WebPages.isOpen(page, to: admin, on: nas), page)
            }
        }
        let editors = WebPages.Entry(route: "sheets", title: "Sheets", icon: "file", roles: ["editor"])
        let viewers = WebPages.Entry(route: "looks", title: "Looks", icon: "file", roles: ["viewer"])
        let nas = try config(admin)
        XCTAssertTrue(editors.isOpen(to: mira(["addons", "organize"]), on: nas)); XCTAssertFalse(viewers.isOpen(to: mira(["addons", "organize"]), on: nas))
        XCTAssertFalse(editors.isOpen(to: mira(["addons"]), on: nas)); XCTAssertTrue(viewers.isOpen(to: mira(["addons"]), on: nas))
        // Without switches as before: from 0.27.0 on, by the role
        XCTAssertFalse(WebPages.isOpen("recipes", to: older, on: try config(older)))
        XCTAssertTrue(WebPages.isOpen("recipes", to: older, on: try config(older, version: "0.27.0")))
    }

    func testAnAddonsCardAndButtonsGoTheSameWay() throws {
        let addons = #"[{"id": "vehicles", "version": "1"}, {"id": "business", "version": "1"}, {"id": "rentals", "version": "1"}, {"id": "subscriptions", "version": "1"}]"#
        func cards(_ me: Me) throws -> [String] { AddonCard.wanted(on: try config(me, addons: addons), hiding: []) }
        XCTAssertEqual(try cards(admin), ["vehicles", "business", "rentals", "subscriptions"])
        XCTAssertEqual(try cards(mira(["addons"])), ["vehicles", "rentals"])
        XCTAssertEqual(try cards(mira(["organize"])), [], "The NAS refuses the card without the switch")
        XCTAssertEqual(try cards(older), ["vehicles", "rentals"])
        for errand in ItemPieces.Errand.allCases {
            XCTAssertTrue(errand.isOffered(to: admin))
            if errand != .inventory { XCTAssertFalse(errand.isOffered(to: mira(every))); XCTAssertFalse(errand.isOffered(to: older)) }
        }
    }

    /// The web offers the editor to everybody with the add-ons' switch and no folder limit, and the NAS has it save for
    /// who may organize there.
    func testWhoGetsTheDocumentEditor() throws {
        func title(_ me: Me, _ path: String = "House/letter.docx", addons: String = #"[{"id": "docedit"}]"#) throws -> String? {
            let file = Item(id: 5, path: path, name: Upkeep.name(path), ext: Upkeep.ending(path), kind: "document")
            return ItemPieces.editorTitle(for: file, with: try config(me, addons: addons))
        }
        for (who, me) in ["owner": owner, "Admin": admin, "Editor": mira(every)] { XCTAssertEqual(try title(me), "Edit", who) }
        XCTAssertEqual(try title(mira(["addons"])), "Open in editor")
        XCTAssertEqual(try title(mira(["addons"]), "Users/mira/letter.docx"), "Edit", "In its own folder everything goes")
        XCTAssertNil(try title(mira([])))
        XCTAssertNil(try title(mira(["organize"])))
        XCTAssertNil(try title(mira(every, folders: ["House"])))
        // Without switches as before
        XCTAssertEqual(try title(olderOwner), "Edit")
        XCTAssertNil(try title(older))
        // Only with the add-on, and for what it opens
        XCTAssertNil(try title(owner, addons: "[]"))
        XCTAssertNil(try title(owner, "House/porch.jpg"))
    }

    // ---------------------------------------------------------------- the settings

    private func fields(_ groups: [SettingGroup]) -> [SettingField] { groups.flatMap(\.parts).flatMap(\.blocks).flatMap(\.fields) }
    private func isOwners(_ key: String) -> Bool { ["mail_", "smtp_", "offsite_"].contains { key.hasPrefix($0) } }

    func testAnAdminsSettingsAreWithoutTheOwners() {
        XCTAssertEqual(SettingGroup.shown(to: olderOwner).map(\.id), SettingGroup.all.map(\.id))
        XCTAssertEqual(SettingGroup.shown(to: owner).flatMap(\.parts).map(\.id), SettingGroup.all.flatMap(\.parts).map(\.id))
        XCTAssertEqual(SettingGroup.shown(to: nil).map(\.id), SettingGroup.all.map(\.id), "Nothing is held back until the NAS has said who this is")
        XCTAssertEqual(SettingGroup.shown(to: mira(every)).map(\.id), [])
        XCTAssertEqual(SettingGroup.shown(to: older).map(\.id), [])

        let theirs = SettingGroup.shown(to: admin)
        XCTAssertEqual(theirs.map(\.id), SettingGroup.shown(to: owner).map(\.id), "Every page of them is there")
        XCTAssertEqual(theirs.flatMap(\.parts).map(\.id), SettingGroup.all.flatMap(\.parts).map(\.id).filter { $0 != "offsite" })
        XCTAssertEqual(fields(theirs).map(\.key).filter(isOwners), [])
        // Only those are gone
        XCTAssertEqual(Set(fields(theirs).map(\.key)), Set(fields(SettingGroup.all).map(\.key).filter { !isOwners($0) }))
        let web = theirs.flatMap { $0.web + $0.parts.flatMap(\.web) }.map(\.page)
        XCTAssertFalse(web.contains("settings/move")); XCTAssertFalse(web.contains("settings/offsite")); XCTAssertFalse(web.contains("settings/reset"))
        XCTAssertTrue(web.contains("settings/cfgfile")); XCTAssertTrue(web.contains("settings/cloud")); XCTAssertTrue(web.contains("settings/offfiles"))
        // Trying the mail server sends what's in its fields
        XCTAssertFalse(theirs.flatMap(\.parts).flatMap(\.blocks).contains { $0.extra == .mailTest })
        XCTAssertNil(SettingPart.reset.shown(to: admin))
        XCTAssertNotNil(SettingPart.reset.shown(to: owner))
        XCTAssertNotNil(SettingPart.homes.shown(to: admin))
    }

    func testWhatIsSaidWhereTheOwnersSettingsWere() throws {
        let parts = SettingGroup.shown(to: admin).flatMap(\.parts)
        let email = try XCTUnwrap(parts.first { $0.id == "inbox" }?.blocks.first { $0.title == "Email import" })
        XCTAssertEqual(email.fields.map(\.label), ["The owner sets this up: the codes for resetting the owner's password can go through the same account."])
        XCTAssertEqual(email.note, "")
        // Nobody is led to a page they haven't got, or called the owner
        var words: [String] = []
        for group in SettingGroup.shown(to: admin) { words.append(group.note); words += group.web.map(\.detail) }
        for part in parts + [SettingPart.homes.shown(to: admin)].compactMap(\.self) {
            words += [part.note, part.brief ?? ""]
            words += part.web.map(\.title)
            for block in part.blocks {
                words.append(block.note)
                for field in block.fields { words += [field.label, field.note] }
            }
        }
        for one in words {
            XCTAssertFalse(one.contains("Password reset by email"), one)
            XCTAssertFalse(one.contains("you, the owner"), one)
            XCTAssertFalse(one.contains("Your password"), one)
            XCTAssertFalse(one.contains("put a folder back"), one)
        }
        XCTAssertTrue(words.contains { $0.contains("the owner and Admins can") })
    }

    /// Admins see into them too, on a NAS that has any.
    func testWhoSeesIntoHomeFolders() throws {
        for (who, me) in ["the owner": owner, "an Admin": admin] {
            let homes = try XCTUnwrap(SettingPart.homes.shown(to: me))
            XCTAssertEqual(homes.title, "Private folders", who)
            XCTAssertEqual(homes.note, "Each person has a private folder in the folder that's set here (for example Users/Ann). "
                           + "Other people can't see what's in it anywhere in Nasby; the owner and Admins can.", who)
            XCTAssertEqual(homes.blocks.flatMap(\.fields).map { [$0.key, $0.label] }, [["homes_folder", "Folder they're kept in"]], who)
        }
        XCTAssertTrue(SettingPart.homes.note.contains("Other accounts can't see what's in it anywhere in Nasby; you, the owner, can see everything. Everything outside it is shared"))
        XCTAssertEqual(SettingPart.homes.shown(to: olderOwner)?.note, SettingPart.homes.note)

        // Whoever finds it by its name, there or in Search, reads the same
        func found(_ place: SettingPlace?) -> String? {
            guard case .part(let part)? = place else { return nil }
            return part.note
        }
        for me in [owner, admin, olderOwner] {
            let note = SettingPart.homes.shown(to: me)?.note
            XCTAssertEqual(found(SettingHit.all(for: me).first { $0.id == "homes" }?.place), note)
            guard case .setting(let place)? = GoTo.find("home folders", for: try config(me)).first?.place else { return XCTFail("not found in Search") }
            XCTAssertEqual(found(place), note)
        }
        XCTAssertEqual(found(SettingHit.all(for: nil).first { $0.id == "homes" }?.place), SettingPart.homes.note)
    }

    /// The NAS's checks lead to where they're put right, and for three of them that takes the owner.
    func testNobodyIsSentToTheOwnersSettingsForACheck() {
        func check(_ state: String?, _ link: String) -> CheckRow {
            CheckRow(key: "x", name: "Off-site copy", icon: "cloud", state: state, said: "", fix: "", link: link, at: nil)
        }
        for name in ["offsite", "reset", "inbox"] {
            for one in [check("off", "#/settings/\(name)"), check("fail", "#/settings/\(name)")] {
                for me in [owner, olderOwner, nil] {
                    XCTAssertEqual(StatusView.way(from: one, for: me), .setting(name)); XCTAssertEqual(CheckView.way(from: one, for: me), .setting(name))
                    XCTAssertFalse(StatusView.isOwners(one, for: me))
                }
                XCTAssertNil(StatusView.way(from: one, for: admin)); XCTAssertNil(CheckView.way(from: one, for: admin), "Status doesn't help with it either")
                XCTAssertTrue(StatusView.isOwners(one, for: admin))
            }
            // Nobody has anything to set up where it works, or hasn't been looked at
            for state in ["ok", nil] { XCTAssertFalse(StatusView.isOwners(check(state, "#/settings/\(name)"), for: admin)) }
        }
        // The other checks are an Admin's as well
        for link in ["#/settings/alerts", "#/settings/updates", "#/settings/drives", "#/settings/backups", "#/photos", "#/cleanup", "act:dbCompact"] {
            let one = check("warn", link)
            XCTAssertEqual(StatusView.way(from: one, for: admin), StatusView.way(from: one, for: owner), link)
            XCTAssertEqual(CheckView.way(from: one, for: admin), CheckView.way(from: one, for: owner), link)
            XCTAssertFalse(StatusView.isOwners(one, for: admin), link)
        }
    }

    /// After a restore the NAS waits for the owner to finish the move, and an Admin is told whom it takes.
    func testWhoCanEndAHold() {
        func way(_ by: String, _ me: Me?) -> HoldNotice<EmptyView>.Way { HoldNotice<EmptyView>.way(on: Changes.Hold(text: "", by: by), for: me) }
        for me in [owner, olderOwner, nil] { XCTAssertEqual(way("move", me), .move) }
        XCTAssertEqual(way("move", admin), .ownersMove)
        // Any other hold is an Admin's to end as well
        for by in ["changes", "main"] {
            for me in [owner, admin, olderOwner, nil] { XCTAssertEqual(way(by, me), .carryOn, by) }
        }
        for by in ["move", "changes", "main"] {
            for me in [mira(every), older] { XCTAssertEqual(way(by, me), .nothing, by) }
        }
    }

    func testFindASettingFindsOnlyWhatIsShown() throws {
        let theirs = SettingHit.all(for: admin), owners = SettingHit.all(for: owner)
        for me in [olderOwner, nil] { XCTAssertEqual(SettingHit.all(for: me).map(\.id), SettingHit.all.map(\.id)) }
        // The owner of one with switches finds all of it too: the page for the recovery address by "Password reset by email", and the folder by its new name
        XCTAssertEqual(Set(SettingHit.all.map(\.id)).subtracting(owners.map(\.id)), ["web|settings/resetRecovery email address", "homes|homes_folder|Folder for everyone's home folders"])
        XCTAssertEqual(SettingHit.all(for: mira(every)).map(\.id), [])
        XCTAssertEqual(Set(theirs.map(\.id)).count, theirs.count)
        XCTAssertEqual(theirs.map(\.id).filter { ["reset", "offsite"].contains($0) || $0.hasPrefix("reset|") || $0.hasPrefix("offsite|") }, [])
        XCTAssertEqual(theirs.compactMap(\.field).filter(isOwners), [])
        for typed in ["mail server", "smtp", "bucket", "encryption passphrase", "move to a new nas", "forgotten password"] {
            XCTAssertFalse(SettingHit.find(typed, in: SettingHit.all).isEmpty, "\(typed): the owner finds it")
            XCTAssertEqual(SettingHit.find(typed, in: theirs).map(\.label), [], typed)
        }
        // What the owner has on Security, an Admin has on "Your account", and that's where it leads
        for (typed, label) in ["password": "Password", "change password": "Password", "two-step": "Two-step sign-in", "2fa": "Two-step sign-in", "recovery codes": "Two-step sign-in",
                               "passkeys": "Passkeys", "face id": "Passkeys", "signed-in browsers": "Where you're signed in", "devices": "Where you're signed in",
                               "your name": "Your account", "your account": "Your account"] {
            let hit = SettingHit.find(typed, in: theirs).first
            XCTAssertEqual(hit?.label, label, typed)
            XCTAssertEqual(hit?.path, "Your account", typed)
            guard case .me? = hit?.place else { XCTFail("\(typed): not to their own account"); continue }
        }
        for hit in theirs {
            switch hit.place {
            case .password, .security: XCTFail("\(hit.label): that page is the owner's")
            default: break
            }
        }
        XCTAssertFalse(SettingHit.all.contains { $0.path == "Your account" })
        // The owner's name and email are on theirs too, which is found by both, and once
        for typed in ["name", "email", "your name", "your email"] {
            let found = SettingHit.find(typed, in: owners).filter { $0.path == "Your account" }
            XCTAssertEqual(found.map(\.label), ["Your account"], typed)
            guard case .me? = found.first?.place else { XCTFail("\(typed): not to their own account"); continue }
        }
        for typed in ["ntfy", "trash", "inbox folder", "home folders", "share links", "settings file", "accounts", "add-ons", "folders to copy"] {
            XCTAssertFalse(SettingHit.find(typed, in: theirs).isEmpty, typed)
        }
        // Security has only the log, so that's where it leads
        guard case .page(.activity)? = theirs.first(where: { $0.id == "activity" })?.place else { return XCTFail("not to Activity") }
        guard case .security? = SettingHit.all.first(where: { $0.id == "activity" })?.place else { return XCTFail("the owner's has a page around it") }
        // Search leads to them too
        XCTAssertEqual(GoTo.find("alerts", for: try config(admin)).first?.words, "Alerts")
        for (typed, words) in ["your account": "Your account", "password": "Password", "passkeys": "Passkeys"] {
            XCTAssertEqual(GoTo.find(typed, for: try config(admin)).first?.words, words, typed)
            XCTAssertEqual(GoTo.find(typed, for: try config(owner)).map(\.words).filter { $0 == words }, [words], "\(typed): the owner finds it once")
        }
        for typed in ["password reset", "off-site copy", "new nas"] {
            XCTAssertFalse(GoTo.find(typed, for: try config(owner)).isEmpty, "\(typed): the owner finds it")
            XCTAssertEqual(GoTo.find(typed, for: try config(admin)).map(\.words), [], typed)
        }
    }

    /// A link can still ask for one of them by name.
    func testAnOwnersPartIsShutToAnAdmin() {
        for name in ["reset", "offsite"] {
            XCTAssertTrue(SettingPageView.has(name))
            XCTAssertTrue(SettingPageView.isOwners(name), name)
        }
        for name in ["security", "people", "backups", "inbox", "offfiles", "homes", "general", "nothing"] { XCTAssertFalse(SettingPageView.isOwners(name), name) }
        XCTAssertEqual(Offsite.Shut.before(asking: admin), .notOwner)
        XCTAssertNil(Offsite.Shut.before(asking: admin, alsoAdmins: true))
        XCTAssertEqual(Offsite.Shut.before(asking: mira(every), alsoAdmins: true), .notOwner)
        XCTAssertEqual(Offsite.Shut.before(asking: older, alsoAdmins: true), .notOwner)
        XCTAssertNil(Offsite.Shut.before(asking: owner, alsoAdmins: true))
        XCTAssertNil(Offsite.Shut.before(asking: nil, alsoAdmins: true))
    }

    // ---------------------------------------------------------------- other accounts

    func account(_ more: String = "") throws -> Account {
        try NasbyClient.decoder.decode(Account.self, from: Data(#"{"id": 3, "name": "Kim", "role": "editor", "folders": []\#(more)}"#.utf8))
    }

    func testAnothersOptionsGoByWhatThatAccountMay() throws {
        func theirs(_ account: Account) -> Me {
            AccountOptions(OptionsReply(prefs: [:]), of: account, session: Session(), client: NasbyClient(base: URL(string: "http://nas.test")!)).me
        }
        let kim = theirs(try account(#", "level": "contributor", "rights": ["add", "ask"]"#))
        XCTAssertTrue(kim.hasSwitches); XCTAssertFalse(kim.runsIt); XCTAssertFalse(kim.owner)
        XCTAssertEqual(kim.level, "contributor")
        XCTAssertFalse(Page.review.isOpen(to: kim)); XCTAssertTrue(Page.trash.isOpen(to: kim)); XCTAssertTrue(Page.ask.isOpen(to: kim))
        let boss = theirs(try account(#", "level": "admin", "rights": []"#))
        XCTAssertTrue(boss.runsIt); XCTAssertFalse(boss.owner); XCTAssertTrue(Page.status.isOpen(to: boss))
        // A Viewer adds and files in its own folder, so it has what goes with that
        let viewer = theirs(try account(#", "level": "viewer", "rights": ["ask"]"#)), nas = try config(viewer)
        for id in ["scan", "me"] { XCTAssertTrue(try XCTUnwrap(Options.section(id)).isOffered(by: nas), id) }
        XCTAssertTrue(viewer.maySomewhere(.organize), "“Changing files by asking” goes by it")
        XCTAssertTrue(WebMenu.items(for: nas, added: []).contains { $0.value == "scan" })
        XCTAssertFalse(viewer.may(.add)); XCTAssertFalse(viewer.may(.organize))
        let before = theirs(try account())
        XCTAssertFalse(before.hasSwitches); XCTAssertNil(before.admin); XCTAssertNil(before.home)
        XCTAssertTrue(Page.review.isOpen(to: before)); XCTAssertFalse(Page.status.isOpen(to: before))
    }

    /// accounts.not_an_admin
    func testOnlyTheOwnerChangesAnAdminsAccount() throws {
        let boss = try account(#", "level": "admin", "rights": []"#), kim = try account(#", "level": "editor", "rights": []"#)
        XCTAssertTrue(AccountsView.mayChange(boss, as: owner)); XCTAssertTrue(AccountsView.mayChange(boss, as: nil))
        XCTAssertFalse(AccountsView.mayChange(boss, as: admin)); XCTAssertTrue(AccountsView.mayChange(kim, as: admin))
        XCTAssertTrue(AccountsView.mayChange(try account(), as: owner))
    }

    // ---------------------------------------------------------------- what else goes by it, and the words

    func testWhatIsTheNassGoesByWhoRunsIt() throws {
        XCTAssertTrue(Recycle.isThere(on: try config(admin))); XCTAssertFalse(Recycle.isThere(on: try config(mira(every))))
        let album = AlbumPage.Info(id: 7, name: "Trip", mine: false)
        XCTAssertTrue(album.mayTakeOutAll(on: try config(admin))); XCTAssertFalse(album.mayTakeOutAll(on: try config(mira(every))))
        var fresh = try config(owner)
        fresh.setupDone = false
        XCTAssertTrue(SetUpCard.isNew(fresh))
        fresh.me = admin
        XCTAssertFalse(SetUpCard.isNew(fresh))
    }

    /// The page itself is shut to those it isn't offered to, and to nobody else.
    func testAskIsShutToThoseWithoutItsSwitch() {
        XCTAssertNil(AskView.shut(to: nil)); XCTAssertNil(AskView.shut(to: owner)); XCTAssertNil(AskView.shut(to: admin))
        XCTAssertNil(AskView.shut(to: mira(["ask"])))
        XCTAssertNil(AskView.shut(to: mira(["ask"], folders: ["House"])), "It's answered from its folders")
        XCTAssertEqual(AskView.shut(to: mira(["add"])), "Your account can't ask about the files on this NAS.")
        XCTAssertEqual(AskView.shut(to: mira([], folders: ["House"])), "Your account can't ask about the files on this NAS.")
        // Without switches as before
        XCTAssertNil(AskView.shut(to: older))
        let kept = Me(name: "Ana", role: "viewer", owner: false, home: nil, folders: ["House"])
        XCTAssertEqual(AskView.shut(to: kept), "It answers from all the files on the NAS, and this account is kept to some of its folders.")
    }

    func testWhoSomebodyIsSentTo() throws {
        XCTAssertEqual(Me.whoRuns(for: mira([])), "whoever runs Nasby")
        // What an Admin can't do is the owner's, and an older NAS has nobody else
        for me in [admin, owner, older, nil] { XCTAssertEqual(Me.whoRuns(for: me), "the owner") }

        let who = Me.whoRuns(for: mira([]))
        XCTAssertEqual(Asking.trouble("The AI stopped answering: MissingSchema", begun: false, runsIt: false, who: who, hasSwitches: true),
                       "No AI is set up yet. Whoever runs Nasby can choose one.")
        XCTAssertEqual(SavedSearchesCard.said(on: true, name: "Bills", sends: false, runsIt: false, who: who).words,
                       "You'll get an alert when something new matches “Bills”, once whoever runs Nasby has turned on Alerts")
        XCTAssertEqual(DuplicatesView.note(trashDays: 0, runsIt: false, who: who).hasSuffix("Nothing is deleted until whoever runs Nasby empties the Trash."), true)
        XCTAssertEqual(SmartFeaturesView.note(for: .refused, runsIt: false, who: who), "This account can't see whether it's on. Whoever runs Nasby can.")
        let off = SmartState(on: false, ready: false, downloading: false, percent: nil, error: nil, left: nil, bytes: nil)
        XCTAssertEqual(SmartFeaturesView.note(for: .said(off), runsIt: false, who: who), "Off. Whoever runs Nasby can turn it on.")
        XCTAssertEqual(SmartFeaturesView.ownersWords(who, hasSwitches: true), "Smart features are for whoever runs Nasby to turn on and off.")
        XCTAssertEqual(IndexedVolumesView.ownersOnly(who), "Your account can't do that. Ask whoever runs Nasby.")
        XCTAssertEqual(CloudDrivesView.ownersOnly(who), "Your account can't do that. Ask whoever runs Nasby.")
        var locked = try config(mira([]))
        locked.uiLocked = ["menu.hidden": ["map"].asOption]
        XCTAssertEqual(ShortcutsView.missing(.map, locked), "Off, set by whoever runs Nasby")
        XCTAssertEqual(FilesExtra.setAddress(runsIt: false, who: who), "whoever runs Nasby can set it in NAS settings, under Alerts: “Address you open Nasby at”")
    }

    /// Nobody is sent to somebody else for what they can do themselves.
    func testWhoRunsItIsToldWhereToDoIt() {
        let accounts = "There are no other accounts on this NAS yet.", until = "Until then, the pictures in the NAS's own folders can be shown."
        for me in [owner, admin] {
            XCTAssertEqual(FilesExtra.noAccounts(for: me), "\(accounts) Add them in NAS settings, under Accounts.")
            XCTAssertEqual(PhotosView.notConnected(for: me), "Connect it in NAS settings, under Photos & media. \(until)")
        }
        XCTAssertEqual(FilesExtra.noAccounts(for: mira(every)), "\(accounts) Whoever runs Nasby adds them in NAS settings, under Accounts.")
        XCTAssertEqual(PhotosView.notConnected(for: mira(every)), "Whoever runs Nasby can connect it. \(until)")
        // Without switches as before, whoever it is
        for me in [olderOwner, older, nil] {
            XCTAssertEqual(FilesExtra.noAccounts(for: me), "\(accounts) The owner adds them in NAS settings, under People & sharing.")
            XCTAssertEqual(PhotosView.notConnected(for: me), "The NAS's owner can connect it. \(until)")
        }
    }

    /// An account that's kept to some folders moves files too, and has no History.
    func testOnlyWhoHasHistoryIsSentThere() {
        for me in [owner, admin, mira(every), olderOwner, older, nil] {
            XCTAssertEqual(Asking.wayBack(moves: true, for: me), "You can undo it here or in History.")
            XCTAssertEqual(Asking.wayBackUnheard(moves: true, for: me), "You can undo it in History.")
            XCTAssertEqual(RenameView.wayBack(for: me), "You can undo it here now, or later in History.")
        }
        let kept = mira(every, folders: ["House"])
        XCTAssertEqual(Asking.wayBack(moves: true, for: kept), "You can undo it here.")
        XCTAssertEqual(Asking.wayBackUnheard(moves: true, for: kept), "Whoever runs Nasby can undo it in History.")
        XCTAssertEqual(RenameView.wayBack(for: kept), "You can undo it here now.")
        // A tag or a category isn't in History for anybody
        for me in [mira(every), kept, older] {
            XCTAssertEqual(Asking.wayBack(moves: false, for: me), "You can undo it here.")
            XCTAssertEqual(Asking.wayBackUnheard(moves: false, for: me), "It can't be undone here.")
        }
    }

    /// Another account's option can have been locked by the owner or by any Admin, and an Admin's own only by the owner.
    func testWhoAFixedOptionIsPutDownTo() {
        for me in [owner, admin] { XCTAssertEqual(OptionRows.fixed(another: true, for: me), "Locked for them.") }
        XCTAssertEqual(OptionRows.fixed(another: true, for: olderOwner), "You locked this.")
        XCTAssertEqual(OptionRows.fixed(another: false, for: mira([])), "Set by whoever runs Nasby.")
        for me in [admin, older] { XCTAssertEqual(OptionRows.fixed(another: false, for: me), "Set by the owner.") }
    }

    // ---------------------------------------------------------------- the door

    private func door(_ more: String) throws -> AuthState {
        try NasbyClient.decoder.decode(AuthState.self, from: Data(#"{"needs_password": false\#(more)}"#.utf8))
    }

    /// A name can be typed for another account and for an owner who has one. A NAS that doesn't say whether its owner has (0.26.0
    /// and older) keeps the box as it always was, and so does one that hasn't answered yet.
    func testWhenADoorAsksForAName() throws {
        for (more, asks) in [("", false), (#", "accounts": false"#, false), (#", "accounts": true"#, true)] {
            let old = try door(more)
            XCTAssertNil(old.named)
            XCTAssertEqual(old.asksName, asks, more)
            XCTAssertEqual(SignInView.nameField(at: old).label, "Name (leave empty if you're the owner)")
            XCTAssertNil(SignInView.nameField(at: old).hint)
        }
        for (more, asks) in [(#", "accounts": false, "named": false"#, false), (#", "accounts": true, "named": false"#, true),
                             (#", "accounts": false, "named": true"#, true), (#", "accounts": true, "named": true"#, true)] {
            let new = try door(more)
            XCTAssertEqual(new.asksName, asks, more)
            XCTAssertEqual(SignInView.nameField(at: new).label, "Name")
            XCTAssertEqual(SignInView.nameField(at: new).hint, "The owner can leave this empty.")
        }
        XCTAssertEqual(SignInView.nameField(at: nil).label, "Name (leave empty if you're the owner)")
        XCTAssertNil(SignInView.nameField(at: nil).hint)
    }

    /// What the web's own function (signin-name.ts) made of each of these when it was asked.
    func testTheNameToSignInWithThatGoesWithAPersons() {
        for (name, login) in [("Zoë van Dam", "zoe"), ("  ", ""), ("", ""), ("  Sam  Okafor ", "sam"), ("Sam\u{A0}Okafor", "sam"), ("Anne-Marie Dupont", "anne-marie"),
                              ("O'Brien", "obrien"), ("J.R. Lund", "j.r."), ("Łukasz", "łukasz"), ("Straße", "straße"), ("Sam_Okafor", "samokafor"),
                              ("Sam😀", "sam"), ("①two", "1two"), ("Пётр Орлов", "петр"), ("ΟΔΟΣ", "οδος"), ("王 小明", "王")] {
            XCTAssertEqual(Profile.login(for: name), login, name)
        }
        XCTAssertEqual(Profile.login(for: String(repeating: "x", count: 60)), String(repeating: "x", count: 40))
        // The NAS compares it letter by letter: it's as a keyboard types it, where the web takes such a letter apart
        XCTAssertEqual(Profile.login(for: "김민준").unicodeScalars.count, 3)
        XCTAssertEqual(Profile.login(for: String(repeating: "김", count: 60)).unicodeScalars.count, 40)
    }

    /// It goes along with the name until somebody types one of their own there. Once that's emptied, it goes along again.
    func testASuggestedNameGivesWayToOnesOwn() {
        var typed = ProfileDraft()
        (typed.name, typed.name) = ("Z", "Zoë van Dam")
        XCTAssertEqual(typed.profile, Profile(name: "Zoë van Dam", login: "zoe"))
        typed.login = "zed"
        typed.name = "Zoë"
        XCTAssertEqual(typed.login, "zed")
        typed.login = ""
        XCTAssertEqual(typed.login, "", "It isn't put back as it's emptied")
        typed.name = "Zoe"
        XCTAssertEqual(typed.login, "zoe")
        // iOS hands a field's words over again as it's left, and that's nobody typing
        typed.login = "zoe"
        typed.name = "Mira"
        XCTAssertEqual(typed.profile, Profile(name: "Mira", login: "mira"))
        // One that's there already is their own
        var known = ProfileDraft(Profile(name: "Sam", login: "sammy"))
        known.name = "Sam Okafor"
        XCTAssertEqual(known.profile, Profile(name: "Sam Okafor", login: "sammy"))
        // Also with the box emptied, on the way to another one
        known.login = ""
        known.name = "Zoë"
        XCTAssertEqual(known.profile, Profile(name: "Zoë", login: ""))
    }

    /// The first page of a new NAS asks for these two before it sends anything.
    func testWhatIsMissingOfWhoTheOwnerIs() {
        var typed = ProfileDraft()
        for nothing in ["", "  "] {
            typed.name = nothing
            XCTAssertEqual(typed.missing?.field, .name)
            XCTAssertEqual(typed.missing?.words, "Fill in your name")
        }
        typed.name = "Sam Okafor"
        XCTAssertNil(typed.missing, "The email can be left out")
        for nothing in ["", "  "] {
            typed.login = nothing
            XCTAssertEqual(typed.missing?.field, .login)
            XCTAssertEqual(typed.missing?.words, "Fill in the name you'll sign in with")
        }
    }

    // ---------------------------------------------------------------- a NAS that says who its owner is, on paper

    let home = "http://home.lan"
    private let sam = Profile(name: "Sam Okafor", login: "sam", email: "sam@example.com")
    private let named = #"{"needs_password": false, "accounts": true, "named": true}"#, new = #"{"needs_password": true, "accounts": false, "named": false}"#

    func nas(_ me: String, door: String = #"{"needs_password": false, "accounts": true, "named": false}"#) -> FakeNAS.NAS {
        .init(people: ["abc": me, "new": me, "kim": FakeNAS.kim], passwords: ["": "new", "sam": "new", "kim": "kim"], door: door)
    }

    /// What it was told last at one of its pages.
    private func told(_ path: String) -> [String: String]? { FakeNAS.told.value.last { $0.path == path }?.what }

    @nonobjc func until(_ line: UInt = #line, _ isSo: () -> Bool) async {
        for _ in 0..<500 where !isSo() { try? await Task.sleep(for: .milliseconds(20)) }
        XCTAssertTrue(isSo(), "It never came to that", line: line)
    }

    /// The fields on the screen, from the top down.
    func fields(_ window: UIWindow) -> [UITextField] {
        func all(_ view: UIView) -> [UITextField] { (view as? UITextField).map { [$0] } ?? view.subviews.flatMap(all) }
        return all(window).sorted { $0.convert($0.bounds, to: nil).minY < $1.convert($1.bounds, to: nil).minY }
    }

    func write(_ words: String, in field: UITextField) async {
        XCTAssertTrue(field.becomeFirstResponder())
        field.insertText(words)
        await until { field.text == words }
    }

    /// The keyboard's return key, as SwiftUI hears of it.
    private func enter(_ field: UITextField) { field.sendActions(for: .editingDidEndOnExit) }

    // ---------------------------------------------------------------- a new NAS

    /// One that doesn't say whether its owner has a name can't be told one: it gets the password alone, whatever there is to tell.
    func testANewNASIsToldWhoItsOwnerIsOnlyWhereItAsks() async throws {
        let alone = ["password": "harbor lantern low", "confirm": "harbor lantern low"]
        for (door, all) in [(#"{"needs_password": true, "accounts": false}"#, alone),
                            (#"{"needs_password": true, "accounts": false, "named": false}"#,
                             alone.merging(["name": "Sam Okafor", "login": "sam", "email": "sam@example.com"]) { $1 })] {
            FakeNAS.there.value = [home: .init(door: door)]
            let session = await FakeApp(for: self).opened(at: nil, with: nil)
            try await session.connect(to: "home.lan")
            try await session.createPassword("harbor lantern low", profile: sam)
            XCTAssertEqual(told("/api/setup/password"), all, door)
            XCTAssertEqual(session.phase, .signedIn)
            XCTAssertEqual(session.config?.me.name, all["name"] ?? "Owner")
            XCTAssertFalse(session.isAskingProfile, "It's been said, or there's nobody to tell it to")
        }
    }

    func testWhatTheFirstPageSays() {
        let new = FirstPasswordDoor.words(asksWho: true, host: "home.lan"), old = FirstPasswordDoor.words(asksWho: false, host: "home.lan")
        XCTAssertEqual([new.line, new.about, new.password, new.hint, new.button],
                       ["Create your account on home.lan", "You're the owner of this Nasby. You can add other people later.",
                        "Password", "At least 12 characters. A few unrelated words work well.", "Create account and continue"])
        // Up to 0.26.0, as it always was
        XCTAssertEqual([old.line, old.about, old.password, old.hint, old.button],
                       ["Create your password for home.lan",
                        "Nasby can open every file in its folder, so it always needs a password. Use at least 12 characters: a few unrelated words make a strong one that's easy to remember.",
                        "New password", "At least 12 characters", "Create password"])
    }

    /// The first page of a new NAS, as it's typed in: the sign-in name comes by itself, and what's missing is asked for in turn.
    func testTheFirstPageOfANewNAS() async throws {
        FakeNAS.there.value = [home: .init(door: #"{"needs_password": true, "accounts": false, "named": false}"#)]
        FakeNAS.there.value[home]?.refuses["/api/setup/password"] = (409, "An account here signs in with that name already. Pick another.")
        let session = await FakeApp(for: self).opened(at: nil, with: nil)
        try await session.connect(to: "home.lan")
        let window = try show(UIHostingController(rootView: SignInView().environment(session)))
        window.makeKey()
        await until { self.fields(window).count == 5 }
        let all = fields(window)
        guard all.count == 5 else { return XCTFail("There are \(all.count) fields") }
        let (name, login, email, password, again) = (all[0], all[1], all[2], all[3], all[4])
        XCTAssertEqual([name, login, email, password, again].map(\.isSecureTextEntry), [false, false, false, true, true])
        await write("harbor lantern low", in: password)
        await write("harbor lantern low", in: again)
        func gap() -> CGFloat { password.convert(password.bounds, to: nil).minY - email.convert(email.bounds, to: nil).maxY }
        let before = gap()
        enter(again)
        await until { name.isFirstResponder }
        XCTAssertNil(told("/api/setup/password"), "It isn't sent without a name")
        await until { gap() > before + 20 }         // that's said between the two. At the foot it would be under the keyboard
        await write("Zoë van Dam", in: name)
        await until { login.text == "zoe" }
        enter(again)
        await until { self.told("/api/setup/password") != nil }
        XCTAssertEqual(told("/api/setup/password"), ["name": "Zoë van Dam", "login": "zoe", "email": "", "password": "harbor lantern low", "confirm": "harbor lantern low"])

        // The name is taken. That's no reason to go to the sign-in card, and what was typed is still there
        try await Task.sleep(for: .milliseconds(500))
        XCTAssertEqual(session.phase, .signIn)
        XCTAssertEqual(fields(window).map(\.text), ["Zoë van Dam", "zoe", "", "harbor lantern low", "harbor lantern low"])
        XCTAssertNil(session.notice, "It's said on this page. The sign-in card would tell it to somebody who picks no name")
        FakeNAS.there.value[home]?.refuses = [:]
        enter(again)
        await until { session.phase == .signedIn }
        XCTAssertEqual(session.config?.me.login, "zoe")
    }

    /// A sign-in name that's taken is said on the page that asks for one. Where somebody has made a password meanwhile the sign-in card
    /// comes next, and that says so.
    func testWhereANoToTheFirstPageIsSaid() async throws {
        let taken = "An account here signs in with that name already. Pick another.", isSet = "A password is already set. Sign in instead."
        for (door, now, words) in [(new, new, taken), (new, named, isSet), (#"{"needs_password": true}"#, #"{"needs_password": false}"#, isSet)] {
            FakeNAS.there.value = [home: .init(door: door)]
            let session = await FakeApp(for: self).opened(at: nil, with: nil)
            try await session.connect(to: "home.lan")
            FakeNAS.there.value[home]?.door = now
            FakeNAS.there.value[home]?.refuses["/api/setup/password"] = (409, words)
            let here = await session.setUp("harbor lantern low", profile: sam)
            XCTAssertEqual(here, now == new ? words : nil)
            XCTAssertEqual(session.notice, now == new ? nil : words)
            XCTAssertEqual(session.phase, .signIn)
            XCTAssertEqual(session.auth?.needsPassword, now == new)
        }
        // Whatever else is wrong is said there as well
        FakeNAS.there.value = [home: .init(door: new)]
        let session = await FakeApp(for: self).opened(at: nil, with: nil)
        try await session.connect(to: "home.lan")
        FakeNAS.there.value[home]?.refuses["/api/setup/password"] = (400, "That doesn't look like an email address")
        var here = await session.setUp("harbor lantern low", profile: sam)
        XCTAssertEqual(here, "That doesn't look like an email address")
        FakeNAS.there.value[home]?.refuses = [:]
        here = await session.setUp("harbor lantern low", profile: sam)
        XCTAssertNil(here)
        XCTAssertEqual(session.phase, .signedIn)
    }

    func testTheFirstPageOfAnOlderNASHasThePasswordAlone() async throws {
        FakeNAS.there.value = [home: .init(door: #"{"needs_password": true, "accounts": false}"#)]
        let session = await FakeApp(for: self).opened(at: nil, with: nil)
        try await session.connect(to: "home.lan")
        let window = try show(UIHostingController(rootView: SignInView().environment(session)))
        window.makeKey()
        await until { !self.fields(window).isEmpty }
        let all = fields(window)
        XCTAssertEqual(all.map(\.isSecureTextEntry), [true, true])
        for one in all { await write("harbor lantern low", in: one) }
        all.last.map(enter)
        await until { session.phase == .signedIn }
        XCTAssertEqual(told("/api/setup/password"), ["password": "harbor lantern low", "confirm": "harbor lantern low"])
    }

    // ---------------------------------------------------------------- the question asked once

    func testTheOwnerIsAskedOnceWhoTheyAre() async throws {
        FakeNAS.there.value = [home: nas(FakeNAS.unnamed)]
        let app = FakeApp(for: self), session = await app.opened()
        XCTAssertTrue(session.asksProfile)
        XCTAssertTrue(session.isAskingProfile)
        let trouble = await session.save(sam)
        XCTAssertNil(trouble)
        XCTAssertTrue(FakeNAS.asked.value.contains("PUT http://home.lan/api/me abc"))
        XCTAssertEqual(told("/api/me"), ["name": "Sam Okafor", "login": "sam", "email": "sam@example.com"])
        XCTAssertEqual(session.config?.me.name, "Sam Okafor")
        XCTAssertEqual(session.config?.me.login, "sam")
        XCTAssertEqual(session.config?.me.firstName, "Sam")
        XCTAssertFalse(session.asksProfile)
        XCTAssertFalse(session.isAskingProfile)
        await session.refreshConfig()
        XCTAssertFalse(session.asksProfile)
        let again = await app.opened()
        XCTAssertEqual(again.phase, .signedIn)
        XCTAssertFalse(again.asksProfile)
        XCTAssertFalse(again.isAskingProfile)
    }

    /// What this iPhone keeps is filed under "owner", before and after, and it's the same sign-in.
    func testNothingMovesWhenTheOwnerHasAName() async throws {
        FakeNAS.there.value = [home: nas(FakeNAS.unnamed)]
        FakeNAS.there.value[home]?.phonesInto = "Inbox"
        let app = FakeApp(for: self), session = await app.opened()
        let whose = try XCTUnwrap(app.store.sending?.whose)
        XCTAssertEqual(session.config?.me.key, "owner")
        XCTAssertTrue(whose.hasSuffix(" owner"))
        _ = await session.save(sam)
        await session.setUpSending()
        XCTAssertEqual(session.config?.me.login, "sam")
        XCTAssertEqual(session.config?.me.key, "owner")
        XCTAssertEqual(app.store.sending?.whose, whose)
        XCTAssertEqual(session.optionsKept?.who, whose)
        XCTAssertEqual(app.keychain.get(Session.tokenKey), "abc")
        XCTAssertEqual(app.store.account?.token, "abc")
        let gone = await app.timesGone()
        XCTAssertEqual(gone, 0)
    }

    func testOnlyANASThatAsksHasItAsked() async {
        let alex = #"{"owner": false, "name": "Alex", "login": "alex", "email": "", "role": "editor", "level": "admin", "admin": true, "needs_profile": false}"#
        for me in [FakeNAS.owner, FakeNAS.known(as: "Sam", login: "sam"), FakeNAS.kim, alex] {
            FakeNAS.there.value = [home: nas(me)]
            let session = await FakeApp(for: self).opened()
            XCTAssertNotNil(session.config)
            XCTAssertFalse(session.asksProfile, me)
            XCTAssertFalse(session.isAskingProfile, me)
        }
    }

    /// Without the NAS it couldn't be saved. By the time that's back somebody is at work in the app, and it waits for the next time.
    func testItIsNotAskedWithoutTheNAS() async {
        FakeNAS.there.value = [:]
        let app = FakeApp(for: self), session = await app.opened()
        session.carryOn()
        XCTAssertFalse(session.asksProfile)
        FakeNAS.there.value = [home: nas(FakeNAS.unnamed)]
        let isBack = await session.isBack()
        XCTAssertTrue(isBack)
        XCTAssertTrue(session.asksProfile, "The NAS says so now")
        XCTAssertFalse(session.isAskingProfile)
        session.wentQuiet()
        XCTAssertFalse(session.asksProfile)
        let again = await app.opened()
        XCTAssertTrue(again.isAskingProfile)
    }

    /// Whoever didn't wait for the NAS and opened the app is in it already when the answer comes.
    func testItDoesNotComeOverWhoeverDidNotWait() async {
        FakeNAS.there.value = [home: nas(FakeNAS.unnamed)]
        FakeNAS.there.value[home]?.takes = 0.4
        let session = FakeApp(for: self).closed(at: home, with: "abc")
        let start = Task { await session.start() }
        await until { !FakeNAS.asked.value.isEmpty }
        session.carryOn()
        await start.value
        XCTAssertTrue(session.asksProfile)
        XCTAssertFalse(session.isAskingProfile)
    }

    /// A no is said in the NAS's own words, and it's still asked. So it is when the NAS has gone quiet over it.
    func testWhatKeepsItFromBeingSaved() async {
        FakeNAS.there.value = [home: nas(FakeNAS.unnamed)]
        let session = await FakeApp(for: self).opened()
        for no in [(400, "Fill in your name"), (400, "That doesn't look like an email address"), (409, "An account here signs in with that name already. Pick another.")] {
            FakeNAS.there.value[home]?.refuses["/api/me"] = no
            let why = await session.save(sam)
            XCTAssertEqual(why, no.1)
            XCTAssertTrue(session.isAskingProfile)
        }
        FakeNAS.there.value = [:]
        let quiet = await session.save(sam)
        XCTAssertNotNil(quiet)
        XCTAssertTrue(session.away)
        XCTAssertTrue(session.isAskingProfile, "It doesn't go from under what's typed in it")
        FakeNAS.there.value = [home: nas(FakeNAS.unnamed)]
        let fine = await session.save(sam)
        XCTAssertNil(fine)
        XCTAssertEqual(session.config?.me.login, "sam")
        XCTAssertFalse(session.isAskingProfile)
        // The session has ended: that's for the sign-in card
        FakeNAS.there.value = [home: .init()]
        let over = await session.save(sam)
        XCTAssertNil(over)
        XCTAssertEqual(session.phase, .signIn)
    }

    func testContinueForNowHoldsUntilTheNextSignIn() async throws {
        FakeNAS.there.value = [home: nas(FakeNAS.unnamed)]
        let app = FakeApp(for: self), session = await app.opened()
        XCTAssertTrue(session.isAskingProfile)
        session.finishLater()
        await session.refreshConfig()
        XCTAssertEqual(session.config?.me.needsProfile, true)
        XCTAssertFalse(session.asksProfile)
        session.askProfile()
        XCTAssertFalse(session.isAskingProfile)
        // iOS has closed the app meanwhile, and nobody has signed in
        let again = await app.opened()
        XCTAssertEqual(again.config?.me.needsProfile, true)
        XCTAssertFalse(again.isAskingProfile)
        // The session ended by itself
        again.ended()
        try await again.signIn(password: "harbor", name: nil, code: nil)
        XCTAssertTrue(again.isAskingProfile)
        // Somebody signed out. Another account isn't asked, and it doesn't hold for whoever comes after
        again.finishLater()
        await again.signOut()
        try await again.signIn(password: "harbor", name: "Kim", code: nil)
        XCTAssertEqual(again.config?.me.name, "Kim")
        XCTAssertFalse(again.isAskingProfile)
        await again.signOut()
        try await again.signIn(password: "harbor", name: nil, code: nil)
        XCTAssertTrue(again.isAskingProfile)
    }

    /// An answer that set out before it was saved says that it's still to be asked.
    func testALateAnswerDoesNotAskAgain() async {
        FakeNAS.there.value = [home: nas(FakeNAS.unnamed)]
        let session = await FakeApp(for: self).opened()
        FakeNAS.there.value[home]?.takes = 0.5
        let late = Task { await session.refreshConfig() }
        await until { FakeNAS.asked.value.count { $0 == "GET http://home.lan/api/config abc" } == 2 }
        FakeNAS.there.value[home]?.takes = 0
        _ = await session.save(sam)
        await late.value
        XCTAssertEqual(session.config?.me.login, "sam")
        XCTAssertFalse(session.asksProfile)
        XCTAssertFalse(session.isAskingProfile)
    }

    /// Saved from here now, what stands in the fields would take the place of what was said in the browser.
    func testItGoesWhenItWasAnsweredInABrowser() async {
        FakeNAS.there.value = [home: nas(FakeNAS.unnamed)]
        let session = await FakeApp(for: self).opened()
        XCTAssertTrue(session.isAskingProfile)
        FakeNAS.there.value[home]?.people["abc"] = FakeNAS.known(as: "Sam", login: "sammy")
        await session.comeToFront(isOld: false)
        XCTAssertEqual(session.config?.me.login, "sammy")
        XCTAssertFalse(session.isAskingProfile)
    }

    /// The question as it's typed in. It stands in the place of the pages, and once it's answered they're there.
    func testTheQuestionStandsInThePagesPlace() async throws {
        FakeNAS.there.value = [home: nas(FakeNAS.unnamed)]
        FakeNAS.there.value[home]?.refuses["/api/me"] = (400, "That doesn't look like an email address")
        let session = await FakeApp(for: self).opened()
        let window = try show(UIHostingController(rootView: RootView().environment(session)))
        window.makeKey()
        func hasTabs(_ page: UIViewController?) -> Bool { page is UITabBarController || page?.children.contains(where: hasTabs) == true }
        await until { self.fields(window).count == 3 }
        let all = fields(window)
        guard all.count == 3 else { return XCTFail("There are \(all.count) fields") }
        XCTAssertFalse(hasTabs(window.rootViewController))
        XCTAssertEqual(all.map(\.text), ["", "", ""], "“Owner” is what the NAS calls somebody without a name")
        await write("Sam Okafor", in: all[0])
        await until { all[1].text == "sam" }
        await write("sam", in: all[2])
        enter(all[2])
        await until { self.told("/api/me") != nil }
        try await Task.sleep(for: .milliseconds(300))
        XCTAssertEqual(fields(window).map(\.text), ["Sam Okafor", "sam", "sam"], "What was typed stays")
        FakeNAS.there.value[home]?.refuses = [:]
        all[2].insertText("@example.com")
        await until { all[2].text == "sam@example.com" }
        enter(all[2])
        await until { !session.isAskingProfile }
        XCTAssertEqual(told("/api/me"), ["name": "Sam Okafor", "login": "sam", "email": "sam@example.com"])
        await until { hasTabs(window.rootViewController) }
        XCTAssertEqual(fields(window).count, 0)
    }

    /// The NAS was updated while the app was put away. As that's come back to, the question takes the pages' place only where nothing has
    /// been begun on them.
    func testItNeverCoversWhatIsBeingDone() async throws {
        let prefs = Prefs.shared, start = prefs.start
        defer { prefs.start = start }
        FakeNAS.there.value = [home: nas(FakeNAS.owner)]
        let session = await FakeApp(for: self).opened()
        XCTAssertFalse(session.isAskingProfile)
        FakeNAS.there.value[home]?.people["abc"] = FakeNAS.unnamed

        func opened(on tab: String) async throws -> (window: UIWindow, pages: Routers) {
            prefs.start = tab
            let pages = Routers()
            // With something to type in on Home, which has nothing of the kind today
            let window = try show(UIHostingController(rootView: MainView(routers: pages).environment(session).overlay(alignment: .top) {
                TextField("", text: .constant("")).frame(width: 100, height: 30)
            }))
            window.makeKey()
            await until { pages[tab].stack != nil }
            return (window, pages)
        }
        func isAsked(within seconds: Double = 3) async throws -> Bool {
            await session.comeToFront(isOld: false, within: seconds)
            XCTAssertTrue(session.asksProfile)
            for _ in 0..<12 where !session.isAskingProfile { try await Task.sleep(for: .milliseconds(50)) }
            return session.isAskingProfile
        }

        // Another page than Home was looked at, where something may be picked or typed
        _ = try await opened(on: "search")
        var asked = try await isAsked()
        XCTAssertFalse(asked, "Search was looked at")

        let (window, pages) = try await opened(on: "home")
        for tab in ["home", "search"] {
            pages[tab].push(.offline)
            asked = try await isAsked()
            XCTAssertFalse(asked, "A page is open in \(tab)")
            pages[tab].path.removeLast()
        }
        let root = try XCTUnwrap(window.rootViewController), sheet = UIViewController()
        root.present(sheet, animated: false)
        asked = try await isAsked()
        XCTAssertFalse(asked, "Something lies over it")
        sheet.dismiss(animated: false)
        await until { root.presentedViewController == nil }
        let field = try XCTUnwrap(fields(window).first)
        XCTAssertTrue(field.becomeFirstResponder())
        asked = try await isAsked()
        XCTAssertFalse(asked, "Somebody is typing")
        field.resignFirstResponder()
        // The NAS took its time: somebody is reading by now
        FakeNAS.there.value[home]?.takes = 0.3
        asked = try await isAsked(within: 0.2)
        XCTAssertFalse(asked, "It came too late")
        FakeNAS.there.value[home]?.takes = 0
        // Something was tapped on Home, and the NAS is still to say what comes of it
        let (answers, answer) = AsyncStream.makeStream(of: Void.self), isUnderWay = Locked(false)
        let tapped = Task {
            await session.attempt { _ in
                isUnderWay.value = true
                for await _ in answers { return }
            }
        }
        await until { isUnderWay.value }
        asked = try await isAsked()
        XCTAssertFalse(asked, "An answer is still on its way")
        answer.yield()
        _ = await tapped.value
        asked = try await isAsked()
        XCTAssertTrue(asked)
    }

    // ---------------------------------------------------------------- the name last used at the door

    func testTheNameLastUsedIsThereAtItsOwnDoor() async throws {
        FakeNAS.there.value = [home: nas(FakeNAS.known(as: "Sam Okafor", login: "sam"), door: named), "http://away.lan": nas(FakeNAS.owner, door: named)]
        let app = FakeApp(for: self), session = await app.opened(at: nil, with: nil)
        try await session.connect(to: "home.lan")
        XCTAssertNil(session.doorName)
        try await session.signIn(password: "harbor", name: "Kim", code: nil)
        await session.signOut()
        XCTAssertEqual(session.doorName, "Kim", "Signing out keeps it")
        session.changeServer()
        try await session.connect(to: "away.lan")
        XCTAssertNil(session.doorName, "It's another NAS's")
        session.changeServer()
        try await session.connect(to: "home.lan")
        XCTAssertEqual(session.doorName, "Kim")

        // The app was closed since
        let again = await app.opened(at: home, with: nil)
        XCTAssertEqual(again.phase, .signIn)
        XCTAssertNil(again.doorName, "The NAS hasn't said yet what it asks")
        await again.refreshAuth()
        XCTAssertEqual(again.doorName, "Kim")
        // One that doesn't say whether its owner has a name keeps the door it had
        FakeNAS.there.value[home]?.door = #"{"needs_password": false, "accounts": true}"#
        await again.refreshAuth()
        XCTAssertNil(again.doorName)
        FakeNAS.there.value[home]?.door = named
        await again.refreshAuth()

        // The owner has a name too, or leaves it out: then there's none to fill in
        try await again.signIn(password: "harbor", name: "SAM", code: nil)
        await again.signOut()
        XCTAssertEqual(again.doorName, "sam", "As the NAS spells it")
        for none in ["", "Owner", nil] {
            try await again.signIn(password: "harbor", name: "Kim", code: nil)
            await again.signOut()
            XCTAssertEqual(again.doorName, "Kim")
            FakeNAS.there.value[home]?.passwords["owner"] = "new"
            try await again.signIn(password: "harbor", name: none, code: nil)
            await again.signOut()
            XCTAssertNil(again.doorName, none ?? "nil")
        }
    }

    /// The app at its sign-in card, on an iPhone where Kim was signed in last, at a NAS whose owner has a name too.
    private func afterKim(in app: FakeApp) async throws -> Session {
        FakeNAS.there.value = [home: nas(FakeNAS.known(as: "Sam", login: "sam"), door: named)]
        let session = await app.opened(at: home, with: nil)
        await session.refreshAuth()
        try await session.signIn(password: "harbor", name: "Kim", code: nil)
        await app.files.last?.value
        session.ended()
        XCTAssertEqual(session.doorName, "Kim")
        return session
    }

    /// The owner types the password before the NAS has said that there's a name to type. With Kim's in the box that comes then, it would be a
    /// wrong one.
    func testNoNameComesInBesideATypedPassword() async throws {
        let app = FakeApp(for: self)
        _ = try await afterKim(in: app)
        let session = await app.opened(at: home, with: nil)
        FakeNAS.there.value[home]?.takes = 4        // enough to type in, on a busy Mac too
        let window = try show(UIHostingController(rootView: SignInView().environment(session)))
        window.makeKey()
        await until { self.fields(window).count == 1 }
        guard let password = fields(window).first else { return }
        await write("harbor", in: password)
        XCTAssertNil(session.auth, "It hasn't answered yet")
        FakeNAS.there.value[home]?.takes = 0
        await until { self.fields(window).count == 2 }
        try await Task.sleep(for: .milliseconds(500))
        XCTAssertEqual(fields(window).map(\.text), ["", "harbor"])
        enter(password)
        await until { self.told("/api/login") != nil }
        XCTAssertEqual(told("/api/login"), ["password": "harbor"])
        await until { session.phase == .signedIn }
        XCTAssertEqual(session.config?.me.owner, true)
    }

    /// While the NAS doesn't answer the box is there in case, and says that an owner leaves it empty. They did.
    func testABoxThatWasLeftEmptyStaysEmpty() async throws {
        let app = FakeApp(for: self)
        _ = try await afterKim(in: app)
        let session = await app.opened(at: home, with: nil), there = FakeNAS.there.value
        FakeNAS.there.value = [:]
        let window = try show(UIHostingController(rootView: SignInView().environment(session)))
        window.makeKey()
        await until { self.fields(window).count == 2 }
        FakeNAS.there.value = there
        await until { session.auth != nil }         // it's asked every 5 seconds
        try await Task.sleep(for: .milliseconds(500))
        let all = fields(window)
        XCTAssertEqual(all.map(\.text), ["", ""])
        guard all.count == 2 else { return }
        await write("harbor", in: all[1])
        enter(all[1])
        await until { self.told("/api/login") != nil }
        XCTAssertEqual(told("/api/login"), ["password": "harbor"])
        await until { session.phase == .signedIn }
        XCTAssertEqual(session.config?.me.owner, true)
    }

    /// Whoever sets a password at the door is the owner. Where something of Kim's may still wait in Files the sign-in card comes next, and there
    /// it goes with the name they've just chosen, or with none: with Kim's it would be a wrong one.
    func testANewPasswordFindsNoOthersNameAtTheDoor() async throws {
        let app = FakeApp(for: self)
        var session = try await afterKim(in: app)
        app.files.somethingWaits = true
        try await session.resetPassword(code: "1234 5678", second: "", to: "harbor lantern low")
        XCTAssertEqual(session.phase, .signIn)
        XCTAssertEqual(session.notice, "Your new password is set. Sign in with it.")
        XCTAssertNil(session.doorName)

        // A NAS that was set up anew
        app.files.somethingWaits = false
        session = try await afterKim(in: app)
        app.files.somethingWaits = true
        FakeNAS.there.value[home]?.door = new
        try await session.createPassword("harbor lantern low", profile: sam)
        XCTAssertEqual(session.phase, .signIn)
        XCTAssertEqual(session.notice, "Your new password is set. Sign in with it.")
        XCTAssertEqual(session.doorName, "sam")

        // Gone to type another address before they were let in, and back again
        app.files.somethingWaits = false
        let gone = try await afterKim(in: app)
        FakeNAS.there.value[home]?.takes = 0.2
        let reset = Task { try await gone.resetPassword(code: "1234 5678", second: "", to: "harbor lantern low") }
        await until { FakeNAS.asked.value.contains("GET http://home.lan/api/config new") }
        gone.changeServer()
        try await reset.value
        try await gone.connect(to: "home.lan")
        XCTAssertNil(gone.doorName)
    }

    private let maybe = "The new password may be set all the same: try to sign in with it."
    private func reset(_ session: Session) async -> String {
        do { try await session.resetPassword(code: "1234 5678", second: "", to: "harbor lantern low") } catch { return error.localizedDescription }
        return ""
    }

    /// The same where the answer was lost, and the page says to try the new password. Not where nothing was sent, and not at another NAS's door.
    func testAPasswordThatMayBeSetFindsNoOthersNameEither() async throws {
        let app = FakeApp(for: self), first = try await afterKim(in: app), there = FakeNAS.there.value
        FakeNAS.there.value = [:]
        var why = await reset(first)
        XCTAssertFalse(why.isEmpty || why.hasSuffix(maybe), why)
        XCTAssertEqual(first.doorName, "Kim", "The NAS wasn't there")
        FakeNAS.there.value = there
        FakeNAS.there.value[home]?.loses = ["/api/reset/finish"]
        why = await reset(first)
        XCTAssertTrue(why.hasSuffix(maybe), why)
        XCTAssertNil(first.doorName)

        let anew = try await afterKim(in: app)
        FakeNAS.there.value[home]?.door = new
        FakeNAS.there.value[home]?.loses = ["/api/setup/password"]
        why = await anew.setUp("harbor lantern low", profile: sam) ?? ""
        XCTAssertTrue(why.hasSuffix(maybe), why)
        XCTAssertEqual(anew.doorName, "sam")

        // Gone to another NAS meanwhile, where Kim was the last as well
        let session = try await afterKim(in: app)
        FakeNAS.there.value["http://away.lan"] = there[home]
        session.changeServer()
        try await session.connect(to: "away.lan")
        try await session.signIn(password: "harbor", name: "Kim", code: nil)
        await session.signOut()
        session.changeServer()
        try await session.connect(to: "home.lan")
        FakeNAS.there.value[home]?.loses = ["/api/reset/finish"]
        FakeNAS.there.value[home]?.takes = 1
        let isBack = Locked(false)
        let late = Task {
            defer { isBack.value = true }
            return await reset(session)
        }
        await until { FakeNAS.asked.value.contains("POST http://home.lan/api/reset/finish") }
        session.changeServer()
        try await session.connect(to: "away.lan")
        XCTAssertEqual(session.doorName, "Kim")
        XCTAssertFalse(isBack.value, "It's given up for lost only once the app is at the other one")
        why = await late.value
        XCTAssertTrue(why.hasSuffix(maybe), why)
        XCTAssertEqual(session.doorName, "Kim", "That's another NAS's door")
        session.changeServer()
        try await session.connect(to: "home.lan")
        XCTAssertNil(session.doorName, "That's the one it may be set at")
    }

    /// Reset by email, it leads straight in where nothing waits. The next time there's no name at the door.
    func testAResetForgetsTheNameAtTheDoor() async throws {
        let session = try await afterKim(in: FakeApp(for: self))
        try await session.resetPassword(code: "1234 5678", second: "", to: "harbor lantern low")
        XCTAssertEqual(session.phase, .signedIn)
        XCTAssertEqual(session.config?.me.owner, true)
        session.ended()
        XCTAssertNil(session.doorName)
    }

    /// Somebody who wasn't let in, or who didn't go in after all, leaves no name behind.
    func testANameIsKeptOnlyOfWhoeverWentIn() async throws {
        FakeNAS.there.value = [home: nas(FakeNAS.known(as: "Sam", login: "sam"))]
        let app = FakeApp(for: self), session = await app.opened()
        session.ended()
        await session.refreshAuth()
        do {
            try await session.signIn(password: "harbor", name: "mira", code: nil)
            XCTFail("The NAS doesn't know her")
        } catch {}
        XCTAssertNil(session.doorName)
        app.files.somethingWaits = true
        do {
            try await session.signIn(password: "harbor", name: "Kim", code: nil)
            XCTFail("Something waits in Files")
        } catch let guest as Session.Guest {
            XCTAssertNil(session.doorName)
            session.turnAway(guest)
            XCTAssertNil(session.doorName)
            await session.goIn(guest)
        }
        session.ended()
        XCTAssertEqual(session.doorName, "Kim")
    }

    /// It can be changed while somebody is signed in, on the web as well. The old one would be a wrong one, and five of those lock the iPhone out.
    func testAChangedNameIsTheOneThatIsThereNext() async throws {
        FakeNAS.there.value = [home: nas(FakeNAS.known(as: "Sam", login: "sam"))]
        let app = FakeApp(for: self), session = await app.opened(at: home, with: nil)
        await session.refreshAuth()
        try await session.signIn(password: "harbor", name: "sam", code: nil)
        FakeNAS.there.value[home]?.people["new"] = FakeNAS.known(as: "Sam", login: "sammy")
        await session.refreshConfig()
        await session.signOut()
        XCTAssertEqual(session.doorName, "sammy")
        // The one a new NAS's owner has just chosen
        FakeNAS.there.value[home] = .init(door: #"{"needs_password": true, "accounts": false, "named": false}"#)
        await session.refreshAuth()
        try await session.createPassword("harbor lantern low", profile: sam)
        await session.signOut()
        XCTAssertEqual(session.doorName, "sam")
    }

    /// Of all that's typed at a door and in the question, the name is what stays on the iPhone.
    func testNothingButTheNameIsKept() async throws {
        let secrets = ["harbor lantern low", "906314", "sam@example.com"]
        FakeNAS.there.value = [home: .init(door: #"{"needs_password": true, "accounts": false, "named": false}"#)]
        let app = FakeApp(for: self), session = await app.opened(at: nil, with: nil)
        try await session.connect(to: "home.lan")
        try await session.createPassword("harbor lantern low", profile: sam)
        _ = await session.save(sam)
        await session.signOut()
        FakeNAS.there.value[home]?.passwords = ["sam": "first"]
        FakeNAS.there.value[home]?.code = "906314"
        try await session.signIn(password: "harbor lantern low", name: "sam", code: "906314")
        XCTAssertEqual(told("/api/login")?["code"], "906314")
        await app.files.last?.value         // what's left for the Files app is written by then
        /// All that's in it, with what's kept as data as the text it holds.
        func words(_ kept: Any) -> String {
            switch kept {
            case let data as Data: String(decoding: data, as: UTF8.self)
            case let all as [String: Any]: all.map { "\($0) \(words($1))" }.joined(separator: "\n")
            case let all as [Any]: all.map(words).joined(separator: "\n")
            default: String(describing: kept)
            }
        }
        let own = try XCTUnwrap(app.defaults.persistentDomain(forName: app.name))
        for kept in [own, UserDefaults.standard.dictionaryRepresentation()] {
            let all = words(kept)
            for secret in secrets { XCTAssertFalse(all.contains(secret), secret) }
        }
        XCTAssertTrue(words(try XCTUnwrap(own["account.me"])).contains("owner"), "What the Files app gets of who's signed in was looked through too")
        XCTAssertEqual((own["door.names"] as? [String: String]).map { Array($0.values) }, ["sam"], "The name, and nothing beside it")
        for one in FakeNAS.asked.value { for secret in secrets { XCTAssertFalse((one.removingPercentEncoding ?? one).contains(secret), one) } }
    }

    /// At the sign-in card the name is filled in, and the password is what's typed next.
    func testTheDoorHasTheNameFilledIn() async throws {
        FakeNAS.there.value = [home: nas(FakeNAS.known(as: "Sam", login: "sam"))]
        let app = FakeApp(for: self), session = await app.opened(at: home, with: nil)
        await session.refreshAuth()
        try await session.signIn(password: "harbor", name: "sam", code: nil)
        await session.signOut()
        // And once the app was closed since: that there's a name to type the NAS only says with the page open
        for one in [session, await app.opened(at: home, with: nil)] {
            let window = try show(UIHostingController(rootView: SignInView().environment(one)))
            window.makeKey()
            await until { self.fields(window).count == 2 && self.fields(window).first?.text == "sam" }
            await until { self.fields(window).last?.isFirstResponder == true }
            XCTAssertEqual(fields(window).map(\.isSecureTextEntry), [false, true])
        }
    }

    // ---------------------------------------------------------------- one's own account, in words

    /// Mira of the approved picture.
    private let keptMira = Me(name: "Mira", role: "viewer", owner: false, home: "Users/mira", folders: ["Photos", "House"], login: "mira", level: "contributor",
                              rights: ["add", "ask"], admin: false)

    func testWhatAnAccountIsCalled() {
        for (level, name) in [("owner", "Owner"), ("admin", "Admin"), ("editor", "Editor"), ("contributor", "Contributor"), ("viewer", "Viewer"), ("keeper", "Keeper")] {
            XCTAssertEqual(AccountWords.level(level), name)
        }
        // Somebody has set the switches otherwise than the level starts with
        for level in Level.allCases {
            let starts = level.starts.map(\.rawValue)
            XCTAssertEqual(AccountWords.level(level.rawValue, rights: starts), AccountWords.level(level.rawValue))
            XCTAssertEqual(AccountWords.level(level.rawValue, rights: starts + ["fly"]), AccountWords.level(level.rawValue), "A switch that this app doesn't know says nothing")
            let less = AccountWords.level(level.rawValue, rights: starts.filter { $0 != "ask" })
            XCTAssertEqual(less, level == .admin ? "Admin" : "\(AccountWords.level(level.rawValue)), changed", "An Admin may do everything, whatever the NAS lists")
        }
        XCTAssertEqual(AccountWords.level("editor", rights: ["ask", "share", "delete", "organize", "add"]), "Editor, changed")
        XCTAssertEqual(AccountWords.level("viewer", rights: ["ask", "add"]), "Viewer, changed")
        for level in ["owner", "keeper"] { XCTAssertEqual(AccountWords.level(level, rights: ["add"]), AccountWords.level(level)) }

        // What stands under one's name in Settings
        XCTAssertEqual([owner, admin, keptMira].map(AccountWords.what), ["Owner", "Admin", "Contributor"])
        XCTAssertEqual(AccountWords.what(olderOwner), "The owner")
        XCTAssertEqual(AccountWords.what(Me(name: "Ana", role: "editor", owner: false, folders: ["Photos", "Taxes"])), "Can look and file · only Photos, Taxes")
    }

    func testWhatSomebodyReadsThatTheyCanDo() {
        let asks = "Ask whoever runs Nasby if you need it."
        func home(_ folder: String) -> String {
            "\(folder) is your private folder. You can do everything there, and only you and whoever runs Nasby can open it."
        }
        var words = AccountWords.may(keptMira)
        XCTAssertEqual(words.can, "You can open and search Photos and House. There you can also add files and use Ask.")
        XCTAssertEqual(words.cannot, "You can't organize and edit, delete, share or open add-on pages there. \(asks)")
        XCTAssertEqual(words.home, home("Users/mira"))
        words = AccountWords.may(admin)
        XCTAssertEqual(words.can, "You run this Nasby along with its owner.")
        XCTAssertNil(words.cannot)
        XCTAssertEqual(words.home, home("Users/alex"))
        // Kim's an Editor who can't open add-on pages
        words = AccountWords.may(mira(every.filter { $0 != "addons" }))
        XCTAssertEqual(words.can, "You can open and search every shared folder. There you can also add files, organize and edit, delete, share and use Ask.")
        XCTAssertEqual(words.cannot, "You can't open add-on pages there. \(asks)")
        words = AccountWords.may(mira(every))
        XCTAssertNil(words.cannot)
        var viewer = mira(["ask"], folders: ["Documents"])
        viewer.home = nil
        words = AccountWords.may(viewer)
        XCTAssertEqual(words.can, "You can open and search Documents. There you can also use Ask.")
        XCTAssertEqual(words.cannot, "You can't add files, organize and edit, delete, share or open add-on pages there. \(asks)")
        XCTAssertNil(words.home)
        words = AccountWords.may(mira([], folders: ["Photos", "House", "Taxes/2026"]))
        XCTAssertEqual(words.can, "You can open and search Photos, House and Taxes/2026.")
        XCTAssertEqual(words.cannot, "You can't add files, organize and edit, delete, share, use Ask or open add-on pages there. \(asks)")
    }

    /// Every mix of switches there can be, kept to folders or not: each thing is in one of the two sentences, and in the one that the app
    /// goes by when it offers it or doesn't.
    func testTheWordsAreTrueForEveryMixOfSwitches() throws {
        let names: [Right: String] = [.add: "add files", .organize: "organize and edit", .delete: "delete", .share: "share", .ask: "use Ask", .addons: "open add-on pages"]
        for mix in 0..<64 {
            let rights = Right.allCases.enumerated().filter { mix & (1 << $0.offset) != 0 }.map(\.element.rawValue)
            for folders in [[], ["Photos"], ["Photos", "House"], ["Photos", "House", "Taxes/2026"]] {
                let me = mira(rights, folders: folders), nas = try config(me), said = AccountWords.may(me), what = "\(rights) \(folders)"
                let opened = said.can.components(separatedBy: ". There you can also ")
                XCTAssertTrue(opened[0].hasPrefix("You can open and search "), what)
                for folder in folders { XCTAssertTrue(opened[0].contains(folder), what) }
                XCTAssertEqual(opened[0].contains("every shared folder"), folders.isEmpty, what)
                let can = opened.count > 1 ? opened[1] : "", cannot = said.cannot ?? ""
                for place in folders.isEmpty ? ["House"] : folders {
                    let file = "\(place)/deed.pdf"
                    let offered: [Right: Bool] = [
                        .add: me.mayAdd(to: place), .organize: me.may(.organize, at: [file]), .delete: me.may(.delete, at: [file]),
                        .share: me.mayLink(to: file) && me.mayGive([file]), .ask: AskView.shut(to: me) == nil, .addons: WebPages.isOpen("vehicles", to: me, on: nas),
                    ]
                    for (right, name) in names {
                        XCTAssertEqual(can.contains(name), offered[right], "\(what): \(right) in “\(said.can)”")
                        XCTAssertEqual(cannot.contains(name), offered[right] == false, "\(what): \(right) in “\(cannot)”")
                    }
                }
                XCTAssertEqual(said.home?.hasPrefix("Users/mira is your private folder."), true)
            }
        }
        // Whoever runs Nasby may do everything, whatever the NAS lists for them
        for rights in [[], every] {
            var boss = admin
            boss.rights = rights
            XCTAssertNil(AccountWords.may(boss).cannot)
            for right in Right.allCases { XCTAssertTrue(boss.mayEverywhere(right)) }
        }
    }

    /// The names of folders stand out, as they are: nothing in one is taken for a mark.
    func testFolderNamesStandOutInTheWords() {
        func bold(_ text: AttributedString) -> [String] {
            text.runs.filter { $0.inlinePresentationIntent?.contains(.stronglyEmphasized) == true }.map { String(text.characters[$0.range]) }
        }
        for folders in [["Photos", "House"], ["*Scans*", "[old](x)", "Tax_2026_"]] {
            let me = mira(["add"], folders: folders), shown = AccountWords.mayShown(me), words = AccountWords.may(me)
            XCTAssertEqual(String(shown.can.characters), words.can)
            XCTAssertEqual(bold(shown.can), folders)
            XCTAssertEqual(shown.cannot, words.cannot)
            XCTAssertEqual(shown.home.map { String($0.characters) }, words.home)
            XCTAssertEqual(shown.home.map(bold), ["Users/mira"])
        }
        XCTAssertEqual(bold(AccountWords.mayShown(mira([])).can), [])
    }

    func testWhatIsOnOnesOwnPage() {
        XCTAssertEqual(MyAccountPage.cards(for: owner), [[.password, .twoStep, .passkeys, .signIns, .reset], [.people], [.signOut]])
        XCTAssertEqual(MyAccountPage.cards(for: admin), [[.password, .twoStep, .passkeys, .signIns], [.people], [.signOut]])
        XCTAssertEqual(MyAccountPage.cards(for: keptMira), [[.password, .passkeys, .signIns], [.signOut]])
        // It goes on being asked for when somebody is no Admin any more
        var was = keptMira
        was.twofa = true
        XCTAssertEqual(MyAccountPage.cards(for: was), [[.password, .twoStep, .passkeys, .signIns], [.signOut]])

        // In the web's words
        XCTAssertEqual(MyAccountPage.signsIn(owner), "Signs in as owner")
        var sam = owner
        (sam.login, sam.email) = ("sam", "")
        XCTAssertEqual(MyAccountPage.signsIn(sam), "Signs in as sam")
        sam.email = "sam@example.com"
        XCTAssertEqual(MyAccountPage.signsIn(sam), "Signs in as sam · sam@example.com")
        XCTAssertEqual(MyAccountPage.signsIn(keptMira), "Signs in as mira")
        // How many recovery codes are left it says while it's on, and only of the owner's
        var alex = admin
        for left in [nil, 8] {
            XCTAssertEqual(MyAccountPage.twoStepLine(sam, codesLeft: left), "A code from an authenticator app on your phone, besides the password")
            XCTAssertEqual(MyAccountPage.twoStepLine(admin, codesLeft: left), "You help run this Nasby, so turning it on is a good idea")
        }
        (sam.twofa, alex.twofa) = (true, true)
        for (left, words) in [(8, "8 recovery codes left"), (1, "1 recovery code left"), (0, "0 recovery codes left")] {
            XCTAssertEqual(MyAccountPage.twoStepLine(sam, codesLeft: left), words)
            XCTAssertNil(MyAccountPage.twoStepLine(alex, codesLeft: left))
            for isOn in [true, false] {
                let onSecurity = SecurityView.twoStep(Security(twofa: isOn, recoveryLeft: left, sessions: []))
                XCTAssertEqual(TwoStepView.words(isOn: isOn, codesLeft: left), onSecurity)
                XCTAssertEqual(onSecurity.hasSuffix(" \(words)."), isOn)
            }
        }
        XCTAssertNil(MyAccountPage.twoStepLine(sam), "The NAS couldn't be asked")
        XCTAssertEqual(TwoStepView.words(isOn: true, codesLeft: nil), "Signing in needs your password and a code from your authenticator app.")

        for (setup, line, value) in [(ResetSetup(email: "sam@example.com", canSend: true), "A code goes to sam@example.com", "Change"),
                                     (ResetSetup(email: "sam@example.com"), "Nasby has no email account to send a code with yet", "Set up"),
                                     (ResetSetup(canSend: true), "Email isn't set up yet, so you'd reset it on the NAS itself", "Set up"),
                                     (ResetSetup(), "Email isn't set up yet, so you'd reset it on the NAS itself", "Set up")] {
            XCTAssertEqual(MyAccountPage.resetLine(setup), line)
            XCTAssertEqual(MyAccountPage.resetValue(setup), value)
        }
        XCTAssertEqual(String(DetailsView.signInNote(keptMira).characters), "You sign in as mira. Whoever runs Nasby can change that.")
        // An Admin is among those who run it, and can't
        XCTAssertEqual(String(DetailsView.signInNote(admin).characters), "You sign in as Alex. The owner can change that.")
        XCTAssertEqual([owner, admin, keptMira].map { InBrowserRow.url(base: home, page: MyAccountPage.passkeysPage(for: $0))?.absoluteString },
                       ["\(home)/#/settings/accounts", "\(home)/#/settings/accounts", "\(home)/#/me"])
        for me in [owner, admin, keptMira] { XCTAssertEqual(PasskeysRow.line(for: me), "Opens in your browser") }
        XCTAssertEqual(SignInsView.name(of: "Safari on Mac"), "Safari on Mac")
        XCTAssertEqual(SignInsView.name(of: "Nasby-iOS/0.2.0"), "Nasby on an iPhone", "As Security calls it")
        XCTAssertEqual(SignInsView.name(of: "OneNAS-iOS/0.2.0"), "Nasby on an iPhone", "Signed in under the old name")
        for none in ["", "unknown", nil] { XCTAssertEqual(SignInsView.name(of: none), "Unknown browser") }

        for (me, others) in [(sam, "Every other browser is"), (admin, "Your other browsers are"), (keptMira, "Your other browsers are")] {
            let words = PasswordSections.words(for: me)
            XCTAssertEqual([words.title, words.hint, words.differ, words.done],
                           ["Change your password", "At least 12 characters. A few unrelated words work well.", "The two don't match", "Password changed. \(others) signed out."])
        }
    }

    // ---------------------------------------------------------------- one's own account on an older NAS

    /// The page of an account on a NAS without switches is what it was: the same words, the password on it, and nothing more that's asked for.
    func testAnOlderNASKeepsThePageItHad() async throws {
        XCTAssertEqual(OlderAccountPage.sentence(older), "Your account on this Nasby: can look and file.")
        XCTAssertEqual(OlderAccountPage.sentence(Me(name: "Ben", role: "viewer", owner: false, folders: ["Photos", "Taxes"])), "Your account on this Nasby: can look, in Photos, Taxes.")
        for me in [older, olderOwner, nil] {
            XCTAssertEqual(PasskeysRow.line(for: me),
                           "Sign in with Face ID, Touch ID or a security key instead of typing your password. A passkey is added in a browser, on an https address.")
        }
        for (me, title, others) in [(older, "Password", "Your other"), (olderOwner, "Password", "Other")] {
            let words = PasswordSections.words(for: me)
            XCTAssertEqual([words.title, words.hint, words.differ, words.done],
                           [title, "At least 12 characters. A few unrelated words make a strong password that's easy to remember.", "The new passwords don't match.",
                            "Password changed. \(others) browsers are signed out."])
        }

        FakeNAS.there.value = [home: nas(FakeNAS.kim)]
        let session = await FakeApp(for: self).opened(), window = try await page(MyAccountView(), of: session)
        await until { self.fields(window).count == 3 }
        XCTAssertEqual(fields(window).map(\.placeholder), ["Current password", "New password", "Type it again"])
        XCTAssertEqual(fields(window).map(\.isSecureTextEntry), [true, true, true])
        try await Task.sleep(for: .milliseconds(500))
        XCTAssertEqual(asked(), [])
    }

    func testTwoStepSignInGoesByTheNASThatIsThere() async throws {
        for (me, path) in [(FakeNAS.sam, "/api/me/2fa"), (FakeNAS.alex, "/api/me/2fa"), (FakeNAS.owner, "/api/security/2fa")] {
            FakeNAS.there.value = [home: nas(me)]
            let session = await FakeApp(for: self).opened(), client = try XCTUnwrap(session.client), who = session.config?.me
            FakeNAS.asked.value = []
            let setup = try await client.twoStepStart(password: "harbor", for: who)
            XCTAssertEqual(setup.secret, "MZXW6YTBOI")
            let first = try await client.twoStepConfirm(code: "314159", for: who), second = try await client.twoStepNewCodes(password: "harbor", for: who)
            XCTAssertEqual([first.recoveryCodes.count, second.recoveryCodes.count], [2, 2])
            try await client.twoStepOff(password: "harbor", for: who)
            XCTAssertEqual(FakeNAS.asked.value.filter { $0.hasPrefix("POST") }, ["start", "confirm", "recovery", "disable"].map { "POST \(home)\(path)/\($0) abc" })
            XCTAssertEqual(asked().count { $0 == "/api/health" }, 3, "Whatever holds a password asks first whether it's a Nasby that's there")
        }
    }

    // ---------------------------------------------------------------- one's own account on a NAS with switches

    /// Somebody else on a NAS with switches reaches "Your account" once from Settings: the name at the top. The row under "Your NAS" leads there too only for the owner, or on a NAS without switches.
    func testSettingsHasNoSecondRowToYourAccountForSomebodyElse() {
        let mira = Me(name: "Mira", role: "viewer", owner: false, home: "Users/mira", folders: [], level: "viewer", rights: Right.allCases.map(\.rawValue), admin: false)
        XCTAssertFalse(SettingsView.hasNASRow(for: mira), "Somebody else with switches has the name at the top, not a second row")
        XCTAssertTrue(SettingsView.hasNASRow(for: owner), "The owner's row is the web app's Settings")
        XCTAssertTrue(SettingsView.hasNASRow(for: admin), "An Admin runs it too, so the row stays")
        XCTAssertTrue(SettingsView.hasNASRow(for: older), "A NAS without switches has no name to tap, so the row stays")
    }

    /// A page as it's pushed, on the screen.
    func page(_ page: some View, of session: Session) async throws -> UIWindow {
        FakeNAS.asked.value = []
        let window = try show(UIHostingController(rootView: NavigationStack { page }.environment(session)))
        window.makeKey()
        return window
    }

    /// The pages it was asked for since.
    func asked() -> [String] {
        FakeNAS.asked.value.compactMap { $0.split(separator: " ").dropFirst().first.flatMap { URL(string: String($0))?.path } }
    }

    /// The same person with two-step sign-in on.
    private func twoStep(_ me: String) -> String { FakeNAS.with(["twofa": true], in: me) }

    /// One page for everybody, that asks for what it shows and for nothing the NAS would refuse this account. How many recovery codes are left it says to
    /// its owner alone.
    func testThePageAsksForWhatItShows() async throws {
        for (me, wanted) in [(FakeNAS.sam, ["/api/accounts", "/api/me", "/api/me/sessions", "/api/reset/setup"]),
                             (twoStep(FakeNAS.sam), ["/api/accounts", "/api/me", "/api/me/sessions", "/api/reset/setup", "/api/security"]),
                             (FakeNAS.alex, ["/api/accounts", "/api/me", "/api/me/sessions"]),
                             (twoStep(FakeNAS.alex), ["/api/accounts", "/api/me", "/api/me/sessions"]),
                             (FakeNAS.mira, ["/api/me", "/api/me/sessions"]), (twoStep(FakeNAS.mira), ["/api/me", "/api/me/sessions"])] {
            FakeNAS.there.value = [home: nas(me)]
            let session = await FakeApp(for: self).opened(), window = try await page(MyAccountView(), of: session)
            await until { self.asked().count >= wanted.count }
            try await Task.sleep(for: .milliseconds(400))
            XCTAssertEqual(asked().sorted(), wanted)
            XCTAssertEqual(fields(window).count, 0, "The password has a page of its own")
            XCTAssertEqual(session.phase, .signedIn)
        }
    }

    /// Somebody who runs Nasby has given her more to do meanwhile, and called her something else. The page asks, and the app goes by it.
    func testThePageBringsWhatWasChangedMeanwhile() async throws {
        FakeNAS.there.value = [home: nas(FakeNAS.mira)]
        let app = FakeApp(for: self), session = await app.opened()
        XCTAssertEqual(session.may(.organize), false)
        FakeNAS.there.value[home]?.people["abc"] = FakeNAS.person("Mira Okafor", login: "mira", level: "editor", folders: ["Photos", "House"])
        _ = try await page(MyAccountView(), of: session)
        await until { session.config?.me.name == "Mira Okafor" }
        XCTAssertTrue(session.may(.organize))
        XCTAssertEqual(session.config?.me.level, "editor")
        await until { app.store.account?.me.rights?.contains("organize") == true }          // Files goes by it too
        XCTAssertEqual(app.store.account?.token, "abc")
        XCTAssertFalse(asked().contains("/api/config"), "It's only asked who this is")
    }

    func testTheLastWordOnWhoThisIsCounts() async throws {
        FakeNAS.there.value = [home: nas(FakeNAS.mira)]
        let session = await FakeApp(for: self).opened(), client = try XCTUnwrap(session.client)
        func slowly(_ path: String, _ ask: @escaping @MainActor () async throws -> Void) async -> Task<Void, Error> {
            FakeNAS.asked.value = []
            FakeNAS.there.value[home]?.takes = 0.4
            let late = Task { try await ask() }
            await until { self.asked().contains(path) }
            FakeNAS.there.value[home]?.takes = 0
            return late
        }
        // An answer that set out before the name was changed
        var late = await slowly("/api/me") { try await session.refreshMe(from: client) }
        _ = await session.save(myName: "Mira Okafor")
        try await late.value
        XCTAssertEqual(session.config?.me.name, "Mira Okafor")
        // All there is to know was asked for first, and comes last. What it says of the options holds, and what it says of her doesn't
        FakeNAS.there.value[home]?.options = #"{"ui.currency": "NOK"}"#
        late = await slowly("/api/config") { await session.refreshConfig() }
        FakeNAS.there.value[home]?.people["abc"] = FakeNAS.with(["name": "Mira O."], in: FakeNAS.mira)
        try await session.refreshMe(from: client)
        XCTAssertEqual(session.config?.me.name, "Mira O.")
        try await late.value
        XCTAssertEqual(session.config?.me.name, "Mira O.")
        XCTAssertEqual(session.kept("ui.currency"), .text("NOK"))
        // Asked for after that, it holds for both
        FakeNAS.there.value[home]?.people["abc"] = FakeNAS.mira
        await session.refreshConfig()
        XCTAssertEqual(session.config?.me.name, "Mira")
        // An answer to somebody who has signed out meanwhile is nobody's
        late = await slowly("/api/me") { try await session.refreshMe(from: client) }
        await session.signOut()
        try await late.value
        XCTAssertNil(session.config)
        XCTAssertEqual(session.phase, .signIn)
    }

    /// Everything kept here for an account goes by what it signs in with, and by its sign-in. Neither is another one with a new name.
    func testNothingMovesWithANewName() async throws {
        for (me, key) in [(FakeNAS.mira, "account mira"), (FakeNAS.sam, "owner")] {
            FakeNAS.there.value = [home: nas(me)]
            FakeNAS.there.value[home]?.phonesInto = "Photos"
            let app = FakeApp(for: self), session = await app.opened()
            func kept() -> [String?] {
                [session.config?.me.key, app.store.sending?.whose, app.store.sending?.key, session.optionsKept?.who, app.keychain.get(Session.tokenKey), app.store.account?.token,
                 PhotoBackup.shared.who, PdfTools.signatureKey(session)]
            }
            let before = kept(), powers = app.store.account?.me
            XCTAssertEqual(before[0], key)
            XCTAssertFalse(before.contains(nil), "\(before)")
            let why = key == "owner" ? await session.save(Profile(name: "Sam Okafor", login: "samuel")) : await session.save(myName: "Mira Okafor")
            XCTAssertNil(why)
            XCTAssertEqual(session.config?.me.login, key == "owner" ? "samuel" : "mira")
            XCTAssertTrue(session.config?.me.name.hasSuffix("Okafor") == true)
            await session.refreshConfig()
            await session.setUpSending()
            XCTAssertTrue(session.config?.me.name.hasSuffix("Okafor") == true)
            XCTAssertEqual(kept(), before)
            XCTAssertEqual(app.store.account?.me, powers)
            let gone = await app.timesGone()
            XCTAssertEqual(gone, 0)
            XCTAssertEqual(session.phase, .signedIn)
        }
    }

    /// What's kept here by her sign-in name alone: the signature she has remembered, what she looked for, and the way to take back what she changed by asking.
    private func keepByName(_ who: String, _ signature: String) throws {
        Keychain().set(signature, for: signatureKey(who))
        _ = RecentSearches.keep("harbor lease")
        let said = #"{"kind": "tag", "what": "2024 bills", "target": "paid", "count": 4, "too_many": false, "ids": [], "items": []}"#
        let plan = try NasbyClient.decoder.decode(Asking.Plan.self, from: Data(said.utf8))
        Asking.Made(owner: asker(who), question: "tag all 2024 bills as paid", plan: plan, applied: .init(done: 4, errors: [], actionId: 7, message: "")).keep()
    }
    /// `who` as in `PhotoBackup.who`: "<the NAS's ID> account mira".
    private func signatureKey(_ who: String) -> String { "pdf.signature." + who.replacing(" ", with: ".", maxReplacements: 1) }
    private func asker(_ who: String) -> Asking.Owner {
        let nas = PhotoBackup.nas(of: who)
        return .init(nas: nas, account: String(who.dropFirst(nas.count + 1)))
    }
    private func forgets(_ names: [String]) {
        addTeardownBlock { @MainActor in
            for who in names { Keychain().set(nil, for: self.signatureKey(who)) }
            RecentSearches.forget()
            Asking.Made.forget()
        }
    }

    /// Whoever runs Nasby has given her another name to sign in with. What's kept here by that name alone goes along, also when the app was closed as
    /// it was changed. Nothing stays for whoever gets the old one.
    func testWhatIsKeptByHerNameGoesAlongWithAnotherOne() async throws {
        FakeNAS.there.value = [home: nas(FakeNAS.mira)]
        let app = FakeApp(for: self)
        var session = await app.opened()
        let id = session.nasID(for: try XCTUnwrap(session.client).base), logins = ["mira", "mirabel", "mira.okafor"], names = logins.map { "\(id) account \($0)" }
        forgets(names)
        XCTAssertEqual(PdfTools.signatureKey(session), signatureKey(names[0]))
        try keepByName(names[0], "Mira's")
        for at in 1...2 {
            FakeNAS.there.value[home]?.people["abc"] = FakeNAS.with(["login": logins[at]], in: FakeNAS.mira)
            // The app hears of it when it comes to the front, and when it's opened again
            if at == 1 { await session.comeToFront(isOld: false) } else { session = await app.opened() }
            XCTAssertEqual(session.config?.me.login, logins[at])
            XCTAssertEqual(PdfTools.signatureKey(session), signatureKey(names[at]))
            XCTAssertEqual(Keychain().get(signatureKey(names[at])), "Mira's")
            XCTAssertNil(Keychain().get(signatureKey(names[at - 1])), "Somebody else may be called that next")
            XCTAssertEqual(RecentSearches.kept(), ["harbor lease"])
            XCTAssertEqual(Asking.Made.kept(for: asker(names[at]))?.question, "tag all 2024 bills as paid")
            XCTAssertNil(Asking.Made.kept(for: asker(names[at - 1])))
        }
    }

    /// Somebody was called Mirabel before, and has a signature here still. Mira, who is called that now, isn't offered it, whether or not she has one of her own.
    func testNobodyIsOfferedTheSignatureOfWhoeverHadTheNameBefore() async throws {
        for hers in ["Mira's", nil] {
            FakeNAS.there.value = [home: nas(FakeNAS.mira)]
            let app = FakeApp(for: self), session = await app.opened(), id = session.nasID(for: try XCTUnwrap(session.client).base)
            let names = ["mira", "mirabel", "kim"].map { "\(id) account \($0)" }
            forgets(names)
            Keychain().set(hers, for: signatureKey(names[0]))
            Keychain().set("The other's", for: signatureKey(names[1]))
            FakeNAS.there.value[home]?.people["abc"] = FakeNAS.with(["login": "mirabel"], in: FakeNAS.mira)
            await session.refreshConfig()
            XCTAssertEqual(session.config?.me.login, "mirabel")
            XCTAssertEqual(Keychain().get(signatureKey(names[1])), hers)

            // Kim is somebody else: another name and another sign-in. Neither has the other's
            FakeNAS.there.value[home]?.people["kim"] = FakeNAS.person("Kim", level: "editor")
            session.ended()
            try await session.signIn(password: "harbor", name: "kim", code: nil)
            XCTAssertEqual(session.config?.me.login, "kim")
            XCTAssertNil(Keychain().get(PdfTools.signatureKey(session)))
            XCTAssertEqual(Keychain().get(signatureKey(names[1])), hers)
        }
    }

    /// Whoever runs Nasby has given her another name to sign in with. The options kept here are still hers: what she chooses goes out, and holds.
    func testHerOptionsStayHersWithAnotherSignInName() async throws {
        FakeNAS.there.value = [home: nas(FakeNAS.mira)]
        FakeNAS.there.value[home]?.options = #"{"ui.currency": "USD"}"#
        let session = await FakeApp(for: self).opened(), client = try XCTUnwrap(session.client), nas = session.nasID(for: client.base)
        XCTAssertEqual(session.optionsKept?.who, "\(nas) account mira")
        for (login, chosen) in [("mirabel", "NOK"), ("mira.okafor", "SEK")] {
            FakeNAS.there.value[home]?.people["abc"] = FakeNAS.with(["login": login], in: FakeNAS.mira)
            // The app hears of it when it asks who this is, and with the answer to a change of her own
            if login == "mirabel" { try await session.refreshMe(from: client) } else { _ = await session.save(myName: "Mira") }
            XCTAssertEqual(session.config?.me.login, login)
            XCTAssertEqual(session.optionsKept?.who, "\(nas) account \(login)")
            FakeNAS.asked.value = []
            session.choose(["ui.currency": .text(chosen)])
            await until { !session.hasUnsentOptions }
            XCTAssertTrue(FakeNAS.asked.value.contains("PUT \(home)/api/prefs abc"))
            await session.refreshConfig()
            XCTAssertEqual(session.kept("ui.currency"), .text(chosen))
            XCTAssertEqual(FakeNAS.there.value[home]?.options, #"{"ui.currency":"\#(chosen)"}"#)
        }
    }

    /// She chose something while the NAS was away, and it has another name for her as it comes back. What she chose goes out then, and holds, also when the
    /// app was closed meanwhile.
    func testWhatSheChoseWithoutTheNASGoesOutUnderHerNewName() async throws {
        for wasClosed in [false, true] {
            FakeNAS.there.value = [home: nas(FakeNAS.mira)]
            FakeNAS.there.value[home]?.options = #"{"ui.currency": "USD"}"#
            let app = FakeApp(for: self), there = FakeNAS.there.value
            var session = await app.opened()
            FakeNAS.there.value = [:]
            session.choose(["ui.currency": .text("NOK")])
            await until { session.away }
            XCTAssertTrue(session.hasUnsentOptions)

            FakeNAS.there.value = there
            FakeNAS.there.value[home]?.people["abc"] = FakeNAS.with(["login": "mirabel"], in: FakeNAS.mira)
            if wasClosed { session = await app.opened() } else { await session.comeToFront(isOld: false) }
            XCTAssertEqual(session.config?.me.login, "mirabel")
            XCTAssertEqual(session.kept("ui.currency"), .text("NOK"), "It doesn't spring back")
            await until { FakeNAS.there.value[home]?.options == #"{"ui.currency":"NOK"}"# }
            await until { !session.hasUnsentOptions }
            await session.refreshConfig()
            XCTAssertEqual(session.kept("ui.currency"), .text("NOK"))
        }
    }

    /// Somebody else signs in, and what she chose isn't theirs.
    func testWhatSheChoseIsNobodyElses() async throws {
        FakeNAS.there.value = [home: nas(FakeNAS.mira)]
        FakeNAS.there.value[home]?.people["kim"] = FakeNAS.person("Kim", level: "editor")
        FakeNAS.there.value[home]?.options = #"{"ui.currency": "USD"}"#
        let session = await FakeApp(for: self).opened(), there = FakeNAS.there.value
        FakeNAS.there.value = [:]
        session.choose(["ui.currency": .text("NOK")])
        await until { session.away }
        session.ended()
        FakeNAS.there.value = there
        try await session.signIn(password: "harbor", name: "kim", code: nil)
        XCTAssertEqual(session.config?.me.login, "kim")
        XCTAssertEqual(session.kept("ui.currency"), .text("USD"))
        XCTAssertFalse(session.hasUnsentOptions)
    }

    /// Her name is all that goes, and what she signs in with is what she's called again once it's empty.
    func testAnAccountChangesItsNameAndNothingElse() async throws {
        FakeNAS.there.value = [home: nas(FakeNAS.mira)]
        let session = await FakeApp(for: self).opened()
        for (typed, name) in [("Mira Okafor", "Mira Okafor"), ("", "mira")] {
            let why = await session.save(myName: typed)
            XCTAssertNil(why)
            XCTAssertEqual(told("/api/me"), ["name": typed])
            XCTAssertEqual(session.config?.me.name, name)
            XCTAssertEqual(session.config?.me.login, "mira")
        }
        FakeNAS.there.value[home]?.refuses["/api/me"] = (400, "Use a name of up to 60 characters")
        let why = await session.save(myName: "M")
        XCTAssertEqual(why, "Use a name of up to 60 characters")
        XCTAssertEqual(session.config?.me.name, "mira")
    }

    /// The owner changes three things, anybody else one. What's typed stays when the NAS won't have it.
    func testTheDetailsAsTheyAreTyped() async throws {
        FakeNAS.there.value = [home: nas(FakeNAS.sam)]
        FakeNAS.there.value[home]?.refuses["/api/me"] = (409, "An account here signs in with that name already. Pick another.")
        var session = await FakeApp(for: self).opened(), window = try await page(DetailsView(of: session.config?.me, said: .constant(nil)), of: session)
        await until { self.fields(window).count == 3 }
        var all = fields(window)
        guard all.count == 3 else { return XCTFail("There are \(all.count) fields") }
        XCTAssertEqual(all.map(\.text), ["Sam", "sam", "sam@example.com"])
        XCTAssertTrue(all[0].becomeFirstResponder())
        all[0].insertText(" Okafor")
        await until { all[0].text == "Sam Okafor" }
        XCTAssertTrue(all[1].becomeFirstResponder())
        all[1].insertText("my")
        await until { all[1].text == "sammy" }
        XCTAssertTrue(all[2].becomeFirstResponder())
        enter(all[2])
        await until { self.told("/api/me") != nil }
        XCTAssertEqual(told("/api/me"), ["name": "Sam Okafor", "login": "sammy", "email": "sam@example.com"])
        try await Task.sleep(for: .milliseconds(400))
        XCTAssertEqual(fields(window).map(\.text), ["Sam Okafor", "sammy", "sam@example.com"])
        XCTAssertEqual(session.config?.me.login, "sam")

        FakeNAS.there.value = [home: nas(FakeNAS.mira)]
        session = await FakeApp(for: self).opened()
        var said: Said?
        window = try await page(DetailsView(of: session.config?.me, said: Binding(get: { said }, set: { said = $0 })), of: session)
        await until { self.fields(window).count == 1 }
        all = fields(window)
        XCTAssertEqual(all.map(\.text), ["Mira"])
        XCTAssertTrue(all[0].becomeFirstResponder())
        all[0].insertText(" Okafor")
        await until { all[0].text == "Mira Okafor" }
        enter(all[0])
        await until { session.config?.me.name == "Mira Okafor" }
        XCTAssertEqual(told("/api/me"), ["name": "Mira Okafor"])
        await until { said?.words == "Saved" }
    }

    // ---------------------------------------------------------------- one's own password

    /// The owner's signs everybody out and brings this iPhone a new sign-in, anybody else's leaves it the one it has. Either way it's in.
    func testThisIPhoneStaysSignedInWithANewPassword() async throws {
        for (me, path, token) in [(FakeNAS.sam, "/api/settings/password", "new-abc"), (FakeNAS.owner, "/api/settings/password", "new-abc"),
                                  (FakeNAS.alex, "/api/me/password", "abc"), (FakeNAS.mira, "/api/me/password", "abc"), (FakeNAS.kim, "/api/me/password", "abc")] {
            FakeNAS.there.value = [home: nas(me)]
            let app = FakeApp(for: self), session = await app.opened(), key = session.config?.me.key
            var how = await session.changePassword(from: "harbour", to: "harbor lantern low")
            XCTAssertFalse(how.done)
            XCTAssertEqual(how.why, "Your current password isn't right")
            XCTAssertEqual(session.client?.token, "abc")
            how = await session.changePassword(from: "harbor", to: "harbor lantern low")
            XCTAssertTrue(how.done)
            XCTAssertNil(how.why)
            let one = "POST \(home)\(path) abc"
            XCTAssertEqual(FakeNAS.asked.value.filter { $0.contains(path) }, [one, one], "Each was sent once")
            XCTAssertEqual(told(path), ["current_password": "harbor", "password": "harbor lantern low"])
            let gone = await app.timesGone()
            XCTAssertEqual(gone, 0)
            XCTAssertEqual([session.client?.token, app.keychain.get(Session.tokenKey), app.store.account?.token], [token, token, token], me)
            await session.refreshConfig()
            XCTAssertEqual(session.phase, .signedIn)
            XCTAssertEqual(session.config?.me.key, key)
            let again = await app.opened(at: home, with: app.keychain.get(Session.tokenKey))
            XCTAssertEqual(again.phase, .signedIn)
        }
    }

    /// The NAS signs everybody out before it says so, this iPhone too. Whatever the app asks for meanwhile, or had asked for before and gets there
    /// late, goes with the new sign-in.
    func testNothingAskedMeanwhileEndsTheSession() async throws {
        FakeNAS.there.value = [home: nas(FakeNAS.sam)]
        FakeNAS.there.value[home]?.takesToRenew = 0.5
        let app = FakeApp(for: self), session = await app.opened(), client = try XCTUnwrap(session.client)
        let late = client.request("/api/config"), change = Task { await session.changePassword(from: "harbor", to: "harbor lantern low") }
        await until { FakeNAS.there.value[self.home]?.people["new-abc"] != nil }
        XCTAssertEqual(client.token, "abc", "The NAS hasn't said it yet")
        var state = Loaded<Security>.waiting
        await session.load(Binding(get: { state }, set: { state = $0 })) { try await $0.security() }
        XCTAssertNotNil(state.value)
        XCTAssertEqual(session.phase, .signedIn)
        let how = await change.value
        XCTAssertTrue(how.done)
        let (_, reply) = try await client.send(late)
        XCTAssertEqual(reply.statusCode, 200)
        // What's fetched as it comes, too
        let again = Task { await session.changePassword(from: "harbor lantern low", to: "harbor lantern high") }
        await until { FakeNAS.there.value[self.home]?.people["new-new-abc"] != nil }
        async let saved = client.download(client.fileURL(3)), itself = client.fileItself(4)
        let (file, answer) = try await (saved, itself)
        XCTAssertEqual(try String(contentsOf: file, encoding: .utf8), "paper")
        XCTAssertEqual(answer?.statusCode, 200)
        let how2 = await again.value
        XCTAssertTrue(how2.done)
        XCTAssertEqual(client.token, "new-new-abc")
        XCTAssertEqual(session.phase, .signedIn)
        // And what changes something. It's taken once, and whole
        FakeNAS.there.value[home]?.takesFiles = true
        let last = Task { await session.changePassword(from: "harbor lantern high", to: "harbor lantern far") }
        await until { FakeNAS.there.value[self.home]?.people["new-new-new-abc"] != nil }
        FakeNAS.asked.value = []
        let picked = try app.pick("paper.pdf"), who = sam
        async let named = session.save(who), sent = client.upload(Data("deed".utf8), name: "deed.pdf", to: "Photos")
        async let picks = client.upload(file: picked, name: "paper.pdf", to: "Photos")
        let (why, first, second) = try await (named, sent, picks)
        XCTAssertNil(why)
        XCTAssertEqual([first.bytes, second.bytes], [4, 5])
        XCTAssertEqual(FakeNAS.took.value.sorted { $0.count < $1.count }, [Data("deed".utf8), Data("paper".utf8)])
        XCTAssertEqual(told("/api/me"), ["name": "Sam Okafor", "login": "sam", "email": "sam@example.com"])
        XCTAssertEqual(session.config?.me.name, "Sam Okafor")
        for one in ["PUT \(home)/api/me ", "name=deed.pdf", "name=paper.pdf"] {
            XCTAssertEqual(FakeNAS.asked.value.filter { $0.contains(one) }.map { $0.split(separator: " ").last }, ["new-new-abc", "new-new-new-abc"], one)
        }
        let how3 = await last.value
        XCTAssertTrue(how3.done)
        XCTAssertEqual(session.phase, .signedIn)
    }

    /// A session that has really ended is over at once: asked once more, the NAS would only say it again.
    func testASessionThatHasEndedIsStillFoundOut() async throws {
        FakeNAS.there.value = [home: nas(FakeNAS.sam)]
        let session = await FakeApp(for: self).opened()
        FakeNAS.there.value = [home: .init()]
        FakeNAS.asked.value = []
        var state = Loaded<Me>.waiting
        await session.load(Binding(get: { state }, set: { state = $0 })) { try await $0.me() }
        XCTAssertEqual(session.phase, .signIn)
        XCTAssertEqual(FakeNAS.asked.value, ["GET \(home)/api/me abc"])
    }

    // ---------------------------------------------------------------- one's second step

    /// How many rows each card of the page has. The page itself comes before a sheet that's over it.
    private func rows(_ window: UIWindow) -> [Int] {
        (list(window) as? UICollectionView).map { all in (0..<all.numberOfSections).map(all.numberOfItems) } ?? []
    }

    /// The only button in the bar of a sheet, as a finger taps it.
    private func tapBar(of sheet: UIViewController?) throws {
        func buttons(_ one: UIViewController) -> [UIBarButtonItem] {
            let own = (one as? UINavigationController)?.topViewController?.navigationItem
            return (own.map { ($0.leadingItemGroups + $0.trailingItemGroups).flatMap(\.barButtonItems) } ?? []) + one.children.flatMap(buttons)
        }
        let button = try XCTUnwrap(buttons(try XCTUnwrap(sheet)).first)
        if let action = button.primaryAction { return action.performWithSender(nil, target: nil) }
        _ = UIApplication.shared.sendAction(try XCTUnwrap(button.action), to: button.target, from: button, for: nil)
    }

    /// Two-step sign-in with its question open over it: the page, and the sheet with the field for the password.
    private func asking(_ what: TwoStepAsk, of session: Session) async throws -> (window: UIWindow, sheet: UIViewController?) {
        let window = try await page(TwoStepView(asking: what), of: session)
        await until { self.fields(window).count == 1 && !self.rows(window).isEmpty }
        // What the page asks as it opens is over
        try await Task.sleep(for: .milliseconds(500))
        return (window, window.rootViewController?.presentedViewController)
    }

    /// It's asked for as the page opens, and once more when that's pulled down. How many recovery codes are left the NAS says to its owner alone.
    func testThePageOfTheSecondStepAsks() async throws {
        for (me, wanted, cards) in [(FakeNAS.sam, ["/api/me"], [2]), (twoStep(FakeNAS.sam), ["/api/me", "/api/security"], [3]),
                                    (twoStep(FakeNAS.alex), ["/api/me"], [3]), (twoStep(FakeNAS.mira), ["/api/me"], [3])] {
            FakeNAS.there.value = [home: nas(me)]
            let session = await FakeApp(for: self).opened(), window = try await page(TwoStepView(), of: session)
            await until { self.asked().count >= wanted.count && self.rows(window) == cards }
            try await Task.sleep(for: .milliseconds(400))
            XCTAssertEqual(asked(), wanted)
            FakeNAS.asked.value = []
            try XCTUnwrap(list(window)?.refreshControl, "It can't be pulled down").sendActions(for: .valueChanged)
            await until { self.asked().filter(wanted.contains) == wanted }
            try await Task.sleep(for: .milliseconds(400))
            XCTAssertEqual(asked().filter(["/api/me", "/api/security"].contains), wanted, "Besides what the app asks for itself")
        }
    }

    /// New recovery codes, or off and on again: the page before this one is told the number, and doesn't show the one from before.
    func testThePageOfTheSecondStepSaysHowManyCodesAreLeftNow() async throws {
        var owner = nas(twoStep(FakeNAS.sam))
        owner.codesLeft = 10
        FakeNAS.there.value = [home: owner]
        var heard: [Int?] = []
        let session = await FakeApp(for: self).opened()
        _ = try await page(TwoStepView(codesLeft: 3) { heard.append($0) }, of: session)
        await until { heard == [10] }
    }

    /// The NAS has turned it off, and its answer is lost, with whatever is asked after that. The page says it's from before, and once the NAS is
    /// found again how it is.
    func testThePageCatchesUpWithAnAnswerThatWasLost() async throws {
        FakeNAS.there.value = [home: nas(twoStep(FakeNAS.sam))]
        let session = await FakeApp(for: self).opened(), (window, sheet) = try await asking(.off, of: session)
        XCTAssertEqual(rows(window), [3])
        FakeNAS.there.value[home]?.loses = ["/api/me/2fa/disable", "/api/me"]
        await write("harbor", in: fields(window)[0])
        enter(fields(window)[0])
        await until { sheet?.presentedViewController != nil }           // it says what may have come of it
        sheet?.presentedViewController?.dismiss(animated: false)
        await until { sheet?.presentedViewController == nil }
        try tapBar(of: sheet)
        await until { session.isBehind }
        XCTAssertTrue(session.away)
        XCTAssertEqual(rows(window), [3], "That's how it was")
        FakeNAS.there.value[home]?.loses = []
        let isBack = await session.isBack()
        XCTAssertTrue(isBack)
        await until { self.rows(window) == [2] }
        XCTAssertEqual(session.config?.me.twofa, false)
        XCTAssertFalse(session.isBehind)
    }

    /// The NAS has said yes, and nothing after that. The page goes by the yes at once.
    func testThePageGoesByAYesAtOnce() async throws {
        for me in [FakeNAS.sam, FakeNAS.alex] {
            FakeNAS.there.value = [home: nas(twoStep(me))]
            let session = await FakeApp(for: self).opened(), (window, _) = try await asking(.off, of: session)
            FakeNAS.there.value[home]?.loses = ["/api/me", "/api/config"]
            await write("harbor", in: fields(window)[0])
            enter(fields(window)[0])
            await until { self.rows(window) == [2] }
            XCTAssertEqual(session.config?.me.twofa, false)
            await until { session.isBehind }
            XCTAssertEqual(rows(window), [2])

            // Turned on, without the sheet for it: nothing here can tap its button
            let client = try XCTUnwrap(session.client)
            _ = try await client.twoStepConfirm(code: "314159", for: session.config?.me)
            session.hasTwoStep(true, by: client)
            await until { self.rows(window) == [3] }
            XCTAssertEqual(session.config?.me.twofa, true)
        }
        // An older NAS says it to Security, and not with who somebody is
        FakeNAS.there.value = [home: nas(FakeNAS.owner)]
        let session = await FakeApp(for: self).opened()
        session.hasTwoStep(true, by: try XCTUnwrap(session.client))
        XCTAssertNil(session.config?.me.twofa)
    }

    /// Other recovery codes are as many as there are now.
    func testNewRecoveryCodesAreCounted() async throws {
        FakeNAS.there.value = [home: nas(twoStep(FakeNAS.sam))]
        let session = await FakeApp(for: self).opened(), (window, sheet) = try await asking(.codes, of: session)
        await write("harbor", in: fields(window)[0])
        enter(fields(window)[0])
        await until { self.asked().contains("/api/me/2fa/recovery") && self.fields(window).isEmpty }
        FakeNAS.asked.value = []
        try tapBar(of: sheet)
        await until { self.asked() == ["/api/me", "/api/security"] }

        let client = try XCTUnwrap(session.client), left = await TwoStepView.codesLeft(of: session.config?.me, by: client)
        XCTAssertEqual(left, 2)
        // Security says it on a NAS where accounts have no switches
        let older = await TwoStepView.codesLeft(of: Me(name: "Owner", role: "owner", owner: true, twofa: true), by: client)
        XCTAssertNil(older)
        FakeNAS.there.value[home]?.trouble = ["/api/security"]
        let none = await TwoStepView.codesLeft(of: session.config?.me, by: client)
        XCTAssertNil(none)
    }

    /// iOS takes a picture of the app for the app switcher as it's put away. The key for an authenticator and the recovery codes aren't in it.
    func testTheKeyAndTheCodesAreNotInTheAppSwitcher() async throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        FakeNAS.there.value = [home: nas(FakeNAS.sam)]
        let session = await FakeApp(for: self).opened()
        let key = TwoStepSetupView(setup: TwoStepSetup(secret: "MZXW6YTBOI", uri: "otpauth://totp/Nasby?secret=MZXW6YTBOI")) {}
        let codes = RecoveryCodesView(codes: ["dune-lark-11", "dune-lark-12"]), password = TwoStepSheet(ask: .on)
        for (page, isSecret) in [(AnyView(key), true), (AnyView(codes), true), (AnyView(password), false)] {
            let window = try show(UIHostingController(rootView: page.environment(session)))
            await until { !self.rows(window).isEmpty }
            NotificationCenter.default.post(name: UIScene.didEnterBackgroundNotification, object: scene)
            XCTAssertEqual(scene.windows.contains { $0.windowLevel > .alert }, isSecret)
            FilesExtra.Curtain.shared.open()
            window.isHidden = true
            window.rootViewController = nil
            try await Task.sleep(for: .milliseconds(50))
        }
    }

    // ---------------------------------------------------------------- where the code for a forgotten password goes

    /// The owner's own address is there to begin with, and the way to the account that sends is there whether or not there's one.
    func testThePageForARecoveryAddress() async throws {
        for (me, address, canSend, starts, cards) in [(FakeNAS.sam, "", true, "sam@example.com", 4), (FakeNAS.sam, "", false, "sam@example.com", 4),
                                                      (FakeNAS.sam, "sam@example.com", true, "", 5), (FakeNAS.owner, "", true, "", 4)] {
            FakeNAS.there.value = [home: nas(me)]
            FakeNAS.there.value[home]?.reset = #"{"email": "\#(address)", "can_send": \#(canSend)}"#
            let session = await FakeApp(for: self).opened(), window = try await page(RecoveryEmailView(), of: session)
            await until { self.fields(window).count == 1 }
            try await Task.sleep(for: .milliseconds(300))
            XCTAssertEqual(fields(window).first?.text, starts)
            XCTAssertEqual(rows(window).count, cards)
        }
    }

    /// Where the page has two columns, an address and the button for its code are in the same one. The way to the account that sends stands under all else.
    func testAnAddressAndItsButtonStandTogether() async throws {
        func lists(_ view: UIView) -> [UICollectionView] { (view as? UICollectionView).map { [$0] } ?? view.subviews.flatMap(lists) }
        let space = Space.shared, before = (space.isTight, space.isAcross)
        defer { (space.isTight, space.isAcross) = before }
        (space.isTight, space.isAcross) = (true, true)
        FakeNAS.there.value = [home: nas(FakeNAS.sam)]
        FakeNAS.there.value[home]?.reset = #"{"email": "sam@example.com", "can_send": true}"#
        let session = await FakeApp(for: self).opened()
        for size in [CGSize(width: 951, height: 669), CGSize(width: 843, height: 390)] {
            let window = try show(UIViewController())
            window.frame.size = size
            window.rootViewController = UIHostingController(rootView: NavigationStack { RecoveryEmailView() }.environment(session))
            await until { lists(window).count == 2 && self.fields(window).count == 1 }
            let sides = lists(window).sorted { $0.convert($0.bounds, to: nil).minX < $1.convert($1.bounds, to: nil).minX }, address = try XCTUnwrap(fields(window).first)
            XCTAssertEqual(sides.map(\.numberOfSections), [1, 4], "That it's on, and beside it the address, its button, what it's for and the way on. \(size.width) wide")
            XCTAssertEqual(sides.map(address.isDescendant), [false, true], "\(size.width) wide")
        }
    }

    // ---------------------------------------------------------------- where one's signed in

    func testWhereSomebodyIsSignedIn() async throws {
        FakeNAS.there.value = [home: .init(people: ["abc": FakeNAS.mira, "laptop": FakeNAS.mira, "tablet": FakeNAS.mira, "kim": FakeNAS.alex])]
        let session = await FakeApp(for: self).opened(), client = try XCTUnwrap(session.client)
        let rows = try await client.mySessions()
        XCTAssertEqual(rows.map(\.id), ["abc", "laptop", "tablet"], "Only her own")
        XCTAssertEqual(rows.map(\.current), [true, false, false])
        XCTAssertEqual(rows.first?.agent, "Safari on Mac")
        for (id, ended) in [("laptop", 1), ("laptop", 0), ("others", 1), ("others", 0)] {
            let out = try await client.endMySession(id)
            XCTAssertEqual(out, ended, id)
        }
        XCTAssertTrue(FakeNAS.asked.value.contains("POST \(home)/api/me/sessions/laptop/end abc"))
        XCTAssertEqual(FakeNAS.there.value[home]?.people.keys.sorted(), ["abc", "kim"])
        await session.refreshConfig()
        XCTAssertEqual(session.phase, .signedIn)
    }

    private func list(_ view: UIView) -> UIScrollView? {
        if let one = view as? UIScrollView, one.bounds.height > 200, one.window != nil { return one }
        return view.subviews.lazy.compactMap(list).first
    }

    /// How far down its list is and how long, once it's as wide as the window and holds still.
    private func place(_ window: UIWindow) async throws -> (at: CGFloat, of: CGFloat) {
        var last: (CGFloat, CGFloat) = (-1, -1), same = 0
        for _ in 0..<80 where same < 6 {
            try await Task.sleep(for: .milliseconds(80))
            let now = list(window).map { ($0.contentOffset.y + $0.adjustedContentInset.top, $0.contentSize.height) } ?? (-1, -1)
            same = now == last && list(window)?.bounds.width == window.bounds.width ? same + 1 : 0
            last = now
        }
        return last
    }

    /// The page comes up on an iPhone on its side, or a folding one that's open, as long as it is once that was turned and is back.
    /// Until then the last of the sign-ins was cut off.
    func testEverySignInIsWhole() async throws {
        FakeNAS.there.value = [home: .init(people: ["abc": FakeNAS.mira, "laptop": FakeNAS.mira, "tablet": FakeNAS.mira])]
        let session = await FakeApp(for: self).opened()
        for size in [CGSize(width: 951, height: 669), CGSize(width: 843, height: 390)] {
            let window = try show(UIViewController())
            window.frame.size = size
            window.rootViewController = UIHostingController(rootView: NavigationStack { SignInsView() }.environment(session))
            await until { (self.list(window)?.contentSize.height ?? 0) > 100 }
            let came = try await place(window)
            window.frame.size.width -= 30
            _ = try await place(window)
            window.frame.size.width += 30
            let back = try await place(window)
            XCTAssertEqual(came.of, back.of, accuracy: 1, "\(size.width) wide")
        }
    }

    /// A long list goes on where it was when the iPhone is opened and folded again, or turned.
    func testManySignInsGoOnWhereTheyWere() async throws {
        let signs = ["abc"] + (10..<40).map { "s\($0)" }
        FakeNAS.there.value = [home: .init(people: Dictionary(uniqueKeysWithValues: signs.map { ($0, FakeNAS.alex) }))]
        try await goesOnWhereItWas(SignInsView(), of: await FakeApp(for: self).opened(), rows: signs.count)
    }

    func goesOnWhereItWas(_ list: some View, of session: Session, rows: Int) async throws {
        for (narrow, wide) in [(CGSize(width: 466, height: 678), CGSize(width: 951, height: 669)), (CGSize(width: 402, height: 874), CGSize(width: 874, height: 402))] {
            let window = try await page(list, of: session)
            window.frame.size = narrow
            await until { (self.list(window)?.contentSize.height ?? 0) > 1500 }
            let all = try XCTUnwrap(self.list(window))
            all.setContentOffset(CGPoint(x: 0, y: 900 - all.adjustedContentInset.top), animated: true)
            let was = try await place(window), row = was.of / CGFloat(rows)
            XCTAssertEqual(was.at, 900, accuracy: 70, "a good way down; the bar above it may have become lower meanwhile")
            window.frame.size = wide
            let opened = try await place(window)
            XCTAssertLessThan(opened.of, was.of * 0.75, "Two beside each other")
            XCTAssertEqual(opened.at / opened.of, was.at / was.of, accuracy: 0.08, "\(wide.width) wide")
            window.frame.size = narrow
            let folded = try await place(window)
            XCTAssertEqual(folded.at, was.at, accuracy: row, "\(narrow.width) wide again")
        }
    }

    // ---------------------------------------------------------------- and nothing of it stays here

    /// All that's in it, with what's kept as data as the text it holds.
    func inWords(_ kept: Any) -> String {
        switch kept {
        case let data as Data: String(decoding: data, as: UTF8.self)
        case let all as [String: Any]: all.map { "\($0) \(inWords($1))" }.joined(separator: "\n")
        case let all as [Any]: all.map { inWords($0) }.joined(separator: "\n")
        default: String(describing: kept)
        }
    }

    /// Passwords, codes and the key for an authenticator: typed or shown, and kept nowhere on this iPhone.
    func testNoSecretOfOnesOwnAccountIsKept() async throws {
        let secrets = ["harbor lantern low", "314159", "MZXW6YTBOI", "dune-lark-11", "fern-wren-21"]
        FakeNAS.there.value = [home: nas(FakeNAS.sam)]
        let app = FakeApp(for: self), session = await app.opened(), me = session.config?.me
        let why = await session.attempt {
            _ = try await $0.twoStepStart(password: "harbor", for: me)
            _ = try await $0.twoStepConfirm(code: "314159", for: me)
            _ = try await $0.twoStepNewCodes(password: "harbor", for: me)
        }
        XCTAssertNil(why)
        let how = await session.changePassword(from: "harbor", to: "harbor lantern low")
        XCTAssertTrue(how.done)
        XCTAssertEqual(FakeNAS.told.value.flatMap(\.what.values).filter(secrets.contains).count, 2, "They were sent")
        await app.files.last?.value         // what's left for the Files app is written by then
        let own = try XCTUnwrap(app.defaults.persistentDomain(forName: app.name))
        for kept in [own, UserDefaults.standard.dictionaryRepresentation()] {
            let words = inWords(kept)
            for secret in secrets { XCTAssertFalse(words.contains(secret), secret) }
        }
        XCTAssertTrue(inWords(try XCTUnwrap(own["account.me"])).contains("owner"), "What the Files app gets of who's signed in was looked through too")
        for one in FakeNAS.asked.value { for secret in secrets { XCTAssertFalse((one.removingPercentEncoding ?? one).contains(secret), one) } }
    }

    // ---------------------------------------------------------------- NAS settings in the web's new order

    /// The pages under each heading, as this account has them.
    private func pages(_ me: Me?) -> [[String]] {
        SettingGroup.Heading.allCases.map { heading in [heading.title(for: me)] + SettingGroup.shown(to: me).filter { $0.heading == heading }.map(\.title) }
    }

    /// As on the web from 0.29.0 on, and the same for the owner and an Admin. A NAS without switches has the list it had.
    func testTheListHasTheWebsNewOrder() {
        let files = ["Files", "Drives & folders", "Filing", "Photos & media", "AI"]
        for me in [owner, admin] {
            XCTAssertEqual(pages(me), [files, ["Security", "Accounts", "Sharing", "Activity"], ["System", "Connections", "Backups", "Updates"]])
            let new = SettingGroup.shown(to: me).filter { $0.heading == .access }
            XCTAssertEqual(new.map(\.id), ["accounts", "sharing", "security"], "Alerts lead to the last one by the name it had")
            XCTAssertEqual(new.map(\.icon), ["person.2", "square.and.arrow.up", Page.activity.icon])
            XCTAssertEqual(new.map(\.note), [
                "Everyone else who can use this Nasby, and where their private folders are.",
                "Links that share a file or folder with anyone, links for getting files from someone, and sending from your phone.",
                "Who signed in and from where, and what happened in Nasby.",
            ])
        }
        for me in [olderOwner, nil] {
            XCTAssertEqual(pages(me), [files, ["Access", "Connections", "People & sharing", "Security"], ["System", "Backups", "Updates"]])
        }
    }

    /// What there is to find under a page, in its order there.
    private func under(_ page: String, _ me: Me) -> [String] {
        SettingHit.all(for: me).filter { $0.path == page || $0.path.hasPrefix("\(page) › ") }.map(\.label)
    }

    /// What's one's own is on "Your account", whoever runs Nasby. Nothing is in two places, and nothing is where it was.
    func testEachSettingIsFoundWhereItIsNow() throws {
        let own = ["Your account", "Password", "Two-step sign-in", "Passkeys", "Where you're signed in"]
        XCTAssertEqual(under("Your account", admin), own)
        XCTAssertEqual(under("Your account", owner), own + ["Password reset by email", "Sending email", "Server", "Port", "User name", "App password", "Send as (optional)"])
        XCTAssertEqual(under("Activity", admin), ["What happened"])
        XCTAssertEqual(under("Activity", owner), ["Signed-in browsers", "What happened"])
        for me in [owner, admin] {
            let all = SettingHit.all(for: me), pages = all.filter { $0.rank == 1 }.map(\.label)
            XCTAssertEqual(under("Accounts", me), ["Accounts", "Private folders", "Folder they're kept in"])
            XCTAssertEqual(under("Sharing", me), ["Share links", "Upload links", "Send from your phone"])
            for gone in ["Security", "People & sharing"] { XCTAssertEqual(under(gone, me), [], gone) }
            XCTAssertEqual(Set(all.map(\.id)).count, all.count, "Each has an id of its own")
            XCTAssertEqual(Set(pages).count, pages.count, "None is there twice")
            guard case .page(.activity)? = all.first(where: { $0.label == "What happened" })?.place else { XCTFail("not to the log"); continue }

            for (typed, label) in ["password": "Password", "change your password": "Password", "two-step": "Two-step sign-in", "2fa": "Two-step sign-in", "two-factor": "Two-step sign-in",
                                   "authenticator": "Two-step sign-in", "recovery codes": "Two-step sign-in", "passkeys": "Passkeys", "face id": "Passkeys", "security key": "Passkeys",
                                   "where you're signed in": "Where you're signed in", "devices": "Where you're signed in"] {
                let found = SettingHit.find(typed, in: all)
                XCTAssertEqual(found.first?.label, label, typed)
                XCTAssertEqual(found.first?.path, "Your account", typed)
                guard case .me? = found.first?.place else { XCTFail("\(typed): not to one's own account"); continue }
            }
            for typed in ["password", "two-step", "passkeys"] { XCTAssertFalse(SettingHit.find(typed, in: all).contains { $0.path.hasPrefix("Activity") }, typed) }
            // In the web's words, and by the names they had
            for (typed, label) in ["accounts": "Accounts", "family": "Accounts", "permissions": "Accounts", "admin": "Accounts",
                                   "private folders": "Private folders", "home folders": "Private folders", "share public": "Share links", "file request": "Upload links",
                                   "camera roll": "Send from your phone", "what happened": "What happened"] {
                XCTAssertEqual(SettingHit.find(typed, in: all).first?.label, label, typed)
            }
            for typed in ["activity", "activity log", "log", "everything that happened"] { XCTAssertTrue(SettingHit.find(typed, in: all).contains { $0.label == "What happened" }, typed) }
        }
        // The owner's alone
        for (typed, label) in ["security": "Signed-in browsers", "signed-in browsers": "Signed-in browsers",
                               "forgot password": "Password reset by email", "recovery email address": "Password reset by email"] {
            XCTAssertTrue(SettingHit.find(typed, in: SettingHit.all(for: owner)).contains { $0.label == label }, typed)
            XCTAssertFalse(SettingHit.find(typed, in: SettingHit.all(for: admin)).contains { $0.label == label }, typed)
        }
        guard case .security? = SettingHit.find("signed-in browsers", in: SettingHit.all(for: owner)).first?.place else { return XCTFail("not to Activity") }
        // To the page for the address, which leads on to the account that sends. A setting of that one opens it itself
        let reset = SettingHit.all(for: owner).filter { $0.path == "Your account › Password reset by email" }
        guard case .web(let web)? = reset.first?.place else { return XCTFail("not to the page for the recovery address") }
        XCTAssertEqual(web.page, "settings/reset")
        for one in reset.dropFirst() { guard case .part(let part) = one.place, part.id == "reset" else { XCTFail(one.label); continue } }
    }

    /// Search has them too, each once.
    func testSearchFindsEachOfThemOnce() throws {
        let both = ["your account", "password", "two-step sign-in", "passkeys", "where you're signed in", "accounts", "private folders",
                    "share links", "upload links", "send from your phone", "what happened"]
        for (me, names) in [(owner, both + ["password reset by email", "signed-in browsers"]), (admin, both)] {
            for name in names {
                let found = GoTo.find(name, for: try config(me)).map { $0.words.lowercased() }
                XCTAssertEqual(found.first, name)
                XCTAssertEqual(found.filter { $0 == name }.count, 1, name)
            }
            XCTAssertEqual(GoTo.find("home folders", for: try config(me)).first?.words, "Private folders", "By the name it had")
            for typed in ["activity", "what changed"] {
                XCTAssertEqual(GoTo.find(typed, for: try config(me)).map(\.words), ["Activity"], "\(typed): the menu's page, and not one of its lists")
            }
        }
        for name in ["password reset by email", "signed-in browsers"] { XCTAssertEqual(GoTo.find(name, for: try config(admin)).map(\.words), [], name) }
    }

    /// Where each of the web's names for a page of Settings leads. Some of them are of pages that were split up, renamed or moved.
    func testLinksLeadToWhereThingsAreNow() {
        let new: [String: SettingPageView.Way] = ["accounts": .accounts, "sharing": .sharing, "people": .sharing, "security": .security, "sessions": .security,
                                                  "password": .me, "twofa": .me, "passkeys": .me, "homes": .part("homes"), "reset": .recovery]
        func ways(_ me: Me?) -> [String: SettingPageView.Way] { new.reduce(into: [:]) { $0[$1.key] = SettingPageView.way($1.key, for: me) } }
        XCTAssertEqual(ways(owner), new)
        XCTAssertEqual(ways(admin), new.merging(["reset": .shut]) { $1 })
        // Without switches they lead to where these things are there
        let old = new.merging(["password": .security, "twofa": .security, "passkeys": .security, "reset": .part("reset")]) { $1 }
        for me in [olderOwner, nil] { XCTAssertEqual(ways(me), old) }
        // Somebody who doesn't run Nasby has nothing of it but their own
        for me in [mira([]), older] { for name in ["password", "twofa", "passkeys"] { XCTAssertEqual(SettingPageView.way(name, for: me), .me, name) } }

        for name in new.keys {
            XCTAssertTrue(SettingPageView.has(name), name)
            guard case .setting(name) = Route.link("#/settings/\(name)", title: "") else { XCTFail("\(name) isn't a page of this app"); continue }
        }
        for me in [owner, admin, olderOwner, nil] {
            for (name, way) in ["rules": .group("filing"), "connections": .group("connections"), "alerts": .part("alerts"), "nothing": .nowhere] as [String: SettingPageView.Way] {
                XCTAssertEqual(SettingPageView.way(name, for: me), way, name)
            }
        }
        XCTAssertFalse(SettingPageView.has("nothing"))
    }

    /// The page for the recovery address leads to the account that sends, and that one not back to it: the two would lead to each other for ever.
    func testTheAccountThatSendsLeadsNoFurther() {
        XCTAssertEqual(SettingPart.reset.web(for: owner).map(\.page), [])
        XCTAssertEqual(SettingPart.reset.shown(to: owner)?.web.map(\.page), [])
        // An older NAS has the way to the address there
        for me in [olderOwner, nil] {
            XCTAssertEqual(SettingPart.reset.web(for: me).map(\.page), ["settings/reset"])
            XCTAssertEqual(SettingPart.reset.shown(to: me)?.web.map(\.page), ["settings/reset"])
        }
        for part in [SettingPart.backups, .offsite, .offfiles] { XCTAssertEqual(part.web(for: owner).map(\.page), part.web.map(\.page), "The others keep theirs") }
    }

    /// Somebody is sent to where it is now, and on an older NAS to where it was.
    func testWordsNameThePlaceThatThereIs() {
        func sender(_ me: Me?) -> [String] {
            (SettingPart.alerts.shown(to: me)?.blocks ?? []).compactMap { block in block.note.range(of: "with the ").map { String(block.note[$0.lowerBound...]) } }
        }
        func sender(_ me: Me?, is words: String) { XCTAssertEqual(sender(me), ["with the account \(words).", "with the email account \(words)."]) }
        sender(owner, is: "under Your account, If you forget your password")
        sender(admin, is: "the owner set up for resetting the password")
        for me in [olderOwner, nil] { sender(me, is: "in Security, Password reset by email") }

        let end = "can turn it off any time in NAS settings, under"
        for (me, words) in [(owner, "You \(end) Sharing."), (admin, "You \(end) Sharing."), (mira(every), "Whoever runs Nasby \(end) Sharing."),
                            (olderOwner, "You \(end) People & sharing."), (older, "The owner \(end) People & sharing.")] {
            XCTAssertEqual(FilesExtra.turnsOff(for: me), words)
        }
        for me in [owner, admin] {
            XCTAssertTrue(SettingsView.holds(for: me).contains(": your account, drives, filing, photos and media, AI, accounts, sharing, activity, connections, backups and updates. "))
        }
        XCTAssertTrue(SettingsView.holds(for: olderOwner).contains(": drives, filing, photos and media, AI, connections, people and sharing, security, backups and updates. "))
    }

    /// Whose a browser is stands first, as in the web's list: once somebody else's is among them, and then on one's own as well.
    func testWhoseEachBrowserIs() {
        func security(_ who: [String?]) -> Security {
            Security(twofa: false, recoveryLeft: 0, sessions: who.enumerated().map { Security.Row(id: "\($0)", ip: "192.168.1.20", current: $0 == 0, who: $1) })
        }
        for (who, whose) in [(["", "kim", ""], ["You", "kim", "You"]), (["", ""], [nil, nil]), ([nil, nil], [nil, nil])] as [([String?], [String?])] {
            let all = security(who)
            XCTAssertEqual(all.sessions.map(all.whose), whose)
            XCTAssertEqual(all.sessions.map { SecurityView.detail($0, whose: all.whose($0)) }, whose.map { ($0.map { "\($0) · " } ?? "") + "192.168.1.20" })
        }
    }

    /// What's written over the page that's open.
    private func title(_ window: UIWindow) -> String? {
        func pages(_ one: UIViewController) -> UINavigationController? { one as? UINavigationController ?? one.children.lazy.compactMap(pages).first }
        return window.rootViewController.flatMap(pages)?.topViewController?.navigationItem.title
    }

    /// Each asks for what it shows, an Admin's for nothing of the owner's. On an older NAS they're the pages it had.
    func testThePagesOfSettingsAskForWhatTheyShow() async throws {
        let own = ["/api/accounts", "/api/me", "/api/me/sessions"], links = ["/api/phone", "/api/shares", "/api/upload-links"]
        let pane = "activity.pane", was = UserDefaults.standard.string(forKey: pane)
        addTeardownBlock { UserDefaults.standard.set(was, forKey: pane) }
        let all: [(me: String, name: String, title: String, asks: [String])] = [
            (FakeNAS.sam, "security", "Activity", ["/api/security"]), (FakeNAS.alex, "security", "Activity", ["/api/activity"]), (FakeNAS.owner, "security", "Security", ["/api/security"]),
            (FakeNAS.sam, "people", "Sharing", links), (FakeNAS.alex, "people", "Sharing", links), (FakeNAS.owner, "people", "People & sharing", ["/api/accounts"] + links),
            (FakeNAS.sam, "twofa", "Your account", own + ["/api/reset/setup"]), (FakeNAS.alex, "twofa", "Your account", own), (FakeNAS.owner, "twofa", "Security", ["/api/security"]),
            (FakeNAS.alex, "reset", "Password reset by email", []), (FakeNAS.owner, "reset", "Password reset by email", ["/api/settings"]),
        ]
        for one in all {
            UserDefaults.standard.set("changes", forKey: pane)
            FakeNAS.there.value = [home: nas(one.me)]
            let session = await FakeApp(for: self).opened(), window = try await page(SettingPageView(name: one.name), of: session), what = "\(one.name) as \(session.config?.me.name ?? "")"
            await until { Set(self.asked()).count >= one.asks.count }
            try await Task.sleep(for: .milliseconds(400))
            // Your account may ask there how many recovery codes the owner has left: the NAS tells it nowhere else
            let spare: Set = one.me == FakeNAS.sam && one.title == "Your account" ? ["/api/security"] : []
            XCTAssertEqual(Set(asked()).subtracting(spare).sorted(), one.asks, what)
            XCTAssertEqual(title(window), one.title, what)
        }
        // The owner's leads to the page for the recovery address
        FakeNAS.there.value = [home: nas(FakeNAS.sam)]
        let session = await FakeApp(for: self).opened(), window = try await page(SettingPageView(name: "reset"), of: session)
        await until { self.asked().contains("/api/reset/setup") }
        XCTAssertEqual(title(window), "Recovery email address")
    }

    /// The log is one of the two lists on the menu's Activity, whichever of them was looked at last. What was chosen there stays as it was, also while
    /// the log is open, twice: "See what changed" leads to the menu's, when a lot has changed at once.
    func testWhatHappenedOpensTheLog() async throws {
        let pane = "activity.pane", was = UserDefaults.standard.string(forKey: pane)
        addTeardownBlock { UserDefaults.standard.set(was, forKey: pane) }
        FakeNAS.there.value = [home: nas(FakeNAS.alex)]
        let session = await FakeApp(for: self).opened()
        for before in ["changes", nil, "log"] {
            UserDefaults.standard.set(before, forKey: pane)
            var open: [UIWindow] = []
            for which in ["one", "another"] {
                open.append(try await page(SettingPageView(name: "security"), of: session))
                let what = "\(before ?? "nothing") was open, \(which) log"
                await until { self.asked().contains("/api/activity") }
                try await Task.sleep(for: .milliseconds(400))
                XCTAssertFalse(asked().contains("/api/changes"), what)
                XCTAssertEqual(UserDefaults.standard.string(forKey: pane), before, what)
            }
            open.forEach { $0.rootViewController = nil }
        }
    }

    /// Everybody's sign-ins, as only the owner is told of them.
    private func everybody(_ more: Int = 0) -> FakeNAS.NAS {
        var nas = nas(FakeNAS.sam)
        nas.listsEverybody = true
        nas.people = ["abc": FakeNAS.sam, "laptop": FakeNAS.sam, "phone": FakeNAS.alex, "tablet": FakeNAS.mira]
        for n in 0..<more { nas.people["s\(n + 10)"] = FakeNAS.alex }
        return nas
    }

    /// Each by itself, with what there's to say when some couldn't be signed out.
    func testEverybodyElseIsSignedOutThere() async throws {
        FakeNAS.there.value = [home: everybody()]
        let session = await FakeApp(for: self).opened(), client = try XCTUnwrap(session.client), all = try await client.security()
        XCTAssertEqual(all.sessions.map { "\($0.id): \(all.whose($0) ?? "")" }, ["abc: You", "laptop: You", "phone: alex", "tablet: mira"])
        FakeNAS.there.value[home]?.refuses["/api/security/sessions/phone/end"] = (409, "Not just now")
        var how = await SecurityView.endOthers(on: session)
        XCTAssertNil(how.said)
        let parts = Problem.parts(of: how.problem ?? "")
        XCTAssertEqual([parts.title, parts.words], ["Some are still signed in", "Signed out 2 of 3 other browsers and phones. The rest couldn't be: Not just now"])
        FakeNAS.there.value[home]?.refuses = [:]
        how = await SecurityView.endOthers(on: session)
        XCTAssertEqual(how.said?.words, "Signed out 1 other browser or phone")
        XCTAssertNil(how.problem)
        XCTAssertEqual(FakeNAS.there.value[home]?.people.keys.sorted(), ["abc"])
        XCTAssertEqual(asked().filter { $0.hasPrefix("/api/me/") }, [], "Those would be one's own only")
    }

    /// The page of a NAS without switches: a sign-out that fails leaves the note of the one before it where it is.
    func testAFailedSignOutLeavesTheNoteThatWasThere() {
        let before = Said("Signed out")
        let failed = SecurityView.after((nil, "Not just now"), said: before)
        XCTAssertEqual(failed.said?.words, "Signed out"); XCTAssertEqual(failed.problem, "Not just now")
        let next = SecurityView.after((Said("No other browser or phone was signed in"), nil), said: before)
        XCTAssertEqual(next.said?.words, "No other browser or phone was signed in"); XCTAssertNil(next.problem)
    }

    /// The page comes up as long as it is once the iPhone was turned and is back, so nothing at its end is cut off.
    func testActivityIsWhole() async throws {
        FakeNAS.there.value = [home: everybody(6)]
        let session = await FakeApp(for: self).opened()
        for size in [CGSize(width: 951, height: 669), CGSize(width: 669, height: 951), CGSize(width: 466, height: 678), CGSize(width: 843, height: 390)] {
            let window = try await page(OwnerActivityView(), of: session)
            window.frame.size = size
            await until { (self.list(window)?.contentSize.height ?? 0) > 100 }
            let came = try await place(window)
            window.frame.size.width -= 30
            _ = try await place(window)
            window.frame.size.width += 30
            let back = try await place(window)
            XCTAssertEqual(came.of, back.of, accuracy: 1, "\(size.width) wide")
        }
    }

    /// With all of them listed it goes on where it was when the iPhone is opened and folded again, or turned.
    func testManyBrowsersGoOnWhereTheyWere() async throws {
        FakeNAS.there.value = [home: everybody(30)]
        let session = await FakeApp(for: self).opened()
        for (narrow, wide) in [(CGSize(width: 466, height: 678), CGSize(width: 951, height: 669)), (CGSize(width: 402, height: 874), CGSize(width: 874, height: 402))] {
            let window = try await page(OwnerActivityView(few: 40), of: session)
            window.frame.size = narrow
            await until { (self.list(window)?.contentSize.height ?? 0) > 1500 }
            let all = try XCTUnwrap(list(window))
            all.setContentOffset(CGPoint(x: 0, y: 900 - all.adjustedContentInset.top), animated: true)
            let was = try await place(window), row = was.of / 34
            XCTAssertEqual(was.at, 900, accuracy: 70, "a good way down; the bar above it may have become lower meanwhile")
            window.frame.size = wide
            let opened = try await place(window)
            XCTAssertLessThan(opened.of, was.of * 0.75, "Two beside each other")
            XCTAssertEqual(opened.at / opened.of, was.at / was.of, accuracy: 0.08, "\(wide.width) wide")
            window.frame.size = narrow
            let folded = try await place(window)
            XCTAssertEqual(folded.at, was.at, accuracy: row, "\(narrow.width) wide again")
        }
    }
}
