import SwiftUI

// A comic or a PDF on a Mac: one page, turned with the arrow keys or a click at its sides, and looked at closer
// by pinching or a double click.

enum Leaf {
    /// The picture of a page, so many dots across; nil when it can't be had.
    typealias Picture = @MainActor (_ page: Int, _ dots: Int) async -> UIImage?
}

/// The pages of a book. It holds the page that shows and the one on each side of it, no more: a page can
/// take 20 MB once it's unpacked.
struct Leaves: View {
    var sizes: [CGSize?]
    var rightToLeft: Bool
    @Binding var page: Int
    var picture: Leaf.Picture

    @Environment(\.displayScale) private var scale
    @State private var pictures: [Int: NSImage] = [:]
    /// How many dots across each was asked for.
    @State private var asked: [Int: Int] = [:]
    @State private var failed: Set<Int> = []
    /// How close the page that shows is looked at.
    @State private var closer: CGFloat = 1
    @State private var again = 0
    @FocusState private var takesKeys: Bool

    /// What a fetch depends on: when any of it changes, what's on its way is called off.
    private struct Wanted: Equatable {
        var page: Int
        var room: CGSize
        var closer: CGFloat
        var again: Int
    }

    var body: some View {
        GeometryReader { box in
            ZStack {
                if let image = pictures[page] {
                    Sheet(image: image, size: Reading.fitted(sizes[page] ?? image.size, in: box.size), room: box.size, number: page,
                          turn: turn, looked: { closer = $0 })
                        .id(page)
                } else if failed.contains(page) {
                    VStack(spacing: 12) {
                        Text("This page couldn't be loaded").font(.subheadline).foregroundStyle(Theme.ink).multilineTextAlignment(.center)
                        Button("Try again") { again += 1 }.buttonStyle(.quiet)
                    }
                } else {
                    PageSquid(white: true, under: .black)
                }
            }
            .frame(width: box.size.width, height: box.size.height)
            .task(id: Wanted(page: page, room: box.size, closer: closer, again: again)) { await fetch(in: box.size) }
        }
        .focusable()
        .focused($takesKeys)
        .focusEffectDisabled()
        .onKeyPress(.leftArrow) { turn(-1); return .handled }
        .onKeyPress(.rightArrow) { turn(1); return .handled }
        .onAppear { takesKeys = true }
        .onChange(of: page) { closer = 1 }
    }

    /// The page to the left (-1) or to the right (1): which comes next goes by the book.
    private func turn(_ side: Int) {
        let next = page + (rightToLeft ? -side : side)
        if sizes.indices.contains(next) { page = next }
    }

    /// The page that shows first, then the next one and the one before, so those are there when turned to.
    private func fetch(in room: CGSize) async {
        guard room.width > 0, room.height > 0 else { return }
        pictures = pictures.filter { abs($0.key - page) < 2 }
        asked = asked.filter { pictures[$0.key] != nil }
        failed = []
        for n in [page, page + 1, page - 1] where sizes.indices.contains(n) {
            let wide = Reading.fitted(sizes[n] ?? room, in: room).width * (n == page ? closer : 1)
            let dots = Int(min(2000, wide * scale))         // the most the NAS draws
            // A picture that is what it is is asked for once; one the NAS draws, again when shown a good deal wider
            if pictures[n] != nil, sizes[n] == nil || Double(dots) <= Double(asked[n] ?? 0) * 1.2 { continue }
            let got = await picture(n, dots)
            if Task.isCancelled { return }
            if let got {
                (pictures[n], asked[n]) = (got, dots)
            } else if pictures[n] == nil {
                failed.insert(n)
            }
        }
    }
}

/// The page itself: whole, or as wide as the window and scrolled down.
private struct Sheet: NSViewRepresentable {
    var image: NSImage
    var size: CGSize
    var room: CGSize
    var number: Int
    var turn: (Int) -> Void
    var looked: (CGFloat) -> Void

    func makeNSView(context: Context) -> Box {
        let box = Box()
        box.drawsBackground = false
        box.allowsMagnification = true
        box.minMagnification = 1
        box.maxMagnification = 5
        box.hasVerticalScroller = true
        box.hasHorizontalScroller = true
        box.autohidesScrollers = true
        box.documentView = box.paper
        NotificationCenter.default.addObserver(box, selector: #selector(Box.magnified), name: NSScrollView.didEndLiveMagnifyNotification, object: box)
        return box
    }

    func updateNSView(_ box: Box, context: Context) {
        (box.turn, box.looked) = (turn, looked)
        box.paper.picture.image = image
        box.paper.picture.setAccessibilityLabel("Page \(number + 1)")
        box.lay(size, in: room)
    }

    final class Box: NSScrollView {
        let paper = Paper()
        var turn: (Int) -> Void = { _ in }
        var looked: (CGFloat) -> Void = { _ in }
        private var laid = CGSize.zero, room = CGSize.zero

        /// A page smaller than the window lies in the middle of it.
        func lay(_ size: CGSize, in new: CGSize) {
            guard size != laid || new != room else { return }
            (laid, room) = (size, new)
            magnification = 1
            paper.frame = CGRect(x: 0, y: 0, width: max(size.width, new.width), height: max(size.height, new.height))
            paper.picture.frame = CGRect(x: (paper.frame.width - size.width) / 2, y: (paper.frame.height - size.height) / 2,
                                         width: size.width, height: size.height)
            contentView.scroll(to: .zero)
            reflectScrolledClipView(contentView)
        }

        @objc func magnified() { looked(magnification) }

        func clicked(_ event: NSEvent) {
            let across = convert(event.locationInWindow, from: nil).x / max(1, bounds.width)
            if magnification <= 1.01, across < 0.25 { return turn(-1) }
            if magnification <= 1.01, across > 0.75 { return turn(1) }
            guard event.clickCount == 2 else { return }
            setMagnification(magnification > 1.01 ? 1 : 2.5, centeredAt: paper.convert(event.locationInWindow, from: nil))
            magnified()
        }
    }

    /// Counted from the top, so that a long page opens at its head.
    final class Paper: NSView {
        let picture = Untouched()
        override var isFlipped: Bool { true }

        override init(frame: NSRect) {
            super.init(frame: frame)
            picture.imageScaling = .scaleProportionallyUpOrDown
            addSubview(picture)
        }

        required init?(coder: NSCoder) { nil }

        override func mouseDown(with event: NSEvent) {}
        override func mouseUp(with event: NSEvent) { (enclosingScrollView as? Box)?.clicked(event) }
    }

    /// Clicks go through it to the paper.
    final class Untouched: NSImageView {
        override func hitTest(_ point: NSPoint) -> NSView? { nil }
    }
}
