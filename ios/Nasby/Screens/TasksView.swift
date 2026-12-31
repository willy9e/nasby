import SwiftUI

/// What the NAS is doing in the background, as the web app's Tasks: what Nasby is using, what
/// it's working on now, what's waiting and why, and the ways to make it wait. The page keeps
/// itself current while it's on screen.
struct TasksView: View {
    @Environment(Session.self) private var session
    @Environment(\.dynamicTypeSize) private var typeSize
    @State private var tasks: Loaded<Tasks> = .waiting
    @State private var round = Round()
    /// Changes on their way to the NAS.
    @State private var changing = 0
    @State private var problem: String?
    /// The jobs asked for by hand a moment ago ("scan", "backup") and when: their rows say so
    /// until the NAS has had time to start them.
    @State private var asked: [String: Date] = [:]
    /// The memory bar's width, and the columns the figures under it line up in.
    @State private var barWidth: CGFloat = 0
    @ScaledMetric(relativeTo: .footnote) private var memoryColumn: CGFloat = 64
    @ScaledMetric(relativeTo: .footnote) private var cpuColumn: CGFloat = 62

    var body: some View {
        LoadedView(state: tasks, retry: load) { t in
            let running = t.tasks.filter { $0.state == "running" }
            let idle = t.tasks.filter { $0.state == "idle" && $0.key != "update" }
            let off = t.tasks.filter { $0.state == "off" }
            // Waiting, paused or failed; and any state a newer NAS adds, so no job goes unseen
            let waiting = t.tasks.filter { !["running", "idle", "off"].contains($0.state) }
            Upkeep.Scroll {
                notices(t)
                figures(t, running: running.count, waiting: waiting.count)
                // Side by side on a wide screen, as Home's cards are
                FoldedCards {
                    controlCard(t)
                    TitledCard(title: "Working on now") {
                        if running.isEmpty {
                            CardEmpty(icon: "checkmark.circle", text: "Nothing right now. Nasby looks for new files on its own.")
                        } else {
                            lines(running)
                        }
                    }
                    if !waiting.isEmpty {
                        TitledCard(title: "Waiting") { lines(waiting) }
                    }
                    if !Space.shared.isTight { byPart(t) }
                    if !idle.isEmpty, !Space.shared.isTight {
                        TitledCard(title: "Done for now") { lines(idle) }
                    }
                }
                // Across the page on a wide screen, as on the web: its list stands in two columns there
                if Space.shared.isTight { byPart(t) }
                if !idle.isEmpty, Space.shared.isTight {
                    // Side by side as well: one long card among the others left half the page empty
                    SectionHeading("Done for now")
                    Upkeep.Rows(items: idle, inset: 50, least: 330) { line($0).cardRow() }
                }
                if !off.isEmpty {
                    Text("Turned off or not set up: \(off.map(\.name).joined(separator: ", ")).")
                        .font(.footnote).foregroundStyle(Theme.muted).padding(.horizontal, 4)
                }
            }
            .pulledDown { await load() }
        }
        .navigationTitle("Tasks")
        .problem($problem)
        .task { await load() }
        .keepsCurrent(every: 5, load)
    }

    // ---------------------------------------------------------------- what Nasby is using

    @ViewBuilder
    private func notices(_ t: Tasks) -> some View {
        if !t.workerOk {
            Upkeep.Notice(icon: "exclamationmark.circle", title: "Needs attention",
                          text: "The part that does the background work hasn't answered for a while.", warn: true) {
                Upkeep.HowToFix {
                    Text("It may just be restarting. If this stays, check the background worker on Apps.")
                    TextLink("Open Apps", to: Page.apps.route, small: true).accessibilityIdentifier("tasksApps")
                }
            }
        }
        if !t.aiOk {
            Upkeep.Notice(icon: "sparkles", title: "Needs attention",
                          text: "The AI isn't answering, so reading new files is waiting. Everything else carries on.", warn: true) {
                Upkeep.HowToFix {
                    Text("Nasby looks for it again by itself. If this stays, check it on the AI page.")
                    // Its page is the AI add-on's
                    if session.config?.has(addon: "ai") == true {
                        TextLink("Open AI", to: .web(route: "ai", title: "AI"), small: true).accessibilityIdentifier("tasksAI")
                    }
                }
            }
        }
    }

    private func figures(_ t: Tasks, running: Int, waiting: Int) -> some View {
        Upkeep.Figures {
            if Self.showsUse(isKnown: t.cpu != nil, workerOk: t.workerOk) {
                Upkeep.Figure(label: "CPU", value: t.cpu.map { Upkeep.percent($0) } ?? "–",
                              note: "of this NAS's \(Upkeep.count(t.cores, "core", "cores")), by Nasby")
            }
            if Self.showsUse(isKnown: t.mem != nil, workerOk: t.workerOk) {
                Upkeep.Figure(label: "Memory", value: t.mem.flatMap { Words.size($0) } ?? "–",
                              note: t.memTotal.flatMap { $0 > 0 ? Words.size($0) : nil }.map { "of \($0), by Nasby" } ?? "used by Nasby")
            }
            Upkeep.Figure(label: "Running", value: running.formatted(), note: "\(waiting.formatted()) waiting")
            if t.errors > 0 {
                NavigationLink(value: Route.page(.status)) {
                    Upkeep.Figure(label: "Couldn't be read", value: t.errors.formatted(), note: "See which files", leads: true)
                }
                .buttonStyle(.plain)
            }
        }
    }

    /// A tile for what's used has no place while the number isn't known and the notice above says why.
    nonisolated static func showsUse(isKnown: Bool, workerOk: Bool) -> Bool { isKnown || workerOk }

    /// All of the NAS's memory as one bar, and under it every one of Nasby's parts.
    struct Memory: Equatable {
        /// What Nasby uses.
        var used: Int64
        /// The NAS's memory; nil when it doesn't say, and then the bar is only what Nasby uses.
        var total: Int64?
        /// The five biggest parts, the others as one, and what's left of the NAS's memory.
        var bar: [Insight.Part]
        /// Each part's color, in the order of the list; nil for one that has no slice.
        var looks: [Insight.Part.Look?]
    }

    /// The NAS sends the parts with the biggest first.
    nonisolated static func memory(_ parts: [TaskPart], used: Int64?, total: Int64?) -> Memory {
        let looks: [Insight.Part.Look?] = parts.enumerated().map { at, part in
            (part.mem ?? 0) <= 0 ? nil : at < 5 ? .ranked(at) : .unmeasured
        }
        var bar: [Insight.Part] = []
        var others: Int64 = 0
        for (part, look) in zip(parts, looks) {
            guard let look, let bytes = part.mem else { continue }
            if look == .unmeasured { others += bytes } else { bar.append(Insight.Part(name: part.name, bytes: bytes, look: look)) }
        }
        if others > 0 { bar.append(Insight.Part(name: "Smaller parts", bytes: others, look: .unmeasured)) }
        let sum = parts.reduce(0) { $0 + ($1.mem ?? 0) }
        let total = total.flatMap { $0 > 0 ? $0 : nil }
        if let total, total > sum { bar.append(Insight.Part(name: "Free", bytes: total - sum, look: .free)) }
        return Memory(used: used ?? sum, total: total, bar: bar, looks: looks)
    }

    /// The memory bar at one width: what's drawn, how wide each piece is, and whether Nasby is one plain piece.
    struct Fitted: Equatable {
        var parts: [Insight.Part]
        var widths: [CGFloat]
        var isPlain: Bool
    }

    /// Nasby's share is its true width, at least 3 points and never more than the bar. Its parts are drawn inside that,
    /// gaps and all, or where they'd be under 3 points it's one plain piece. What's left of the bar is free.
    nonisolated static func fit(_ memory: Memory, in width: CGFloat) -> Fitted {
        let mine = memory.bar.filter { $0.look != .free }
        guard width > 0, !mine.isEmpty else { return Fitted(parts: [], widths: [], isPlain: false) }
        let least: CGFloat = 3, gap: CGFloat = 2
        let own = memory.total.map { min(width, max(least, width * CGFloat(Double(memory.used) / Double($0)))) } ?? width
        let isPlain = CGFloat(mine.count) * least + CGFloat(mine.count - 1) * gap > own
        var parts = isPlain ? [Insight.Part(name: "Nasby", bytes: memory.used, look: .own)] : mine
        var widths = isPlain ? [own] : SpaceBar.widths(mine.map(\.bytes), of: mine.reduce(0) { $0 + $1.bytes }, in: own, least: least, gap: gap)
        if width - own > gap {
            parts.append(Insight.Part(name: "Free", bytes: max(0, (memory.total ?? 0) - memory.used), look: .free))
            widths.append(width - own - gap)
        }
        return Fitted(parts: parts, widths: widths, isPlain: isPlain)
    }

    @ViewBuilder private func byPart(_ t: Tasks) -> some View {
        if let parts = t.containers, !parts.isEmpty { partsCard(Self.memory(parts, used: t.mem, total: t.memTotal), parts) }
    }

    private func partsCard(_ memory: Memory, _ parts: [TaskPart]) -> some View {
        let used = Words.size(memory.used) ?? "–"
        let of = memory.total.flatMap { Words.size($0) }.map { "of \($0), by Nasby" } ?? "used by Nasby"
        let said = "Memory by part: " + memory.bar.filter { $0.look != .free }.map { "\($0.name) \(Words.size($0.bytes) ?? "")" }.joined(separator: ", ")
        let fitted = Self.fit(memory, in: barWidth)
        // Two columns where there's room for two names and their figures
        let columns = Array(repeating: GridItem(.flexible(), spacing: 32, alignment: .top), count: barWidth >= 600 && !typeSize.isAccessibilitySize ? 2 : 1)
        return TitledCard(title: "CPU and memory by part") {
            NameAndAmount {
                Text("\(Text(used).bold().foregroundStyle(Theme.ink)) \(of)").font(.subheadline).foregroundStyle(Theme.muted)
            } amount: {
                if let total = memory.total {
                    Text(Upkeep.percent(Double(memory.used) / Double(total) * 100)).font(.subheadline).monospacedDigit().foregroundStyle(Theme.muted)
                }
            }
            .accessibilityElement(children: .combine)
            Insight.SpaceBar(parts: fitted.parts, spoken: said, widths: fitted.widths, height: 14)
                .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { barWidth = $0 }
                .accessibilityIdentifier("memoryBar")
            LazyVGrid(columns: columns, spacing: 9) {
                ForEach(Array(zip(parts, memory.looks)), id: \.0.id) { part, look in
                    partLine(part, look, marked: !fitted.isPlain)
                }
            }
            Text("\(memory.total == nil ? "The whole bar is the memory Nasby uses." : "The whole bar is this NAS's memory. The gray end is free or used by other things.") CPU is per core: 100% is one core fully busy. Parts that don't report themselves are up to a minute old.")
                .font(.footnote).foregroundStyle(Theme.muted)
        }
    }

    /// One part: its color on the bar where the bar shows it, its name, its memory and its CPU.
    private func partLine(_ part: TaskPart, _ look: Insight.Part.Look?, marked: Bool) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            if marked {
                RoundedRectangle(cornerRadius: 3, style: .continuous)
                    .fill(look.map { Insight.color(Insight.Part(name: part.name, bytes: 0, look: $0)) } ?? .clear)
                    .frame(width: 10, height: 10)
                    .accessibilityHidden(true)
            }
            NameAndAmount(spacing: 12) {
                Text(part.name).font(.subheadline).foregroundStyle(Theme.ink)
            } amount: {
                HStack(spacing: 8) {
                    Text(part.mem.flatMap { Words.size($0) } ?? "–").foregroundStyle(Theme.ink)
                        .frame(minWidth: memoryColumn, alignment: .trailing)
                    Text(part.cpu.map { Upkeep.percent($0) + " CPU" } ?? "–").foregroundStyle(Theme.muted)
                        .frame(minWidth: cpuColumn, alignment: .trailing)
                }
                .font(.footnote).monospacedDigit().lineLimit(1)
            }
        }
        .accessibilityElement(children: .combine)
    }

    // ---------------------------------------------------------------- making it wait

    /// Pause and carry on, and the three rules the web app has under them: at what hours, which
    /// hours are the night, and how much of the processor.
    private func controlCard(_ t: Tasks) -> some View {
        let c = t.control
        return TitledCard(title: "Background work") {
            if c.paused {
                VStack(alignment: .leading, spacing: 10) {
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Image(systemName: "pause.circle.fill").foregroundStyle(Theme.muted).accessibilityHidden(true)
                        Text("Background work is paused\(Self.until(c.pausedUntil))")
                            .font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                    }
                    Text("New files are still found, and backups and email still run.").font(.footnote).foregroundStyle(Theme.muted)
                    Button("Carry on now") {
                        control(["pause": 0]) { $0.paused = false; $0.pausedUntil = nil }
                    }
                    .buttonStyle(.primary)
                    .accessibilityIdentifier("carryOn")
                }
            } else {
                Flow {
                    Button("Pause for an hour") {
                        control(["pause": 60]) { $0.paused = true; $0.pausedUntil = Date.now.timeIntervalSince1970 + 3600 }
                    }
                    Button("Until morning") { control(["pause": "morning"]) { $0.paused = true; $0.pausedUntil = nil } }
                    Button("Until I say") { control(["pause": "on"]) { $0.paused = true; $0.pausedUntil = nil } }
                }
                .buttonStyle(.quiet)
            }
            Upkeep.Lines(leading: true) {
                rule("Runs") {
                    Upkeep.Choice(name: "Runs", value: Binding(get: { c.nightAll }, set: { on in control(["night_all": .b(on)]) { $0.nightAll = on } }),
                                  options: [(false, "at any hour"), (true, "only at night")], bare: true)
                }
                if c.night.count == 2 {
                    rule("Night is") {
                        Upkeep.Choice(name: "Night starts at", value: Binding(get: { c.night[0] }, set: { night($0, c.night[1]) }), options: Self.hours, bare: true)
                        Text("to").font(.subheadline).foregroundStyle(Theme.muted)
                        Upkeep.Choice(name: "Night ends at", value: Binding(get: { c.night[1] }, set: { night(c.night[0], $0) }), options: Self.hours, bare: true)
                    }
                }
                rule("May use") {
                    Upkeep.Choice(name: "May use", value: Binding(get: { Self.chosen(c) }, set: { mayUse($0) }), options: Self.shares(c), bare: true)
                }
                if let line = Self.automaticLine(c, cores: t.cores, memTotal: t.memTotal) {
                    VStack(alignment: .leading, spacing: 6) {
                        Text(line).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
                        if c.cpuAuto == false {
                            TextButton("Use Automatic", small: true) { mayUse(Self.automatic) }.accessibilityIdentifier("useAutomatic")
                        }
                    }
                }
                // The scan has a row of its own with this on it; without that row, it's here
                if !t.tasks.contains(where: { $0.key == "scan" && $0.state != "off" }) {
                    if let words = note("scan") {
                        Text(words).font(.subheadline).foregroundStyle(Theme.muted)
                    } else {
                        TextButton("Look for new files now") { start("scan") { try await $0.scanNow() } }
                    }
                }
            }
        }
    }

    /// A rule on the control card: its name, and the choice at the end of the row.
    private func rule(_ name: String, @ViewBuilder _ choice: () -> some View) -> some View {
        NameAndAmount(spacing: 24) {
            Text(name).font(.subheadline).foregroundStyle(Theme.ink)
        } amount: {
            Flow { choice() }
        }
    }

    private func mayUse(_ share: Int) {
        control(Self.sent(share)) { Self.take(share, &$0) }
    }

    /// Automatic among the shares in the menu, which are in percent.
    nonisolated static let automatic = 0

    /// What "May use" offers. A NAS from before Automatic doesn't say whether it's on, and has no such choice.
    nonisolated static func shares(_ c: TaskControl) -> [(value: Int, label: String)] {
        (c.cpuAuto == nil ? [] : [(automatic, "Automatic")]) + [25, 50, 75, 100].map { ($0, share($0)) }
    }

    nonisolated static func share(_ percent: Int) -> String { percent == 100 ? "the whole processor" : "\(percent)% of the processor" }

    nonisolated static func chosen(_ c: TaskControl) -> Int { c.cpuAuto == true ? automatic : c.cpu }

    nonisolated static func sent(_ share: Int) -> J { ["cpu": share == automatic ? "auto" : .i(share)] }

    /// The choice as the page shows it before the NAS has answered.
    nonisolated static func take(_ share: Int, _ c: inout TaskControl) {
        c.cpu = share == automatic ? c.cpuFit ?? c.cpu : share
        if c.cpuAuto != nil { c.cpuAuto = share == automatic }
    }

    /// The memory in the size people know: the system's own figure is a little under it.
    nonisolated static func usualGB(_ bytes: Int64) -> Int {
        let gb = Double(bytes) / 1_073_741_824
        return [1, 2, 3, 4, 6, 8, 10, 12, 16, 18, 20, 24, 32, 40, 48, 64, 96, 128, 192, 256, 512].first { Double($0) >= gb } ?? Int(gb.rounded(.up))
    }

    /// The line under "May use": what Automatic made of this NAS, or what it would. Nil from a NAS before Automatic.
    nonisolated static func automaticLine(_ c: TaskControl, cores: Int, memTotal: Int64?) -> String? {
        guard let isAuto = c.cpuAuto, let fit = c.cpuFit, let files = c.files else { return nil }
        let memory = memTotal.flatMap { $0 > 0 ? " and \(usualGB($0)) GB" : nil } ?? ""
        let nas = "this NAS, \(Upkeep.count(cores, "core", "cores"))\(memory)"
        if !isAuto { return "You chose \(share(c.cpu)). For \(nas), Nasby would take \(share(fit))." }
        return "Set for \(nas): reads \(files == 1 ? "one file at a time" : "\(files) files at once"), and uses \(share(fit))."
    }

    private func night(_ from: Int, _ to: Int) {
        control(["night": [.i(from), .i(to)]]) { $0.night = [from, to] }
    }

    /// " until today 7:00 AM"; nothing for "until I say", which the NAS keeps as a time far off.
    nonisolated static func until(_ seconds: Double?, now: Date = .now) -> String {
        guard let seconds, seconds > 0 else { return "" }
        let date = Date(timeIntervalSince1970: seconds)
        guard date < now.addingTimeInterval(30 * 86_400), let words = Upkeep.dayTime(date, inLine: true) else { return "" }
        return " until \(words)"
    }

    /// The hours of the day, as they're written for this account: "11 PM" or "23:00".
    private static var hours: [(value: Int, label: String)] {
        (0..<24).map { hour in
            let date = Calendar.current.date(from: DateComponents(year: 2000, month: 1, day: 1, hour: hour)) ?? .now
            return (hour, date.asHour)
        }
    }

    // ---------------------------------------------------------------- the jobs

    private func lines(_ rows: [TaskRow]) -> some View {
        Upkeep.Lines {
            ForEach(rows) { line($0) }
        }
    }

    private func line(_ task: TaskRow) -> some View {
        // Once it's running, the row says what it's doing: no need to say it was asked for
        TaskLine(task: task, asked: task.state == "running" ? nil : note(task.key), setMode: { setMode(task, $0) }, start: starter(task))
    }

    /// The two jobs that can be started by hand, as on the web: the scan and Nasby's own backup.
    private func starter(_ task: TaskRow) -> (name: String, action: () -> Void)? {
        switch task.key {
        case "scan": return (name: "Scan now", action: { start("scan") { try await $0.scanNow() } })
        case "backup": return (name: "Back up now", action: { start("backup") { try await $0.act("/api/backups/run") } })
        default: return nil
        }
    }

    /// What the web app says in a toast after asking: here it stands on the job's row for a minute.
    private func note(_ key: String) -> String? {
        guard let at = asked[key], Date.now.timeIntervalSince(at) < 60 else { return nil }
        return key == "backup" ? "Asked for a backup; it takes a minute or so" : "Asked for a scan; it starts within a minute"
    }

    private func start(_ key: String, _ work: @escaping (NasbyClient) async throws -> Void) {
        // From the tap on, in the button's place: a NAS that's slow to answer isn't asked twice
        asked[key] = .now
        Task {
            let failed = await session.attempt(work)
            problem = failed
            if failed != nil { asked[key] = nil }
            await load()
        }
    }

    private func setMode(_ task: TaskRow, _ mode: String) {
        if var now = tasks.value, let i = now.tasks.firstIndex(where: { $0.key == task.key }) {
            now.tasks[i].mode = mode
            tasks = .here(now)
        }
        change { try await $0.taskControl(["jobs": .o([task.key: .s(mode)])]) }
    }

    /// Changes how background work runs. The page shows the change at once, sends it, and reads
    /// back what the NAS made of it.
    private func control(_ body: J, _ edit: (inout TaskControl) -> Void) {
        if var now = tasks.value {
            edit(&now.control)
            tasks = .here(now)
        }
        change { try await $0.taskControl(body) }
    }

    private func change(_ work: @escaping (NasbyClient) async throws -> Void) {
        // An answer that's still on its way tells of how things were, and would undo what the page shows
        _ = round.ask()
        changing += 1
        Task {
            problem = await session.attempt(work)
            changing -= 1
            await load()
        }
    }

    private func load() async {
        // Until a change has got there, the NAS tells of how things were. It's read back after that.
        guard changing == 0 else { return }
        await session.load($tasks, round: $round) { try await $0.tasks() }
    }
}

/// One job: what it is, what it's doing or why it's waiting, how far along it is, and when it may run.
private struct TaskLine: View {
    var task: TaskRow
    /// Asked for by hand a moment ago: what to say about that.
    var asked: String?
    var setMode: (String) -> Void
    /// "Scan now" or "Back up now", on the jobs that can be started by hand.
    var start: (name: String, action: () -> Void)?

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: Upkeep.icon(task.icon))
                .font(.body)
                .foregroundStyle(task.state == "running" ? Theme.shared.accent : Theme.muted)
                .iconColumn(24)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 4) {
                let bits = Self.bits(task)
                NameAndAmount(spacing: 22) {
                    // VoiceOver reads the whole job at its name, and the control beside it by itself
                    Upkeep.SideBySide {
                        Text(task.name).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                        if task.state == "failed" { ToneChip(text: "Failed", tone: .over).fixedSize() }
                    }
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel([task.name, task.state == "failed" ? "Failed" : nil, Self.words(task), bits, asked]
                        .compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: ", "))
                } amount: {
                    when
                }
                Group {
                    Text(Self.words(task)).font(.footnote).foregroundStyle(Theme.muted)
                    if !bits.isEmpty { Text(bits).font(.footnote).foregroundStyle(Theme.ink) }
                    if let asked { Text(asked).font(.footnote).foregroundStyle(Theme.muted) }
                    if let p = task.progress, p.count == 2, p[1] > 0 {
                        Meter(share: Double(min(p[0], p[1])) / Double(p[1]), warns: false).padding(.top, 3)
                    }
                }
                .accessibilityHidden(true)
            }
            .wordsColumn()
        }
    }

    /// At the end of the row: when this job may run, or the button that starts it.
    @ViewBuilder private var when: some View {
        if let mode = task.mode {
            Menu {
                Picker("When \(task.name) runs", selection: Binding(get: { mode }, set: { setMode($0) })) {
                    Text("Any time").tag("auto")
                    Text("At night").tag("night")
                    Text("Paused").tag("off")
                }
            } label: {
                HStack(spacing: 3) {
                    Text(Self.modeWord(mode))
                    Image(systemName: "chevron.up.chevron.down").font(.caption2.weight(.semibold))
                }
                .font(.footnote.weight(.medium))
                .foregroundStyle(Theme.shared.accent)
                // As the bare Choice: more room for a finger than the words take
                .padding(.vertical, 13)
                .contentShape(Rectangle())
            }
            .wholeLabel()
            .ownShape(isWords: true)
            .fixedSize()
            .padding(.vertical, -13)
            .accessibilityLabel("When \(task.name) runs")
            .accessibilityValue(Self.modeWord(mode))
        } else if let start, asked == nil, task.state != "running" {
            TextButton(start.name, small: true, action: start.action)
        }
    }

    nonisolated static func modeWord(_ mode: String) -> String {
        switch mode {
        case "night": "At night"
        case "off": "Paused"
        default: "Any time"
        }
    }

    /// What it's on right now while it runs; otherwise why it's waiting, or what it does.
    nonisolated static func words(_ task: TaskRow) -> String {
        if task.state == "running", !task.detail.isEmpty { return task.detail }
        return task.why.isEmpty ? task.what : task.why
    }

    /// "12 waiting · 30 of 120 · 96 done in the last hour · about 4 minutes left at this pace"
    nonisolated static func bits(_ task: TaskRow) -> String {
        // Jobs that are one long run, not a count of files: how many they did in an hour means nothing
        let once: Set<String> = ["scan", "measure", "backup", "update", "import", "cloud", "offsite"]
        var bits: [String] = []
        if let left = task.left, left > 0 { bits.append("\(left.formatted()) waiting") }
        if let p = task.progress, p.count == 2 { bits.append("\(p[0].formatted()) of \(p[1].formatted())") }
        if !once.contains(task.key) {
            if let hour = task.hour, hour > 0 {
                bits.append("\(hour.formatted()) done in the last hour")
            } else if let day = task.day, day > 0 {
                bits.append("\(day.formatted()) done in the last day")
            }
        }
        if let eta = task.eta, eta > 0 { bits.append("\(Upkeep.howLong(eta)) left at this pace") }
        if task.state != "running", let last = Upkeep.dayTime(Upkeep.moment(task.last), inLine: true) { bits.append("last \(last)") }
        return bits.joined(separator: " · ")
    }
}
