import SwiftUI
import XCTest
@testable import Nasby

/// The keyboard doesn't come back by itself: iOS gives a field it again that had it before something lay over it.
@MainActor
final class KeyboardTests: XCTestCase {
    @Observable final class Asking {
        var isOpen = false
        var name = ""
    }

    private struct Form: View {
        @Bindable var asking: Asking

        var body: some View {
            CardForm {
                Section("One") {
                    TextField("Name", text: $asking.name)
                    Button("Choose") { asking.isOpen = true }
                        .sheet(isPresented: $asking.isOpen) { FolderPicker(title: "Save in") { _ in } }
                }
            }
        }
    }

    func testFoldingUnderTheFolderChooserBringsNoKeyboard() async throws {
        let asking = Asking(), router = Router()
        let (window, field) = try await typing(in: asking, router: router)
        defer { close(window) }
        asking.isOpen = true
        try await wait(1.5)
        for width in [466.0, 951.0] {
            (Space.shared.isTight, Space.shared.width) = (width < 500, width)
            window.frame.size.width = width
            try await wait(1.6)
            XCTAssertFalse(field.isFirstResponder, "At \(Int(width)) points")
        }
        asking.isOpen = false
        try await wait(1.2)
    }

    func testAPageThatIsComeBackToHasNoKeyboard() async throws {
        let router = Router()
        let (window, field) = try await typing(in: Asking(), router: router)
        defer { close(window) }
        router.push(Route.folder("Photos"))
        try await wait(1.2)
        router.path.removeLast()
        try await wait(1.5)
        XCTAssertFalse(field.isFirstResponder)
    }

    private var before = (false, CGFloat.zero)

    /// A tab's pages on the open iPhone Duo, with somebody typing in the first one.
    private func typing(in asking: Asking, router: Router) async throws -> (UIWindow, UITextField) {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        before = (Space.shared.isTight, Space.shared.width)
        (Space.shared.isTight, Space.shared.width) = (false, 951)
        let window = UIWindow(windowScene: scene)
        window.frame = CGRect(x: 0, y: 0, width: 951, height: 669)
        let session = Session(signedInTo: NasbyClient(base: URL(string: "http://localhost:8484")!, token: "abc"))
        window.rootViewController = UIHostingController(rootView: TabPages(router: router) { Form(asking: asking) }
            .environment(session).environment(TabRowState()))
        window.makeKeyAndVisible()
        try await wait(0.5)
        let field = try XCTUnwrap(first(UITextField.self, in: window))
        XCTAssertTrue(field.becomeFirstResponder())
        try await wait(0.8)
        return (window, field)
    }

    private func close(_ window: UIWindow) {
        window.endEditing(true)
        window.isHidden = true
        window.rootViewController = nil
        (Space.shared.isTight, Space.shared.width) = before
    }

    private func wait(_ seconds: Double) async throws { try await Task.sleep(for: .seconds(seconds)) }

    private func first<Kind: UIView>(_ kind: Kind.Type, in view: UIView) -> Kind? {
        if let found = view as? Kind { return found }
        return view.subviews.lazy.compactMap { self.first(kind, in: $0) }.first
    }
}
