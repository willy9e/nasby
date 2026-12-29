import SwiftUI

// What the Updates page has besides its settings, as the web app's has it (updates.ts): which version
// is on the NAS, the new one and how installing it goes, the programs Nasby works with, and its restart.

/// What's known about Nasby's version, and what's being done about it. The page keeps one, and has it
/// ask for news for as long as the page shows and there's something going on.
@MainActor @Observable
final class Updating {
    /// How a restart asked for here is going.
    enum Restart { case going, back, lost }

    /// Nil until the NAS has said.
    private(set) var now: Updates?
    private(set) var restart: Restart?
    /// GitHub is being asked for new versions.
    private(set) var checking = false
    /// The NAS doesn't answer in the middle of an update: that's Nasby restarting.
    private(set) var offline = false
    /// An update's bar never goes back, whatever the build prints.
    private(set) var furthest = 0
    /// When an update was started here. One that was going already began nobody here knows when.
    private(set) var began: Date?
    /// Goes up when something was started here: there's news to ask for again.
    private(set) var round = 0
    /// Nasby's folder got its new name while this page looked on.
    private(set) var renamed = false
    /// Since when Nasby has been away because of that.
    private(set) var away: Date?
    /// The version there was when the update began. Another one means it's done.
    @ObservationIgnored private var before: String?
    /// How long it waits between one look and the next, as a share of what's usual. The tests don't.
    @ObservationIgnored private let pace: Double

    init(pace: Double = 1) { self.pace = pace }

    /// An update is being installed, or the programs are being fetched: Nasby restarts at the end of
    /// either, and nothing else can be started meanwhile.
    var isBusy: Bool { isGoing || restart == .going }
    /// Something the NAS says how it's going with.
    private var isGoing: Bool { now?.isBusy == true || now?.system?.isBusy == true || now?.rename?.isBusy == true }
    /// There is a new version, or word of how installing one went.
    var hasNews: Bool { now.map { $0.available || $0.status?.state != nil } ?? false }

    func wake() { round += 1 }

    /// Asks how things are, and goes on asking until nothing is going on any more.
    func follow(_ session: Session) async {
        guard let client = session.client else { return }
        await ask(client, session)
        while !Task.isCancelled, session.client === client, let now, isGoing {
            // A few minutes for an update, up to twenty for the programs
            try? await Task.sleep(for: .seconds((now.system?.isBusy == true && !now.isBusy ? 5 : 2) * pace))
            guard !Task.isCancelled else { return }
            await ask(client, session)
        }
    }

    private func ask(_ client: NasbyClient, _ session: Session) async {
        do {
            let got = try await Session.within(8) { try await client.updates() }
            guard !Task.isCancelled else { return }
            take(got, session)
        } catch APIError.notSignedIn {
            session.ended(for: client)
        } catch {
            guard !Task.isCancelled, let now, isGoing else { return }
            offline = true
            if now.rename?.isBusy == true, away == nil { away = .now }
            if now.isBusy { furthest = max(furthest, now.progress(offline: true).percent) }
        }
    }

    private func take(_ got: Updates, _ session: Session) {
        offline = false
        away = nil
        if now?.rename?.isBusy == true, got.rename == nil {
            renamed = true
            Task { await session.refreshConfig() }
        }
        if let before, got.current != before {
            self.before = nil
            var done = got
            done.status = .init(state: "done", message: "Updated to v\(got.current)")
            now = done
            furthest = 100
            // What this version has and can do, for every page
            Task { await session.refreshConfig() }
            return
        }
        now = got
        before = got.isBusy ? got.current : nil
        guard got.status?.state != nil else { return }
        let percent = got.progress().percent
        // Failed, it stays where it got to
        if got.status?.state != "failed" { furthest = max(furthest, percent) } else if furthest == 0 { furthest = percent }
    }

    // ---------------------------------------------------------------- what can be asked for. Each gives back what went wrong

    func check(_ session: Session) async -> String? {
        checking = true
        defer { checking = false }
        var got: Updates?
        let problem = await session.attempt { got = try await $0.checkForUpdates() }
        if let got {
            take(got, session)
            Task { await session.refreshConfig() }          // whether there's one to tell of elsewhere
        }
        return problem
    }

    func install(_ session: Session) async -> String? {
        if let problem = await session.attempt({ try await $0.installUpdate() }) { return problem }
        restart = nil
        furthest = 0
        began = .now
        if var going = now {
            before = going.current
            going.status = .init(state: "queued", tag: going.latest)
            going.log = nil
            now = going
        }
        wake()
        return nil
    }

    /// Has Nasby's folder on the NAS renamed. Nasby is away for a while, and `follow` waits for it.
    func rename(_ session: Session) async -> String? {
        if let problem = await session.attempt({ try await $0.renameFolder() }) { return problem }
        restart = nil
        now?.rename?.state = "queued"
        now?.rename?.message = "Waiting for the updater"
        wake()
        return nil
    }

    func refreshTools(_ session: Session) async -> String? {
        var got: Updates.Tools?
        let problem = await session.attempt { got = try await $0.refreshTools() }
        if let got {
            now?.system = got
            wake()
        }
        return problem
    }

    func refreshTools(monthly: Bool, _ session: Session) async -> String? {
        let was = now?.system
        now?.system?.auto = monthly         // at once, under the finger
        var got: Updates.Tools?
        let problem = await session.attempt { got = try await $0.refreshTools(monthly: monthly) }
        now?.system = got ?? was
        return problem
    }

    /// Asks Nasby to restart and waits for it: it has to go away first, and then come back.
    func restart(_ session: Session) async -> String? {
        guard let client = session.client else { return nil }
        restart = .going
        if let problem = await session.attempt({ try await $0.restartNasby() }) {
            restart = nil
            return problem
        }
        let asked = Date.now
        var went = false
        while -asked.timeIntervalSinceNow < 180 {
            try? await Task.sleep(for: .seconds(2 * pace))
            guard session.client === client else { return nil }
            let there = (try? await Session.within(4) { try await client.health() }) != nil
            if !there { went = true }
            // One that was never seen to go was quick about it: half a minute is enough
            else if went || -asked.timeIntervalSinceNow > 30 * pace {
                restart = .back
                await session.refreshConfig()
                wake()
                return nil
            }
        }
        restart = .lost
        return nil
    }
}

enum UpdatePieces {
    /// Which version is on the NAS, and a way to look for a newer one.
    struct Version: View {
        var updating: Updating
        @Binding var problem: String?
        @Environment(Session.self) private var session

        var body: some View {
            HStack(spacing: 14) {
                Mark(size: 44)
                VStack(alignment: .leading, spacing: 2) {
                    Text("Nasby v\(updating.now?.current ?? session.config?.version ?? "")").font(.headline).foregroundStyle(Theme.ink)
                    Text(standing).font(.subheadline).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
                }
            }
            .padding(.vertical, 6)
            .accessibilityElement(children: .combine)

            Button { Task { problem = await updating.check(session) } } label: {
                HStack(spacing: 8) {
                    SettingsLabel(title: "Check now", icon: "arrow.clockwise", detail: checked)
                    Spacer(minLength: 8)
                    if updating.checking { ProgressView() }
                }
            }
            .disabled(updating.checking || updating.isBusy)
            .opacity(updating.isBusy ? 0.55 : 1)
            // What GitHub said just now, or why the last look came to nothing
            if let check = updating.now?.check, let words = check.message, !words.isEmpty {
                if check.ok { small(words) } else { SettingsWarning(text: words) }
            } else if let error = updating.now?.error, !error.isEmpty {
                SettingsWarning(text: error)
            }
        }

        private var standing: String {
            guard let now = updating.now else { return " " }
            if now.isBusy { return now.latest.isEmpty ? "Being updated" : "Being updated to \(now.latest)" }
            if now.available { return "\(now.latest) is out" }
            return now.latest.isEmpty ? "What's the latest isn't known yet" : "You're on the latest version"
        }

        private var checked: String {
            Upkeep.dayTime(Upkeep.moment(updating.now?.checked), inLine: true).map { "Last checked \($0)" } ?? "Not checked yet"
        }
    }

    /// The new version: what's in it and the button that installs it, or how installing it goes.
    struct New: View {
        var updating: Updating
        @Binding var problem: String?
        @Environment(Session.self) private var session
        /// All of what's new, and not only the start of it.
        @State private var whole = false
        @State private var asked = false

        var body: some View {
            if let now = updating.now {
                if now.status?.state != nil { Going(updating: updating, now: now) }
                if now.available, !now.isBusy { offer(now) }
            }
        }

        @ViewBuilder private func offer(_ now: Updates) -> some View {
            Group {
                VStack(alignment: .leading, spacing: 12) {
                    Label {
                        Text("\(now.latest) is available").font(.headline).foregroundStyle(Theme.ink)
                    } icon: {
                        Image(systemName: "arrow.down.circle.fill").foregroundStyle(Theme.shared.accent)
                    }
                    AskingButton(question: "Install \(now.latest)?",
                                 detail: "Nasby will be unavailable for a few minutes while it rebuilds. Your settings and index are kept.",
                                 yes: "Install \(now.latest)") {
                        asked = true
                        Task {
                            problem = await updating.install(session)
                            asked = false
                        }
                    } label: {
                        Text(asked ? "Starting…" : "Update now").frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.primary)
                    .disabled(!now.updaterOnline || updating.isBusy || asked)
                }
                .padding(.vertical, 6)
                if !now.updaterOnline {
                    SettingsWarning(text: "The updater isn't running on the NAS yet. Run install.sh on the NAS once (see the README); after that, updates install from here.")
                }
                let news = now.news
                if !news.isEmpty {
                    let some = 7
                    VStack(alignment: .leading, spacing: 9) {
                        ForEach(whole ? news : Array(news.prefix(some))) { News(note: $0) }
                    }
                    .padding(.vertical, 4)
                    if news.count > some {
                        Button(whole ? "Show fewer" : "Show everything that's new") { withAnimation(.snappy) { whole.toggle() } }
                            .font(.subheadline.weight(.medium))
                    }
                }
            }
            .listRowBackground(Theme.card.overlay(Theme.shared.soft))
        }
    }

    /// One line of what's new.
    struct News: View {
        var note: Updates.Note

        var body: some View {
            switch note.kind {
            case .version:
                let (version, day) = Self.version(note.text)
                Upkeep.SideBySide {
                    Text(version).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                    if let day { Text(day).font(.footnote).foregroundStyle(Theme.muted) }
                }
                .accessibilityElement(children: .combine)
                .accessibilityAddTraits(.isHeader)
            case .heading:
                Text(note.text).font(.footnote.weight(.semibold)).foregroundStyle(Theme.muted)
            case .bullet:
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text("•").foregroundStyle(Theme.muted).accessibilityHidden(true)
                    Text(Self.marked(note.text)).foregroundStyle(Theme.ink).fixedSize(horizontal: false, vertical: true)
                }
                .font(.subheadline)
            case .text:
                Text(Self.marked(note.text)).font(.subheadline).foregroundStyle(Theme.ink).fixedSize(horizontal: false, vertical: true)
            }
        }

        /// The bold and the code of a line, as the change log marks them.
        nonisolated static func marked(_ text: String) -> AttributedString {
            (try? AttributedString(markdown: text, options: .init(interpretedSyntax: .inlineOnlyPreservingWhitespace))) ?? AttributedString(text)
        }

        /// "0.24.0 - 2026-12-30" as a name and a day.
        nonisolated static func version(_ text: String) -> (String, String?) {
            let parts = text.components(separatedBy: " - ")
            guard parts.count == 2, let day = Words.day(Dates.parse(parts[1])) else { return (text, nil) }
            return ("v\(parts[0])", day)
        }
    }

    /// How installing goes, from the first download to the restart, and how it ended.
    struct Going: View {
        var updating: Updating
        var now: Updates
        /// The build's own words. Open by itself when it failed.
        @State private var open: Bool?

        private var failed: Bool { now.status?.state == "failed" }
        private var done: Bool { now.status?.state == "done" }

        var body: some View {
            let progress = now.progress(offline: updating.offline)
            VStack(alignment: .leading, spacing: 12) {
                NameAndAmount(spacing: 28) {
                    Text(failed ? "Update failed" : done && progress.words.isEmpty ? "Updated" : progress.words)
                        .font(.headline).foregroundStyle(Theme.ink)
                } amount: {
                    if !failed, !done { HowFar(percent: percent(progress), began: updating.began) }
                }
                if !done {
                    ProgressView(value: Double(percent(progress)), total: 100)
                        .tint(failed ? Theme.critical : Theme.shared.fill)
                        .accessibilityHidden(true)
                }
                Flow(spacing: 14, lineSpacing: 6) {
                    ForEach(Updates.Progress.Stage.allCases, id: \.self) { step($0, at: progress.stage) }
                }
                if failed {
                    Text(now.status?.message ?? "").font(.footnote).foregroundStyle(Theme.warn).fixedSize(horizontal: false, vertical: true)
                } else if !done {
                    small("This takes a few minutes. You can leave this page: the update keeps going.")
                }
            }
            .padding(.vertical, 6)
            .animation(.snappy, value: progress)
            if let log = now.log, !log.isEmpty {
                // Not a DisclosureGroup: that sets what it unfolds in from the edge, and the log needs the width
                let shown = open ?? failed
                Button { withAnimation { open = !shown } } label: {
                    HStack {
                        Text("Details").foregroundStyle(Theme.ink)
                        Spacer()
                        Image(systemName: "chevron.right").font(.footnote.weight(.semibold)).foregroundStyle(Theme.muted)
                            .rotationEffect(.degrees(shown ? 90 : 0))
                            .accessibilityHidden(true)
                    }
                    .contentShape(Rectangle())
                }
                .accessibilityValue(shown ? "Open" : "Closed")
                .listRowSeparator(shown ? .hidden : .automatic, edges: .bottom)
                if shown {
                    ScrollView {
                        Text(log).font(.caption2.monospaced()).foregroundStyle(Theme.ink).textSelection(.enabled)
                            .frame(maxWidth: .infinity, alignment: .leading).padding(10)
                    }
                    .defaultScrollAnchor(.bottom)
                    .frame(height: 240)
                    .background(Theme.field, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                    .padding(.bottom, 6)
                }
            }
        }

        private func percent(_ progress: Updates.Progress) -> Int { failed ? updating.furthest : max(updating.furthest, progress.percent) }

        /// "Build", with a tick once it's behind, a cross where it stopped, and in the accent while it's at it.
        private func step(_ stage: Updates.Progress.Stage, at now: Updates.Progress.Stage) -> some View {
            let behind = stage.rawValue < now.rawValue || done
            let here = stage == now && !behind
            let name = switch stage { case .download: "Download"; case .build: "Build"; case .restart: "Restart"; case .done: "Done" }
            return HStack(spacing: 5) {
                Image(systemName: behind ? "checkmark.circle.fill" : here ? failed ? "xmark.circle.fill" : "circle.dotted" : "circle")
                    .foregroundStyle(behind ? Theme.good : here ? failed ? Theme.warn : Theme.shared.accent : Theme.muted)
                    .accessibilityHidden(true)
                Text(name).foregroundStyle(here ? Theme.ink : Theme.muted)
            }
            .font(.footnote.weight(here ? .semibold : .regular))
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(name + (behind ? ", done" : here ? failed ? ", failed" : ", going on" : ", still to come"))
        }
    }

    /// "42% · 3:05", counting by itself.
    private struct HowFar: View {
        var percent: Int
        var began: Date?

        var body: some View {
            TimelineView(.periodic(from: .now, by: 1)) { at in
                let seconds = began.map { max(0, Int(at.date.timeIntervalSince($0))) }
                Text("\(percent)%" + (seconds.map { " · \($0 / 60):" + String(format: "%02d", $0 % 60) } ?? ""))
                    .font(.footnote.monospacedDigit()).foregroundStyle(Theme.muted)
            }
        }
    }

    /// The programs Nasby works with: fetched afresh once a month, or now.
    struct Tools: View {
        var updating: Updating
        /// What a search in Settings brings up this card by.
        var anchor: String
        @Binding var problem: String?
        @Environment(Session.self) private var session

        var body: some View {
            let tools = updating.now?.system
            Toggle(isOn: Binding(get: { tools?.auto ?? true }, set: { on in
                Task { problem = await updating.refreshTools(monthly: on, session) }
            })) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Refresh once a month").foregroundStyle(Theme.ink)
                    Text("At 4 in the morning. Off, only when you ask.").font(.footnote).foregroundStyle(Theme.muted)
                }
            }
            .disabled(tools == nil)
            .id(anchor)
            Button { Task { problem = await updating.refreshTools(session) } } label: {
                HStack(spacing: 8) {
                    SettingsLabel(title: tools?.isBusy == true ? "Refreshing…" : "Refresh now", icon: "arrow.triangle.2.circlepath", detail: when(tools))
                    Spacer(minLength: 8)
                    if tools?.isBusy == true { ProgressView() }
                }
            }
            .disabled(tools == nil || updating.isBusy)
            .opacity(tools == nil || updating.isBusy ? 0.55 : 1)
            if let tools, tools.isBusy {
                small((updating.offline ? "Restarting Nasby" : tools.message?.isEmpty == false ? tools.message! : "Waiting for the updater")
                      + ". It takes 5 to 20 minutes; you can leave this page.")
            } else if tools?.state == "failed", let words = tools?.message, !words.isEmpty {
                SettingsWarning(text: words)
            }
        }

        private func when(_ tools: Updates.Tools?) -> String {
            Upkeep.dayTime(Upkeep.moment(tools?.done), inLine: true).map { "Last refreshed \($0)" } ?? "Not refreshed yet"
        }
    }

    /// Nasby's own restart.
    struct Restart: View {
        var updating: Updating
        var anchor: String
        @Binding var problem: String?
        @Environment(Session.self) private var session

        var body: some View {
            let offline = updating.now?.updaterOnline == false
            let still = offline || updating.isBusy || updating.now == nil
            AskingButton(question: "Restart Nasby now?", detail: "It's back in about half a minute.", yes: "Restart Nasby") {
                Task { problem = await updating.restart(session) }
            } label: {
                HStack(spacing: 8) {
                    SettingsLabel(title: updating.restart == .going ? "Restarting…" : "Restart Nasby", icon: "power",
                                  detail: offline ? "Needs the updater, which isn't running on the NAS." : nil)
                    Spacer(minLength: 8)
                    if updating.restart == .going { ProgressView() }
                }
            }
            .disabled(still)
            .opacity(still && updating.restart != .going ? 0.55 : 1)
            .id(anchor)
            switch updating.restart {
            case .back:
                Label {
                    Text("Nasby is back.").font(.footnote).foregroundStyle(Theme.ink)
                } icon: {
                    Image(systemName: "checkmark.circle.fill").foregroundStyle(Theme.good)
                }
            case .lost:
                SettingsWarning(text: "Nasby hasn't come back yet. If it stays away, look at the NAS itself.")
            default: EmptyView()
            }
        }
    }

    /// An install from before still has the old name on the NAS: its folder, its Docker project and its database get the new one.
    struct Rename: View {
        var updating: Updating
        @Binding var problem: String?
        @Environment(Session.self) private var session

        var body: some View {
            if let its = updating.now?.rename {
                VStack(alignment: .leading, spacing: 6) {
                    Text("Rename Nasby's folder").font(.headline).foregroundStyle(Theme.ink)
                    Text("Nasby's folder, containers and database on your NAS are still called \(its.folder). This gives them the name nasby.")
                        .font(.subheadline).foregroundStyle(Theme.ink).fixedSize(horizontal: false, vertical: true)
                    small(Self.after(its))
                }
                .padding(.vertical, 6)
                let offline = updating.now?.updaterOnline == false
                let still = offline || updating.isBusy
                AskingButton(question: "Rename Nasby's folder now?",
                             detail: "A backup is made first, then Nasby is away for about a minute. If anything goes wrong, it all goes back to how it was.",
                             yes: "Rename") {
                    Task { problem = await updating.rename(session) }
                } label: {
                    HStack(spacing: 8) {
                        SettingsLabel(title: its.isBusy ? "Renaming…" : its.state == "failed" ? "Try again" : "Rename", icon: "folder",
                                      detail: offline ? "Needs the updater, which isn't running on the NAS." : nil)
                        Spacer(minLength: 8)
                        if its.isBusy { ProgressView() }
                    }
                }
                .disabled(still)
                .opacity(still && !its.isBusy ? 0.55 : 1)
                if its.isBusy {
                    TimelineView(.periodic(from: .now, by: 5)) { at in small(Self.going(its.message, away: updating.away.map { at.date.timeIntervalSince($0) })) }
                } else if its.state == "failed", let words = its.message, !words.isEmpty {
                    SettingsWarning(text: words)
                }
            } else if updating.renamed {
                Label {
                    Text("Nasby's folder has its new name.").font(.footnote).foregroundStyle(Theme.ink)
                } icon: {
                    Image(systemName: "checkmark.circle.fill").foregroundStyle(Theme.good)
                }
            }
        }

        /// What's left for the person to do, in one piece.
        nonisolated static func after(_ its: Updates.Rename) -> String {
            var says: [String] = []
            if its.override == true { says.append("Your docker-compose.override.yml is changed for you.") }
            if let apps = its.apps, !apps.isEmpty { says.append("Once it's done, change the old name yourself in \(apps.joined(separator: ", ")).") }
            says.append("If your NAS's own Docker app lists Nasby as a project, delete that project there afterwards: it keeps the old folder.")
            return says.joined(separator: " ")
        }

        /// What it's at, or that Nasby is away because of it, and after ten minutes what to do.
        nonisolated static func going(_ message: String?, away: TimeInterval?) -> String {
            guard let away else { return (message?.isEmpty == false ? message! : "Waiting for the updater") + "…" }
            return away < 600 ? "Nasby is away. This page goes on by itself when it's back."
                : "Nasby isn't back yet. Restart your NAS: the renaming is finished then, or undone. If Nasby still doesn't come back, run install.sh on the NAS."
        }
    }

    /// Where new versions come from, which is only changed on the NAS.
    struct Source: View {
        var updating: Updating

        var body: some View {
            if let repo = updating.now?.repo, !repo.isEmpty {
                small("Updates come from \(repo), branch \(updating.now?.branch ?? "main"). For safety this can only be changed in .env on the NAS (UPDATE_REPO, UPDATE_BRANCH), not here.")
            }
        }
    }

    /// On the front page, to whoever runs Nasby: a new version is out. The web app's "Update" in its top bar.
    struct Out: View {
        @Environment(Session.self) private var session

        var body: some View {
            if let config = session.config, config.me.runsIt, config.updateAvailable == true {
                Upkeep.NoticeLink(icon: "arrow.down.circle.fill", text: "Nasby \(config.updateLatest ?? "") is available", to: .setting("updates"))
                    .accessibilityIdentifier("updateOut")
            }
        }
    }
}

/// A line of small print, for the pieces above.
@MainActor private func small(_ text: String) -> some View {
    Text(text).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
}
