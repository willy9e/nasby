#if os(iOS)
import SwiftUI

// The squid where the system's circle turns when a page is pulled down. The pull itself stays the system's: its
// feel, its point and what VoiceOver does with it. Only the circle is made unseen, with the squid in its place.
// Where the system's control can't be found, its circle shows as ever.

/// Lies behind a page that's pulled down, and finds what scrolls on it.
struct PullFinder: UIViewRepresentable {
    func makeUIView(context: Context) -> PullProbe { PullProbe() }
    func updateUIView(_ probe: PullProbe, context: Context) { probe.look() }
    static func dismantleUIView(_ probe: PullProbe, coordinator: ()) { probe.letGo() }
}

final class PullProbe: UIView {
    private var squid: PulledSquid?
    private var touch: TouchSpy?

    init() {
        super.init(frame: .zero)
        isUserInteractionEnabled = false
    }

    @available(*, unavailable) required init?(coder: NSCoder) { fatalError() }

    override func didMoveToWindow() {
        super.didMoveToWindow()
        if let touch { touch.view?.removeGestureRecognizer(touch) }
        touch = nil
        guard let window else { return letGo() }
        // A page may get its list only after it has loaded, or another one later. A finger comes down
        // before every pull: then it's looked for again.
        let spy = TouchSpy { [weak self] view, place in
            guard let self, !isHidden, bounds.contains(convert(place, from: nil)) else { return }
            look(from: view)
        }
        window.addGestureRecognizer(spy)
        touch = spy
        Task { [weak self] in self?.look() }
    }

    override func layoutSubviews() {
        super.layoutSubviews()
        look()
    }

    /// Puts the squid on the pull of the list under `view`, or else of the one on this page.
    func look(from view: UIView? = nil) {
        guard window != nil else { return }
        // Only this page's: a finger on a sheet over it isn't on this one
        let page = sequence(first: self as UIView, next: \.superview).first { $0.next is UIViewController }
        let touched = sequence(first: view, next: { $0?.superview }).lazy.compactMap { $0 as? UIScrollView }
            .first { list in list.refreshControl != nil && page.map(list.isDescendant) != false }
        guard let list = touched ?? (squid?.control?.window == nil ? Self.list(near: self) : nil),
              let control = list.refreshControl, control !== squid?.control,
              !control.subviews.contains(where: { $0 is PulledSquid.Holder }) else { return }
        letGo()
        squid = PulledSquid(list: list, control: control)
    }

    /// The system's circle is back, and nothing of the page is held on to.
    func letGo() {
        squid?.end()
        squid = nil
    }

    /// What scrolls, with a pull of its own, where `probe` lies: looked for beside it first, then further out, no
    /// further than the page.
    static func list(near probe: UIView) -> UIScrollView? {
        let place = probe.convert(probe.bounds, to: nil)
        func lists(in view: UIView) -> [UIScrollView] {
            ((view as? UIScrollView).flatMap { $0.refreshControl == nil ? nil : [$0] } ?? []) + view.subviews.flatMap(lists)
        }
        func shared(_ list: UIScrollView) -> CGFloat {
            let both = list.convert(list.bounds, to: nil).intersection(place)
            return both.isNull ? 0 : both.width * both.height
        }
        var inner = probe
        while let outer = inner.superview {
            let found = outer.subviews.filter { $0 !== inner }.flatMap(lists).filter { shared($0) > 0 }
            if let most = found.max(by: { shared($0) < shared($1) }) { return most }
            if outer.next is UIViewController { return nil }
            inner = outer
        }
        return nil
    }
}

/// Hears of each finger that comes down, and nothing more: it recognizes nothing and holds nothing up.
private final class TouchSpy: UIGestureRecognizer {
    private let heard: (UIView?, CGPoint) -> Void

    init(heard: @escaping (UIView?, CGPoint) -> Void) {
        self.heard = heard
        super.init(target: nil, action: nil)
        cancelsTouchesInView = false
        delaysTouchesBegan = false
        delaysTouchesEnded = false
    }

    override func touchesBegan(_ touches: Set<UITouch>, with event: UIEvent) {
        if let touch = touches.first { heard(touch.view, touch.location(in: nil)) }
        state = .failed
    }
}

/// The squid on one list's pull.
@MainActor
final class PulledSquid {
    /// How far a page is pulled before it catches.
    static let catches = 100.0

    @Observable @MainActor final class Look {
        var pull = 0.0
        var lift = 0.0
        var isSwimming = false
    }

    private struct Drawn: View {
        var look: Look

        var body: some View {
            Squid(size: 50, travel: 30, mood: look.isSwimming ? .swimming : .still, period: 3.4, pull: look.pull, lift: look.lift)
                .accessibilityHidden(true)
        }
    }

    final class Holder: UIView {}

    private(set) weak var list: UIScrollView?
    private(set) weak var control: UIRefreshControl?
    private let look = Look()
    private let holder = Holder(frame: CGRect(x: 0, y: 0, width: 200, height: 80))
    private let drawn: UIHostingController<AnyView>
    private var watch: NSKeyValueObservation?
    private var link: CADisplayLink?
    private var wasRefreshing = false
    /// When it began to leave.
    private var leaving: CFTimeInterval?
    /// It has left, and stays away until the page is at rest or pulled anew.
    private var isGone = false
    /// A finger was on the list a frame ago.
    private var wasTracking = false

    init(list: UIScrollView, control: UIRefreshControl) {
        (self.list, self.control) = (list, control)
        drawn = UIHostingController(rootView: AnyView(Drawn(look: look)))
        drawn.safeAreaRegions = []
        drawn.view.backgroundColor = .clear
        drawn.view.frame = holder.bounds
        holder.addSubview(drawn.view)
        holder.isUserInteractionEnabled = false
        holder.accessibilityElementsHidden = true
        holder.alpha = 0
        control.addSubview(holder)
        control.tintColor = .clear
        watch = list.observe(\.contentOffset) { [weak self] _, _ in
            MainActor.assumeIsolated { self?.wake() }
        }
        wake()
    }

    /// Takes the squid away and gives the system its circle back.
    func end() {
        watch?.invalidate()
        watch = nil
        link?.invalidate()
        link = nil
        holder.removeFromSuperview()
        control?.tintColor = nil
        (list, control) = (nil, nil)
    }

    /// How far the page is pulled down.
    private var gap: Double {
        guard let list else { return 0 }
        return max(0, -(list.contentOffset.y + list.adjustedContentInset.top))
    }

    private func wake() {
        guard link == nil, let control, gap > 0.5 || control.isRefreshing else { return }
        // The link holds what it calls: by way of this, it doesn't hold the squid
        let link = CADisplayLink(target: Ticker { [weak self] in self?.tick($0) }, selector: #selector(Ticker.tick))
        link.add(to: .main, forMode: .common)
        self.link = link
    }

    private func tick(_ link: CADisplayLink) {
        guard let list, let control, control.window != nil else { return rest() }
        if control.tintColor != .clear { control.tintColor = .clear }
        let gap = gap, isNewPull = list.isTracking && !wasTracking
        wasTracking = list.isTracking
        if control.isRefreshing {
            (wasRefreshing, leaving, isGone) = (true, nil, false)
            look.isSwimming = true
            look.lift = 0
            look.pull *= pow(0.72, (link.targetTimestamp - link.timestamp) / 0.016)
            show(1, scale: 1)
        } else if wasRefreshing {
            (wasRefreshing, leaving) = (false, link.timestamp)
        }
        if let since = leaving {
            let k = (link.timestamp - since) / 0.016
            look.lift = k * k * 0.55
            show(max(0, 1 - k / 14), scale: 1)
            if k >= 14 { (leaving, isGone) = (nil, true) }
        } else if !control.isRefreshing {
            // Not by the finger that's still holding the page down from before
            if isGone, isNewPull || gap <= 0.5 { isGone = false }
            if isGone {
                show(0, scale: 1)
            } else {
                look.isSwimming = false
                look.lift = 0
                look.pull = min(1, gap / Self.catches)
                show(min(1, max(0, (gap - 14) / 40)), scale: min(1, 0.5 + gap / 160))
            }
            if gap <= 0.5 { rest() }
        }
    }

    private func show(_ alpha: Double, scale: Double) {
        guard let control else { return }
        holder.alpha = alpha
        holder.transform = .identity
        holder.center = CGPoint(x: control.bounds.midX, y: control.bounds.midY)
        holder.transform = CGAffineTransform(scaleX: scale, y: scale)
    }

    /// Nothing to draw until the page moves again.
    private func rest() {
        link?.invalidate()
        link = nil
        (wasRefreshing, leaving, isGone, wasTracking) = (false, nil, false, false)
        (look.pull, look.lift, look.isSwimming) = (0, 0, false)
        holder.alpha = 0
    }

    private final class Ticker: NSObject {
        private let run: (CADisplayLink) -> Void
        init(_ run: @escaping (CADisplayLink) -> Void) { self.run = run }
        @objc func tick(_ link: CADisplayLink) { run(link) }
    }
}
#endif
