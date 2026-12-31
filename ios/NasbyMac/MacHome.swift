import SwiftUI

// Home's own on a Mac, laid out as the web app's Home is (home.ts and app.css).

/// The greeting and the day at the left of the bar (.hello), or whose NAS this is for somebody who'd rather not be greeted.
struct MacGreeting: View {
    var greets: Bool
    var name: String?
    var address: String
    var now: Date

    var body: some View {
        let hello = HomeView.greeting(at: now)
        VStack(alignment: .leading, spacing: 0) {
            Text(greets ? name.map { "\(hello), \($0)" } ?? hello : "Nasby").font(.system(size: 18, weight: .bold)).foregroundStyle(Theme.ink)
            Text(greets ? now.formatted(.dateTime.weekday(.wide).month(.wide).day()) : address).font(.system(size: 12.5)).foregroundStyle(Theme.muted)
        }
        .lineLimit(1)
        // Level with what's on the page under it
        .padding(.leading, MacWeb.edge - 20)
        .frame(maxWidth: 330, alignment: .leading)
        .fixedSize()
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
    }
}

/// Everything that waits for the person, as one card in their color (.hneed): a hold first, then what's waiting for a
/// yes and the PDFs that want a password, a row each with its button at the far end.
struct MacNeedsYou: View {
    var rows: [NeedsYou.Row]
    var hold: Changes.Hold?
    var review: SuggestionGroups
    var locked: [LockedPdf]
    var carryingOn: Bool
    var skipping: Bool
    var me: Me?
    var carryOn: () -> Void
    var skip: () -> Void

    /// Closed at first, every time.
    @State private var open: [NeedsYou.Row] = []

    var body: some View {
        let theme = Theme.shared
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 8) {
                Text("Needs you").font(.system(size: 14, weight: .semibold))
                Text(rows.count.formatted()).font(.system(size: 12.5, weight: .semibold)).monospacedDigit()
                    .foregroundStyle(theme.fill).padding(.horizontal, 8).background(theme.accentInk, in: Capsule())
            }
            .padding(.bottom, 8)
            .accessibilityElement(children: .combine)
            .accessibilityAddTraits(.isHeader)
            ForEach(rows, id: \.self) { row in
                if row != rows.first, rows[rows.firstIndex(of: row)! - 1] != .hold { theme.accentInk.opacity(0.22).frame(height: 1) }
                switch row {
                case .hold: if let hold { holdRow(hold) }
                case .review: reviewRow
                case .locked: lockedRow
                }
            }
        }
        .foregroundStyle(theme.accentInk)
        .padding(.horizontal, 22).padding(.top, 16).padding(.bottom, rows.last == .hold ? 16 : 6)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(theme.fill, in: RoundedRectangle(cornerRadius: Theme.corner, style: .continuous))
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("needsYou")
    }

    /// The one row where waiting can cost files: never folded away, in the warning's color on a card of its own.
    private func holdRow(_ hold: Changes.Hold) -> some View {
        let text = hold.text ?? "", why = String(hold.words.dropFirst(text.count)).trimmingCharacters(in: .whitespaces)
        return ViewThatFits(in: .horizontal) {
            HStack(spacing: 14) {
                holdWords(hold, why).frame(minWidth: 380, maxWidth: .infinity, alignment: .leading)
                holdButtons(hold).fixedSize()
            }
            VStack(alignment: .leading, spacing: 10) {
                holdWords(hold, why)
                holdButtons(hold).padding(.leading, 30)
            }
        }
        .foregroundStyle(Theme.ink)
        .padding(.horizontal, 16).padding(.vertical, 12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Theme.card, in: RoundedRectangle(cornerRadius: Theme.corner, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: Theme.corner, style: .continuous).strokeBorder(Theme.warn.opacity(0.6)))
        .padding(.bottom, 8)
    }

    private func holdWords(_ hold: Changes.Hold, _ why: String) -> some View {
        HStack(alignment: .top, spacing: 12) {
            WebIcon(name: "shield", otherwise: "exclamationmark.shield").foregroundStyle(Theme.warn).padding(.top, 2)
            VStack(alignment: .leading, spacing: 3) {
                (Text("Off-site copies and clean-ups are on hold.").fontWeight(.semibold).foregroundStyle(Theme.warn) + Text(" \(hold.text ?? "")"))
                    .font(.system(size: 14))
                if !why.isEmpty { Text(why).font(.system(size: 12.5)).foregroundStyle(Theme.muted) }
            }
            .fixedSize(horizontal: false, vertical: true)
        }
    }

    /// One under the other where the window is too narrow for both: a row that can't shrink pushed the whole window aside.
    @ViewBuilder private func holdButtons(_ hold: Changes.Hold) -> some View {
        Flow {
            switch HoldNotice<EmptyView>.way(on: hold, for: me) {
            case .move:
                NavigationLink(value: Route.web(route: "settings/move", title: "Move to a new NAS")) { bordered("Finish the move") }
                    .buttonStyle(.plain).accessibilityIdentifier("homeFinishMove")
            case .ownersMove:
                Text("Only the owner can finish the move.").font(.system(size: 12.5)).foregroundStyle(Theme.muted)
            case .nothing:
                EmptyView()
            case .carryOn:
                AskingButton(question: "Let the off-site copy and clean-ups carry on? Files changed or deleted here will change there too.",
                             yes: "Carry on", action: carryOn) {
                    Text(hold.goingOn).font(.system(size: 14, weight: .medium)).foregroundStyle(Theme.shared.accentInk)
                        .padding(.horizontal, 16).frame(height: 32).background(Theme.shared.fill, in: Capsule()).contentShape(Capsule())
                }
                .buttonStyle(.plain)
                .disabled(carryingOn)
                .accessibilityIdentifier("homeCarryOn")
                NavigationLink(value: Page.activity.route) { bordered("See what changed") }.buttonStyle(.plain)
            }
        }
    }

    private func bordered(_ title: String) -> some View {
        Text(title).font(.system(size: 14, weight: .medium)).foregroundStyle(Theme.ink)
            .padding(.horizontal, 16).frame(height: 32).overlay(Capsule().strokeBorder(Theme.line)).contentShape(Capsule())
    }

    /// The words, which open what's behind them, the row's button, and the arrow that says it opens.
    private func line(_ row: NeedsYou.Row, icon: String, words: String, @ViewBuilder button: () -> some View) -> some View {
        let isOpen = open.contains(row)
        let flip = { withAnimation(.snappy(duration: 0.2)) { if isOpen { open.removeAll { $0 == row } } else { open.append(row) } } }
        return HStack(spacing: 12) {
            Button(action: flip) {
                HStack(spacing: 12) {
                    WebIcon(name: icon, otherwise: "circle")
                    Text(words).font(.system(size: 16, weight: .semibold)).multilineTextAlignment(.leading).fixedSize(horizontal: false, vertical: true)
                    Spacer(minLength: 0)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityValue(isOpen ? "Open" : "Closed")
            button()
            Button(action: flip) {
                Image(systemName: "chevron.down").font(.system(size: 11, weight: .bold)).rotationEffect(.degrees(isOpen ? 180 : 0))
                    .opacity(0.7).frame(width: 18, height: 30).contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityHidden(true)
        }
        .frame(minHeight: 52)
    }

    private var reviewRow: some View {
        let isOne = review.total == 1
        return VStack(alignment: .leading, spacing: 0) {
            line(.review, icon: "review", words: NeedsYou.waiting(review.total)) {
                NavigationLink(value: Page.review.route) { NeedsButton.Face(title: isOne ? "Review it" : "Review them", filled: true) }
                    .buttonStyle(NeedsButton())
                    .accessibilityIdentifier("reviewCount")
            }
            if open.contains(.review) {
                VStack(alignment: .leading, spacing: 0) {
                    Text("Nasby worked out where \(isOne ? "it belongs" : "they belong"). Nothing moves until you approve it.")
                        .font(.system(size: 12.5)).opacity(0.85).padding(.bottom, 6)
                    ForEach(Array(review.groups.prefix(4)), id: \.self) { group in
                        Theme.shared.accentInk.opacity(0.14).frame(height: 1)
                        NavigationLink(value: Route.reviewGroup(group.key ?? "")) {
                            HStack(spacing: 12) {
                                Text(group.key?.isEmpty == false ? group.key! : "(top folder)").lineLimit(1).truncationMode(.middle)
                                Spacer(minLength: 0)
                                Text(group.n.formatted()).fontWeight(.semibold).monospacedDigit()
                            }
                            .font(.system(size: 14)).padding(.vertical, 8).contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                    }
                }
                .padding(.horizontal, 30).padding(.bottom, 10)
            }
        }
    }

    private var lockedRow: some View {
        VStack(alignment: .leading, spacing: 0) {
            line(.locked, icon: "lock", words: LockedPdfs.title(locked.count)) {
                LockedPdfs.SkipButton(files: locked, busy: skipping, skip: skip)
            }
            if open.contains(.locked) { LockedPdfs.HomeNames(files: locked).padding(.horizontal, 30).padding(.bottom, 10) }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("lockedPdfs")
    }
}

/// What takes the space, as the web app's card shows it: a thick bar in parts by kind of file, what each color is, and
/// under them how full the disk is.
struct MacSpace: View {
    var shares: [Insight.Analytics.Share]
    var disk: DiskSpace?

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            if case .kinds(let pieces) = SpaceBar.plan(shares, disk: nil) {
                VStack(alignment: .leading, spacing: 10) {
                    GeometryReader { room in
                        let widths = SpaceBar.widths(pieces.map(\.bytes), of: pieces.reduce(0) { $0 + $1.bytes }, in: room.size.width)
                        HStack(spacing: 2) {
                            ForEach(Array(zip(pieces, widths).enumerated()), id: \.offset) { _, one in
                                Self.color(one.0.label).frame(width: one.1)
                            }
                        }
                    }
                    .frame(height: 44)
                    .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                    Flow(spacing: 16, lineSpacing: 6) {
                        ForEach(pieces, id: \.label) { one in
                            HStack(spacing: 6) {
                                RoundedRectangle(cornerRadius: 4).fill(Self.color(one.label)).frame(width: 10, height: 10)
                                Text(one.label)
                                Text(Words.size(one.bytes) ?? "").foregroundStyle(Theme.muted).monospacedDigit()
                            }
                            .lineLimit(1)
                        }
                    }
                    .font(.system(size: 12.5))
                    .foregroundStyle(Theme.ink)
                }
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(SpaceBar.said(shares, pieces))
                .accessibilityIdentifier("spaceBars")
            }
            if let disk {
                VStack(spacing: 8) {
                    HStack {
                        Text("Storage").fontWeight(.medium).foregroundStyle(Theme.ink)
                        Spacer(minLength: 8)
                        Text("\(Words.size(disk.used) ?? "") of \(Words.size(disk.total) ?? "")").foregroundStyle(Theme.muted)
                    }
                    .font(.system(size: 12.5))
                    Meter(share: Double(disk.used) / Double(disk.total))
                }
                .accessibilityElement(children: .combine)
            }
        }
    }

    /// The web app's chart colors (--s1 to --s5).
    static let series: [Color] = [
        Color(light: 0x257de0, dark: 0x338ced), Color(light: 0xf47230, dark: 0xe76624), Color(light: 0x00b894, dark: 0x00a888),
        Color(light: 0xf2a600, dark: 0xd28e05), Color(light: 0xee7fac, dark: 0xe24d8b),
    ]

    static func color(_ label: String) -> Color {
        series[["Photos", "Videos", "Music", "Papers"].firstIndex(of: label) ?? 4]
    }
}

/// Which cards the Mac's Home has, by the account's own Home settings, as the web page goes (home.ts). The
/// iPhone's other cards, like "Carry on" and "Recent photos", aren't the web's.
enum MacHomeCards {
    static let all: [HomeCard] = [.review, .due, .storage, .addons, .recent]

    /// All of them in the account's order, those it didn't place after them.
    static func order(_ saved: [String]) -> [HomeCard] {
        let placed = saved.compactMap(HomeCard.init(rawValue:)).filter(all.contains).uniqued()
        return placed + all.filter { !placed.contains($0) }
    }

    static func shown(order saved: [String], hidden: [String]) -> [HomeCard] {
        order(saved).filter { !hidden.contains($0.rawValue) }
    }
}
