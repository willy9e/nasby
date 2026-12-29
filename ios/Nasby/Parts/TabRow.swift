#if os(iOS)
import SwiftUI

/// The tabs at the foot of every page: a slim row on the page's own ground, each tab its icon over its name. iOS would
/// draw them as a piece of glass that floats over the page or, on an iPhone Duo, in a column down its side.
///
/// On an iPhone on its side, Back stands among them, before the last one: under the thumb, and the page has the corner at
/// the top that iOS's own button would take. It's there on a tab's first page too, dimmed: a tab that took its place would be
/// under the finger of whoever taps it once more.
struct TabRow: View {
    struct Item: Identifiable, Equatable {
        var id: String
        var title: String
        var icon: String
        /// How much waits there. None shows nothing.
        var count = 0
    }

    var items: [Item]
    var open: String
    /// How high the tabs are, and what the row leaves free around them.
    var place = TabFoot.Place()
    /// Leads back a page. Nil when there's none to go back to.
    var back: (() -> Void)?
    var pick: (String) -> Void

    private var isLow: Bool { place.isSlim }
    /// How much further down than it's drawn a low row can be tapped: to what's left free under it.
    private var reach: CGFloat { isLow ? place.around.bottom : 0 }

    var body: some View {
        let way = isLow ? AnyLayout(EvenRow()) : AnyLayout(HStackLayout(spacing: 0))
        way {
            ForEach(Self.cells(items, hasBack: place.takesBack)) { cell in
                switch cell {
                case .tab(let item): tab(item)
                case .back: backButton
                }
            }
        }
        .frame(height: place.height + reach)
        .frame(maxWidth: 860)               // on an open iPhone Duo they stay within a thumb's reach of each other
        .frame(maxWidth: .infinity)
        .padding(EdgeInsets(top: place.around.top, leading: place.around.leading, bottom: place.around.bottom - reach, trailing: place.around.trailing))
        .background { Theme.bg.ignoresSafeArea(edges: .horizontal) }
        .overlay(alignment: .top) { Theme.line.frame(height: 0.5).ignoresSafeArea(edges: .horizontal) }
        .accessibilityElement(children: .contain)
        .accessibilityAddTraits(.isTabBar)
    }

    private func tab(_ item: Item) -> some View {
        Button { pick(item.id) } label: { Face(item: item, isOpen: item.id == open, isLow: isLow, lower: place.lower, reach: reach) }
            .buttonStyle(.plain)
            .accessibilityLabel(item.title)
            .accessibilityValue(item.count > 0 ? "\(item.count.formatted()) waiting" : "")
            .accessibilityAddTraits(item.id == open ? .isSelected : [])
            .accessibilityShowsLargeContentViewer { Label(item.title, systemImage: item.icon) }
            .accessibilityIdentifier("tab-\(item.id)")
    }

    private var backButton: some View {
        Button { back?() } label: {
            HStack(spacing: 3) {
                Image(systemName: "chevron.backward").font(.system(size: 15, weight: .semibold))
                Text("Back").font(.system(size: 12, weight: .semibold)).lineLimit(1)
            }
            .foregroundStyle(Theme.ink)
            .offset(y: place.lower)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .padding(.bottom, reach)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(back == nil)
        .accessibilityLabel("Back")
        .accessibilityHidden(back == nil)
        .accessibilityShowsLargeContentViewer { Label("Back", systemImage: "chevron.backward") }
        .accessibilityIdentifier("back")
    }

    enum Cell: Identifiable, Equatable {
        case tab(Item), back
        var id: String { if case .tab(let item) = self { item.id } else { "‹" } }
    }

    /// The tabs in their order, with Back between the last two.
    nonisolated static func cells(_ items: [Item], hasBack: Bool) -> [Cell] {
        var cells = items.map(Cell.tab)
        if hasBack { cells.insert(.back, at: max(0, cells.count - 1)) }
        return cells
    }

    /// A count as there's room for it.
    nonisolated static func short(_ count: Int) -> String { count > 99 ? "99+" : "\(count)" }

    private struct Face: View {
        var item: Item
        var isOpen: Bool
        var isLow: Bool
        var lower: CGFloat = 0
        var reach: CGFloat = 0

        var body: some View {
            let way = isLow ? AnyLayout(HStackLayout(spacing: 4)) : AnyLayout(VStackLayout(spacing: 1))
            way {
                Image(systemName: item.icon)
                    .symbolVariant(isOpen ? .fill : .none)
                    .font(.system(size: isLow ? 17 : 20, weight: .medium))
                    .frame(width: isLow ? 28 : 34, height: 25)
                    .overlay(alignment: .topLeading) {
                        if item.count > 0 {
                            Text(TabRow.short(item.count))
                                .font(.system(size: 10, weight: .bold)).monospacedDigit()
                                .foregroundStyle(Theme.shared.accentInk)
                                .padding(.horizontal, 4).frame(minWidth: 16, minHeight: 16)
                                .background(Theme.shared.fill, in: Capsule())
                                .overlay { Capsule().stroke(Theme.bg, lineWidth: 1.5) }
                                .fixedSize()
                                .offset(x: isLow ? 17 : 21, y: isLow ? -1 : -4)
                        }
                    }
                Text(item.title)
                    .font(.system(size: isLow ? 12 : 10.5, weight: isOpen ? .semibold : .medium))
                    .lineLimit(1).minimumScaleFactor(0.75)
            }
            .foregroundStyle(isOpen ? Theme.shared.accent : Theme.muted)
            .offset(y: lower)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .padding(.bottom, reach)
            .contentShape(Rectangle())
        }
    }
}

/// Side by side over the whole width, each as wide as what's in it and with the same room around it. Where they need more
/// than there is, each gives way by its share.
struct EvenRow: Layout {
    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let natural = subviews.map { $0.sizeThatFits(.unspecified) }
        return CGSize(width: proposal.width ?? natural.reduce(0) { $0 + $1.width }, height: proposal.height ?? natural.map(\.height).max() ?? 0)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        var x = bounds.minX
        for (one, width) in zip(subviews, Self.widths(subviews.map { $0.sizeThatFits(.unspecified).width }, in: bounds.width)) {
            one.place(at: CGPoint(x: x, y: bounds.minY), proposal: ProposedViewSize(width: width, height: bounds.height))
            x += width
        }
    }

    nonisolated static func widths(_ natural: [CGFloat], in all: CGFloat) -> [CGFloat] {
        let needs = natural.reduce(0, +)
        guard needs < all else { return natural.map { $0 * all / needs } }
        return natural.map { $0 + (all - needs) / CGFloat(natural.count) }
    }
}

/// Where the row of tabs stands: at the foot of the screen, in front of the pages and behind the keyboard.
struct TabFoot: View {
    var items: [TabRow.Item]
    var open: String
    var isHidden: Bool
    /// Leads back a page. Nil when there's none to go back to, or its page keeps one for now.
    var back: (() -> Void)?
    /// What the row takes of a page, and what it's to keep clear of.
    @Binding var place: Place
    var pick: (String) -> Void
    /// It's measured on what fills the screen. The row itself moves by it: measured there, it went to and fro for good,
    /// and the app never got any further.
    @State private var ground = Ground()
    @Environment(\.verticalSizeClass) private var height
    /// Who can't see the screen looks for Back where every app has it, before the page.
    @Environment(\.accessibilityVoiceOverEnabled) private var isSpoken

    var body: some View {
        let place = ground.place(isLow: height == .compact, isSpoken: isSpoken)
        VStack(spacing: 0) {
            Spacer(minLength: 0)
            if !isHidden { TabRow(items: items, open: open, place: place, back: back, pick: pick) }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .ignoresSafeArea(edges: .bottom)                    // also the keyboard's: it slides over the row
        .background {
            Color.clear.onGeometryChange(for: CGFloat.self) { $0.safeAreaInsets.bottom } action: { ground.inset = $0 }
                .ignoresSafeArea(.keyboard, edges: .bottom)
            // The whole screen is what ignores the bars from the outside: measured there, it's the room they leave
            Color.clear.onGeometryChange(for: Ground.self) { Ground($0) } action: { ground.screen = $0.screen; ground.holes = $0.holes }
                .ignoresSafeArea()
        }
        .onChange(of: place, initial: true) { _, now in self.place = now }
        // Where the tabs stand on iOS's own line, iOS takes that away while nobody touches the screen
        .persistentSystemOverlays(place.isAtTheEdge && !isHidden ? .hidden : .automatic)
    }

    /// The foot of the screen, as iOS tells of it.
    struct Ground: Equatable {
        var screen = CGSize.zero
        /// What iOS keeps clear at the foot, for its own line there or for a camera.
        var inset: CGFloat = 0
        /// Where the screen shows nothing or something of iOS's, on an iPhone that says where: its camera, the clock.
        var holes: [CGRect] = []
    }

    struct Place: Equatable {
        var height: CGFloat = 48
        /// How much lower than the middle of that the tabs stand. At the very edge of the screen the eye takes the black
        /// around the glass for part of the row.
        var lower: CGFloat = 0
        var around = EdgeInsets()
        /// What the row takes of a page, above what iOS keeps clear itself. Below nothing, it stands lower than that.
        var room: CGFloat = 0
        /// What a strip above the row leaves free at its ends, for a camera that looks through there.
        var beside = EdgeInsets()
        var isAtTheEdge = false
        /// Back stands in the row, and not at the top of the pages.
        var takesBack = false
        /// Nothing of iOS's stands at the top of the screen.
        var isFreeAtTop = false
        /// How far a page's bar runs at the top: to the screen's edge, or to a clock that stands in the same line.
        var bar: CGFloat = 0
        /// The screen is wider than it's high.
        var isAcross = false
        /// A name stands beside its icon: there's little height to give away, or width enough.
        var isSlim: Bool { height < 44 }
    }
}

extension TabFoot.Ground {
    nonisolated init(_ proxy: GeometryProxy) {
        self.init(screen: proxy.size)
        guard #available(iOS 27.1, *) else { return }
        holes = proxy.reservedRegions(kind: .occlusion).filter(\.isActive).map(\.frame)
    }

    nonisolated func place(isLow: Bool, isSpoken: Bool = false) -> TabFoot.Place {
        let clock = holes.filter { $0.minY < 40 && $0.midX > screen.width / 2 }.map(\.minX).min(), bar = clock ?? screen.width
        // A folded iPhone Duo on its side can have its camera in a corner at the foot of the screen. iOS keeps a band clear
        // there, higher than the camera. The tabs stand under the camera, at the very edge, and the page gets the rest.
        let corner = holes.filter { $0.midY > screen.height - inset && ($0.maxX < screen.width / 3 || $0.minX > screen.width * 2 / 3) }
        if isLow, let camera = corner.min(by: { $0.height < $1.height }), case let under = screen.height - camera.maxY - 1, 24...36 ~= under {
            let isFirst = camera.midX < screen.width / 2
            return TabFoot.Place(height: under, lower: 3.5, around: EdgeInsets(top: 0, leading: 18, bottom: 0, trailing: 18), room: under - inset,
                                 beside: EdgeInsets(top: 0, leading: isFirst ? corner.map(\.maxX).max() ?? 0 : 0, bottom: 0,
                                                    trailing: isFirst ? 0 : screen.width - (corner.map(\.minX).min() ?? screen.width)),
                                 isAtTheEdge: true, takesBack: !isSpoken, isFreeAtTop: isLow && holes.allSatisfy { $0.minY > screen.height / 2 }, bar: bar,
                                 isAcross: true)
        }
        // iOS's line at the foot needs less than what's kept clear for it: the row reaches into that, and the page gets it.
        // An iPhone Duo is wide enough for a name beside its icon however it's held, folded too.
        let isSlim = isLow || screen.width >= 460
        let height: CGFloat = isSlim ? 37 : 48, below = isSlim ? min(inset, 11) : inset - min(14, max(0, inset - 16))
        return TabFoot.Place(height: height, around: EdgeInsets(top: 0, leading: 0, bottom: below, trailing: 0), room: height + below - inset,
                             takesBack: isLow && !isSpoken, isFreeAtTop: isLow && holes.allSatisfy { $0.minY > screen.height / 2 }, bar: bar,
                             isAcross: screen.width > screen.height)
    }
}

/// Where neither the clock nor a camera stands at the top of the screen, iOS puts its bar there lower than it has to. Told of
/// a small edge, it keeps to that one, and every page begins higher.
struct TopEdge: UIViewControllerRepresentable {
    var isFree: Bool

    func makeUIViewController(context: Context) -> Lifter { Lifter() }
    func updateUIViewController(_ lifter: Lifter, context: Context) { lifter.isFree = isFree }

    final class Lifter: UIViewController {
        var isFree = false { didSet { if isFree != oldValue { lift() } } }

        override func viewDidLayoutSubviews() {
            super.viewDidLayoutSubviews()
            lift()
        }

        private func lift() {
            guard let window = viewIfLoaded?.window, let all = window.rootViewController else { return }
            let edge: CGFloat = isFree && window.safeAreaInsets.top < 1 ? 4 : 0
            if all.additionalSafeAreaInsets.top != edge { all.additionalSafeAreaInsets.top = edge }
        }
    }
}

/// On an iPhone on its side the bar at the top makes way while a page is read on, and is back with the first move the other way.
/// It stays where it has the only way out: a page that mustn't be left has its Done or Cancel there. So it does for whoever
/// goes from one thing on the screen to the next, and would look for Back up there.
private struct BarMakesWay: ViewModifier {
    @Environment(\.verticalSizeClass) private var height
    @Environment(\.accessibilityVoiceOverEnabled) private var isSpoken
    @Environment(\.accessibilitySwitchControlEnabled) private var isSwitched
    @State private var hasTheWayOut = false

    func body(content: Content) -> some View {
        if #available(iOS 27.0, *) {
            content
                .onPreferenceChange(BackIsHidden.self) { hasTheWayOut = $0 }
                .toolbarMinimizationBehavior(height != .compact ? .automatic : hasTheWayOut || isSpoken || isSwitched ? .never : .onScrollDown,
                                             for: .navigationBar)
        } else {
            content
        }
    }
}

/// Whether the row of tabs is there, and Back in it: a page may ask either to go while leaving would lose something.
@MainActor @Observable
final class TabRowState {
    /// Where the row stands.
    var place = TabFoot.Place()
    private var hiders: Set<UUID> = []
    private var keepers: Set<UUID> = []
    var isHidden: Bool { !hiders.isEmpty }
    var hidesBack: Bool { !keepers.isEmpty }
    /// Back stands in the row now, and not at the top of the pages.
    var takesBack: Bool { place.takesBack && !isHidden }

    func hide(_ hides: Bool, for page: UUID) {
        if hides { hiders.insert(page) } else { hiders.remove(page) }
    }

    func hideBack(_ hides: Bool, for page: UUID) {
        if hides { keepers.insert(page) } else { keepers.remove(page) }
    }
}

private struct HidesTabRow: ViewModifier {
    var hides: Bool
    @Environment(TabRowState.self) private var row: TabRowState?
    @State private var id = UUID()
    @State private var isHere = false

    func body(content: Content) -> some View {
        content
            .onAppear {
                isHere = true
                row?.hide(hides, for: id)
            }
            .onChange(of: hides) { _, now in if isHere { row?.hide(now, for: id) } }
            .onDisappear {
                isHere = false
                row?.hide(false, for: id)
            }
    }
}

/// A page's word that there's no going back from it for now.
private struct BackIsHidden: PreferenceKey {
    static let defaultValue = false
    static func reduce(value: inout Bool, nextValue: () -> Bool) { value = value || nextValue() }
}

/// Where Back stands on a page that was opened from another: in iOS's bar at the top, or in the row of tabs. It's asked
/// here alone, around the page: of two that say whether the bar shows its Back, the outer one is heard.
private struct BackPlace: ViewModifier {
    @Environment(TabRowState.self) private var row: TabRowState?
    @Environment(Router.self) private var router: Router?
    @State private var isHidden = false
    @State private var id = UUID()
    /// How many pages lie under it.
    @State private var depth: Int?
    /// It's the page in front. One that isn't has nothing to say about the way back from the one that is, even when something
    /// comes to an end on it meanwhile.
    @State private var isHere = false

    func body(content: Content) -> some View {
        content
            .onPreferenceChange(BackIsHidden.self) { isHidden = $0 }
            .navigationBarBackButtonHidden(isHidden || row?.takesBack == true)
            .background { SwipeBack(isOn: !isHidden && row?.takesBack == true) }
            .onAppear {
                isHere = true
                // Once: come back to, it appears while the page over it is still counted
                if depth == nil { depth = router?.path.count }
                if let depth { router?.hold(isHidden, at: depth) }
                row?.hideBack(isHidden, for: id)
            }
            .onChange(of: isHidden) { _, now in
                if isHere { row?.hideBack(now, for: id) }
                if let depth { router?.hold(now, at: depth) }
            }
            .onDisappear {
                isHere = false
                row?.hideBack(false, for: id)
            }
    }
}

/// The swipe back, which iOS gives up together with its own button. While Back stands in the row of tabs it stays, on a page
/// that may be left.
private struct SwipeBack: UIViewControllerRepresentable {
    var isOn: Bool

    func makeUIViewController(context: Context) -> Watcher { Watcher() }
    func updateUIViewController(_ watcher: Watcher, context: Context) { watcher.isOn = isOn }

    /// Knows when its page is in front.
    final class Watcher: UIViewController {
        var isOn = false { didSet { if isOn != oldValue, viewIfLoaded?.window != nil { share() } } }

        override func viewWillAppear(_ animated: Bool) {
            super.viewWillAppear(animated)
            share()
        }

        override func viewWillDisappear(_ animated: Bool) {
            super.viewWillDisappear(animated)
            navigationController?.allowsSwipesBack(false)
        }

        private func share() { navigationController?.allowsSwipesBack(isOn) }
    }
}

/// Answers for iOS's own judge of a swipe back that it may begin, without a button to go by. All else that one decides itself.
private final class SwipeJudge: NSObject, UIGestureRecognizerDelegate {
    weak var usual: (any UIGestureRecognizerDelegate)?
    private weak var stack: UINavigationController?

    init(for stack: UINavigationController, before usual: (any UIGestureRecognizerDelegate)?) {
        self.stack = stack
        self.usual = usual
    }

    private var mayGoBack: Bool { stack.map { $0.viewControllers.count > 1 && $0.transitionCoordinator == nil } ?? false }

    func gestureRecognizer(_ swipe: UIGestureRecognizer, shouldReceive event: UIEvent) -> Bool { mayGoBack }
    /// Before iOS 26 it isn't known which of its questions the usual judge says no to for want of a button. The swipe comes from
    /// the edge there, so it's nobody else's.
    func gestureRecognizerShouldBegin(_ swipe: UIGestureRecognizer) -> Bool {
        if #available(iOS 26.0, *) { mayGoBack && usual?.gestureRecognizerShouldBegin?(swipe) ?? true } else { mayGoBack }
    }
    func gestureRecognizer(_ swipe: UIGestureRecognizer, shouldReceive touch: UITouch) -> Bool {
        if #available(iOS 26.0, *) { usual?.gestureRecognizer?(swipe, shouldReceive: touch) ?? true } else { mayGoBack }
    }
    func gestureRecognizer(_ swipe: UIGestureRecognizer, shouldRecognizeSimultaneouslyWith other: UIGestureRecognizer) -> Bool {
        usual?.gestureRecognizer?(swipe, shouldRecognizeSimultaneouslyWith: other) ?? false
    }
    func gestureRecognizer(_ swipe: UIGestureRecognizer, shouldRequireFailureOf other: UIGestureRecognizer) -> Bool {
        usual?.gestureRecognizer?(swipe, shouldRequireFailureOf: other) ?? false
    }
    func gestureRecognizer(_ swipe: UIGestureRecognizer, shouldBeRequiredToFailBy other: UIGestureRecognizer) -> Bool {
        usual?.gestureRecognizer?(swipe, shouldBeRequiredToFailBy: other) ?? false
    }
}

extension UINavigationController {
    private static var judges: Void?

    /// Whether a swipe leads back although iOS's button isn't there to do it.
    func allowsSwipesBack(_ allows: Bool) {
        var swipes = [interactivePopGestureRecognizer]
        if #available(iOS 26.0, *) { swipes.append(interactiveContentPopGestureRecognizer) }
        for swipe in swipes.compactMap({ $0 }) {
            if let own = swipe.delegate as? SwipeJudge {
                if !allows { swipe.delegate = own.usual }
            } else if allows {
                let own = SwipeJudge(for: self, before: swipe.delegate)
                objc_setAssociatedObject(swipe, &Self.judges, own, .OBJC_ASSOCIATION_RETAIN_NONATOMIC)      // the swipe doesn't keep it
                swipe.delegate = own
            }
        }
    }
}

extension EnvironmentValues {
    /// The row of tabs at the foot of the pages. Nil while it's away.
    @Entry var tabRow: TabFoot.Place?
}

extension View {
    /// Takes the row of tabs away while this page is in front, as long as `hides`.
    func hidesTabRow(_ hides: Bool) -> some View { modifier(HidesTabRow(hides: hides)) }

    /// Takes Back away as long as `hides`, wherever it stands: leaving would lose something, or the page has a button of its
    /// own for it. In a sheet's own stack that's only iOS's.
    func hidesBack(_ hides: Bool) -> some View { navigationBarBackButtonHidden(hides).preference(key: BackIsHidden.self, value: hides) }

    /// For a page that was opened from another, in a tab.
    func placesBack() -> some View { modifier(BackPlace()) }

    /// Gives a page the room of the bar at its top while it's read, where there's little height.
    func barMakesWay() -> some View { modifier(BarMakesWay()) }

    /// Buttons across the top and tabs across the foot, on every iPhone. Folded or on its side, an iPhone Duo would stack
    /// them with the clock in a column of their own, and keep the page out of it.
    @ViewBuilder func barsAcross() -> some View {
        if #available(iOS 27.1, *) { toolbarVerticalBehavior(.disabled) } else { self }
    }

    /// For the pages of a sheet: they have no column left empty beside the clock either. On a folded iPhone Duo held upright
    /// the sheet is the whole screen, and its buttons stand in the clock's line. One that's fine with half of the screen stays
    /// what it is, with `isWhole` false.
    func sheetAcross(isWhole: Bool = true) -> some View { modifier(SheetRoom(isWhole: isWhole)) }
}

/// A folded iPhone Duo on its side is left to iOS: a sheet with its bar across would only begin under the clock there. Its
/// buttons stand in the clock's column, and what's in the sheet has nearly all of the height.
private struct SheetRoom: ViewModifier {
    var isWhole: Bool
    @Environment(\.verticalSizeClass) private var height

    func body(content: Content) -> some View {
        let isLow = height == .compact
        if #available(iOS 27.1, *) {
            content
                .toolbarVerticalBehavior(isLow ? .automatic : .disabled)
                .presentationCompactAdaptation(isWhole && !isLow && Space.shared.isTight ? .fullScreenCover : .automatic)
        } else {
            content
        }
    }
}

/// The page in front, back to where it begins: what the open tab does when it's tapped once more.
@MainActor
enum ToTop {
    static func go() {
        for window in UIApplication.shared.connectedScenes.compactMap({ ($0 as? UIWindowScene)?.keyWindow }) { go(in: window) }
    }

    static func go(in window: UIWindow) {
        for list in lists(in: window) { list.setContentOffset(CGPoint(x: list.contentOffset.x, y: -list.adjustedContentInset.top), animated: true) }
    }

    /// The list that fills the page, or those that stand beside each other in it: not a strip of pictures, nor a field with a
    /// few lines. What lies under another isn't asked.
    static func lists(in view: UIView) -> [UIScrollView] {
        guard !view.isHidden, view.alpha > 0.01, let window = view.window ?? (view as? UIWindow) else { return [] }
        if let list = view as? UIScrollView, list.scrollsToTop, list.isScrollEnabled, list.bounds.height > window.bounds.height / 2,
           list.contentSize.height > list.bounds.height - list.adjustedContentInset.top - list.adjustedContentInset.bottom { return [list] }
        return view.subviews.reversed().reduce(into: []) { found, part in
            for list in lists(in: part) where !found.contains(where: { overlap($0, list) }) { found.append(list) }
        }
    }

    private static func overlap(_ one: UIView, _ other: UIView) -> Bool {
        let shared = one.convert(one.bounds, to: nil).intersection(other.convert(other.bounds, to: nil))
        return !shared.isNull && shared.width > 1 && shared.height > 1
    }
}
#endif
