import SwiftUI
import Testing
@testable import Nasby

@MainActor
struct MacCommandsTests {
    private func only(_ command: MacCommand, _ action: MacAction) -> MacActions {
        var all = MacActions()
        switch command {
        case .newFolder: all.newFolder = action
        case .upload: all.upload = action
        case .open: all.open = action
        case .quickLook: all.quickLook = action
        case .rename: all.rename = action
        case .trash: all.trash = action
        case .find: all.find = action
        case .searchNAS: all.searchNAS = action
        case .refresh: all.refresh = action
        case .back: all.back = action
        case .playPause: all.playPause = action
        case .next: all.next = action
        case .previous: all.previous = action
        }
        return all
    }

    @Test(arguments: MacCommand.allCases) func callsItsActionAndIsOffWithoutOne(_ command: MacCommand) {
        var called = 0
        let all = only(command, MacAction { called += 1 })
        command.action(in: all)?.run()
        #expect(called == 1)
        #expect(command.action(in: MacActions()) == nil)
        // One page's word turns on one command and no other
        #expect(MacCommand.allCases.filter { $0.action(in: all) != nil } == [command])
    }

    private func me(_ json: String) throws -> Me { try NasbyClient.decoder.decode(Me.self, from: Data(json.utf8)) }
    private func owner() throws -> Me { try me(#"{"name": "Sam", "role": "owner", "owner": true}"#) }
    private func viewer() throws -> Me {
        try me(#"{"name": "Tax helper", "role": "viewer", "owner": false, "folders": ["Documents"], "rights": [], "level": "viewer"}"#)
    }
    private func file(_ id: Int) throws -> Item {
        try NasbyClient.decoder.decode(Item.self, from: Data(#"{"id": \#(id), "path": "Documents/f\#(id).pdf", "name": "f\#(id).pdf", "kind": "pdf"}"#.utf8))
    }

    /// Search results and the other pages with picking.
    @Test func whatIsPickedTurnsOnItsCommands() throws {
        let owner = try owner()
        #expect(MacFileOffer.chosen([try file(1)], me: owner) == MacFileOffer(open: true, quickLook: true, rename: true, trash: true))
        #expect(MacFileOffer.chosen([try file(1), try file(2)], me: owner) == MacFileOffer(trash: true))
        #expect(MacFileOffer.chosen([], me: owner) == MacFileOffer())
        // The NAS is still at a change to it
        #expect(MacFileOffer.chosen([try file(1)], me: owner, busy: true) == MacFileOffer())
        let may = MacFileOffer.chosen([try file(1)], me: try viewer())
        #expect(!may.rename && !may.trash && may.quickLook)
    }

    /// A file's own page, and a picture that's open: only what its menu has.
    @Test func aFilesPageHasWhatItsMenuHas() throws {
        let item = try file(1)
        for me in [try owner(), try viewer()] {
            let rows = FileMenus.file(item, me: me, in: .page(inFolder: true))
            let offer = MacFileOffer.menu(rows, of: item, me: me)
            #expect(offer.rename == rows.contains(.rename) && offer.trash == rows.contains(.trash))
            #expect(offer.quickLook)
        }
        #expect(!MacFileOffer.menu(FileMenus.file(item, me: try viewer(), in: .page(inFolder: true)), of: item, me: try viewer()).trash)
        #expect(MacFileOffer.menu([], of: nil, me: nil) == MacFileOffer())
    }

    /// Browse goes by the same: one file chosen, beside the list or picked, has all four.
    @Test func browseHasAllFourForOneChosenFile() throws {
        let files = [try file(1), try file(2)], owner = try owner()
        func offer(beside: Item?, selecting: Bool, picked: Set<Int>) -> MacFileOffer {
            .chosen(MacBrowse.marked(files, beside: beside, selecting: selecting, picked: picked), me: owner)
        }
        let all = MacFileOffer(open: true, quickLook: true, rename: true, trash: true)
        #expect(offer(beside: files[0], selecting: false, picked: []) == all)
        #expect(offer(beside: nil, selecting: true, picked: [2]) == all)
        #expect(offer(beside: nil, selecting: true, picked: [1, 2]) == MacFileOffer(trash: true))
        #expect(offer(beside: nil, selecting: false, picked: []) == MacFileOffer())
    }

    @Test func spaceAndReturnAreLeftToTheList() {
        for command in MacCommand.allCases {
            #expect(command.keys?.key != .space)
            #expect(command.keys?.key != .return)
        }
    }
}
