import SwiftUI
import XCTest
@testable import Nasby

/// The photo backup's page: what it says and offers in each state, and photos that were edited.
final class BackupPageTests: XCTestCase {
    private func facts(_ status: PhotoBackup.Status, settled: PhotoBackup.Status? = nil, isOn: Bool = true, there: Int = 100, of: Int = 412,
                       isLimited: Bool = false, isWhole: Bool = true, hiding: Bool = false, canAsk: Bool = false) -> BackupCard.Facts {
        .init(isOn: isOn, status: status, settled: settled ?? status, progress: .init(there: there, of: of), isLimited: isLimited, isWhole: isWhole,
              folder: "Photos", hiding: hiding, canAsk: canAsk)
    }

    func testEachStateHasItsWordAtTheEndOfSettingsRow() {
        let all: [(PhotoBackup.Status, String)] = [
            (.checking, "Looking"), (.comparing(left: 9), "Looking"), (.sending(left: 312), "312 to go"), (.waitingForWiFi(left: 3), "Waiting for Wi-Fi"),
            (.away("Your Nasby isn't answering."), "Waiting"), (.signedOut, "Waiting"), (.missed(3, why: "x"), "3 failed"), (.upToDate, "All there"),
            (.needsAccess, "No access"), (.needsFolder, "No folder"), (.gone, "Stopped"), (.stopped("The NAS is full"), "Stopped"), (.albumGone(others: 1), "Album gone"),
        ]
        for (status, word) in all { XCTAssertEqual(BackupCard.word(facts(status)), word, "\(status)") }
        XCTAssertEqual(BackupCard.word(facts(.upToDate, isOn: false)), "Off")
        XCTAssertEqual(BackupCard.word(facts(.upToDate, of: 214, isLimited: true)), "214 there")
        // It looks again each time the app is opened, and what it said stays
        XCTAssertEqual(BackupCard.word(facts(.checking, settled: .upToDate)), "All there")
    }

    func testEachStateHasItsWordsAndButtons() {
        func card(_ status: PhotoBackup.Status) -> BackupCard { BackupCard.of(facts(status)) }
        let off = BackupCard.of(facts(.off, isOn: false))
        XCTAssertEqual(off.title, "Back up your photos")
        XCTAssertEqual(off.presses, [])
        XCTAssertNil(off.bar)
        XCTAssertEqual(card(.checking).title, "Looking at what’s there")
        XCTAssertTrue(card(.checking).isSpinning)
        XCTAssertEqual(card(.comparing(left: 112)).detail, "300 of 412 compared")
        XCTAssertEqual(card(.sending(left: 312)).title, "312 to go")
        XCTAssertEqual(card(.sending(left: 312)).detail, "100 of 412 are on your NAS")
        XCTAssertEqual(card(.sending(left: 312)).bar ?? 0, 100.0 / 412, accuracy: 0.001)
        XCTAssertEqual(card(.sending(left: 312)).presses, [])
        XCTAssertEqual(card(.waitingForWiFi(left: 312)).title, "312 wait for Wi-Fi")
        XCTAssertEqual(card(.waitingForWiFi(left: 1)).title, "1 waits for Wi-Fi")
        XCTAssertEqual(card(.waitingForWiFi(left: 312)).presses, [.mobileOnce])
        XCTAssertEqual(card(.away("Your Nasby isn't answering.")).detail, "312 are left. It goes on by itself when the NAS is back.")
        XCTAssertEqual(card(.away("It's starting up")).detail, "It's starting up. 312 are left. It goes on by itself when the NAS is back.")
        XCTAssertEqual(card(.away("x")).presses, [.tryNow])
        XCTAssertEqual(card(.missed(3, why: "x")).title, "100 of 412")
        XCTAssertEqual(card(.upToDate).title, "All 412 are there")
        XCTAssertEqual(card(.upToDate).detail, "Each one confirmed by your NAS.")
        XCTAssertEqual(card(.needsAccess).presses, [.openSettings])
        XCTAssertEqual(BackupCard.of(facts(.needsAccess, canAsk: true)).presses, [.allowAccess])
        XCTAssertEqual(card(.needsFolder).presses, [.chooseFolder])
        XCTAssertEqual(card(.gone).presses, [.chooseFolder, .sendAgain])
        XCTAssertTrue(card(.gone).detail.hasPrefix("“Photos” is gone from your NAS"))
        XCTAssertTrue(BackupCard.of(facts(.gone, hiding: true)).detail.contains("marked sensitive"))
        XCTAssertEqual(card(.stopped(PhotoBackup.mayNotAdd)).presses, [.chooseFolder])
        XCTAssertEqual(card(.stopped("The NAS is full")).presses, [.tryNow])
        XCTAssertEqual(card(.stopped("The NAS is full")).detail, "The NAS is full.")
        XCTAssertEqual(card(.albumGone(others: 0)).presses, [.chooseAlbums])
        XCTAssertEqual(card(.signedOut).presses, [])
    }

    func testItDoesNotClaimMoreThanItKnows() {
        let some = BackupCard.of(facts(.upToDate, there: 214, of: 214, isLimited: true))
        XCTAssertEqual(some.title, "All 214 you picked are there")
        XCTAssertEqual(some.presses, [.allowAll])
        XCTAssertFalse(BackupCard.of(facts(.upToDate, isWhole: false)).detail.contains("confirmed"), "an older NAS goes by name and size")
        var none = facts(.upToDate, there: 0, of: 0)
        XCTAssertEqual(BackupCard.of(none).title, "Nothing to copy yet")
        XCTAssertTrue(BackupCard.of(none).detail.contains("as you take them"))
        none.ofAlbums = true
        XCTAssertFalse(BackupCard.of(none).detail.contains("as you take them"), "one that's in no picked album stays")
    }

    func testTheButtonsStayWhileItLooksAgain() {
        XCTAssertEqual(BackupCard.of(facts(.checking, settled: .gone)).presses, [.chooseFolder, .sendAgain])
    }

    func testANASFromBeforeHasNoRowItCannotDo() {
        XCTAssertEqual(BackupCard.choices(isWhole: true), [.albums, .videos, .folder, .sorted, .mobileData])
        XCTAssertEqual(BackupCard.choices(isWhole: false), [.albums, .videos, .folder, .mobileData])
        let old = BackupCard.footnotes(videos: true, isWhole: false, device: "iPhone", immich: false)
        XCTAssertEqual(old, [PhotoBackup.about(videos: true)])
        let new = BackupCard.footnotes(videos: true, isWhole: true, device: "iPad", immich: true)
        XCTAssertEqual(new.count, 2)
        XCTAssertTrue(new[1].contains("removed from this iPad"))
        XCTAssertTrue(new[1].hasSuffix("you don’t need this."))
    }

    #if os(iOS)      // the Mac has no such page: its photos don't go up from there
    func testComparingIsOfferedOnlyWhereItHelps() {
        XCTAssertTrue(PhotoBackupView.offersComparing(isOn: true, folder: "Photos", settled: .upToDate))
        XCTAssertFalse(PhotoBackupView.offersComparing(isOn: false, folder: "Photos", settled: .upToDate))
        XCTAssertFalse(PhotoBackupView.offersComparing(isOn: true, folder: "", settled: .needsFolder))
        XCTAssertFalse(PhotoBackupView.offersComparing(isOn: true, folder: "Photos", settled: .stopped(PhotoBackup.mayNotAdd)))
    }
    #endif

    func testSortingSaysWhereAPhotoGoes() {
        var parts = DateComponents()
        (parts.year, parts.month, parts.day, parts.hour) = (2026, 12, 24, 12)
        let date = Calendar(identifier: .gregorian).date(from: parts)!
        XCTAssertEqual(BackupCard.example("{year}/{year}-{month}", in: "Photos", on: date), "Photos/2026/2026-12/IMG_0001.HEIC")
        XCTAssertEqual(BackupCard.example("", in: "", on: date), "Photos/IMG_0001.HEIC")
        XCTAssertEqual(BackupCard.sortName("{year}"), "Year")
        XCTAssertEqual(BackupCard.sortName(""), "One folder")
        XCTAssertEqual(BackupCard.sortName("{year}/trips"), "My own")
        XCTAssertNil(PhotoBackup.trouble(withPattern: BackupCard.own))
        XCTAssertEqual(BackupCard.albumsWord(nil), "All photos")
        XCTAssertEqual(BackupCard.albumsWord(["a"]), "1 album")
        XCTAssertEqual(BackupCard.albumsWord(["a", "b", "c"]), "3 albums")
    }

    #if os(iOS)      // the Mac has no such page: its photos don't go up from there
    func testNotEverythingElseIsThereWhileItIsStillSending() {
        XCTAssertTrue(BackupFailuresView.note(.missed(1, why: "x"), device: "iPhone").hasPrefix("Everything else is on your NAS."))
        XCTAssertFalse(BackupFailuresView.note(.sending(left: 4), device: "iPhone").contains("Everything else"))
    }
    #endif

    // Photos that were edited

    private func decode<T: Decodable>(_ type: T.Type, _ json: String) throws -> T {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return try decoder.decode(T.self, from: Data(json.utf8))
    }

    func testAnEditedPhotoIsLookedAtAsItsEditAndActedOnAsItself() throws {
        let client = NasbyClient(base: URL(string: "http://nas.test:8484")!, token: "abc")
        let photo = try decode(NasPhoto.self, #"{"id":1,"name":"IMG_1.HEIC","kind":"image","path":"Photos/IMG_1.HEIC","live_id":2,"edit_id":3}"#)
        let shot = client.shot(photo)
        XCTAssertEqual(shot.thumb.path, "/api/thumb/3")
        XCTAssertEqual(shot.big.path, "/api/thumb/3")
        XCTAssertEqual(shot.shownFile, 3)
        XCTAssertEqual(shot.home, .nas(1), "what's done is done to the photo")
        XCTAssertEqual(shot.file?.id, 1)
        XCTAssertNil(shot.liveFile, "the original's clip is not the edit's")
        XCTAssertEqual(FullPicture.address(of: shot, on: client)?.path, "/api/file/3")
        let moving = client.shot(try decode(NasPhoto.self, #"{"id":1,"name":"IMG_1.HEIC","kind":"image","path":"a","live_id":2,"edit_id":3,"edit_live_id":4}"#))
        XCTAssertEqual(moving.liveFile, 4)
        let plain = client.shot(try decode(NasPhoto.self, #"{"id":1,"name":"IMG_1.HEIC","kind":"image","path":"a","live_id":2}"#))
        XCTAssertEqual(plain.shownFile, 1)
        XCTAssertEqual(plain.liveFile, 2, "and an older NAS says nothing of edits")
    }

    func testALaterEditOfAPhotoHasAnotherPictureAddress() throws {
        let client = NasbyClient(base: URL(string: "http://nas.test:8484")!, token: "abc")
        func shot(_ version: Int) throws -> Shot {
            client.shot(try decode(NasPhoto.self, #"{"id":1,"name":"IMG_1.HEIC","kind":"image","path":"a","size":10,"edit_id":3,"edit_v":\#(version)}"#))
        }
        let first = try shot(1000), later = try shot(2000)
        XCTAssertEqual(first.thumb.query, "v=1000")
        XCTAssertEqual(later.thumb.query, "v=2000")
        XCTAssertTrue(later.big.query?.contains("v=2000") == true && later.big.query?.contains("size=large") == true)
        // The same for a photo that came as a file: the edit's date counts, not the original's
        let item = try decode(Item.self, #"{"id":1,"path":"a","name":"IMG_1.HEIC","kind":"image","edit_id":3,"edit_v":2000}"#)
        XCTAssertEqual(client.shot(item).thumb.query, "v=2000")
        // An older NAS says no version, and the address is as it was
        let old = client.shot(try decode(NasPhoto.self, #"{"id":1,"name":"IMG_1.HEIC","kind":"image","path":"a","size":10,"edit_id":3}"#))
        XCTAssertEqual(old.thumb.query, "v=10")
    }

    func testDetailsNameWhatElseBelongsToAPhoto() throws {
        let item = try decode(Item.self, #"{"id":1,"path":"a","name":"IMG_1.HEIC","parts":[{"kind":"edit","id":3,"name":"IMG_E1.HEIC","size":2048},{"kind":"raw","id":4,"name":"IMG_1.DNG"}]}"#)
        let line = try XCTUnwrap(PhotoFile.line(item.parts))
        XCTAssertTrue(line.hasPrefix("Edit IMG_E1.HEIC, "))
        XCTAssertTrue(line.hasSuffix(" · RAW IMG_1.DNG"))
        XCTAssertNil(PhotoFile.line(nil))
        XCTAssertNil(PhotoFile.line([]))
    }
}
