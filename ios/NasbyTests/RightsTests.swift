import FileProvider
import XCTest
@testable import Nasby

/// What an account may do, by the switches the NAS gives it, and by the old rules on a NAS that has none.
/// No server needed: the replies are made here.
@MainActor
final class RightsTests: XCTestCase {
    private func me(_ rights: [String]?, folders: [String] = [], home: String? = "Users/mira", role: String = "viewer", admin: Bool? = false) -> Me {
        Me(name: "Mira", role: role, owner: false, home: home, folders: folders, rights: rights, admin: admin)
    }

    func testInOnesOwnFolderEverythingGoes() {
        let mira = me(["add", "ask"])
        XCTAssertTrue(mira.may(.delete, at: ["Users/mira/a.pdf"]))
        XCTAssertTrue(mira.may(.organize, at: ["Users/mira"]))
        XCTAssertFalse(mira.may(.delete, at: ["House/a.pdf"]))
        XCTAssertFalse(mira.may(.delete, at: ["Users/miranda/a.pdf"]))
        XCTAssertFalse(mira.may(.delete, at: ["Users/mira/a.pdf", "House/a.pdf"]))
    }

    func testWhatSomebodySharedFromTheirsIsForLooking() {
        XCTAssertFalse(me(Right.allCases.map(\.rawValue)).may(.organize, at: ["Users/kim/a.pdf"]))
        // Nor is anything put in the folder that everybody's are in
        XCTAssertFalse(me(["add"]).may(.add, at: ["Users"]))
        XCTAssertTrue(me(["add"]).may(.add, at: ["Usersmanual"]))
    }

    func testKeptToFolders() {
        let kept = me(["add", "organize"], folders: ["House"])
        XCTAssertTrue(kept.may(.organize, at: ["House/a.pdf"])); XCTAssertFalse(kept.mayEverywhere(.organize))
        XCTAssertEqual(kept.placeToAdd("Inbox"), "Users/mira")       // Inbox isn't one of theirs
        XCTAssertEqual(me(["add"]).placeToAdd("Inbox"), "Inbox")
        XCTAssertEqual(kept.placeToAdd("House/Post"), "House/Post")
        XCTAssertEqual(kept.placeToAdd("Household"), "Users/mira")   // it only starts like House
        XCTAssertNil(me(["add"], folders: ["House"], home: nil).placeToAdd("Inbox"))
        XCTAssertEqual(me([]).placeToAdd("Inbox"), "Users/mira")     // no switch is needed in one's own
    }

    func testAnAdminRunsIt() {
        let alex = me([], role: "editor", admin: true)
        XCTAssertTrue(alex.runsIt); XCTAssertFalse(alex.owner); XCTAssertTrue(alex.may(.delete, at: ["Users/kim/a.pdf"]))
        // Whatever folders are written beside the name
        let kept = me(["add"], folders: ["House"], role: "editor", admin: true)
        XCTAssertFalse(kept.isLimited)
        XCTAssertTrue(kept.mayEverywhere(.organize))
    }

    /// The NAS compares names byte for byte, and Swift takes these two for the same.
    func testAnotherSpellingOfTheNameIsAnotherFolder() {
        let composed = "Users/zo\u{e9}", apart = "Users/zoe\u{301}"
        XCTAssertEqual(composed, apart)
        let zoe = me(["ask"], home: composed)
        XCTAssertTrue(zoe.may(.delete, at: ["\(composed)/a.pdf"]))
        XCTAssertFalse(zoe.may(.delete, at: ["\(apart)/a.pdf"]))
    }

    // ---------------------------------------------------------------- what takes more than one switch, or another

    func testALinkAlwaysTakesTheSwitch() {
        XCTAssertFalse(me(["add"]).mayLink(to: "Users/mira/a.pdf"))
        XCTAssertTrue(me(["share"]).mayLink(to: "Users/mira/a.pdf"))
        XCTAssertTrue(me(["share"]).mayLink(to: "House"))
        XCTAssertFalse(me(["share"]).mayLink(to: "Users/kim/a.pdf"))
        // What others put in lands there: that takes adding as well
        XCTAssertFalse(me(["share"]).mayGetFiles(in: "House"))
        XCTAssertTrue(me(["share"]).mayGetFiles(in: "Users/mira"))
        XCTAssertTrue(me(["share", "add"]).mayGetFiles(in: "House"))
        XCTAssertFalse(me(["add"]).mayGetFiles(in: "House"))
    }

    /// Kept to some folders: what somebody shared with it from another one isn't its own to pass on.
    func testWhatWasSharedWithALimitedAccountIsntPassedOn() {
        let kept = me(["share", "add"], folders: ["Papers"])
        for path in ["Papers", "Papers/a.pdf", "Users/mira/a.pdf"] {
            XCTAssertTrue(kept.mayLink(to: path), path)
            XCTAssertTrue(kept.mayGive([path]), path)
        }
        XCTAssertFalse(kept.mayLink(to: "House/Post/a.pdf"))
        // Having others put files in there isn't passing it on
        XCTAssertTrue(kept.mayGetFiles(in: "House/Post"))
        XCTAssertFalse(kept.mayGetFiles(in: "Users/kim/Post"))
        XCTAssertFalse(me(["share"], folders: ["Papers"]).mayGetFiles(in: "House/Post"))
        XCTAssertFalse(me(["add"], folders: ["Papers"]).mayGetFiles(in: "Users/mira"))
        XCTAssertFalse(me(nil, folders: ["Papers"], role: "editor", admin: nil).mayGetFiles(in: "Papers"))
        XCTAssertFalse(kept.mayGive(["House/Post"]))
        XCTAssertFalse(kept.mayGive(["Papers", "House/Post"]))
        XCTAssertTrue(me(["share"]).mayGive(["House/Post"]))
        XCTAssertTrue(me([], folders: ["Papers"], admin: true).mayLink(to: "House/Post"))
        XCTAssertTrue(me(nil, folders: ["Papers"], admin: nil).mayGive(["House/Post"]))      // an older NAS has its old rules
    }

    /// The NAS leaves everybody's own folder where it is, an Admin's too.
    func testTheOwnFolderItselfStaysWhereItIs() {
        for mira in [me(["ask"]), me(["organize", "delete"]), me([], admin: true)] {
            for right in [Right.organize, .delete] {
                XCTAssertFalse(mira.mayTakeFolder("Users/mira", right))
                XCTAssertTrue(mira.mayTakeFolder("Users/mira/Trips", right))
            }
            XCTAssertTrue(mira.may(.add, at: ["Users/mira"]))
            XCTAssertTrue(mira.may(.organize, at: ["Users/mira"]))       // things are moved into it
        }
        XCTAssertTrue(me(["organize"]).mayTakeFolder("House", .organize))
        XCTAssertFalse(me(["organize"]).mayTakeFolder("House", .delete))
        XCTAssertTrue(me(nil, role: "editor", admin: nil).mayTakeFolder("Users/mira", .delete))
        XCTAssertFalse(me(nil, admin: nil).mayTakeFolder("Users/mira/Trips", .delete))
    }

    /// Everybody's private folders can lie deeper than at the top. A folder with those in it is for whoever runs Nasby to rename, move,
    /// delete, link to and share (accounts.check_whole). What others may do there is put files into it.
    func testAFolderWithEverybodysPrivateOnesIsForWhoeverRunsNasby() {
        let all = Right.allCases.map(\.rawValue), home = "Docs/Family/Users/mira"
        func can(_ me: Me, _ path: String) -> [Bool] {
            [me.mayTakeFolder(path, .organize), me.mayTakeFolder(path, .delete), me.mayLink(to: path), me.mayGive([path])]
        }
        for mira in [me(all, home: home), me(all, folders: ["Docs"], home: home)] {
            for path in ["Docs", "Docs/Family", "Docs/Family/Users"] { XCTAssertEqual(can(mira, path), [false, false, false, false], path) }
            for path in ["Docs/Fam", "Docs/Family/Trips", "Docs/Family/Usersmanual"] { XCTAssertEqual(can(mira, path), [true, true, true, true], path) }
            XCTAssertFalse(mira.mayGive(["Docs/Fam", "Docs/Family"]))
            XCTAssertTrue(mira.may(.add, at: ["Docs/Family"]) && mira.may(.organize, at: ["Docs/Family"]))      // things are moved into it
            XCTAssertTrue(mira.mayGetFiles(in: "Docs/Family"))
            XCTAssertTrue(mira.mayLink(to: "Docs/Family/a.pdf") && mira.mayGiveAlbum(of: ["Docs/Family/a.jpg"]))
        }
        for alex in [me([], home: "Docs/Family/Users/alex", admin: true), me(nil, home: nil, role: "editor", admin: nil), me(nil, home: home, role: "editor", admin: nil)] {
            XCTAssertEqual(can(alex, "Docs/Family"), [true, true, true, true], "an Admin, and an older NAS, which says it itself")
        }
    }

    /// Whoever is kept to a folder can't have it called something else (files._not_ours). Its place and the Trash are another matter.
    func testAFolderThatAnAccountIsKeptToKeepsItsName() {
        let all = Right.allCases.map(\.rawValue), kept = me(all, folders: ["House/Post"])
        XCTAssertTrue(kept.keepsItsName(locked: nil))
        XCTAssertTrue(kept.mayTakeFolder("House/Post", .organize) && kept.mayTakeFolder("House/Post", .delete))
        XCTAssertFalse(kept.keepsItsName(locked: false), "what's in one of its own is listed with this")
        for free in [me(all), me(all, folders: ["House/Post"], admin: true), me(nil, role: "editor", admin: nil)] { XCTAssertFalse(free.keepsItsName(locked: nil)) }
    }

    func testWithoutTheSwitchPeopleAreOnlyTakenOffAnAlbum() {
        XCTAssertTrue(AlbumShareSheet.mayTick(3, with: [3], mayAdd: false))
        XCTAssertFalse(AlbumShareSheet.mayTick(4, with: [3], mayAdd: false))
        XCTAssertTrue(AlbumShareSheet.mayTick(4, with: [3], mayAdd: true))
    }

    /// The NAS asks only about the files this account put in, and doesn't say which those are.
    func testWhoMayShareAnAlbumWithMorePeople() {
        let looks = me(["ask"]), own = ["Users/mira/a.jpg"], mixed = own + ["House/b.jpg"]
        func may(_ me: Me, _ paths: [String], smart: Bool = false, shared: Bool = true, othersAdd: Bool = false) -> Bool {
            AlbumShareSheet.mayAdd(me, smart: smart, isShared: shared, othersAdd: othersAdd, paths: paths)
        }
        XCTAssertTrue(may(looks, own))
        XCTAssertFalse(may(looks, mixed))
        XCTAssertTrue(may(looks, mixed, othersAdd: true))                       // b.jpg can be somebody else's: the NAS knows
        XCTAssertFalse(may(looks, mixed, shared: false, othersAdd: true))       // nobody else has put anything in
        XCTAssertFalse(may(looks, [], smart: true, othersAdd: true))
        XCTAssertTrue(may(me(["share"]), mixed))
        XCTAssertTrue(may(me(["share"]), [], smart: true))
        XCTAssertTrue(may(me(nil, admin: nil), mixed))                          // an older NAS has its old rules
    }

    func testSharingWithOtherAccounts() {
        XCTAssertTrue(me(["ask"]).mayGive(["Users/mira/Trips"]))
        XCTAssertFalse(me(["ask"]).mayGive(["House"]))
        XCTAssertTrue(me(["share"]).mayGive(["House"]))
        XCTAssertFalse(me(["share"]).mayGive(["Users/kim/Trips"]))
        // On a NAS without switches every account may, one that only looks and one that's kept to some folders too
        XCTAssertTrue(me(nil, admin: nil).mayGive(["House"]))
        XCTAssertTrue(me(nil, folders: ["House"], admin: nil).mayGive(["House"]))
    }

    func testSharingAnAlbum() {
        let looks = me(["ask"])
        XCTAssertTrue(looks.mayGiveAlbum(of: ["Users/mira/a.jpg"]))
        XCTAssertTrue(looks.mayGiveAlbum(of: []))
        XCTAssertFalse(looks.mayGiveAlbum(of: ["Users/mira/a.jpg", "House/b.jpg"]))
        // What was only shared with this account the others don't see there, so it stands in nobody's way
        XCTAssertTrue(looks.mayGiveAlbum(of: ["Users/mira/a.jpg", "Users/kim/c.jpg"]))
        XCTAssertTrue(me(["ask"], folders: ["House"]).mayGiveAlbum(of: ["Papers/c.jpg"]))
        // A smart album has no files of its own, and one that isn't known yet goes by the switch
        XCTAssertFalse(looks.mayGiveAlbum(of: nil))
        XCTAssertTrue(me(["share"]).mayGiveAlbum(of: nil))
        XCTAssertTrue(me(nil, admin: nil).mayGiveAlbum(of: nil))
    }

    func testUndoingGoesByWhatWasDone() {
        let organizes = me(["organize"]), deletes = me(["delete"])
        XCTAssertTrue(organizes.mayUndo(from: "House/a.pdf", to: "Bills/a.pdf"))
        XCTAssertFalse(deletes.mayUndo(from: "House/a.pdf", to: "Bills/a.pdf"))
        XCTAssertFalse(organizes.mayUndo(from: "House/a.pdf", to: "_to_delete/House/a.pdf"))
        XCTAssertTrue(deletes.mayUndo(from: "House/a.pdf", to: "_to_delete/House/a.pdf"))
        XCTAssertTrue(deletes.mayUndo(from: "_to_delete/House/a.pdf", to: "House/a.pdf"))
        let looks = me(["ask"])
        XCTAssertTrue(looks.mayUndo(from: "Users/mira/a.pdf", to: "_to_delete/Users/mira/a.pdf"))
        XCTAssertFalse(looks.mayUndo(from: "Users/mira/a.pdf", to: "House/a.pdf"))
        XCTAssertFalse(looks.mayUndo(from: "_to_delete/a", to: "_to_delete/b"))
        XCTAssertTrue(me(nil, role: "editor", admin: nil).mayUndo(from: "House/a.pdf", to: "_to_delete/House/a.pdf"))
        XCTAssertFalse(me(nil, admin: nil).mayUndo(from: "Users/mira/a.pdf", to: "Users/mira/b.pdf"))
        // Of a go of several, all of them that are still to be undone
        func move(_ id: Int, _ from: String, _ to: String, undone: Bool = false) -> Filing.Move {
            Filing.Move(id: id, fromPath: from, toPath: to, movedAt: .now, undoneAt: undone ? .now : nil, batch: "b")
        }
        let own = move(1, "Users/mira/a.pdf", "Users/mira/b.pdf")
        XCTAssertTrue(Filing.Moved(move: own, all: [own]).isUndone(by: looks))
        XCTAssertFalse(Filing.Moved(move: own, all: [own, move(2, "House/a.pdf", "House/b.pdf")]).isUndone(by: looks))
        XCTAssertTrue(Filing.Moved(move: own, all: [own, move(2, "House/a.pdf", "House/b.pdf", undone: true)]).isUndone(by: looks))
    }

    /// Files moved together are one row, and in its list each can still be put back by itself, as on the web.
    func testOneOfSeveralMovedTogetherIsUndoneByItself() {
        func move(_ id: Int, _ from: String) -> Filing.Move {
            Filing.Move(id: id, fromPath: from, toPath: "Users/mira/Taxes/\(id).pdf", movedAt: .now, batch: "move-1")
        }
        let all = [move(3, "Users/mira/c.pdf"), move(2, "House/b.pdf"), move(1, "Users/mira/a.pdf")]
        var row = Filing.Moved(move: all[0], all: all)
        let looks = me(["ask"])
        XCTAssertTrue(row.isUndoneAlone(all[0], by: looks))
        XCTAssertFalse(row.isUndoneAlone(all[1], by: looks))
        row.noteUndone(3)
        XCTAssertEqual(row.open, 2)
        XCTAssertNotNil(row.move.undoneAt)
        XCTAssertFalse(row.isUndoneAlone(row.all![0], by: looks))
        XCTAssertTrue(row.isUndoneAlone(row.all![2], by: looks))
        // The last one left is undone by the row's own button, unless the list may have left some out
        row.noteUndone(2)
        XCTAssertFalse(row.isUndoneAlone(row.all![2], by: looks))
        row.isCut = true
        XCTAssertTrue(row.isUndoneAlone(row.all![2], by: looks))
    }

    func testAChangeByAskingTakesItsOwnSwitchToo() {
        XCTAssertFalse(me(["ask"]).mayChangeByAsking(in: ""))
        XCTAssertFalse(me(["organize"]).mayChangeByAsking(in: ""))
        XCTAssertTrue(me(["ask", "organize"]).mayChangeByAsking(in: ""))
        XCTAssertTrue(me(["ask"]).mayChangeByAsking(in: "Users/mira/Bills"))
        XCTAssertFalse(me(["ask"]).mayChangeByAsking(in: "House"))
        XCTAssertTrue(me(nil, role: "editor", admin: nil).mayChangeByAsking(in: ""))
        XCTAssertFalse(me(nil, admin: nil).mayChangeByAsking(in: "Users/mira"))
    }

    // ---------------------------------------------------------------- many files at once

    private func file(_ path: String, kind: String = "pdf") -> Item { Item(id: abs(path.hashValue), path: path, name: (path as NSString).lastPathComponent, kind: kind) }

    func testManyFilesAtOnce() {
        let own = file("Users/mira/a.pdf"), house = file("House/b.pdf"), song = file("House/c.mp3", kind: "audio")
        let mixed = FilesExtra.FilePowers([own, house], me: me(["organize"]))
        XCTAssertTrue(mixed.organizes); XCTAssertFalse(mixed.deletes)
        let looks = me(["ask"]), page = FilesExtra.FilePowers.anywhere(in: [house, own], me: looks)
        XCTAssertTrue(page.organizes && page.deletes && page.makes)
        XCTAssertEqual(FilesExtra.FilePowers([house], me: looks), FilesExtra.FilePowers([], me: looks))
        XCTAssertFalse(FilesExtra.FilePowers([house, own], me: looks).organizes)
        // Put together they're a new file, beside the first of them
        XCTAssertTrue(FilesExtra.FilePowers([own, house], me: looks).makes)
        XCTAssertFalse(FilesExtra.FilePowers([house, own], me: looks).makes)
        XCTAssertFalse(FilesExtra.FilePowers([own, song], me: me(["add"])).makes)
        for (role, may) in [("editor", true), ("viewer", false)] {
            let old = FilesExtra.FilePowers([own, house], me: me(nil, role: role, admin: nil))
            XCTAssertEqual([old.organizes, old.deletes, old.makes], [may, may, may])
        }
    }

    /// Kept to some folders, an account is shown the ones above them, as the way down only: the NAS puts nothing there.
    func testTheWayDownIsNotAFolderToUse() {
        let kept = me(["add"], folders: ["House/Post"])
        let above = [BrowseFolder(name: "Post", files: 1, bytes: 1)], within = [BrowseFolder(name: "2026", files: 1, bytes: 1, locked: false)]
        XCTAssertTrue(FilesExtra.isWayDown(above, me: kept))
        XCTAssertFalse(FilesExtra.isWayDown(within, me: kept))
        XCTAssertFalse(FilesExtra.isWayDown([], me: kept))
        XCTAssertFalse(FilesExtra.isWayDown(above, me: me(["add"])))         // an older NAS says it of none
    }

    /// A folder in a list and on its own page: each offers what this account may do with it there.
    func testWhatAFolderIsOffered() {
        typealias Powers = FilesExtra.FolderPowers
        let all = Right.allCases.map(\.rawValue), kept = me(all, folders: ["House/Post"])
        func one(_ name: String, locked: Bool? = false) -> BrowseFolder { BrowseFolder(name: name, files: 1, bytes: 1, locked: locked) }

        // Its own folder is listed as the way down to it is, and only that leads somewhere else
        let own = Powers(listed: one("Post", locked: nil), at: "House/Post", me: kept), nothing = Powers(page: "", showing: [], me: kept)
        XCTAssertTrue(own.moves && own.trashes && own.gives && own.links); XCTAssertFalse(own.renames || own.locks)
        XCTAssertEqual(Powers(listed: one("House", locked: nil), at: "House", me: kept), nothing); XCTAssertFalse(nothing.isAny)
        XCTAssertEqual(Powers(page: "House", showing: [one("Post", locked: nil)], me: kept), nothing)
        let page = Powers(page: "House/Post", showing: [one("2026")], me: kept)
        XCTAssertTrue(page.adds && page.gives && page.links && page.gets)
        XCTAssertTrue(Powers(listed: one("2026"), at: "House/Post/2026", me: kept).renames)

        // One that's locked is opened, or stops being locked. Only the owner is shown one
        let owner = Me(name: "Kim", role: "editor", owner: true)
        XCTAssertTrue(Powers(listed: one("House"), at: "House", me: owner).locks)
        XCTAssertEqual(Powers(listed: one("House", locked: true), at: "House", me: owner), nothing)
        // Nasby's top folders are its own, for the owner too. And with the switch for asking alone there's nothing to a folder
        XCTAssertFalse(Powers(page: "", showing: [one("House")], me: owner).adds); XCTAssertTrue(Powers(page: "House", showing: [], me: owner).adds)
        XCTAssertFalse(Powers(listed: one("House"), at: "House", me: me(["ask"])).isAny)
        XCTAssertTrue(Powers(listed: one("House"), at: "House", me: nil).renames)           // before the NAS has said who this is
    }

    // ---------------------------------------------------------------- where what's added goes

    private func config(_ me: String) throws -> ServerConfig {
        try NasbyClient.decoder.decode(ServerConfig.self, from: Data(#"{"version": "0.27.0", "inbox": "Inbox", "immich": false, "categories": [], "thumb_exts": [], "me": \#(me)}"#.utf8))
    }

    func testWhatIsOfferedOfTheOptionsAndTheMenu() throws {
        let adds = try config(#"{"owner": false, "name": "Mira", "role": "viewer", "home": "Users/mira", "rights": ["ask"], "admin": false}"#)
        XCTAssertTrue(try XCTUnwrap(Options.section("scan")).isOffered(by: adds))            // into the own folder
        XCTAssertTrue(WebMenu.items(for: adds, added: []).contains { $0.value == "scan" })
        let looks = try config(#"{"owner": false, "name": "Mira", "role": "viewer", "home": "Users/mira"}"#)
        XCTAssertFalse(try XCTUnwrap(Options.section("scan")).isOffered(by: looks))
        XCTAssertFalse(WebMenu.items(for: looks, added: []).contains { $0.value == "scan" })
    }

    func testTheInventoryTakesTheAddOnsAndOrganizing() {
        XCTAssertTrue(ItemPieces.Errand.inventory.isOffered(to: me(["addons", "organize"])))
        XCTAssertFalse(ItemPieces.Errand.inventory.isOffered(to: me(["organize"])))
        XCTAssertFalse(ItemPieces.Errand.inventory.isOffered(to: me(["addons"])))
        XCTAssertFalse(ItemPieces.Errand.inventory.isOffered(to: me(["addons", "organize"], folders: ["House"])))
        XCTAssertTrue(ItemPieces.Errand.inventory.isOffered(to: me(nil, role: "editor", admin: nil)))
    }

    /// Home's + and a scan: the inbox, or the own folder for who may add nothing there.
    func testWhatsAddedOnHomeGoesWhereTheAccountMayPutIt() async {
        let address = "http://adds.lan", app = FakeApp(for: self)
        FakeNAS.there.value[address] = .init(people: ["abc": #"{"owner": false, "name": "Mira", "role": "viewer", "home": "Users/mira", "rights": ["ask"], "admin": false}"#])
        let session = app.closed(at: address, with: "abc")
        XCTAssertNil(session.ownPlaceToAdd)
        await session.start()
        XCTAssertEqual(session.ownPlaceToAdd, "Users/mira")
        XCTAssertEqual(session.placeToAdd("House"), "Users/mira")
        let desk = ScanDesk(.camera, in: session.ownPlaceToAdd, with: session, scans: app.scans)
        XCTAssertEqual(desk.place, .folder("Users/mira"))
        XCTAssertEqual(desk.places, [.folder("Users/mira")])
        FakeNAS.there.value[address]?.people["abc"] = #"{"owner": false, "name": "Mira", "role": "viewer", "home": "Users/mira", "rights": ["add"], "admin": false}"#
        await session.refreshConfig()
        XCTAssertNil(session.ownPlaceToAdd)
    }

    // ---------------------------------------------------------------- outside the app: Files

    /// A file is opened, or a folder is looked into: to iOS that's the same.
    private let onlyRead: NSFileProviderItemCapabilities = .allowsReading
    private let wholeFile: NSFileProviderItemCapabilities = [.allowsReading, .allowsRenaming, .allowsReparenting, .allowsDeleting]
    /// All but moving it.
    private let whereItIs: NSFileProviderItemCapabilities = [.allowsReading, .allowsRenaming, .allowsDeleting]
    private let addedTo: NSFileProviderItemCapabilities = [.allowsContentEnumerating, .allowsAddingSubItems]
    private let wholeFolder: NSFileProviderItemCapabilities = [.allowsContentEnumerating, .allowsAddingSubItems, .allowsRenaming, .allowsDeleting]

    func testInFilesAContributorAddsAndHasTheirOwnFolder() {
        let mira = me(["add", "ask"])
        XCTAssertEqual(mira.filesPowers(file: "House/a.pdf"), onlyRead)
        XCTAssertEqual(mira.filesPowers(folder: "House", locked: false), addedTo)
        XCTAssertEqual(mira.filesPowers(folder: "House/Post", locked: false), addedTo)
        XCTAssertEqual(mira.filesPowers(file: "Users/mira/a.pdf"), whereItIs, "or it could be put in House, see below")
        XCTAssertEqual(mira.filesPowers(folder: "Users/mira/Trips", locked: false), wholeFolder)
        XCTAssertEqual(mira.filesPowers(folder: "Users/mira", locked: false), addedTo, "the own folder itself stays where it is")
        XCTAssertEqual(mira.filesPowers(folder: "Users", locked: false), onlyRead, "nothing is put among everybody's")
        XCTAssertEqual(mira.filesPowers(file: "Users/miranda/a.pdf"), onlyRead)
        XCTAssertEqual(mira.filesPowers(folder: "Users/miranda/Trips", locked: false), onlyRead)
        // One that only looks has its own folder all the same
        XCTAssertEqual(me(["ask"]).filesPowers(folder: "House", locked: false), onlyRead)
        XCTAssertEqual(me(["ask"]).filesPowers(folder: "Users/mira/Trips", locked: false), wholeFolder)
        XCTAssertEqual(me(["ask"]).filesPowers(file: "Users/mira/a.pdf"), wholeFile)
    }

    /// iOS lets a file that may be moved be dropped in every folder that takes files, and the NAS turns down what would go from the
    /// private folder into House: Files put it back then, without a word. So whoever adds there and moves nothing isn't offered
    /// moving in the private folder either, though the NAS would do that much. In the app they can, and a copy into House works.
    func testInFilesNothingIsMovedByWhoeverOnlyAdds() {
        for rights in [["add"], ["add", "ask"], ["add", "delete", "share", "ask", "addons"]] {
            let mira = me(rights)
            XCTAssertTrue(mira.may(.organize, at: ["Users/mira/a.pdf"]))
            XCTAssertEqual(mira.filesPowers(file: "Users/mira/a.pdf"), whereItIs, "\(rights)")
            XCTAssertEqual(mira.filesPowers(file: "Users/mira/Trips/a.pdf"), whereItIs, "\(rights)")
        }
        // With both switches the NAS moves it, and with neither there's no other folder it could be dropped in
        for rights in [["add", "organize"], ["organize"], ["ask"], []] {
            XCTAssertEqual(me(rights).filesPowers(file: "Users/mira/a.pdf"), wholeFile, "\(rights)")
        }
        XCTAssertEqual(me(["add"], folders: ["House"]).filesPowers(file: "Users/mira/a.pdf"), whereItIs)
        XCTAssertEqual(me(["add"], role: "editor", admin: true).filesPowers(file: "Users/mira/a.pdf"), wholeFile)
    }

    func testInFilesEachSwitchGivesItsOwn() {
        let organizes = me(["organize"]), deletes = me(["delete"])
        XCTAssertEqual(organizes.filesPowers(file: "House/a.pdf"), [.allowsReading, .allowsRenaming, .allowsReparenting])
        XCTAssertEqual(organizes.filesPowers(folder: "House/Post", locked: false), [.allowsContentEnumerating, .allowsRenaming])
        XCTAssertEqual(deletes.filesPowers(file: "House/a.pdf"), [.allowsReading, .allowsDeleting])
        XCTAssertEqual(deletes.filesPowers(folder: "House/Post", locked: false), [.allowsContentEnumerating, .allowsDeleting])
        for none in [me([]), me(["share", "ask", "addons", "fly"])] {
            XCTAssertEqual(none.filesPowers(file: "House/a.pdf"), onlyRead)
            XCTAssertEqual(none.filesPowers(folder: "House/Post", locked: false), onlyRead)
        }
    }

    func testInFilesATopFolderStaysAndALockedOneHasNothing() {
        let all = Right.allCases.map(\.rawValue)
        for who in [me(all), me([], role: "editor", admin: true), Me(name: "Sam", role: "owner", owner: true, folders: [], rights: all, admin: true)] {
            XCTAssertEqual(who.filesPowers(folder: "House", locked: false), addedTo)
            XCTAssertEqual(who.filesPowers(folder: "House/Post", locked: false), wholeFolder)
            XCTAssertEqual(who.filesPowers(file: "House/a.pdf"), wholeFile)
            for path in ["House", "House/Post", "Users/mira/Diary"] { XCTAssertEqual(who.filesPowers(folder: path, locked: true), [], path) }
        }
    }

    /// Where a page of the app's own offers an Admin another name for one, the NAS says why not, and what to do instead. In Files the
    /// name only goes back to what it was, without a word.
    func testInFilesNobodysPrivateFolderIsTakenAlong() {
        // The one they're all in can be deeper down, and what's above it is for whoever runs Nasby (accounts.check_whole)
        let all = Right.allCases.map(\.rawValue), home = "Docs/Family/Users/mira", mira = me(all, home: home)
        XCTAssertEqual(mira.filesPowers(folder: "Docs/Family", locked: false), addedTo)
        XCTAssertEqual(mira.filesPowers(folder: "Docs/Family/Users", locked: false), onlyRead)
        XCTAssertEqual(mira.filesPowers(folder: "Docs/Fam", locked: false), wholeFolder, "it only starts like it")
        XCTAssertEqual(me(all, home: home, admin: true).filesPowers(folder: "Docs/Family", locked: false), wholeFolder)
        // And nobody gives one of them another name, an Admin neither (files._not_a_home). It isn't told which of the
        // folders beside its own are somebody's
        let alex = me([], home: "Users/alex", role: "editor", admin: true)
        XCTAssertEqual(alex.filesPowers(folder: "Users/kim", locked: false), [.allowsContentEnumerating, .allowsAddingSubItems, .allowsDeleting])
        XCTAssertEqual(alex.filesPowers(folder: "Users/alex", locked: false), addedTo)
        XCTAssertEqual(alex.filesPowers(folder: "Users/kim/Trips", locked: false), wholeFolder)
        XCTAssertEqual(alex.filesPowers(file: "Users/kim/a.pdf"), wholeFile)
    }

    /// An account that's kept to some folders is shown the ones above them as the way there, and the NAS doesn't say of those
    /// whether they're locked.
    func testInFilesTheWayDownTakesNothing() {
        let kept = me(Right.allCases.map(\.rawValue), folders: ["House/Post"])
        XCTAssertEqual(kept.filesPowers(folder: "House", locked: nil), onlyRead)
        XCTAssertEqual(kept.filesPowers(folder: "Docs/Shared", locked: nil), onlyRead)
        XCTAssertEqual(kept.filesPowers(folder: "Docs", locked: nil, shared: ["Docs/Shared"]), onlyRead)
        // Its own is listed beside the way down, and keeps its name: under another it wouldn't be the account's any more, so the NAS
        // says no (files._not_ours)
        XCTAssertEqual(kept.filesPowers(folder: "House/Post", locked: nil), [.allowsContentEnumerating, .allowsAddingSubItems, .allowsDeleting])
        XCTAssertEqual(me(["add"], folders: ["House/Post"]).filesPowers(folder: "House/Post", locked: nil), addedTo)
        XCTAssertEqual(kept.filesPowers(file: "House/Post/a.pdf"), wholeFile)
        XCTAssertEqual(kept.filesPowers(folder: "House/Post/2026", locked: false), wholeFolder)
        XCTAssertEqual(kept.filesPowers(folder: "Users/mira", locked: nil), addedTo)
        // What somebody shared with it isn't on the way down, and isn't among its folders either: there it goes by the switches
        XCTAssertEqual(kept.filesPowers(folder: "Docs/Shared/Trips", locked: false), wholeFolder)
        XCTAssertEqual(me(["add"], folders: ["House/Post"]).filesPowers(folder: "Docs/Shared/Trips", locked: false), addedTo)
        XCTAssertEqual(kept.filesPowers(folder: "Users/kim/Trips", locked: false), onlyRead, "somebody's private one is for looking at")
        // Whoever isn't kept to some has no way down
        XCTAssertEqual(me(["add"]).filesPowers(folder: "House", locked: nil), addedTo)
    }

    /// What somebody shared with such an account is listed like the way down, and the NAS has to be asked which it is (`isUnsure`).
    /// Files go in there by the switches, as they do in the folders inside it. It keeps its name (files._not_ours).
    func testInFilesWhatWasSharedWithAnAccountTakesFiles() {
        let kept = me(Right.allCases.map(\.rawValue), folders: ["House/Post"]), shared = ["Docs/Shared", "Garden", "Users/kim/Trips"]
        XCTAssertEqual(kept.filesPowers(folder: "Docs/Shared", locked: nil, shared: shared), [.allowsContentEnumerating, .allowsAddingSubItems, .allowsDeleting])
        XCTAssertEqual(me(["add"], folders: ["House/Post"]).filesPowers(folder: "Docs/Shared", locked: nil, shared: shared), addedTo)
        XCTAssertEqual(me(["delete"], folders: ["House/Post"]).filesPowers(folder: "Docs/Shared", locked: nil, shared: shared),
                       [.allowsContentEnumerating, .allowsDeleting])
        for rights in [["ask"], ["organize"]] {
            XCTAssertEqual(me(rights, folders: ["House/Post"]).filesPowers(folder: "Docs/Shared", locked: nil, shared: shared), onlyRead, "\(rights)")
        }
        XCTAssertEqual(kept.filesPowers(folder: "Garden", locked: nil, shared: shared), addedTo, "a top folder stays where it is")
        XCTAssertEqual(kept.filesPowers(folder: "Users/kim/Trips", locked: nil, shared: shared), onlyRead, "somebody's private one is for looking at")
        XCTAssertEqual(kept.filesPowers(folder: "Docs/Shared2", locked: nil, shared: shared), onlyRead, "it only starts like it")

        // Asked only where it makes a difference
        XCTAssertTrue(kept.isUnsure(of: "Docs/Shared", locked: nil))
        XCTAssertTrue(kept.isUnsure(of: "House", locked: nil))
        for own in ["House/Post", "Users/mira"] { XCTAssertFalse(kept.isUnsure(of: own, locked: nil), own) }
        XCTAssertFalse(kept.isUnsure(of: "House/Post/2026", locked: false), "the NAS says of that whether it's locked")
        XCTAssertFalse(me(["add"]).isUnsure(of: "House", locked: nil))
        for older in [me(nil, folders: ["House"], role: "editor", admin: nil), me(nil, role: "viewer", admin: nil)] {
            XCTAssertFalse(older.isUnsure(of: "Docs/Shared", locked: nil), "nothing goes in there anyway")
        }
    }

    /// Files makes "untitled folder" first, and only then can somebody type. Where no other name is offered for a folder, the NAS would
    /// have it under that one for good.
    func testInFilesANewFolderWaitsForItsNameWhereItCantGetAnother() {
        let mira = me(["add", "ask"])
        for place in ["House", "House/Post"] { XCTAssertTrue(mira.mustNameFolderFirst(in: place), place) }
        for place in ["Users/mira", "Users/mira/Trips"] { XCTAssertFalse(mira.mustNameFolderFirst(in: place), place) }
        XCTAssertTrue(me(["add"], folders: ["House"]).mustNameFolderFirst(in: "House"))
        XCTAssertTrue(me(["add"], folders: ["House"]).mustNameFolderFirst(in: "Docs/Shared"))
        // One that renames has nothing to wait for, and one that adds nothing is told so at once
        let sam = Me(name: "Sam", role: "owner", owner: true, folders: [], rights: Right.allCases.map(\.rawValue), admin: true)
        let admin = me([], role: "editor", admin: true)
        for other in [me(["add", "organize"]), me(["ask"]), me(["organize"]), admin, sam] {
            for place in ["House", "House/Post", "Users/mira", "Users/kim"] { XCTAssertFalse(other.mustNameFolderFirst(in: place), "\(other.rights ?? []) \(place)") }
        }
        // An Admin isn't offered other names for what's among everybody's private folders, but may add one there
        XCTAssertTrue(admin.mustNameFolderFirst(in: "Users"))
        for other in [sam, mira] { XCTAssertFalse(other.mustNameFolderFirst(in: "Users"), other.name) }
        // On an older NAS whoever adds can rename, too
        for older in [me(nil, role: "editor", admin: nil), me(nil, admin: nil), me(nil, folders: ["House"], role: "editor", admin: nil),
                      Me(name: "Sam", role: "owner", owner: true)] {
            for place in ["House", "House/Post", "Users/mira"] { XCTAssertFalse(older.mustNameFolderFirst(in: place), place) }
        }
    }

    /// What `FileProviderExtension` offered before there were switches, word for word: it had one yes or no for everything.
    func testOnAnOlderNASFilesOffersWhatItDid() {
        func was(file canEdit: Bool) -> NSFileProviderItemCapabilities {
            canEdit ? [.allowsReading, .allowsRenaming, .allowsReparenting, .allowsDeleting] : [.allowsReading]
        }
        func was(folder path: String, locked: Bool, canEdit: Bool) -> NSFileProviderItemCapabilities {
            let above = (path as NSString).deletingLastPathComponent
            return locked ? [] : !canEdit ? [.allowsContentEnumerating] : above.isEmpty ? [.allowsContentEnumerating, .allowsAddingSubItems]
                : [.allowsContentEnumerating, .allowsAddingSubItems, .allowsRenaming, .allowsDeleting]
        }
        let accounts: [(String, Me, canEdit: Bool)] = [
            ("the owner", Me(name: "Sam", role: "owner", owner: true, folders: []), true),
            ("an editor", me(nil, role: "editor", admin: nil), true),
            ("a viewer", me(nil, role: "viewer", admin: nil), false),
            ("an editor kept to a folder", me(nil, folders: ["House"], role: "editor", admin: nil), false),
            // From a NAS before private folders
            ("an editor without one", me(nil, home: nil, role: "editor", admin: nil), true),
        ]
        for (who, account, canEdit) in accounts {
            for path in ["a.pdf", "House/a.pdf", "Users/mira/a.pdf", "Users/kim/a.pdf"] {
                XCTAssertEqual(account.filesPowers(file: path), was(file: canEdit), "\(who), \(path)")
            }
            for path in ["House", "House/Post", "Docs", "Users", "Users/mira", "Users/mira/Trips", "Users/kim"] {
                for locked in [true, false, nil] {
                    XCTAssertEqual(account.filesPowers(folder: path, locked: locked), was(folder: path, locked: locked == true, canEdit: canEdit), "\(who), \(path)")
                }
            }
        }
    }

    /// iOS shows what it has for as long as this is the same.
    func testFilesIsToldThatSomethingElseIsOffered() {
        let path = "House/a.pdf", before = me(["add"]).filesPowers(file: path), after = me(["add", "organize"]).filesPowers(file: path)
        XCTAssertNotEqual(before.version(at: path), after.version(at: path))
        XCTAssertEqual(after.version(at: path), me(["organize"]).filesPowers(file: path).version(at: path), "the same is offered")
        XCTAssertNotEqual(after.version(at: path), after.version(at: "House/b.pdf"))
        XCTAssertLessThanOrEqual(after.version(at: String(repeating: "House/", count: 200)).count, 128, "iOS takes no more")
    }

    // ---------------------------------------------------------------- what's kept for it

    private let nas = URL(string: "http://home.lan")!

    /// The store as the Files extension finds it, and what lies in it.
    private func shelf() -> (app: FakeApp, store: SharedStore) {
        let app = FakeApp(for: self)
        return (app, app.store)
    }

    func testFilesIsLeftWhatTheAccountMayDoAndNotWhoItIs() throws {
        let (app, store) = shelf()
        let mira = Me(name: "Mira Vale", role: "viewer", owner: false, home: "Users/mira", folders: ["House"], needsProfile: false, login: "m.vale",
                      email: "mira@example.com", level: "contributor", rights: ["add", "ask"], admin: false, twofa: true)
        store.account = .init(address: nas, token: "abc", me: mira)
        XCTAssertEqual(store.account, .init(address: nas, token: "abc", me: mira))
        let got = try XCTUnwrap(store.account?.me)
        XCTAssertEqual([got.role, got.home, got.level], ["viewer", "Users/mira", "contributor"])
        XCTAssertEqual([got.folders, got.rights], [["House"], ["add", "ask"]])
        XCTAssertEqual([got.owner, got.admin], [false, false])
        let kept = try XCTUnwrap(app.defaults.data(forKey: "account.me")), json = try XCTUnwrap(JSONSerialization.jsonObject(with: kept) as? [String: Any])
        XCTAssertEqual(Set(json.keys), ["role", "owner", "admin", "level", "rights", "folders", "home"])
        let words = String(decoding: kept, as: UTF8.self)
        for who in ["Vale", "m.vale", "example.com"] { XCTAssertFalse(words.contains(who), who) }

        store.account = nil
        XCTAssertNil(store.account)
        XCTAssertEqual(app.defaults.dictionaryRepresentation().keys.filter { $0.hasPrefix("account.") }, [])
    }

    /// The app was updated, and hasn't been opened since: what the one before left is all there is.
    func testWhatAnOlderAppLeftStillHolds() throws {
        for (left, role) in [(true, "editor"), (nil, "editor"), (false, "viewer")] as [(Bool?, String)] {
            let (app, store) = shelf()
            store.account = .init(address: nas, token: "abc")
            for key in app.defaults.dictionaryRepresentation().keys where key.hasPrefix("account.") && key != "account.address" { app.defaults.removeObject(forKey: key) }
            if let left { app.defaults.set(left, forKey: "account.canEdit") }
            let me = try XCTUnwrap(store.account?.me)
            XCTAssertFalse(me.hasSwitches)
            XCTAssertFalse(me.runsIt)
            XCTAssertEqual(me.role, role)
            XCTAssertEqual(me.filesPowers(file: "House/a.pdf"), left == false ? onlyRead : wholeFile)
            XCTAssertEqual(me.filesPowers(folder: "House/Post", locked: false), left == false ? onlyRead : wholeFolder)
        }
    }

    /// Back to the version before: that one goes by one yes or no for everything, which is still written for it. And on again
    /// to this one, after somebody else has signed in there: what's left of the first isn't theirs.
    func testGoingBackToAnOlderAppAndOnAgain() throws {
        let (app, store) = shelf(), box = Keychain(service: app.name, group: SharedStore.group)
        let all = ["add", "organize", "delete"]
        for (account, canEdit) in [(Me(name: "Sam", role: "owner", owner: true, rights: [], admin: true), true), (me(all), true), (me(all, folders: ["House"]), false),
                                   (me(["organize", "delete"]), false), (me(["add", "ask"]), false), (me(nil, role: "editor", admin: nil), true), (me(nil, admin: nil), false)] {
            store.account = .init(address: nas, token: "abc", me: account)
            XCTAssertEqual(app.defaults.object(forKey: "account.canEdit") as? Bool, canEdit)
            XCTAssertEqual(app.defaults.string(forKey: "account.address"), nas.absoluteString)
            XCTAssertEqual(box.get("account.token"), "abc")
        }
        store.account = .init(address: nas, token: "abc", me: me(["add"]))
        for (canEdit, role) in [(false, "viewer"), (true, "editor")] {
            box.set("kim", for: "account.token")
            app.defaults.set(canEdit, forKey: "account.canEdit")
            let kim = try XCTUnwrap(store.account)
            XCTAssertEqual(kim.token, "kim")
            XCTAssertNil(kim.me.rights)
            XCTAssertNil(kim.me.home)
            XCTAssertEqual(kim.me.role, role)
        }
    }

    /// The Files extension can be of another version than whatever wrote it, and has to go on.
    func testWhatsMissingInWhatWasLeftStopsNothing() throws {
        let (app, store) = shelf()
        func left(_ json: String) throws -> Me {
            store.account = .init(address: nas, token: "abc", me: me(["add"]))
            app.defaults.set(Data(json.utf8), forKey: "account.me")
            return try XCTUnwrap(store.account?.me)
        }
        let some = try left(#"{"rights": ["add"], "home": "Users/mira", "wings": 2}"#)
        XCTAssertTrue(some.may(.add, at: ["House"]))
        XCTAssertFalse(some.may(.delete, at: ["House/a.pdf"]))
        XCTAssertTrue(some.may(.delete, at: ["Users/mira/a.pdf"]))
        XCTAssertFalse(some.runsIt)
        for none in ["{}", "not json", ""] { XCTAssertEqual(try left(none).filesPowers(folder: "House/Post", locked: false), onlyRead, none) }
    }

    private func mira(_ rights: String) -> String { #"{"owner": false, "name": "Mira", "role": "viewer", "home": "Users/mira", "admin": false, "rights": [\#(rights)]}"# }

    /// Whoever runs Nasby changes a switch while the app is open.
    func testFilesHearsOfItWhenTheAccountMayDoMoreOrLess() async {
        let address = "http://files.lan", app = FakeApp(for: self)
        FakeNAS.there.value[address] = .init(people: ["abc": mira(#""add", "organize""#)])
        let session = app.closed(at: address, with: "abc")
        await session.start()
        await app.files.last?.value
        XCTAssertEqual(app.store.account?.me.rights, ["add", "organize"])
        let told = app.files.told
        await session.refreshConfig()
        await app.files.last?.value
        XCTAssertEqual(app.files.told, told, "nothing has changed")
        FakeNAS.there.value[address]?.people["abc"] = mira(#""add""#)
        await session.refreshConfig()
        await app.files.last?.value
        XCTAssertEqual(app.store.account?.me.rights, ["add"])
        XCTAssertEqual(app.files.told, told + 1)
        XCTAssertEqual(app.files.gone, 0, "the place stays, with what waits in it")
    }

    /// Nor has an older NAS anything to tell that Files would have to hear.
    func testOnAnOlderNASFilesIsToldNothingAnew() async {
        let address = "http://files.lan", app = FakeApp(for: self)
        FakeNAS.there.value[address] = .init(people: ["abc": #"{"owner": false, "name": "Mira", "role": "editor", "home": "Users/mira"}"#])
        let session = app.closed(at: address, with: "abc")
        await session.start()
        await app.files.last?.value
        XCTAssertNotNil(app.store.account)
        let told = app.files.told
        await session.refreshConfig()
        await app.files.last?.value
        XCTAssertEqual(app.files.told, told)
    }

    /// Opened away from home: what Files offered goes on, and once the NAS is back it's asked.
    func testFilesGoesOnAsItWasUntilTheNASIsAsked() async {
        let address = "http://files.lan", app = FakeApp(for: self), before = PhotoBackup.shared.who
        defer { PhotoBackup.shared.belong(to: before, by: nil) }
        FakeNAS.there.value = [:]
        app.store.account = .init(address: URL(string: address)!, token: "abc", me: me(["add"]))
        let session = app.closed(at: address, with: "abc")
        PhotoBackup.shared.belong(to: "\(session.nasID(for: URL(string: address)!)) account Mira", by: "abc")
        await session.start()
        session.carryOn()
        await app.files.last?.value
        XCTAssertEqual(app.store.account?.me.rights, ["add"])
        FakeNAS.there.value[address] = .init(people: ["abc": mira(#""add", "delete""#)])
        let isBack = await session.isBack()
        XCTAssertTrue(isBack)
        await app.files.last?.value
        XCTAssertEqual(app.store.account?.me.rights, ["add", "delete"])
    }

    // ---------------------------------------------------------------- the share sheet's key

    /// What the NAS at an address was asked. The app of the test before may still be asking its own.
    private func asked(_ address: String) -> [String] { FakeNAS.asked.value.filter { $0.contains(" \(address)/") } }

    /// It's for one folder, and the NAS turns it down once that isn't one the account may put files in: whatever was shared
    /// went nowhere, until somebody signed out and in again.
    func testTheShareSheetGetsAKeyForAFolderItMayUse() async {
        let address = "http://share.lan", app = FakeApp(for: self), home = URL(string: address)!
        FakeNAS.there.value[address] = .init(people: ["abc": mira(#""add""#)], phonesInto: "Inbox")
        let session = app.closed(at: address, with: "abc"), who = "\(session.nasID(for: home)) account Mira"
        let had = SharedStore.Sending(address: home, key: "on_old", keyID: 7, folder: "Inbox", whose: who)
        app.store.sending = had
        await session.start()
        XCTAssertEqual(app.store.sending, had)
        // Nothing may be added to the inbox any more, and the NAS has another folder for its phones
        FakeNAS.there.value[address]?.people["abc"] = mira("")
        FakeNAS.there.value[address]?.phonesInto = "Users/mira"
        await session.refreshConfig()
        await session.setUpSending()
        for _ in 0..<200 where app.store.sending?.key != "on_new" { try? await Task.sleep(for: .milliseconds(20)) }
        XCTAssertEqual(app.store.sending, .init(address: home, key: "on_new", keyID: 8, folder: "Users/mira", whose: who))
        XCTAssertTrue(asked(address).contains("DELETE \(address)/api/phone/7 abc"))
        FakeNAS.asked.value = []
        await session.setUpSending()
        XCTAssertEqual(asked(address), [], "that one will do")
        // It may add to the inbox again: what's shared from this iPhone goes where it went before
        FakeNAS.there.value[address]?.people["abc"] = mira(#""add""#)
        FakeNAS.there.value[address]?.phonesInto = "Inbox"
        await session.refreshConfig()
        await session.setUpSending()
        for _ in 0..<200 where app.store.sending?.folder != "Inbox" { try? await Task.sleep(for: .milliseconds(20)) }
        XCTAssertEqual(app.store.sending, .init(address: home, key: "on_new", keyID: 8, folder: "Inbox", whose: who))
        FakeNAS.asked.value = []
        await session.setUpSending()
        XCTAssertEqual(asked(address), [])
    }

    /// A Viewer's key is for their private folder. When whoever runs Nasby lets them add files, theirs go where everybody's do: the
    /// NAS is asked for that once, and not each time the app is opened.
    func testTheShareSheetsKeyFollowsAViewerWhoMayAddLater() async {
        let address = "http://share.lan", app = FakeApp(for: self), home = URL(string: address)!
        func questions() -> Int { asked(address).count { $0.hasPrefix("GET \(address)/api/phone") } }
        FakeNAS.there.value[address] = .init(people: ["abc": mira(#""ask""#)], phonesInto: "Users/mira")
        let session = app.closed(at: address, with: "abc"), who = "\(session.nasID(for: home)) account Mira"
        let had = SharedStore.Sending(address: home, key: "on_old", keyID: 7, folder: "Users/mira", whose: who)
        app.store.sending = had
        FakeNAS.asked.value = []
        await session.start()
        await session.setUpSending()
        XCTAssertEqual(app.store.sending, had)
        XCTAssertEqual(questions(), 0, "there's no other folder it could be")

        FakeNAS.there.value[address]?.people["abc"] = mira(#""ask", "add""#)
        FakeNAS.there.value[address]?.phonesInto = "Inbox"
        await session.refreshConfig()
        await session.setUpSending()
        for _ in 0..<200 where app.store.sending?.key != "on_new" { try? await Task.sleep(for: .milliseconds(20)) }
        XCTAssertEqual(app.store.sending, .init(address: home, key: "on_new", keyID: 8, folder: "Inbox", whose: who))
    }

    /// The NAS may have the private folder for its phones though the account adds files elsewhere: it's kept to some folders, and the
    /// inbox isn't one of them.
    func testTheShareSheetAsksOnceForEachChange() async {
        let address = "http://share.lan", app = FakeApp(for: self), home = URL(string: address)!
        func kept(_ rights: String) -> String {
            #"{"owner": false, "name": "Mira", "role": "viewer", "home": "Users/mira", "folders": ["House"], "admin": false, "rights": [\#(rights)]}"#
        }
        func questions() -> Int { asked(address).count { $0.hasPrefix("GET \(address)/api/phone") } }
        FakeNAS.there.value[address] = .init(people: ["abc": kept(#""add""#)], phonesInto: "Users/mira")
        let session = app.closed(at: address, with: "abc")
        let had = SharedStore.Sending(address: home, key: "on_old", keyID: 7, folder: "Users/mira", whose: "\(session.nasID(for: home)) account Mira")
        app.store.sending = had
        FakeNAS.asked.value = []
        await session.start()
        for _ in 0..<3 {
            await session.refreshConfig()
            await session.setUpSending()
        }
        XCTAssertEqual(app.store.sending, had)
        XCTAssertEqual(questions(), 1)
        FakeNAS.there.value[address]?.people["abc"] = kept(#""add", "share""#)
        for _ in 0..<3 {
            await session.refreshConfig()
            await session.setUpSending()
        }
        XCTAssertEqual(app.store.sending, had)
        XCTAssertEqual(questions(), 2)
        XCTAssertFalse(asked(address).contains { $0.hasPrefix("POST") || $0.hasPrefix("DELETE") })
    }

    /// No answer isn't a no: the key it has may be good for a while yet, and one that's thrown away is gone.
    func testTheShareSheetKeepsItsKeyWhenTheNASDoesNotSay() async {
        let address = "http://share.lan", app = FakeApp(for: self), home = URL(string: address)!
        FakeNAS.there.value[address] = .init(people: ["abc": mira("")], trouble: ["/api/phone"], phonesInto: "Users/mira")
        let session = app.closed(at: address, with: "abc"), who = "\(session.nasID(for: home)) account Mira"
        let had = SharedStore.Sending(address: home, key: "on_old", keyID: 7, folder: "Inbox", whose: who)
        app.store.sending = had
        FakeNAS.asked.value = []
        await session.start()
        await session.setUpSending()
        XCTAssertTrue(asked(address).contains { $0.hasPrefix("GET \(address)/api/phone") })
        XCTAssertEqual(app.store.sending, had)
        XCTAssertFalse(asked(address).contains { $0.hasPrefix("POST") || $0.hasPrefix("DELETE") })
        // It's asked again, and says it this time
        FakeNAS.there.value[address]?.trouble = []
        await session.setUpSending()
        XCTAssertEqual(app.store.sending, .init(address: home, key: "on_new", keyID: 8, folder: "Users/mira", whose: who))
    }

    /// Kept to some folders, with an inbox that somebody shared with it: the NAS knows of that, and the app doesn't.
    func testTheShareSheetKeepsAKeyThatTheNASWouldMakeAgain() async {
        let address = "http://share.lan", app = FakeApp(for: self), home = URL(string: address)!
        let kept = #"{"owner": false, "name": "Mira", "role": "viewer", "home": "Users/mira", "folders": ["House"], "admin": false, "rights": ["add"]}"#
        FakeNAS.there.value[address] = .init(people: ["abc": kept], phonesInto: "Inbox")
        let session = app.closed(at: address, with: "abc")
        let had = SharedStore.Sending(address: home, key: "on_old", keyID: 7, folder: "Inbox", whose: "\(session.nasID(for: home)) account Mira")
        app.store.sending = had
        await session.start()
        await session.setUpSending()
        XCTAssertEqual(app.store.sending, had)
        XCTAssertFalse(asked(address).contains { $0.hasPrefix("POST") || $0.hasPrefix("DELETE") })
    }

    /// An older NAS says it itself, as it always has.
    func testOnAnOlderNASTheShareSheetKeepsItsKey() async {
        let address = "http://share.lan", app = FakeApp(for: self), home = URL(string: address)!
        FakeNAS.there.value[address] = .init(people: ["abc": #"{"owner": false, "name": "Mira", "role": "viewer", "home": "Users/mira"}"#], phonesInto: "Users/mira")
        let session = app.closed(at: address, with: "abc")
        let had = SharedStore.Sending(address: home, key: "on_old", keyID: 7, folder: "Inbox", whose: "\(session.nasID(for: home)) account Mira")
        app.store.sending = had
        await session.start()
        await session.setUpSending()
        XCTAssertEqual(app.store.sending, had)
        XCTAssertEqual(asked(address).filter { $0.contains("/api/phone") }, [])
    }

    // ---------------------------------------------------------------- an older NAS

    func testAnOlderNASHasItsOldRules() {
        XCTAssertTrue(me(nil, role: "editor", admin: nil).may(.share))
        XCTAssertFalse(me(nil, folders: ["House"], role: "editor", admin: nil).may(.organize, at: ["House/a.pdf"]))
        XCTAssertFalse(me(nil, role: "viewer", admin: nil).may(.delete, at: ["Users/mira/a.pdf"]))
        XCTAssertTrue(me(nil, role: "viewer", admin: nil).may(.ask))
        XCTAssertTrue(me(nil, role: "viewer", admin: nil).may(.addons))
        XCTAssertFalse(me(nil, folders: ["House"], role: "viewer", admin: nil).may(.ask))
        XCTAssertNil(me(nil, role: "viewer", admin: nil).placeToAdd("Inbox"))
        XCTAssertTrue(Me(name: "Sam", role: "owner", owner: true).may(.delete, at: ["Users/mira/a.pdf"]))
    }

    func testWhereEachLevelStarts() {
        XCTAssertEqual(Level.allCases.map(\.starts), [[.ask], [.add, .ask], Set(Right.allCases), Set(Right.allCases)])
    }

    func testWhatThisAppDoesNotKnowIsLeftOut() throws {
        let said = #"{"name": "Mira", "role": "viewer", "owner": false, "login": "mira", "email": "mira@example.com", "level": "guest", "rights": ["add", "fly"], "admin": false, "needs_profile": false, "twofa": true}"#
        let got = try NasbyClient.decoder.decode(Me.self, from: Data(said.utf8))
        XCTAssertTrue(got.may(.add))
        XCTAssertFalse(got.may(.ask))
        XCTAssertNil(got.level.flatMap(Level.init(rawValue:)))
        XCTAssertEqual([got.login, got.email], ["mira", "mira@example.com"])
        XCTAssertEqual(got.twofa, true)
    }

    /// The NAS is updated, or put back, under an app that's signed in: what it says next is what holds.
    func testTheRulesFollowTheNAS() async {
        let older = #"{"owner": false, "name": "Mira", "role": "viewer"}"#
        let newer = #"{"owner": false, "name": "Mira", "role": "viewer", "rights": ["add"], "admin": false}"#
        let address = "http://rights.lan", app = FakeApp(for: self)
        FakeNAS.there.value[address] = .init(people: ["abc": older])
        // Before the NAS has said who this is, nothing is held back
        let session = app.closed(at: address, with: "abc")
        XCTAssertTrue(session.may(.delete, at: ["House/a.pdf"]))
        XCTAssertTrue(session.mayEverywhere(.organize))
        XCTAssertTrue(session.runsIt)
        // Files and the share sheet go by what's kept for them, and that follows along
        func kept() async -> Me? {
            await app.files.last?.value
            return app.store.account?.me
        }
        await session.start()
        XCTAssertFalse(session.may(.add))
        XCTAssertFalse(session.runsIt)
        var me = await kept()
        XCTAssertEqual(me?.role, "viewer")
        XCTAssertEqual(me?.hasSwitches, false)
        FakeNAS.there.value[address]?.people["abc"] = newer
        await session.refreshConfig()
        XCTAssertTrue(session.may(.add))
        XCTAssertTrue(session.mayEverywhere(.add))
        me = await kept()
        XCTAssertEqual(me?.rights, ["add"])
        FakeNAS.there.value[address]?.people["abc"] = older
        await session.refreshConfig()
        XCTAssertFalse(session.may(.add))
        me = await kept()
        XCTAssertEqual(me?.role, "viewer")
        XCTAssertEqual(me?.hasSwitches, false)
    }
}
