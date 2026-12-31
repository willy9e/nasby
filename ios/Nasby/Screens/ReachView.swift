import SwiftUI

/// Shown at launch while the app looks for the NAS, and when the NAS doesn't answer: what can be
/// done instead of waiting.
struct ReachView: View {
    @Environment(Session.self) private var session
    var trying: Bool
    @State private var readdressing = false
    @State private var signingOut = SigningOut()
    @Environment(\.verticalSizeClass) private var vertical
    @Environment(\.dynamicTypeSize) private var typeSize
    @Environment(\.scenePhase) private var scenePhase

    /// Nothing is open that going into the app would close: the address sheet, or the question before signing out.
    private var isFree: Bool { !readdressing && !signingOut.isOpen }

    var body: some View {
        Door {
            // Both are laid out and one shows, so the card is the same size looking as not: nothing
            // on the page moves when the looking gives up, or when "Try again" starts it over.
            VStack(spacing: 16) {
                // One squid for both, so it goes over from drifting to swimming where it is
                Squid(size: vertical == .compact ? 64 : 84, travel: vertical == .compact ? 30 : 38,
                      mood: trying ? .swimming : .drifting, period: trying ? 3 : nil, under: Theme.card)
                    .accessibilityHidden(true)          // the words say it
                ZStack(alignment: .top) {
                    answer
                        .opacity(trying ? 0 : 1)
                        .disabled(trying)
                        .allowsHitTesting(!trying)
                        .accessibilityHidden(trying)
                    if trying { looking }
                }
            }
            .card(padding: 20)

            // One under another, or side by side on a phone held on its side, where it's height
            // that is short, unless the type is too large for that. The same buttons either way, so
            // turning doesn't close what one opened.
            let beside = vertical == .compact && !typeSize.isAccessibilitySize
            let choices = beside ? AnyLayout(HStackLayout(spacing: 0)) : AnyLayout(VStackLayout(spacing: 0))
            choices {
                Button("Change the address") {
                    signingOut.callOff()
                    readdressing = true
                }
                if let title = Self.inAnyway(keeps: !Offline.shared.items.isEmpty, isTooOld: session.isTooOld) {
                    Button(title) { session.carryOn() }
                }
                SignOutButton(signingOut: signingOut) { isLooking in
                    // The wheel beside the words, however large the type is, and those stay where they are
                    Text("Sign out").overlay(alignment: .trailing) {
                        if isLooking { ProgressView().controlSize(.small).fixedSize().frame(width: 0, alignment: .leading).offset(x: 12) }
                    }
                }
            }
            .buttonStyle(.doorLink)
        }
        .bareSheet(isPresented: $readdressing) { AddressEditor() }
        // While it isn't answering, ask now and then: when the NAS is back the app goes in by itself
        .task(id: trying) {
            guard !trying else { return }
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(10))
                if Task.isCancelled { return }
                if isFree, await session.isBack(), isFree {         // the asking takes a few seconds
                    // On its own, not as part of this: the check turns `trying`, which ends this
                    Task { await session.check() }
                    return
                }
            }
        }
        // Back in the app after a while (and perhaps home again): look at once
        .onChange(of: scenePhase) { _, now in
            if now == .active, !trying, isFree { Task { await session.check() } }
        }
    }

    private var looking: some View {
        Text("Looking for your Nasby at \(session.shortAddress)…")
            .font(.subheadline)
            .foregroundStyle(Theme.muted)
            .multilineTextAlignment(.center)
            .accessibilityIdentifier("reach")
    }

    /// What may be the matter. At home it can also be iOS that keeps Nasby off the network: see `NasbyClient.noNetwork`.
    nonisolated static func causes(atHome: Bool) -> String {
        "It may be off, or this \(ThisDevice.name) may be away from home without Tailscale, or the NAS's address may have changed"
            + (atHome ? ", or Local Network may be off for Nasby in this \(ThisDevice.name)'s Settings." : ".")
    }

    /// What's said when the app can't get in, in two lines: what, and what to do about it.
    nonisolated static func words(at address: String, isTooOld: Bool, atHome: Bool) -> (what: String, why: String) {
        isTooOld ? ("Your Nasby at \(address) is too old for this app.", "It needs \(ServerConfig.oldest) or later. Update Nasby on the NAS.")
            : ("Your Nasby at \(address) isn't answering.", causes(atHome: atHome))
    }

    /// The button that goes into the app without the NAS. None with one that's too old and nothing kept here:
    /// there'd be nothing to see.
    nonisolated static func inAnyway(keeps: Bool, isTooOld: Bool) -> String? {
        keeps ? "Open the files kept on this \(ThisDevice.name)" : isTooOld ? nil : "Open the app anyway"
    }

    private var answer: some View {
        let (what, why) = Self.words(at: session.shortAddress, isTooOld: session.isTooOld, atHome: session.client?.isAtHome == true)
        return VStack(spacing: 16) {
            VStack(spacing: 6) {
                Text(what)
                    .font(.body.weight(.medium))
                    .foregroundStyle(Theme.ink)
                Text(why)
                    .font(.footnote)
                    .foregroundStyle(Theme.muted)
            }
            .multilineTextAlignment(.center)
            .fixedSize(horizontal: false, vertical: true)
            // The words, once: the picture beside them says nothing more
            .accessibilityElement(children: .ignore)
            .accessibilityLabel("\(what) \(why)")
            .accessibilityIdentifier("reach")
            DoorButton(title: "Try again") { Task { await session.check() } }
        }
    }
}

/// Type a new address for the NAS. The same NAS at a new address keeps you signed in.
struct AddressEditor: View {
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    @State private var address = ""
    @State private var checking = false
    @State private var problem: String?
    /// What's to be asked before this address is used, and what the person has said to that by now.
    @State private var doubt: Session.Doubt?
    @State private var agreed: Set<Session.Doubt.About> = []
    @State private var work: Task<Void, Never>?
    @FocusState private var typing: Bool
    /// What's kept for other NASes, and the one of which it's being asked whether it's this one.
    @State private var others: [Session.Another] = []
    @State private var same: Session.Another?

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    DoorField(label: "Your Nasby's address",
                              hint: "If it's the same Nasby at a new address, you stay signed in and the files kept on this \(ThisDevice.name) come along. A different Nasby asks for its password.",
                              focused: typing, focus: { typing = true }) {
                        TextField("Address", text: $address, prompt: .standIn("192.168.1.10:8484"))
                            .keyboardType(.URL)
                            .textContentType(.URL)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .submitLabel(.go)
                            .focused($typing)
                            .onSubmit { save() }
                            .accessibilityIdentifier("newAddress")
                    }
                    if let problem {
                        DoorNote(icon: "exclamationmark.triangle.fill", text: problem)
                    }
                }
                .card(padding: 20)
                // The same width as the card this address was first typed into.
                .frame(maxWidth: 420)
                .padding(16)
                .frame(maxWidth: .infinity)
                ForEach(others) { other in
                    VStack(alignment: .leading, spacing: 12) {
                        Text(other.words).font(.footnote).foregroundStyle(Theme.muted)
                        Button("It's the same Nasby") { same = other }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .card(padding: 20)
                    .frame(maxWidth: 420)
                    .padding([.horizontal, .bottom], 16)
                    .frame(maxWidth: .infinity)
                }
            }
            .scrollDismissesKeyboard(.interactively)
            .background(Theme.bg.ignoresSafeArea())
            .animation(.snappy(duration: 0.25), value: problem)
            .navigationTitle("NAS address")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    BarButton("Cancel") { work?.cancel(); dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    if checking { ProgressView() } else {
                        BarButton("Save") { save() }
                            .disabled(address.trimmingCharacters(in: .whitespaces).isEmpty)
                    }
                }
            }
        }
        .sheetAcross()
        // While it's looking only Cancel leaves, which calls the looking off. Swiped away, it would
        // go on, and move the app to the new address after the person had thought better of it.
        .interactiveDismissDisabled(checking)
        .asks($doubt) { save(despite: agreed.union($0)) }
        .onAppear {
            if address.isEmpty { address = session.shortAddress }
            others = session.keptForAnother
        }
        .alert(same?.question ?? "", isPresented: Binding(get: { same != nil }, set: { if !$0 { same = nil } }), presenting: same) { other in
            Button("Yes, the same one") {
                session.join(with: other)
                others = session.keptForAnother
            }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("\($0.words) With a yes it's kept for this one.")
        }
    }

    private func save(despite agreed: Set<Session.Doubt.About> = []) {
        guard !checking else { return }
        (problem, doubt, self.agreed) = (nil, nil, agreed)
        checking = true
        work = Task {
            defer { checking = false }
            do {
                try await session.changeAddress(to: address, despite: agreed)
                dismiss()
            } catch is CancellationError {
            } catch let doubt as Session.Doubt {
                if !Task.isCancelled { self.doubt = doubt }
            } catch {
                if !Task.isCancelled { problem = error.localizedDescription }
            }
        }
    }
}

extension View {
    /// Asks what there is to ask before an address is used, and goes on with what was said.
    func asks(_ doubt: Binding<Session.Doubt?>, then goOn: @escaping (Set<Session.Doubt.About>) -> Void) -> some View {
        alert(doubt.wrappedValue?.title ?? "", isPresented: Binding(get: { doubt.wrappedValue != nil }, set: { if !$0 { doubt.wrappedValue = nil } }), presenting: doubt.wrappedValue) { doubt in
            if doubt.about == .sameNAS {
                Button("Yes, the same one") { goOn([.sameNAS]) }
                // What goes with a no is said in this very question
                Button("No, another one") { goOn([.otherNAS, .signingOut]) }
            } else {
                Button("Use it anyway") { goOn([doubt.about]) }
            }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text($0.words)
        }
    }
}
