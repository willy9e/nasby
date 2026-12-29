import AppKit
import SwiftUI

/// Where something of SwiftUI's is among the Mac's own views, for what only those can say. A `ViewFinder` with it goes in its
/// background.
@MainActor final class ViewSpot {
    weak var view: NSView?

    /// The text field that stands in the same place.
    var field: NSTextField? {
        var around = view?.superview
        while let one = around {
            if let field = Self.field(in: one) { return field }
            around = one.superview
        }
        return nil
    }

    private static func field(in view: NSView) -> NSTextField? {
        if let field = view as? NSTextField, field.isEditable { return field }
        for one in view.subviews { if let field = field(in: one) { return field } }
        return nil
    }

    /// Something is open over the window it's in, or somebody types there.
    var isBusy: Bool {
        guard let window = view?.window else { return false }
        return window.attachedSheet != nil || window.firstResponder is NSTextView
    }
}

struct ViewFinder: NSViewRepresentable {
    var spot: ViewSpot

    /// Clicks go through it to what it stands behind.
    private final class Untouched: NSView {
        override func hitTest(_ point: NSPoint) -> NSView? { nil }
    }

    func makeNSView(context: Context) -> NSView {
        let view = Untouched()
        spot.view = view
        return view
    }

    func updateNSView(_ view: NSView, context: Context) {}
}

@MainActor enum Keyboard {
    /// Leaves the field somebody types in. Lists keep what they have the focus of.
    static func away() {
        guard let window = NSApplication.shared.keyWindow, window.firstResponder is NSTextView else { return }
        window.makeFirstResponder(nil)
    }
}
