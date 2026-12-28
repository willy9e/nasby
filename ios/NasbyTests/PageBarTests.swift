import SwiftUI
import XCTest
@testable import Nasby

/// The one line at the top of a page.
@MainActor
final class PageBarTests: XCTestCase {
    @Observable final class Typed { var text = "" }

    /// As Search is: one thing stands under the field, and from the second letter on another.
    private struct Page: View {
        @Bindable var typed: Typed

        @ViewBuilder private var states: some View {
            if typed.text.count > 1 { ScrollView { Text("Found") } } else { List { Text("Begin") } }
        }

        var body: some View { states.pageBar(search: BarSearch(text: $typed.text, prompt: "Files", leads: true)) { EmptyView() } }
    }

    private struct First: View {
        @Bindable var typed: Typed

        var body: some View { List { Text("First") }.pageBar("First", search: BarSearch(text: $typed.text, prompt: "Files")) }
    }

    /// With a tab tapped again, Back in the row of tabs, or a folder in the line of names, iOS gave the page before no more of
    /// the bar than it asks for. Asked itself to go back, it doesn't; and the tab knows of it.
    func testGoingBackIsLeftToIOS() async throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene), pages = Router(), typed = Typed(), row = TabRowState()
        window.rootViewController = UIHostingController(rootView: TabPages(router: pages) { First(typed: typed) }.environment(row).environment(Session()))
        window.makeKeyAndVisible()
        defer { window.isHidden = true; window.rootViewController = nil }
        func until(_ holds: () -> Bool) async throws { for _ in 0..<100 where !holds() { try await Task.sleep(for: .milliseconds(50)) } }
        try await until { pages.stack != nil }
        let stack = try XCTUnwrap(pages.stack)
        for (deep, to) in [(1, 0), (3, 2), (3, 0), (4, 1)] {
            for n in 1...deep { pages.push(Pushed { Text("Page \(n)") }) }
            try await until { stack.viewControllers.count == deep + 1 && stack.transitionCoordinator == nil }
            XCTAssertEqual(stack.viewControllers.count, deep + 1)
            pages.back(to: to)
            XCTAssertEqual(stack.viewControllers.count, to + 1, "iOS is asked at once")
            try await until { pages.path.count == to && stack.transitionCoordinator == nil }
            XCTAssertEqual(pages.path.count, to, "\(deep) deep, back to \(to)")
            XCTAssertEqual(stack.viewControllers.count, to + 1)
            // Nothing to go back to is no trouble, and neither is a tap that comes too soon
            pages.back(to: pages.path.count)
            pages.back(to: -1)
            XCTAssertEqual(pages.path.count, to)
            if to > 0 { pages.back(to: 0); pages.back(to: 0); try await until { pages.path.isEmpty && stack.transitionCoordinator == nil } }
            XCTAssertEqual(pages.path.count, 0)
            XCTAssertEqual(stack.viewControllers.count, 1)
        }
    }

    /// Two taps on Back are two pages, however close together: neither the pages nor the count of them loses its way.
    func testTwoQuickTapsOnBack() async throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene), pages = Router(), row = TabRowState()
        window.rootViewController = UIHostingController(rootView: TabPages(router: pages) { Text("First") }.environment(row).environment(Session()))
        window.makeKeyAndVisible()
        defer { window.isHidden = true; window.rootViewController = nil }
        func until(_ holds: () -> Bool) async throws { for _ in 0..<100 where !holds() { try await Task.sleep(for: .milliseconds(50)) } }
        try await until { pages.stack != nil }
        let stack = try XCTUnwrap(pages.stack)
        for wait in [0, 60, 150, 300] {
            for n in 1...4 { pages.push(Pushed { Text("Page \(n)") }) }
            try await until { stack.viewControllers.count == 5 && stack.transitionCoordinator == nil }
            pages.back(to: pages.path.count - 1)
            try await Task.sleep(for: .milliseconds(wait))
            pages.back(to: pages.path.count - 1)
            try await Task.sleep(for: .milliseconds(1500))
            XCTAssertEqual(stack.viewControllers.count, pages.path.count + 1, "\(wait) ms apart")
            pages.back(to: 0)
            try await until { pages.path.isEmpty && stack.transitionCoordinator == nil }
            XCTAssertEqual(stack.viewControllers.count, 1)
        }
    }

    private func field(in view: UIView) -> UITextField? { view as? UITextField ?? view.subviews.lazy.compactMap { self.field(in: $0) }.first }

    /// The field was made anew with the page under it, and the keyboard went away in the middle of a word.
    func testTheKeyboardStaysWhileThePageUnderTheFieldChanges() async throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene), typed = Typed()
        window.rootViewController = UIHostingController(rootView: NavigationStack { Page(typed: typed) })
        window.makeKeyAndVisible()
        defer { window.isHidden = true; window.rootViewController = nil }
        for _ in 0..<100 where field(in: window) == nil { try await Task.sleep(for: .milliseconds(100)) }
        let first = try XCTUnwrap(field(in: window))
        XCTAssertTrue(first.becomeFirstResponder())
        for words in ["p", "po", "p", "pol", ""] {
            typed.text = words
            try await Task.sleep(for: .milliseconds(400))
            XCTAssertTrue(field(in: window) === first, "another field with “\(words)” in it")
            XCTAssertTrue(first.isFirstResponder, "nobody types any more after “\(words)”")
        }
    }

    /// It's asked for each time somebody begins to type or ends, and iOS puts it far down among views of its own.
    func testTheBarsFieldIsFoundAtOnce() {
        let bar = UIView(), mark = UIView(), field = UITextField(), spot = ViewSpot()
        bar.addSubview(mark)
        spot.view = mark
        XCTAssertNil(spot.field)
        var deep = bar
        for _ in 0..<20 {
            let next = UIView()
            for view in [UIView(), next] { deep.addSubview(view) }
            deep = next
        }
        deep.addSubview(field)
        let began = ContinuousClock.now
        XCTAssertIdentical(spot.field, field)
        XCTAssertLessThan(ContinuousClock.now - began, .milliseconds(50))
    }

    /// While the bar has none yet, one on the page isn't taken for it.
    func testAFieldOnThePageIsntTheBars() {
        let window = UIWindow(), bar = UINavigationBar(), item = UIView(), mark = UIView(), spot = ViewSpot()
        window.addSubview(UITextField())
        window.addSubview(bar)
        bar.addSubview(item)
        item.addSubview(mark)
        spot.view = mark
        XCTAssertNil(spot.field)
        let field = UITextField()
        item.addSubview(field)
        XCTAssertIdentical(spot.field, field)
    }

    /// The bar is made anew when an iPhone is folded, opened or turned. Whoever is typing goes on typing; whoever isn't gets no
    /// keyboard for it.
    func testTheKeyboardComesBackWithAnotherBar() async throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene), typed = Typed(), row = TabRowState()
        row.place.bar = 807
        window.rootViewController = UIHostingController(rootView: NavigationStack { First(typed: typed) }.environment(row))
        window.makeKeyAndVisible()
        defer { window.isHidden = true; window.rootViewController = nil }
        for _ in 0..<100 where field(in: window) == nil { try await Task.sleep(for: .milliseconds(100)) }
        let first = try XCTUnwrap(field(in: window))
        typed.text = "po"
        XCTAssertTrue(first.becomeFirstResponder())
        try await Task.sleep(for: .milliseconds(400))
        for bar: CGFloat in [525, 678, 466, 807] {
            row.place.bar = bar
            for _ in 0..<40 {
                try await Task.sleep(for: .milliseconds(100))
                if field(in: window)?.isFirstResponder == true { break }
            }
            XCTAssertEqual(field(in: window)?.text, "po")
            XCTAssertEqual(field(in: window)?.isFirstResponder, true, "nobody types any more in a bar of \(bar)")
        }
        // As an iPhone is turned, the field goes a moment before the bar is another
        _ = field(in: window)?.resignFirstResponder()
        try await Task.sleep(for: .milliseconds(100))
        row.place.bar = 678
        for _ in 0..<40 where field(in: window)?.isFirstResponder != true { try await Task.sleep(for: .milliseconds(100)) }
        XCTAssertEqual(field(in: window)?.isFirstResponder, true)
        _ = field(in: window)?.resignFirstResponder()
        try await Task.sleep(for: .milliseconds(1300))
        row.place.bar = 525
        try await Task.sleep(for: .milliseconds(900))
        XCTAssertEqual(field(in: window)?.isFirstResponder, false, "nobody asked for a keyboard")
    }

    /// Where the bar is short the field is a button until it's asked for. It comes with the keyboard then, and left without a word it's
    /// a button again; with one in it, it stays.
    func testAFieldThatIsAskedForComesWithTheKeyboard() async throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene), typed = Typed(), row = TabRowState()
        row.place.bar = 266
        window.rootViewController = UIHostingController(rootView: NavigationStack { First(typed: typed) }.environment(row))
        window.makeKeyAndVisible()
        defer { window.isHidden = true; window.rootViewController = nil }
        func until(_ holds: () -> Bool) async throws { for _ in 0..<60 where !holds() { try await Task.sleep(for: .milliseconds(100)) } }
        func bar(_ one: UIViewController?) -> UINavigationItem? {
            guard let one else { return nil }
            return (one as? UINavigationController)?.topViewController?.navigationItem ?? one.children.lazy.compactMap { bar($0) }.first
        }
        func button() -> UIBarButtonItem? { bar(window.rootViewController)?.trailingItemGroups.flatMap(\.barButtonItems).first }
        try await until { button() != nil }
        XCTAssertNil(field(in: window))
        for words in ["", "po"] {
            let glass = try XCTUnwrap(button())
            if let action = glass.primaryAction { action.performWithSender(nil, target: nil) } else { _ = UIApplication.shared.sendAction(try XCTUnwrap(glass.action), to: glass.target, from: glass, for: nil) }
            try await until { field(in: window)?.isFirstResponder == true }
            XCTAssertEqual(field(in: window)?.isFirstResponder, true)
            typed.text = words
            try await Task.sleep(for: .milliseconds(300))
            _ = field(in: window)?.resignFirstResponder()
            try await until { (field(in: window) == nil) == words.isEmpty }
            try await Task.sleep(for: .milliseconds(300))
            XCTAssertEqual(field(in: window) == nil, words.isEmpty)
        }
    }
}
