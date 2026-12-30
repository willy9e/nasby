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

    @Test func spaceAndReturnAreLeftToTheList() {
        for command in MacCommand.allCases {
            #expect(command.keys?.key != .space)
            #expect(command.keys?.key != .return)
        }
    }
}
