import AppKit
import SwiftUI

/// A sheet of a size that can be used: left to itself a Mac makes it as small as what's on it asks for.
struct MacSheet<Content: View>: View {
    @ViewBuilder var content: Content

    var body: some View {
        content.looksOfAMac().scrollIndicators(.never)
            .frame(minWidth: 460, minHeight: 360)
            .presentationSizing(.form)
    }
}

/// In the place of a full-screen cover: a sheet as large as the window. It closes by the same code.
struct MacCover<Content: View>: View {
    @ViewBuilder var content: Content
    /// As it was when this opened.
    @State private var size = Self.room

    /// The main window's, which a Mac doesn't call that while another app is in front.
    private static var room: CGSize {
        let app = NSApplication.shared
        let window = app.mainWindow ?? app.windows.first { $0.isVisible && $0.sheetParent == nil && $0.canBecomeMain }
        return window?.contentLayoutRect.size ?? CGSize(width: 1180, height: 760)
    }

    var body: some View {
        content.looksOfAMac().scrollIndicators(.never)
            .frame(width: size.width, height: size.height)
            .presentationSizing(.fitted)
    }
}
