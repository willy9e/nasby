import AVKit
import SwiftUI

// The players, under the names the pages ask for them by.

/// A view that a player's picture is drawn on.
class PlayerView: NSView {
    let playerLayer = AVPlayerLayer()

    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        layer?.addSublayer(playerLayer)
    }

    required init?(coder: NSCoder) { nil }

    override func layout() {
        super.layout()
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        playerLayer.frame = bounds
        CATransaction.commit()
    }
}

extension Watching {
    typealias Surface = PlayerView

    /// The film's picture: a player's layer and nothing else.
    struct Picture: NSViewRepresentable {
        var player: AVPlayer
        var pip: Pip
        /// Fills the window, losing the picture's edges, instead of showing all of it.
        var fills = false

        func makeNSView(context: Context) -> Surface {
            let view = Surface()
            view.layer?.backgroundColor = .black
            view.playerLayer.player = player
            view.playerLayer.videoGravity = fills ? .resizeAspectFill : .resizeAspect
            pip.attach(view.playerLayer)
            return view
        }

        func updateNSView(_ view: Surface, context: Context) {
            if view.playerLayer.player !== player { view.playerLayer.player = player }
            let gravity: AVLayerVideoGravity = fills ? .resizeAspectFill : .resizeAspect
            if view.playerLayer.videoGravity != gravity { view.playerLayer.videoGravity = gravity }
        }

        static func dismantleNSView(_ view: Surface, coordinator: ()) { view.playerLayer.player = nil }
    }

    /// The system's AirPlay button, in its own colors.
    struct RoutePicker: NSViewRepresentable {
        var video = true

        func makeNSView(context: Context) -> AVRoutePickerView {
            let view = AVRoutePickerView()
            view.isRoutePickerButtonBordered = false
            return view
        }

        func updateNSView(_ view: AVRoutePickerView, context: Context) {}
    }
}

/// The clip, over the picture it belongs to and just as big.
struct LiveClip: NSViewRepresentable {
    var player: AVPlayer

    /// Clicks go through it to the picture's tile.
    private final class Untouched: PlayerView {
        override func hitTest(_ point: NSPoint) -> NSView? { nil }
    }

    func makeNSView(context: Context) -> PlayerView {
        let view = Untouched()
        view.playerLayer.player = player
        // A clip's shape is a little off its picture's: it's cut to that, not set in it
        view.playerLayer.videoGravity = .resizeAspectFill
        view.layer?.masksToBounds = true
        return view
    }

    func updateNSView(_ view: PlayerView, context: Context) {}

    static func dismantleNSView(_ view: PlayerView, coordinator: ()) { view.playerLayer.player = nil }
}

/// What the film is drawn on, over the still. It moves while the pointer is over its LIVE mark, and a click
/// anywhere does what one on any other picture does.
struct LiveSurface: NSViewRepresentable {
    let player: AVPlayer
    var isMoving: Bool
    var tap: () -> Void
    var hold: (Bool) -> Void

    final class Face: PlayerView {
        var tap: () -> Void = {}
        var hold: (Bool) -> Void = { _ in }
        private var area: NSTrackingArea?
        override var isFlipped: Bool { true }

        /// Where the mark stands.
        override func updateTrackingAreas() {
            super.updateTrackingAreas()
            if let area { removeTrackingArea(area) }
            let new = NSTrackingArea(rect: NSRect(x: 0, y: 0, width: 70, height: 40), options: [.mouseEnteredAndExited, .activeInKeyWindow], owner: self)
            addTrackingArea(new)
            area = new
        }

        override func mouseEntered(with event: NSEvent) { hold(true) }
        override func mouseExited(with event: NSEvent) { hold(false) }
        override func mouseUp(with event: NSEvent) {
            if bounds.contains(convert(event.locationInWindow, from: nil)) { tap() }
        }
    }

    func makeNSView(context: Context) -> Face {
        let face = Face()
        face.playerLayer.player = player
        face.playerLayer.videoGravity = .resizeAspect
        face.playerLayer.opacity = 0
        return face
    }

    func updateNSView(_ face: Face, context: Context) {
        (face.tap, face.hold) = (tap, hold)
        // It fades in and out by itself
        face.playerLayer.opacity = isMoving ? 1 : 0
    }
}

/// The mouse button held on a picture, and let go of again.
struct HoldGesture: ViewModifier {
    var on: Bool
    /// True when it has been held long enough, and false when it's let go of.
    var held: (Bool) -> Void
    @State private var waiting: Task<Void, Never>?
    @State private var isHeld = false

    func body(content: Content) -> some View {
        content.simultaneousGesture(DragGesture(minimumDistance: 0)
            .onChanged { _ in
                guard on, waiting == nil else { return }
                waiting = Task {
                    try? await Task.sleep(for: .seconds(0.28))      // the web's
                    guard !Task.isCancelled else { return }
                    isHeld = true
                    held(true)
                }
            }
            .onEnded { _ in letGo() })
        .onDisappear(perform: letGo)
    }

    private func letGo() {
        waiting?.cancel()
        waiting = nil
        if isHeld { held(false) }
        isHeld = false
    }
}

extension View {
    /// Under the name the pages put it on by: a Mac before 26 takes no gesture of AppKit's from SwiftUI.
    func gesture(_ hold: HoldGesture) -> some View { modifier(hold) }
}

extension AlbumPlayer {
    /// The system's own player, with its own buttons. It stops when it's taken away for good.
    struct SystemPlayer: NSViewRepresentable {
        var player: AVPlayer

        func makeNSView(context: Context) -> AVPlayerView {
            let view = AVPlayerView()
            view.controlsStyle = .floating
            view.player = player
            return view
        }

        func updateNSView(_ view: AVPlayerView, context: Context) {}

        static func dismantleNSView(_ view: AVPlayerView, coordinator: ()) {
            view.player?.replaceCurrentItem(with: nil)
            view.player = nil
            MusicPlayer.shared.standAside(false)
        }
    }
}
