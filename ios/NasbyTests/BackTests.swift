import SwiftUI
import XCTest
@testable import Nasby

/// Where Back stands: in iOS's bar at the top or, on an iPhone on its side, among the tabs at the foot. A page that mustn't be
/// left has it in neither place, and the swipe back goes with the button that does what it does.
@MainActor
final class BackTests: XCTestCase {
    /// A stack with one page open over the first, as UIKit has it, on a screen where Back stands in the row of tabs or not.
    private func stack(_ page: some View, inTheRow: Bool, _ look: (UINavigationController, TabRowState) async throws -> Void) async throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene), row = TabRowState()
        row.place.takesBack = inTheRow
        window.rootViewController = UIHostingController(rootView: NavigationStack(path: .constant([1])) {
            Text("First").navigationDestination(for: Int.self) { _ in page.placesBack() }
        }.environment(row))
        window.makeKeyAndVisible()
        defer { window.isHidden = true; window.rootViewController = nil }
        func stack(_ one: UIViewController?) -> UINavigationController? {
            guard let one else { return nil }
            return one as? UINavigationController ?? one.children.lazy.compactMap { stack($0) }.first
        }
        for _ in 0..<40 where (stack(window.rootViewController)?.viewControllers.count ?? 0) < 2 { try await Task.sleep(for: .milliseconds(50)) }
        try await Task.sleep(for: .milliseconds(300))
        try await look(try XCTUnwrap(stack(window.rootViewController)), row)
    }

    private func isLed(_ stack: UINavigationController) -> [Bool] {
        var swipes = [stack.interactivePopGestureRecognizer]
        if #available(iOS 26.0, *) { swipes.append(stack.interactiveContentPopGestureRecognizer) }
        return swipes.compactMap { $0 }.map { "\(type(of: $0.delegate!))".contains("SwipeJudge") }
    }

    func testBackStandsInOnePlace() async throws {
        try await stack(Text("Page"), inTheRow: false) { stack, row in
            XCTAssertFalse(try XCTUnwrap(stack.topViewController).navigationItem.hidesBackButton)
            XCTAssertFalse(row.hidesBack)
            XCTAssertFalse(self.isLed(stack).contains(true), "iOS has its button, and its own swipe")
        }
        try await stack(Text("Page"), inTheRow: true) { stack, row in
            XCTAssertTrue(try XCTUnwrap(stack.topViewController).navigationItem.hidesBackButton)
            XCTAssertFalse(row.hidesBack, "the row has it")
            XCTAssertFalse(self.isLed(stack).contains(false), "the swipe stays, though iOS's button is away")
        }
    }

    func testAPageThatMustNotBeLeftHasBackInNeitherPlace() async throws {
        for inTheRow in [false, true] {
            try await stack(Text("Page").hidesBack(true), inTheRow: inTheRow) { stack, row in
                XCTAssertTrue(try XCTUnwrap(stack.topViewController).navigationItem.hidesBackButton)
                XCTAssertTrue(row.hidesBack)
                XCTAssertFalse(self.isLed(stack).contains(true), "nor a swipe")
            }
        }
    }

    /// An account's own page has a button to save. Changed and not saved, it's left by a Cancel that asks; and what was typed is
    /// still there after its options have been looked at.
    func testAChangedAccountIsNotLeftWithoutAsking() async throws {
        func field(_ view: UIView) -> UITextField? { view as? UITextField ?? view.subviews.lazy.compactMap(field).first }
        let page = AccountEditor(account: Account(id: 7, name: "Ann", role: "viewer")) {}.environment(Session())
        for inTheRow in [false, true] {
            try await stack(page, inTheRow: inTheRow) { stack, row in
                let view = try XCTUnwrap(stack.topViewController?.view), item = try XCTUnwrap(stack.topViewController).navigationItem
                for _ in 0..<40 where field(view)?.text != "Ann" { try await Task.sleep(for: .milliseconds(100)) }
                let name = try XCTUnwrap(field(view))
                XCTAssertEqual(name.text, "Ann")
                XCTAssertFalse(row.hidesBack, "nothing to lose yet")
                XCTAssertTrue(name.becomeFirstResponder())
                name.insertText("a")
                for _ in 0..<40 where !row.hidesBack { try await Task.sleep(for: .milliseconds(100)) }
                XCTAssertTrue(row.hidesBack, "“Anna” isn't saved")
                XCTAssertTrue(item.hidesBackButton)
                XCTAssertFalse(self.isLed(stack).contains(true), "nor a swipe")
                XCTAssertEqual(item.leadingItemGroups.flatMap(\.barButtonItems).count, 1, "Cancel stands there")
                name.deleteBackward()
                for _ in 0..<40 where row.hidesBack { try await Task.sleep(for: .milliseconds(100)) }
                XCTAssertFalse(row.hidesBack, "it's as it was")
            }
        }
    }

    /// Signed in to a NAS with switches, as the owner, and what's filled in about one of the others.
    private func somebody() async -> (session: Session, form: AccountForm) {
        FakeNAS.there.value = ["http://home.lan": .init(people: ["abc": FakeNAS.sam], accounts: #"""
            [{"id": 4, "name": "mira", "display": "Mira", "role": "viewer", "level": "contributor", "rights": ["add", "ask"], "folders": ["Photos"], "disabled": false}]
            """#)]
        return (await FakeApp(for: self).opened(), AccountForm(of: Account(id: 4, name: "mira", role: "viewer"), among: OtherPeople()))
    }

    /// The same on the page an account has from a NAS with switches, also when it's another part of it that's changed.
    func testSomebodysPageIsNotLeftWithoutAsking() async throws {
        let (session, form) = await somebody()
        for change in [{ form.draft.rights.insert(.delete) }, { form.draft.folders = [] }, { form.draft.lastDay = "2027-01-31" }] as [@MainActor () -> Void] {
            try await stack(AccountPage(form).environment(session), inTheRow: false) { stack, row in
                for _ in 0..<40 where form.now.value == nil { try await Task.sleep(for: .milliseconds(100)) }
                XCTAssertFalse(form.isChanged); XCTAssertFalse(row.hidesBack, "nothing to lose yet")
                let was = form.draft
                change()
                for _ in 0..<40 where !row.hidesBack { try await Task.sleep(for: .milliseconds(100)) }
                XCTAssertTrue(row.hidesBack, "it isn't saved")
                XCTAssertFalse(self.isLed(stack).contains(true), "nor a swipe")
                XCTAssertEqual(try XCTUnwrap(stack.topViewController).navigationItem.leadingItemGroups.flatMap(\.barButtonItems).count, 1, "Cancel stands there")
                form.draft = was
                for _ in 0..<40 where row.hidesBack { try await Task.sleep(for: .milliseconds(100)) }
                XCTAssertFalse(row.hidesBack, "it's as it was")
            }
        }
    }

    /// A tab as the app has it, with one page open over its first.
    private func tab(_ page: Pushed, of session: Session, _ look: (Router, UIWindow) async throws -> Void) async throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first), window = UIWindow(windowScene: scene), pages = Router()
        window.rootViewController = UIHostingController(rootView: TabPages(router: pages) { Text("First") }.environment(TabRowState()).environment(session))
        window.makeKeyAndVisible()
        defer { window.isHidden = true; window.rootViewController = nil }
        try await until("the first page is there") { pages.stack != nil }
        pages.push(page)
        try await until("the one over it is there") { stands(pages, at: 1) }
        try await look(pages, window)
    }

    private func until(_ what: String, line: UInt = #line, _ isSo: () -> Bool) async throws {
        for _ in 0..<50 where !isSo() { try await Task.sleep(for: .milliseconds(100)) }
        XCTAssertTrue(isSo(), what, line: line)
    }

    private func stands(_ pages: Router, at depth: Int) -> Bool {
        pages.path.count == depth && pages.stack?.viewControllers.count == depth + 1 && pages.stack?.transitionCoordinator == nil
    }

    /// A day, a role and a folder are chosen on pages of their own, over the one that saves them. The open tab tapped again goes back to that one,
    /// and not past it.
    func testWhatIsChosenOverSomebodysPageIsNotLeftWithoutAsking() async throws {
        let (session, form) = await somebody()
        try await tab(Pushed { AccountPage(form) }, of: session) { pages, _ in
            try await until("theirs is there") { form.now.value != nil }
            @MainActor func over(_ page: Pushed, line: UInt = #line, _ choose: () -> Void) async throws {
                let was = form.draft
                XCTAssertEqual(pages.wayBack, 0, "nothing to lose yet", line: line)
                pages.push(page)
                try await until("another lies over it", line: line) { stands(pages, at: 2) }
                choose()
                try await until("theirs mustn't be left", line: line) { pages.wayBack == 1 }
                pages.back(to: pages.wayBack)
                try await until("back on theirs", line: line) { stands(pages, at: 1) }
                form.draft = was
                try await until("nothing is lost any more", line: line) { pages.wayBack == 0 }
            }
            try await over(Pushed { LastDayView(form: form) }) { form.draft.lastDay = "2027-01-31" }
            try await over(Pushed { RoleView(form: form) }) { form.draft.choose(.viewer) }
            try await over(Pushed { SomeFoldersView(form: form) }) { form.draft.add("House") }
        }
    }

    /// Whoever goes on to another page has no more to type on this one, and that holds with the field scrolled out of sight too. iOS would bring the keyboard
    /// back with it, and leave no room for it there: what was under it couldn't be scrolled into sight.
    func testTheKeyboardDoesntComeBackWithThePageForSomebodyNew() async throws {
        func all<V: UIView>(_ what: V.Type, in view: UIView) -> [V] { ((view as? V).map { [$0] } ?? []) + view.subviews.flatMap { all(what, in: $0) } }
        for isFar in [false, true] {
            let (session, _) = await somebody(), form = AccountForm(of: nil, among: OtherPeople())
            try await tab(Pushed { AccountPage(form) }, of: session) { pages, window in
                // A big screen has room for all of this page: lower, so that there's something to scroll
                if isFar { window.frame.size.height = min(window.bounds.height, window.bounds.width > 700 ? 360 : 640) }
                try await until("two fields are there") { all(UITextField.self, in: window).count == 2 }
                let field = all(UITextField.self, in: window)[1]
                XCTAssertTrue(field.becomeFirstResponder())
                try await Task.sleep(for: .milliseconds(800))
                if isFar {
                    let list = try XCTUnwrap(all(UICollectionView.self, in: window).first { $0.contentSize.height > $0.bounds.height })
                    list.setContentOffset(CGPoint(x: 0, y: list.contentSize.height - list.bounds.height), animated: true)
                    try await Task.sleep(for: .milliseconds(800))
                }
                XCTAssertTrue(field.isFirstResponder)
                pages.push(Pushed { RoleView(form: form) })
                try await until("another lies over it") { stands(pages, at: 2) }
                pages.back(to: 1)
                try await until("back on theirs") { stands(pages, at: 1) }
                try await Task.sleep(for: .milliseconds(800))
                XCTAssertFalse(field.isFirstResponder || all(UITextField.self, in: window).contains(where: \.isFirstResponder), isFar ? "scrolled away" : "in sight")
            }
        }
    }

    /// Turned upright, the iPhone has Back at the top again, and iOS judges its own swipe.
    func testTurnedItMovesToTheOtherPlace() async throws {
        try await stack(Text("Page"), inTheRow: true) { stack, row in
            row.place.takesBack = false
            try await Task.sleep(for: .milliseconds(300))
            XCTAssertFalse(try XCTUnwrap(stack.topViewController).navigationItem.hidesBackButton)
            XCTAssertFalse(self.isLed(stack).contains(true))
        }
    }

    @Observable final class Work {
        var tab = "a"
        var isDone = false
    }

    private struct Tabs: View {
        @Bindable var work: Work

        var body: some View {
            TabView(selection: $work.tab) {
                Tab("A", systemImage: "house", value: "a") {
                    NavigationStack(path: .constant([1])) {
                        Text("First").navigationDestination(for: Int.self) { _ in Text("Page").hidesBack(work.isDone).placesBack() }
                    }
                }
                Tab("B", systemImage: "folder", value: "b") { Text("Other") }
            }
        }
    }

    /// Another tab is open, and on the page that was left something comes to an end that mustn't be lost. That page has nothing to
    /// say about the way back from the one in front.
    func testAPageOutOfSightDoesNotTakeBackAway() async throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene), row = TabRowState(), work = Work()
        window.rootViewController = UIHostingController(rootView: Tabs(work: work).environment(row))
        window.makeKeyAndVisible()
        defer { window.isHidden = true; window.rootViewController = nil }
        try await Task.sleep(for: .milliseconds(900))
        work.tab = "b"
        try await Task.sleep(for: .milliseconds(700))
        work.isDone = true
        try await Task.sleep(for: .milliseconds(500))
        XCTAssertFalse(row.hidesBack, "the open tab's page may be left")
        work.tab = "a"
        try await Task.sleep(for: .milliseconds(700))
        XCTAssertTrue(row.hidesBack, "back on it, it's asked again")
    }

    func testInTheRowItStandsBeforeTheLastTab() {
        let tabs = ["home", "browse", "search"].map { TabRow.Item(id: $0, title: $0, icon: "house") }
        XCTAssertEqual(TabRow.cells(tabs, hasBack: false).map(\.id), ["home", "browse", "search"])
        XCTAssertEqual(TabRow.cells(tabs, hasBack: true).map(\.id), ["home", "browse", "‹", "search"])
        XCTAssertEqual(TabRow.cells([], hasBack: true).map(\.id), ["‹"])
    }

    /// Only on an iPhone on its side. Who has the screen read out finds it where every app has it.
    func testWhereTheRowTakesIt() {
        func takes(_ wide: CGFloat, _ high: CGFloat, isLow: Bool, isSpoken: Bool = false) -> Bool {
            TabFoot.Ground(screen: CGSize(width: wide, height: high), inset: 34).place(isLow: isLow, isSpoken: isSpoken).takesBack
        }
        XCTAssertTrue(takes(874, 402, isLow: true))
        XCTAssertTrue(takes(678, 466, isLow: true))
        XCTAssertFalse(takes(678, 466, isLow: true, isSpoken: true))
        XCTAssertFalse(takes(402, 874, isLow: false))
        XCTAssertFalse(takes(951, 669, isLow: false), "open, a Duo has room for it at the top")
    }

    /// While the row is away, over a film or a picture, Back is at the top.
    func testWithoutTheRowItIsAtTheTop() {
        let row = TabRowState(), page = UUID()
        row.place.takesBack = true
        XCTAssertTrue(row.takesBack)
        row.hide(true, for: page)
        XCTAssertFalse(row.takesBack)
    }
}
