import XCTest
@testable import Nasby

/// One menu for a file wherever it's met, and one order over several. No server and no screen needed: which rows
/// there are is worked out by plain functions.
@MainActor
final class OneMenuTests: XCTestCase {
    private let editor = Me(name: "Ana", role: "editor", owner: false, home: "Users/Ana", rights: Right.allCases.map(\.rawValue))
    private let url = URL(string: "https://nas.invalid/x")!

    private func me(_ rights: [String], folders: [String] = []) -> Me {
        Me(name: "Mira", role: "viewer", owner: false, home: "Users/mira", folders: folders, rights: rights, admin: false)
    }

    private func item(_ path: String = "Pictures/a.jpg", kind: String = "image") -> Item {
        Item(id: 1, path: path, name: (path as NSString).lastPathComponent, kind: kind)
    }

    private func shot(_ path: String = "Pictures/a.jpg") -> Shot {
        let file = item(path)
        var shot = Shot(id: "n1", home: .nas(1), name: file.name, isVideo: false, thumb: url, big: url)
        (shot.file, shot.favorite, shot.archived) = (file, false, false)
        return shot
    }

    private func titles(_ rows: [FileMenuRow]) -> [[String]] { FileMenuRow.groups(rows).map { $0.map(\.title) } }

    func testAFilesMenu() {
        XCTAssertEqual(titles(FileMenus.file(item(), me: editor, in: .search)), [
            ["Select"],
            ["Share a link…", "Share or save a copy", "Add to album", "Keep offline"],
            ["Rename…", "Move to…", "Edit details…", "Show in folder"],
            ["Move to Trash"],
        ])
    }

    func testBrowseAndSearchHaveTheSameListButForShowInFolder() {
        for who in [editor, me(["ask"]), me(["delete"]), me(["organize", "share"])] {
            for kind in ["image", "pdf"] {
                let search = FileMenus.file(item(kind: kind), me: who, in: .search)
                XCTAssertEqual(FileMenus.file(item(kind: kind), me: who, in: .browse), search.filter { $0 != .showInFolder })
                // Home has nothing to select
                XCTAssertEqual(FileMenus.file(item(kind: kind), me: who, in: .home), search.filter { $0 != .select })
            }
        }
    }

    func testAFilesPageKeepsItsOwnRowsInTheirGroup() {
        let rows = FileMenus.file(item("Documents/a.pdf", kind: "pdf"), me: editor, in: .page(inFolder: false),
                                  extras: [.searchable, .errand(.resume), .editPages])
        XCTAssertEqual(titles(rows), [
            ["Share a link…", "Share or save a copy", "Add to album", "Keep offline"],
            ["Rename…", "Move to…", "Edit details…", "Show in folder", "Remind me…", "Edit pages", "Make searchable", "Add to Resumes"],
            ["Move to Trash"],
        ])
        XCTAssertFalse(FileMenus.file(item(), me: editor, in: .page(inFolder: true)).contains(.showInFolder))
    }

    func testOnlyPicturesAndVideosGoInAnAlbumFromAList() {
        XCTAssertFalse(FileMenus.file(item("a.pdf", kind: "pdf"), me: editor, in: .browse).contains(.addToAlbum))
        XCTAssertTrue(FileMenus.file(item("a.mov", kind: "video"), me: editor, in: .browse).contains(.addToAlbum))
    }

    func testWhatAnAccountMayNotDoIsLeftOut() {
        XCTAssertEqual(titles(FileMenus.file(item("House/a.jpg"), me: me(["ask"]), in: .search)), [
            ["Select"], ["Share or save a copy", "Add to album", "Keep offline"], ["Show in folder"],
        ])
        // While the NAS is at a change to it there's nothing to do to it
        XCTAssertEqual(FileMenus.file(item(), me: editor, in: .search, busy: true), [.select, .showInFolder])
        XCTAssertFalse(FileMenus.file(item(), me: editor, in: .browse, kept: true).contains(.keepOffline))
    }

    func testAFoldersMenu() {
        let folder = BrowseFolder(name: "Kids", files: 1, bytes: 1)
        let owner = Me(name: "Ana", role: "editor", owner: true, home: nil, rights: Right.allCases.map(\.rawValue))
        let all = FileMenus.folder(.init(listed: folder, at: "House/Kids", me: owner), asks: true)
        XCTAssertEqual(titles(all), [["Share a link…", "Share with people…"], ["Rename…", "Move to…", "Lock folder…", "Ask about it"], ["Move to Trash"]])
        XCTAssertEqual(FileMenus.folder(.init(listed: folder, at: "House/Kids", me: me(["ask"])), asks: false), [])
    }

    func testAPhotosMenu() {
        let rows = FileMenus.shot(shot(), me: editor, album: AlbumPage.Info(id: 9, name: "Mine", mine: true), markable: true,
                                  picking: true, shows: true, kept: false)
        XCTAssertEqual(titles(rows), [
            ["Select", "Favorite"],
            ["Share a link…", "Share or save a copy", "Add to album", "Keep offline"],
            ["Rename…", "Move to…", "Edit details…", "Show in folder", "Archive", "Use as the album's cover", "Mark as sensitive", "Take out of the album"],
            ["Move to Trash"],
        ])
        // What a photo's menu shares with a file's stands in the same order
        let file = FileMenus.file(item(), me: editor, in: .search)
        XCTAssertEqual(rows.filter(file.contains), file)
        let looks = FileMenus.shot(shot("House/a.jpg"), me: me(["ask"]), album: nil, markable: false, picking: false, shows: false, kept: true)
        XCTAssertEqual(looks, [.share, .addToAlbum])
    }

    func testTheBarsOrder() {
        let can = FilesExtra.FilePowers([item()], me: editor)
        XCTAssertEqual(BarSlot.files(can), [.move, .album, .keep, .share, .trash, .more])
        XCTAssertEqual(BarSlot.files(.init([item("House/a.jpg")], me: me(["ask"]))), [.album, .keep, .share])
        let photos = ShotPowers([shot()], me: editor)
        XCTAssertEqual(BarSlot.photos(photos, hearts: true, edits: true), [.move, .album, .keep, .share, .trash, .more])
        // Where the bar has room, the heart stands on it
        XCTAssertEqual(BarSlot.photos(ShotPowers([shot("House/a.jpg")], me: me(["ask"])), hearts: true, edits: false),
                       [.favorite, .album, .keep, .share, .more])
    }

    func testMoreListsTheSameActionsInTheSameOrderForFilesAndPhotos() {
        let files = MoreRow.files([item()], can: .init([item()], me: editor), runsIt: false, ai: false)
        XCTAssertEqual(files, [.addTag, .removeTag, .category, .editDetails, .rename, .combine, .sensitive(on: true)])
        let can = ShotPowers([shot()], me: editor)
        let photos = MoreRow.photos([shot()], can: can, bar: BarSlot.photos(can, hearts: true, edits: true), hearts: true, markable: true, edits: true)
        XCTAssertEqual(photos, [.favorite(loved: false), .addTag, .removeTag, .category, .date, .place, .rating, .rename, .combine,
                                .archive(archived: false), .sensitive(on: true)])
        XCTAssertEqual(photos.filter(files.contains), files.filter(photos.contains))
    }

    func testTheWordsBeforeTheTrash() {
        XCTAssertEqual(FilesExtra.trashQuestion("a.jpg"), "Move “a.jpg” to the Trash?")
        XCTAssertEqual(FilesExtra.trashNote(1), "It stays in Nasby's Trash for a while, where it can be put back.")
        XCTAssertEqual(FilesExtra.trashNote(2), "They stay in Nasby's Trash for a while, where they can be put back.")
    }
}
