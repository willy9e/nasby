import SwiftUI

/// Signing out, from the tap to the question. What waits on this iPhone to be sent is looked for at the tap, and the
/// question opens with what was found: something may have been added in the Files app since the page was opened.
@MainActor @Observable
final class SigningOut {
    private(set) var isLooking = false
    var isAsking = false
    /// What signing out would lose, and what stays here.
    private(set) var found: String?
    @ObservationIgnored private var work: Task<Void, Never>?

    /// The page is needed until there's an answer.
    var isOpen: Bool { isLooking || isAsking }

    func ask(_ look: @escaping @MainActor () async -> String?) {
        guard !isLooking else { return }
        isLooking = true
        work = Task {
            let found = await look()
            guard !Task.isCancelled else { return }
            (self.found, isLooking, isAsking) = (found, false, true)
        }
    }

    /// Something else was tapped, or the page is gone: no question comes up over the next one.
    func callOff() {
        work?.cancel()
        isLooking = false
    }

    /// The app is put away, and something may be added in the Files app: the question only knows what waited before.
    func close() {
        callOff()
        isAsking = false
    }

    /// What waits here to be sent and would be lost.
    static func look(_ session: Session) async -> String? {
        let files = await FilesApp.shared.unsent()
        let words = [Uploads.shared.staying(of: PhotoBackup.shared.who, by: session.client?.token), files].compactMap(\.self)
        return words.isEmpty ? nil : words.joined(separator: " ")
    }
}

/// The question itself, on whatever it's asked from.
struct AsksToSignOut: ViewModifier {
    @Environment(Session.self) private var session
    @Bindable var signingOut: SigningOut

    func body(content: Content) -> some View {
        content.confirmationDialog("Sign out of Nasby on this \(ThisDevice.name)?", isPresented: $signingOut.isAsking, titleVisibility: .visible) {
            Button("Sign out", role: .destructive) { Task { await session.signOut() } }
        } message: {
            if let found = signingOut.found { Text(found) }
        }
    }
}

/// "Sign out", on every page that has it. `label` is told whether it's looking just now, for a wheel.
struct SignOutButton<Content: View>: View {
    @Environment(Session.self) private var session
    @Environment(\.scenePhase) private var scenePhase
    @Bindable var signingOut: SigningOut
    @ViewBuilder var label: (Bool) -> Content

    var body: some View {
        Button(role: .destructive) { signingOut.ask { await SigningOut.look(session) } } label: { label(signingOut.isLooking) }
            .disabled(signingOut.isLooking)
            .accessibilityLabel("Sign out")         // without the wheel, which the value stands for
            .accessibilityValue(signingOut.isLooking ? "Checking what's still to be sent" : "")
            // Asked from the button itself, so on a wide screen the question points at it
            .modifier(AsksToSignOut(signingOut: signingOut))
            .onDisappear { signingOut.callOff() }
            .onChange(of: scenePhase) { if scenePhase == .background { signingOut.close() } }
    }
}

/// The same as a row of a list.
struct SignOutRow: View {
    var signingOut: SigningOut

    var body: some View {
        SignOutButton(signingOut: signingOut) { isLooking in
            Label {
                Text("Sign out")
            } icon: {
                // The wheel in its place, and the words stay where they are. In large text they'd have no room beside it
                if isLooking { ProgressView() } else { Image(systemName: "rectangle.portrait.and.arrow.right") }
            }
        }
        .wholeRow()
    }
}
