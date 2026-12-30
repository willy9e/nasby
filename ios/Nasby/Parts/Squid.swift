import SwiftUI

// The squid from the logo, without its tile, swimming where a spinning circle would turn. The numbers are
// those of the approved mockup, and the web app's: docs/superpowers/specs/2026-12-28-squid-loading-design.md.

/// How the squid holds itself at one moment, in the 512 square of the logo.
struct SquidPose: Equatable, Sendable {
    /// Where it is on its way there and back: a full turn is once there and back.
    var phase = Double.pi * 1.5
    /// The wave that runs down the arms.
    var beat = 0.0
    /// How much it swims, from 0 to 1. At 0 it is the logo.
    var amount = 0.0
    /// How far a page is pulled down, to where it catches: the arms stretch.
    var pull = 0.0
    /// How far it has darted up, in points.
    var lift = 0.0

    /// Which way it goes and how fast, from -1 to 1.
    private var way: Double { cos(phase) * amount }

    /// What's done to the whole squid: it moves, rises in the middle, leans into the way it swims and stretches.
    /// `size` and `travel` are in points.
    func body(size: Double, travel: Double) -> CGAffineTransform {
        let v = way, unit = 512 / size
        let x = sin(phase) * travel * amount * unit, y = (cos(2 * phase) * -0.16 * travel * amount - lift) * unit
        let tall = 1 + 0.05 * v * v + 0.05 * pull + lift / 400, wide = 1 - 0.035 * v * v - 0.04 * pull
        return CGAffineTransform(translationX: -256, y: -230)
            .concatenating(CGAffineTransform(scaleX: wide, y: tall))
            .concatenating(CGAffineTransform(rotationAngle: v * 24 * .pi / 180))
            .concatenating(CGAffineTransform(translationX: 256 + x, y: 230 + y))
    }

    /// The three arms, left to right, each from its root to its tip.
    var arms: [[CGPoint]] {
        let v = way
        return Self.rest.enumerated().map { i, points in
            points.enumerated().map { n, point in
                let u = Double(n) / Double(points.count - 1), side = Double(i - 1)
                let wave = (amount * 30 + pull * 7) * pow(u, 1.2) * sin(beat - 4.2 * u + Double(i) * 0.8)    // runs down the arm
                let drag = -34 * v * u * u                                                                  // trails behind
                let fan = side * u * (amount * (20 * (1 - cos(phase) * cos(phase)) - 16) - 26 * pull)        // together when fast, open at the turn
                return CGPoint(x: point.x + wave + drag + fan, y: point.y + 46 * pull * u - abs(wave) * 0.18 * u)
            }
        }
    }

    /// The logo's own arms as points, root to tip, evenly spaced. The swim only bends these.
    static let rest: [[CGPoint]] = (0..<3).map { evenly(16, along: MarkArm(arm: $0).path(in: CGRect(x: 0, y: 0, width: 512, height: 512))) }

    /// `count` points at equal distances along a line of one piece.
    static func evenly(_ count: Int, along path: Path) -> [CGPoint] {
        var line: [CGPoint] = []
        path.forEach { element in
            let from = line.last ?? .zero
            func add(_ at: (Double) -> CGPoint) { for k in 1...64 { line.append(at(Double(k) / 64)) } }
            func blend(_ a: CGPoint, _ b: CGPoint, _ t: Double) -> CGPoint { CGPoint(x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t) }
            switch element {
            case .move(let to): line.append(to)
            case .line(let to): add { blend(from, to, $0) }
            case .quadCurve(let to, let c): add { blend(blend(from, c, $0), blend(c, to, $0), $0) }
            case .curve(let to, let c, let d):
                add { t in blend(blend(blend(from, c, t), blend(c, d, t), t), blend(blend(c, d, t), blend(d, to, t), t), t) }
            case .closeSubpath: break
            }
        }
        var far = [0.0]
        for i in line.indices.dropFirst() { far.append(far[i - 1] + hypot(line[i].x - line[i - 1].x, line[i].y - line[i - 1].y)) }
        guard let all = far.last else { return [] }
        return (0..<count).map { n in
            let want = all * Double(n) / Double(count - 1)
            return line[far.firstIndex { $0 >= want - 1e-6 } ?? line.count - 1]
        }
    }

    /// The line through an arm's points, smoothed.
    static func line(through p: [CGPoint]) -> Path {
        var path = Path()
        path.move(to: p[0])
        for n in 1..<(p.count - 1) {
            path.addQuadCurve(to: CGPoint(x: (p[n].x + p[n + 1].x) / 2, y: (p[n].y + p[n + 1].y) / 2), control: p[n])
        }
        path.addLine(to: p[p.count - 1])
        return path
    }

    /// On by `seconds`, toward swimming as much as `want`, once there and back in `period` seconds. A change of
    /// either eases in: nothing jumps.
    mutating func step(_ seconds: Double, want: Double, period: Double) {
        let dt = min(0.05, max(0, seconds))
        amount += (want - amount) * min(1, dt * 5)
        phase = (phase + dt * 2 * .pi / period).truncatingRemainder(dividingBy: 2 * .pi)
        beat = (beat + dt * (2.6 + 3.4 * min(1, 4.2 / period))).truncatingRemainder(dividingBy: 2 * .pi)
    }
}

struct Squid: View {
    enum Mood: Equatable {
        /// Something is on its way.
        case swimming
        /// The NAS is away and is being asked for.
        case drifting
        /// It failed and nothing is being tried.
        case still

        var amount: Double { self == .swimming ? 1 : self == .drifting ? 0.7 : 0 }
        var period: Double { self == .drifting ? 8.5 : 4.2 }
    }

    var size: CGFloat
    /// How far it swims to either side.
    var travel: CGFloat = 0
    var mood = Mood.swimming
    /// How long there and back takes, where that isn't the mood's.
    var period: Double?
    /// From 0 to 1 while a page is pulled down, and nil where nothing is.
    var pull: Double?
    var lift: Double = 0
    /// Over a film or a photo: a white body.
    var white = false
    /// The color of what it stands on, which its eyes show.
    var under = Theme.bg

    @State private var swimmer = Swimmer()
    @State private var isAtRest = false
    @State private var isDim = false
    @Environment(\.scenePhase) private var phase
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    /// Keeps the pose from one frame to the next.
    @MainActor private final class Swimmer {
        private var pose: SquidPose?
        private var last: Date?

        func pose(at date: Date, mood: Mood, period: Double) -> SquidPose {
            var now = pose ?? SquidPose(amount: mood.amount)
            if let last { now.step(date.timeIntervalSince(last), want: mood.amount, period: period) }
            (pose, last) = (now, date)
            return now
        }
    }

    var body: some View {
        // Room around it for what swims, stretches and darts past its own square
        let side = size * 0.4, above = side + (pull == nil ? 0 : 120)
        Color.clear
            .frame(width: size + 2 * travel, height: size)
            .overlay {
                TimelineView(.animation(paused: phase == .background || reduceMotion || (mood == .still && pull == nil && isAtRest))) { time in
                    drawing(pose(at: time.date), above: above)
                }
                .padding(.horizontal, -side)
                .padding(.top, -above)
                .padding(.bottom, -side)
                .allowsHitTesting(false)
            }
            // With Reduce Motion it stands, and its brightness goes slowly up and down
            .opacity(isDim ? 0.4 : 1)
            .onChange(of: reduceMotion && mood != .still, initial: true) { _, breathes in
                withAnimation(breathes ? .easeInOut(duration: 2.2).repeatForever(autoreverses: true) : .default) { isDim = breathes }
            }
            // It draws on for a moment after it's told to be still, to ease into the logo
            .task(id: mood) {
                isAtRest = false
                guard mood == .still else { return }
                try? await Task.sleep(for: .seconds(1.5))
                if !Task.isCancelled { isAtRest = true }
            }
            .accessibilityElement()
            .accessibilityLabel("Loading")
            .accessibilityAddTraits(.updatesFrequently)
            .accessibilityIdentifier("squid")
    }

    private func pose(at date: Date) -> SquidPose {
        var pose = swimmer.pose(at: date, mood: mood, period: period ?? mood.period)
        if reduceMotion { pose.amount = 0 }
        (pose.pull, pose.lift) = (pull ?? 0, reduceMotion ? 0 : lift)
        return pose
    }

    private func drawing(_ pose: SquidPose, above: CGFloat) -> some View {
        let theme = Theme.shared
        let body = white ? Color.white : theme.fill
        let arms = white ? Theme.arms(loose: theme.paints.dark.fill, dark: true).map { Color(hex: $0) } : theme.looseArms
        let eyes = white ? Color.black : under
        return Canvas { context, room in
            context.translateBy(x: (room.width - size) / 2, y: above)
            context.scaleBy(x: size / 512, y: size / 512)
            context.concatenate(pose.body(size: size, travel: travel))
            let square = CGRect(x: 0, y: 0, width: 512, height: 512)
            for (arm, points) in pose.arms.enumerated() {
                context.stroke(SquidPose.line(through: points),
                               with: .linearGradient(Gradient(colors: [body, arms[arm]]), startPoint: CGPoint(x: 0, y: 296),
                                                     endPoint: CGPoint(x: 0, y: MarkArm.full[arm])),
                               style: StrokeStyle(lineWidth: 26, lineCap: .round, lineJoin: .round))
                if let tip = points.last {
                    context.fill(Path(ellipseIn: CGRect(x: tip.x - 25, y: tip.y - 25, width: 50, height: 50)), with: .color(arms[arm]))
                }
            }
            context.fill(MarkBody().path(in: square), with: .color(body))
            context.fill(MarkEyes().path(in: square), with: .color(eyes))
        }
        .accessibilityHidden(true)
    }
}

/// The squid in the middle of a page or a panel that's waiting. Nothing for the first moment, so that a quick
/// page doesn't flicker, and after a while it says that this is taking long.
struct PageSquid: View {
    static let late = "Still loading. This is taking longer than usual."

    var white = false
    var under = Theme.bg

    @State private var isShown = false
    @State private var isLate = false

    var body: some View {
        Squid(size: 72, travel: 46, white: white, under: under)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            // Under the squid and outside the layout: nothing moves when it comes
            .overlay {
                Text(Self.late)
                    .font(.footnote)
                    .foregroundStyle(white ? Color.white.opacity(0.75) : Theme.muted)
                    .multilineTextAlignment(.center)
                    .padding(.horizontal, 24)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(height: 0, alignment: .top)
                    .offset(y: 72 / 2 + 16)
                    .opacity(isLate ? 1 : 0)
                    .accessibilityHidden(!isLate)
            }
            .opacity(isShown ? 1 : 0)
            .allowsHitTesting(false)
            .task {
                try? await Task.sleep(for: .milliseconds(300))
                if Task.isCancelled { return }
                withAnimation(.easeIn(duration: 0.2)) { isShown = true }
                try? await Task.sleep(for: .milliseconds(4700))
                if Task.isCancelled { return }
                withAnimation(.easeIn(duration: 0.3)) { isLate = true }
            }
    }
}
