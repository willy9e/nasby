import SwiftUI
import XCTest
@testable import Nasby

/// The app shows no scroll bars, whatever it is that scrolls.
@MainActor
final class ScrollBarTests: XCTestCase {
    private struct Page: View {
        /// The pages gone on to from the first.
        var path: [Int]
        @State private var isOpen = false
        @State private var text = String(repeating: "Line\n", count: 80)

        var body: some View {
            NavigationStack(path: .constant(path)) {
                VStack {
                    ScrollView { Text(String(repeating: "Line\n", count: 80)) }.accessibilityIdentifier("page")
                    List(0..<60, id: \.self) { Text("Row \($0)") }
                    TextEditor(text: $text)
                    Insight.LogText(text: text)
                }
                .navigationDestination(for: Int.self) { _ in List(0..<60, id: \.self) { Text("Row \($0)") } }
            }
            .bareSheet(isPresented: $isOpen) {
                NavigationStack { Form { ForEach(0..<60, id: \.self) { Text("Row \($0)") } } }
            }
            .task { isOpen = true }
        }
    }

    private func scrolling(in view: UIView) -> [UIScrollView] {
        ((view as? UIScrollView).map { [$0] } ?? []) + view.subviews.flatMap(scrolling)
    }

    func testNothingThatScrollsHasABar() async throws {
        try await look(at: Page(path: []), least: 4)            // the page, its list, its text and its log
        try await look(at: Page(path: [1]), least: 1)
    }

    private func look(at page: Page, least: Int) async throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.rootViewController = UIHostingController(rootView: page.themed())
        window.makeKeyAndVisible()
        defer { window.isHidden = true; window.rootViewController = nil }
        var sheet: UIView?
        for _ in 0..<50 where sheet.map({ scrolling(in: $0).isEmpty }) ?? true {
            try await Task.sleep(for: .milliseconds(200))
            sheet = window.rootViewController?.presentedViewController?.view
        }
        let onPage = scrolling(in: try XCTUnwrap(window.rootViewController?.view)), onSheet = scrolling(in: try XCTUnwrap(sheet))
        XCTAssertGreaterThanOrEqual(onPage.count, least)
        XCTAssertFalse(onSheet.isEmpty)
        for (place, all) in [("page", onPage), ("sheet", onSheet)] {
            for one in all {
                XCTAssertFalse(one.showsVerticalScrollIndicator, "\(place): \(type(of: one))")
                XCTAssertFalse(one.showsHorizontalScrollIndicator, "\(place): \(type(of: one))")
            }
        }
    }

    /// A sheet doesn't take the rule on from the page under it, so each has to be opened with `bareSheet` or `bareCover`.
    func testEverySheetIsOpenedWithoutBars() throws {
        let app = URL(filePath: #filePath).deletingLastPathComponent().deletingLastPathComponent().appending(path: "Nasby")
        let files = try XCTUnwrap(FileManager.default.enumerator(at: app, includingPropertiesForKeys: nil)).compactMap { $0 as? URL }.filter { $0.pathExtension == "swift" }
        XCTAssertGreaterThan(files.count, 50)
        for file in files {
            XCTAssertFalse(try String(contentsOf: file, encoding: .utf8).contains(/\.(sheet|fullScreenCover|popover)\(/), file.lastPathComponent)
        }
    }
}
