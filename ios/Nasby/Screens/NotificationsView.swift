import SwiftUI
import UserNotifications

/// Settings, Notifications: whether this iPhone gets them, which phones and browsers do, and for whoever
/// runs Nasby what it sends alerts about and where else. A Mac gets none itself yet, so it has no switch.
struct NotificationsView: View {
    /// A setting or a card that was found by name.
    var opening: String?
    var block: String?
    @Environment(Session.self) private var session
    @Environment(\.openURL) private var openURL
    @State private var list: Loaded<PushDevices> = .waiting
    @State private var round = Round()
    @State private var problem: String?
    @State private var busy = false
    @State private var testing = false
    @State private var tested: PushTest?

    /// Settings has a row for it: for everybody where the NAS sends to phones, and for whoever runs an older one, whose alerts are here.
    nonisolated static func isOffered(by config: ServerConfig?) -> Bool { config?.push == true || config?.me.runsIt == true }

    /// The alerts' cards. A NAS that sends nothing to phones and browsers doesn't say that it does.
    nonisolated static func alerts(for me: Me, sendsToDevices: Bool) -> SettingPart? {
        guard var part = SettingPart.alerts.shown(to: me) else { return nil }
        if !sendsToDevices {
            part.blocks[0].note = "Get alerts on your phone, plus one short summary a day. Nothing is sent when there's nothing to say."
            for i in part.blocks.indices { part.blocks[i].fields.removeAll { $0.key == "push_relay" } }
        }
        return part
    }

    var body: some View {
        let offered = session.config?.push == true
        Group {
            if let me = session.config?.me, me.runsIt, let alerts = Self.alerts(for: me, sendsToDevices: offered) {
                SettingsForm(part: alerts, opening: opening, at: block, titled: "Notifications",
                             top: offered ? AnyView(devices) : nil)
            } else if offered {
                CardForm { devices }
                    .navigationTitle("Notifications")
                    .navigationBarTitleDisplayMode(.inline)
            } else {
                EmptyNote(icon: "bell.slash", title: "No notifications here", text: "Update Nasby on the NAS to get them on this \(ThisDevice.name).")
                    .frame(maxWidth: .infinity, maxHeight: .infinity).background(Theme.bg.ignoresSafeArea())
                    .navigationTitle("Notifications")
                    .navigationBarTitleDisplayMode(.inline)
            }
        }
        .problem($problem)
        // Again once the NAS has taken or dropped this iPhone
        .task(id: offered ? session.pushes.changes : nil) { if offered { await load() } }
    }

    @ViewBuilder private var devices: some View {
        #if os(iOS)
        thisDevice
        #endif
        yours
    }

    #if os(iOS)
    private var isOn: Bool {
        let pushes = session.pushes
        return !pushes.isOff && pushes.status != .denied && (list.value.map { $0.devices.contains(where: \.here) } ?? (pushes.deviceID != nil))
    }

    private var thisDevice: some View {
        Section {
            Toggle(isOn: Binding(get: { isOn }, set: { flip($0) })) {
                SettingsLabel(title: "Notifications", icon: "bell.badge")
            }
            .disabled(busy || session.pushes.status == .denied)
            .accessibilityIdentifier("pushSwitch")
            if session.pushes.status == .denied {
                SettingsWarning(text: "Turned off in iOS Settings")
                Button { URL(string: UIApplication.openNotificationSettingsURLString).map { openURL($0) } } label: {
                    SettingsLabel(title: "Open iOS Settings", icon: "gear")
                }
            } else if let trouble = session.pushes.trouble, !session.pushes.isOff {
                SettingsWarning(text: trouble)
            }
            if list.value?.relay == false {
                SettingsWarning(text: "This NAS sends nothing to apps: that's turned off in its settings.")
            }
        } header: {
            Text("This \(ThisDevice.name)")
        }
    }
    #endif

    private var yours: some View {
        Section {
            switch list {
            case .waiting:
                ProgressView().frame(maxWidth: .infinity)
            case .failed(let words):
                SettingsWarning(text: words)
                Button { Task { await load() } } label: { SettingsLabel(title: "Try again", icon: "arrow.clockwise") }
            case .here(let got):
                if got.devices.isEmpty {
                    Text("No device gets notifications yet.").font(.footnote).foregroundStyle(Theme.muted)
                }
                ForEach(got.devices) { device in
                    GlanceRow(icon: Self.icon(device), title: device.name.isEmpty ? "A device" : device.name,
                              detail: Self.detail(device), trouble: device.lastError) {
                        if device.here { Chip(text: "this \(ThisDevice.name)") }
                    } accessory: {
                        Button { remove(device) } label: {
                            Image(systemName: "trash").foregroundStyle(Theme.muted).frame(width: 44, height: 44).contentShape(Rectangle())
                        }
                        .buttonStyle(.borderless)
                        .disabled(busy)
                        .accessibilityLabel("Remove \(device.name)")
                    }
                }
                if !got.devices.isEmpty {
                    Button { test() } label: {
                        HStack(spacing: 8) {
                            SettingsLabel(title: "Send a test", icon: "paperplane")
                            Spacer(minLength: 8)
                            if testing { ProgressView() }
                        }
                    }
                    .disabled(testing)
                    if let tested {
                        Text(tested.message).font(.footnote).foregroundStyle(tested.ok ? Theme.muted : Theme.warn)
                    }
                }
            }
        } header: {
            Text("Your devices")
        }
    }

    /// "Browser · last alert Dec 3 at 2:10 PM"
    nonisolated static func detail(_ device: PushDevices.Row) -> String {
        [device.kind == "web" ? "Browser" : "App", device.lastOk.map { "last alert \($0.asMoment)" } ?? "nothing sent yet"].joined(separator: " · ")
    }

    /// A browser keeps its globe. The app names itself "iPad" on an iPad; any other app gets the iPhone's picture.
    nonisolated static func icon(_ device: PushDevices.Row) -> String {
        if device.kind == "web" { return "globe" }
        return device.name == "iPad" ? "ipad" : "iphone"
    }

    private func load() async {
        await session.load($list, round: $round) { try await $0.push() }
    }

    private func flip(_ on: Bool) {
        busy = true
        Task {
            if on {
                await session.pushes.turnOn(session)
            } else {
                problem = await session.pushes.turnOff(session)
            }
            await load()
            busy = false
        }
    }

    private func remove(_ device: PushDevices.Row) {
        // This iPhone taken off the list is switched off, or it would be back at the next start
        guard !device.here else { return flip(false) }
        busy = true
        Task {
            problem = await session.attempt { try await $0.removePush(device.id) }
            await load()
            busy = false
        }
    }

    private func test() {
        testing = true
        tested = nil
        Task {
            problem = await session.attempt { tested = try await $0.testPush() }
            testing = false
            await load()
        }
    }
}
