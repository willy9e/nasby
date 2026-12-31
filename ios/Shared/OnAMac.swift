import SwiftUI
#if os(macOS)
import AppKit
import MediaAccessibility
#else
import UIKit
#endif

// What the iPhone's code asks for by name and a Mac hasn't got. The one place for such stand-ins: a
// page stays as it is, and what only looks (which keyboard, where a title stands) does nothing here.
// Nothing that keeps, deletes or hides a file belongs in this file.

#if os(macOS)

typealias UIColor = NSColor
typealias UIImage = NSImage
typealias UIFont = NSFont
typealias UITextContentType = NSTextContentType

extension NSImage {
    convenience init(cgImage: CGImage) { self.init(cgImage: cgImage, size: NSSize(width: cgImage.width, height: cgImage.height)) }
    var cgImage: CGImage? { cgImage(forProposedRect: nil, context: nil, hints: nil) }
    /// Dots to the point: a picture file can say it's meant smaller than it is. Counted in the picture itself, as
    /// its representations answer for the screen the Mac has.
    var scale: CGFloat {
        let dots = cgImage?.width ?? 0
        return dots > 0 && size.width > 0 ? CGFloat(dots) / size.width : 1
    }
    func jpegData(compressionQuality: CGFloat) -> Data? { data(.jpeg, [.compressionFactor: compressionQuality]) }
    func pngData() -> Data? { data(.png, [:]) }
    func byPreparingForDisplay() async -> NSImage? { self }
    private func data(_ kind: NSBitmapImageRep.FileType, _ how: [NSBitmapImageRep.PropertyKey: Any]) -> Data? {
        cgImage.flatMap { NSBitmapImageRep(cgImage: $0).representation(using: kind, properties: how) }
    }
}
extension Image { init(uiImage: NSImage) { self.init(nsImage: uiImage) } }
extension Color { init(uiColor: NSColor) { self.init(nsColor: uiColor) } }

enum NavBarTitleMode { case automatic, inline, large }
enum SectionGap { case `default`, compact, custom(CGFloat) }
struct TextInputAutocapitalization { static let never = Self(), words = Self(), sentences = Self(), characters = Self() }
enum UIKeyboardType { case `default`, URL, emailAddress, numberPad, decimalPad, numbersAndPunctuation, phonePad, asciiCapable, webSearch, asciiCapableNumberPad }
struct MenuDismissal { static let automatic = Self(), disabled = Self(), enabled = Self() }
enum EditMode { case inactive, active, transient; var isEditing: Bool { self != .inactive } }

extension EnvironmentValues { @Entry var editMode: Binding<EditMode>? }
extension ContentShapeKinds { static var contextMenuPreview: ContentShapeKinds { .interaction } }
extension ToolbarItemPlacement {
    static var topBarLeading: ToolbarItemPlacement { .navigation }
    /// Not the primary action: a Mac puts that at the left.
    static var topBarTrailing: ToolbarItemPlacement { .automatic }
    static var bottomBar: ToolbarItemPlacement { .automatic }
}
extension SearchFieldPlacement {
    enum Drawer { case automatic, always }
    static func navigationBarDrawer(displayMode: Drawer) -> SearchFieldPlacement { .toolbar }
}
extension View {
    func navigationBarTitleDisplayMode(_ mode: NavBarTitleMode) -> some View { self }
    func textInputAutocapitalization(_ way: TextInputAutocapitalization?) -> some View { self }
    func keyboardType(_ kind: UIKeyboardType) -> some View { self }
    func listSectionSpacing(_ gap: SectionGap) -> some View { self }
    func listSectionSpacing(_ gap: CGFloat) -> some View { self }
    func statusBarHidden(_ hides: Bool = true) -> some View { self }
    func menuActionDismissBehavior(_ way: MenuDismissal) -> some View { self }
}
#endif

// MARK: - Both have it, each in its own way

enum Clipboard {
    @MainActor static func copy(_ text: String) {
        #if os(macOS)
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(text, forType: .string)
        #else
        UIPasteboard.general.string = text
        #endif
    }
}

/// What somebody has turned on to hear or work the screen.
@MainActor
enum Spoken {
    static var isVoiceOverOn: Bool {
        #if os(macOS)
        NSWorkspace.shared.isVoiceOverEnabled
        #else
        UIAccessibility.isVoiceOverRunning
        #endif
    }

    static var isSwitchControlOn: Bool {
        #if os(macOS)
        NSWorkspace.shared.isSwitchControlEnabled
        #else
        UIAccessibility.isSwitchControlRunning
        #endif
    }

    static var wantsCaptions: Bool {
        #if os(macOS)
        MACaptionAppearanceGetDisplayType(.user) == .alwaysOn
        #else
        UIAccessibility.isClosedCaptioningEnabled
        #endif
    }
}
