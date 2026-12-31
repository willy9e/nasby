import AuthenticationServices
import SwiftUI

/// The NAS's door. A Nasby that has no password yet wants one made before anything else, and who
/// forgot theirs makes a new one; for everybody else there's the sign-in card.
struct SignInView: View {
    @Environment(Session.self) private var session
    @State private var forgot = false

    /// What the name field is called, and what stands under it. At a NAS that doesn't say whether its owner has a name, or hasn't
    /// answered yet, that's what it always was.
    nonisolated static func nameField(at auth: AuthState?) -> (label: String, hint: String?) {
        auth == nil ? ("Name (leave empty if you're the owner)", nil) : ("Name", "The owner can leave this empty.")
    }

    var body: some View {
        if session.auth?.needsPassword == true {
            FirstPasswordDoor()
        } else if forgot {
            ForgotPasswordDoor { forgot = false }
        } else {
            SignInDoor { forgot = true }
        }
    }
}

/// Password, a name when the NAS has more than one account, and the two-step code when it asks.
/// The web app's sign-in card, field for field and in its words.
private struct SignInDoor: View {
    @Environment(Session.self) private var session
    var forgot: () -> Void
    @State private var name = ""
    @State private var password = ""
    @State private var code = ""
    @State private var wantsCode = false
    @State private var busy = false
    @State private var problem: String?
    /// The NAS was asked whether it has several accounts, and didn't answer.
    @State private var unsure = false
    /// Something may still wait in the Files app, for whoever was signed in here before.
    @State private var filesWait = false
    /// Was let in, and is asked about that before going in.
    @State private var guest: Session.Guest?
    /// What's asked before the password goes to a Nasby that may be another one than the app knows at this address, and what
    /// was said to it.
    @State private var doubt: Session.Doubt?
    @State private var agreed: Set<Session.Doubt.About> = []
    /// The other service's page is open, or about to be.
    @State private var opening = false
    /// The last try was with the other service: what's asked before it goes on is answered for that one.
    @State private var byService = false
    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.webAuthenticationSession) private var web
    @FocusState private var focus: Field?

    enum Field { case name, password, code }

    /// Also while there's no telling: the password of anyone but the owner is a wrong one without
    /// the name it goes with, and a few of those lock this iPhone out for a while.
    private var asksName: Bool { session.auth?.asksName ?? unsure }

    private static let mayWait = "Something added in the Files app may still be waiting to be sent"

    /// Why the app is back at this screen, and what's good to know before somebody signs in.
    private var news: String? {
        let files = "\(Self.mayWait), and may be deleted unless the same person signs in to the same Nasby."
        let words = [session.notice, filesWait ? files : nil].compactMap(\.self)
        return words.isEmpty ? nil : words.joined(separator: " ")
    }

    var body: some View {
        Door(line: "Sign in to \(session.host)", long: ServiceSignIn.offered(by: session.auth) != nil) {
            VStack(alignment: .leading, spacing: 16) {
                if asksName {
                    let words = SignInView.nameField(at: session.auth)
                    DoorField(label: words.label, hint: words.hint, focused: focus == .name, focus: { focus = .name }) {
                        TextField("", text: $name)
                            .textContentType(.username)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .focused($focus, equals: .name)
                            .submitLabel(.next)
                            .onSubmit { focus = .password }
                            .accessibilityIdentifier("name")
                    }
                }
                // Once it was right it makes way for the code, as on the web
                if !wantsCode {
                    DoorField(label: "Password", focused: focus == .password, focus: { focus = .password }) {
                        SecureField("", text: $password)
                            .textContentType(.password)
                            .focused($focus, equals: .password)
                            .submitLabel(.go)
                            .onSubmit { Task { await go() } }
                            .accessibilityIdentifier("password")
                    }
                } else {
                    DoorField(label: "Code from your authenticator app",
                              hint: "Lost your phone? Type one of your recovery codes instead.",
                              focused: focus == .code, focus: { focus = .code }) {
                        TextField("Code", text: $code, prompt: .standIn("123456"))
                            .textContentType(.oneTimeCode)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                            .monospacedDigit()
                            .focused($focus, equals: .code)
                            .submitLabel(.go)
                            .onSubmit { Task { await go() } }
                            .accessibilityIdentifier("code")
                            // go() sends typing here as it asks for the field, which can be a moment
                            // before there is one. Asked again once the field is really there.
                            .onAppear { focus = .code }
                    }
                }

                if session.warnsAboutHTTP { InTheClearNote() }
                if let words = problem ?? news {
                    // What went wrong is trouble, and the rest is only news.
                    DoorNote(icon: problem == nil ? "info.circle" : "exclamationmark.triangle.fill", text: words, warns: problem != nil)
                        .aloud(filesWait ? news ?? "" : "")
                        .accessibilityIdentifier("problem")
                }

                // The password was right and only the code is being asked: the web says "Verify" then.
                DoorButton(title: wantsCode ? "Verify" : "Sign in", busy: busy) { Task { await go() } }
                    .disabled(busy || opening || password.isEmpty || (wantsCode && code.isEmpty))
                    .accessibilityIdentifier("signin")

                // One way in at a time: once the password was right, only the code is left
                if !wantsCode, let service = ServiceSignIn.offered(by: session.auth) {
                    OrLine()
                    Button { Task { await go(with: service) } } label: {
                        Text(opening ? "Opening \(service)…" : "Sign in with \(service)").frame(maxWidth: .infinity, minHeight: 28)
                    }
                    .buttonStyle(.quiet)
                    .disabled(busy || opening)
                    .accessibilityIdentifier("service")
                }
            }
            .card(padding: 20)

            VStack(spacing: 0) {
                // The code is only asked for once the password was right
                if !wantsCode { Button("Forgot password?", action: forgot).accessibilityIdentifier("forgot") }
                Button("Use a different address") { session.changeServer() }
            }
            .buttonStyle(.doorLink)
        }
        // A field or a note that comes or goes changes the card's height: the page makes room for it.
        .animation(.snappy(duration: 0.25), value: asksName)
        .animation(.snappy(duration: 0.25), value: wantsCode)
        .animation(.snappy(duration: 0.25), value: problem ?? news)
        .alert("Sign in to Nasby on this \(ThisDevice.name)?", isPresented: Binding(get: { guest != nil }, set: { if !$0 { guest = nil } }), presenting: guest) { guest in
            Button("Sign in anyway", role: .destructive) { Task { await session.goIn(guest) } }
            Button("Cancel", role: .cancel) {
                session.turnAway(guest)
                // For whoever comes next. A code that was typed has been used up as well
                (name, password, code, wantsCode) = ("", "", "", false)
            }
        } message: { _ in
            Text("\(Self.mayWait). It was added with another account or at another address, and signing in here deletes it.")
        }
        .asks($doubt) { said in
            agreed = said
            let service = byService ? ServiceSignIn.offered(by: session.auth) : nil
            Task { if let service { await go(with: service) } else { await go() } }
        }
        // Also when the app is come back to: it may have been added since
        .task(id: scenePhase) {
            guard scenePhase == .active else { return }
            let waits = await FilesApp.shared.mayWaitForSomebody()
            if !Task.isCancelled { filesWait = waits }
        }
        .onAppear {
            fillIn()
            focus = asksName && name.isEmpty ? .name : .password
        }
        .task {
            // The app may have last asked before it was signed in, or never: a NAS with several
            // accounts needs the name field, and it only says so here. One that doesn't answer is
            // asked until it does.
            let had = asksName
            while !(await session.refreshAuth()) {
                if Task.isCancelled { return }
                unsure = true
                try? await Task.sleep(for: .seconds(5))
            }
            // Not beside a password that's typed already, nor in a box that stood there empty and said that an owner leaves it so: with a
            // name there the right password can be a wrong one
            if !had, !unsure, password.isEmpty { fillIn() }
            if !had, asksName, name.isEmpty, password.isEmpty { focus = .name }
            // One account after all: the name field goes, and the keyboard needn't go with it
            if !asksName, focus == .name { focus = .password }
        }
    }

    private func go(with service: String) async {
        guard !busy, !opening else { return }
        byService = true
        opening = true
        problem = nil
        focus = nil
        defer { opening = false }
        do {
            try await session.signIn(with: service, despite: agreed) { page in
                // The browser's own sign-ins: who is signed in at the service needn't type it all again. It's never silent: Nasby's
                // page asks, by name, before the app is let in
                do { return try await web.authenticate(using: page, callbackURLScheme: ServiceSignIn.scheme, preferredBrowserSession: .shared) }
                catch { return try ServiceSignIn.closed(by: error) }
            }
        } catch let guest as Session.Guest {
            self.guest = guest
        } catch let doubt as Session.Doubt {
            self.doubt = doubt
        } catch {
            problem = error.localizedDescription
            // It may have been turned off since the NAS was last asked: then the button goes
            Task { await session.refreshAuth() }
        }
    }

    /// The name that was last signed in with here. What somebody has typed meanwhile stays.
    private func fillIn() { if asksName, name.isEmpty, let last = session.doorName { name = last } }

    private func go() async {
        guard !busy, !opening, !password.isEmpty else { return }
        byService = false
        busy = true
        problem = nil
        defer { busy = false }
        do {
            try await session.signIn(password: password, name: asksName ? name.trimmingCharacters(in: .whitespaces) : nil,
                                     code: wantsCode ? code.trimmingCharacters(in: .whitespaces) : nil, despite: agreed)
        } catch let guest as Session.Guest {
            self.guest = guest
        } catch let doubt as Session.Doubt {
            self.doubt = doubt
        } catch APIError.needsCode(let words) {
            if wantsCode { problem = words }        // the first time it's only asking
            wantsCode = true
            code = ""
            focus = .code
        } catch APIError.wrongPassword(let words) {
            problem = words
            password = ""
            // It isn't right any more (changed since, in a browser): back from the code to it
            if wantsCode {
                wantsCode = false
                focus = .password
            }
            // It may be right for an account made since the NAS was last asked: then there's a name to type
            Task { await session.refreshAuth() }
        } catch {
            problem = error.localizedDescription
        }
    }
}

/// The web's "or" between one way in and another, with a line to either side.
private struct OrLine: View {
    var body: some View {
        HStack(spacing: 12) {
            line
            Text("or").font(.footnote).foregroundStyle(Theme.muted)
            line
        }
    }

    private var line: some View { Rectangle().fill(Theme.line).frame(height: 1) }
}

/// Before a password is typed for an address where it could be read on the way.
struct InTheClearNote: View {
    var body: some View {
        DoorNote(icon: "lock.open.trianglebadge.exclamationmark",
                 text: "This address isn't on your home network and doesn't use https, so your password could be read on the way. Tailscale or https keeps it private.",
                 standing: true)
    }
}
