import SwiftUI
import XCTest
@testable import Nasby

/// Browse's and Search's two-line rows, "Roomy rows", and a file's page beside the list.
@MainActor
final class FileListTests: XCTestCase {
    private func item(_ extra: String = "") throws -> Item {
        try NasbyClient.decoder.decode(Item.self, from: Data(#"{"id": 1, "path": "Papers/lease.pdf", "name": "lease.pdf", "size": 1200000\#(extra)}"#.utf8))
    }

    func testANarrowRowSaysSizeAndDayAndNotTypeOrAmount() throws {
        let file = try item(#", "doc_type": "lease", "amount": 240, "correspondent": "Acme""#)
        let size = try XCTUnwrap(Words.size(file.size))
        XCTAssertEqual(FileListRow.line(file, found: false, columns: false), size)
        XCTAssertEqual(FileListRow.line(file, found: true, columns: false), "Papers · \(size)")
    }

    func testInColumnsTheSecondLineIsTheWebs() throws {
        let plain = try item()
        XCTAssertEqual(FileListRow.line(plain, found: false, columns: true), "")
        XCTAssertEqual(FileListRow.line(try item(#", "title": "Lease""#), found: false, columns: true), "lease.pdf")
        let read = FileListRow.line(try item(#", "correspondent": "Acme""#), found: true, columns: true)
        XCTAssertEqual(read, "Acme · Papers")
    }

    func testTheMatchedWordIsInSight() {
        XCTAssertEqual(FileListRow.cut("the <mark>rent</mark> is due"), "the <mark>rent</mark> is due")
        let long = "one two three four five six seven eight nine ten <mark>rent</mark> is due"
        let cut = FileListRow.cut(long)
        XCTAssertTrue(cut.hasSuffix("<mark>rent</mark> is due"))
        XCTAssertLessThan(cut.count, long.count - 20)
        let unbroken = String(repeating: "x", count: 60) + "<mark>rent</mark>"
        XCTAssertEqual(FileListRow.cut(unbroken), "<mark>rent</mark>")
    }

    func testOnlyAnOpenDuoHasAFileBesideTheList() {
        XCTAssertTrue(SideFile.fits(width: 951, across: .regular, height: .regular))
        XCTAssertFalse(SideFile.fits(width: 466, across: .compact, height: .regular), "folded")
        #if os(iOS)      // a Mac's window has no height to be short of
        XCTAssertFalse(SideFile.fits(width: 956, across: .regular, height: .compact), "an iPhone on its side")
        #endif
        XCTAssertFalse(SideFile.fits(width: 440, across: .compact, height: .regular), "an iPhone")
        let list = SideFile.listWidth(in: 951)
        XCTAssertLessThan(list, FileListRow.wide, "the list beside a file has its narrow rows")
        XCTAssertGreaterThan(951 - list, list)
    }

    func testRoomyRowsIsOfferedOnlyByANASThatHasIt() throws {
        func offered(_ section: String, on version: String) throws -> Bool {
            let nas = try NasbyClient.decoder.decode(ServerConfig.self, from: Data(#"{"version": "\#(version)", "inbox": "Inbox", "immich": false, "categories": [], "thumb_exts": [], "me": {"name": "Ann", "role": "editor", "owner": false}}"#.utf8))
            let field = try XCTUnwrap(Options.section(section)?.fields.first { $0.key == "\(section).roomy" })
            XCTAssertEqual(Options.usual[field.key], .flag(false))
            return field.since.map(nas.isAtLeast) ?? true
        }
        XCTAssertFalse(try offered("browse", on: "0.30.0"))
        XCTAssertTrue(try offered("browse", on: "0.31.0"))
        XCTAssertFalse(try offered("search", on: "0.31.0"))
        XCTAssertTrue(try offered("search", on: "0.32.0"))
    }
}
