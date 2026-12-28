import SwiftUI

/// The first screen: where is your Nasby?
struct ConnectView: View {
    @Environment(Session.self) private var session
    @State private var address = ""
    @State private var checking = false
    @State private var problem: String?
    /// What's to be asked before this address is used.
    @State private var doubt: Session.Doubt?
    @FocusState private var typing: Bool

    var body: some View {
        Door {
            VStack(alignment: .leading, spacing: 16) {
                DoorField(label: "Your Nasby's address",
                          hint: "The address you open Nasby at in a browser, at home or over Tailscale.",
                          focused: typing, focus: { typing = true }) {
                    TextField("Address", text: $address, prompt: .standIn("192.168.1.10:8484"))
                        .keyboardType(.URL)
                        .textContentType(.URL)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .submitLabel(.go)
                        .focused($typing)
                        .onSubmit { Task { await check() } }
                        .accessibilityIdentifier("address")
                }
                if let problem {
                    DoorNote(icon: "exclamationmark.triangle.fill", text: problem)
                        .accessibilityIdentifier("problem")
                }
                DoorButton(title: "Connect", busy: checking) { Task { await check() } }
                    .disabled(checking || address.trimmingCharacters(in: .whitespaces).isEmpty)
                    .accessibilityIdentifier("connect")
            }
            .card(padding: 20)
        }
        // The card grows by a line when there's a problem to tell: the page makes room, not a jump.
        .animation(.snappy(duration: 0.25), value: problem)
        .asks($doubt) { said in Task { await check(despite: said) } }
        .onAppear { if address.isEmpty { address = session.address } }
    }

    private func check(despite agreed: Set<Session.Doubt.About> = []) async {
        typing = false
        problem = nil
        checking = true
        defer { checking = false }
        do {
            try await session.connect(to: address, despite: agreed)
        } catch let doubt as Session.Doubt {
            self.doubt = doubt
        } catch {
            problem = error.localizedDescription
        }
    }
}
