import SwiftUI

// Who the owner of a Nasby is: asked on the first page of a new one (SignInPasswordViews.swift), and once of an owner whose
// Nasby is from before that. In the web app's words (login.html, profile.ts).

/// What's typed of it. The name to sign in with goes along with the person's name, until somebody types one of their own there.
struct ProfileDraft: Equatable {
    private(set) var profile: Profile
    /// There was one to begin with. Then none is suggested in its place, also when that's emptied.
    private let hadLogin: Bool
    private var hasOwnLogin: Bool

    init(_ profile: Profile = Profile()) {
        self.profile = profile
        hadLogin = !profile.login.isEmpty
        hasOwnLogin = hadLogin
    }

    /// With what the NAS knows already. "Owner" is what it calls one without a name.
    init(of me: Me?) {
        let isNameless = me?.name == "Owner" && me?.needsProfile == true
        self.init(Profile(name: isNameless ? "" : me?.name ?? "", login: me?.login ?? "", email: me?.email ?? ""))
    }

    // A field can hand over the same words again as it's left. That's nobody typing
    var name: String {
        get { profile.name }
        set {
            guard newValue != profile.name else { return }
            profile.name = newValue
            if !hasOwnLogin { profile.login = Profile.login(for: newValue) }
        }
    }
    var login: String {
        get { profile.login }
        set { if newValue != profile.login { (profile.login, hasOwnLogin) = (newValue, hadLogin || !newValue.isEmpty) } }
    }
    var email: String {
        get { profile.email }
        set { profile.email = newValue }
    }

    /// The first thing that can't be left out and isn't there yet.
    var missing: (field: ProfileField, words: String)? {
        func isEmpty(_ text: String) -> Bool { text.allSatisfy(\.isWhitespace) }
        if isEmpty(name) { return (.name, "Fill in your name") }
        return isEmpty(login) ? (.login, "Fill in the name you'll sign in with") : nil
    }
}

enum ProfileField { case name, login, email }

/// What a person is called.
struct ProfileNameField: View {
    @Binding var draft: ProfileDraft
    var focus: FocusState<ProfileField?>.Binding
    /// What the keyboard's own button says, and does.
    var submit = SubmitLabel.next
    var done: () -> Void

    var body: some View {
        DoorField(label: "Your name", focused: focus.wrappedValue == .name, focus: { focus.wrappedValue = .name }) {
            TextField("", text: $draft.name)
                .textContentType(.name)
                .textInputAutocapitalization(.words)
                .autocorrectionDisabled()
                .focused(focus, equals: .name)
                .submitLabel(submit)
                .onSubmit(done)
                .accessibilityIdentifier("profileName")
        }
    }
}

/// The three fields for it, on a door's card.
struct ProfileFields: View {
    @Binding var draft: ProfileDraft
    var focus: FocusState<ProfileField?>.Binding
    /// Under the name to sign in with.
    var loginHint: String?
    /// Under the email. The page for the address that a code goes to starts with this one.
    var emailHint: String? = "For resetting your password, once Nasby can send email. It stays on this NAS."
    /// What the keyboard's own button says at the last of them, and does.
    var last = SubmitLabel.next
    var done: () -> Void

    var body: some View {
        ProfileNameField(draft: $draft, focus: focus) { focus.wrappedValue = .login }
        DoorField(label: "Name you sign in with", hint: loginHint, focused: focus.wrappedValue == .login, focus: { focus.wrappedValue = .login }) {
            TextField("", text: $draft.login)
                .textContentType(.username)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .focused(focus, equals: .login)
                .submitLabel(.next)
                .onSubmit { focus.wrappedValue = .email }
                .accessibilityIdentifier("profileLogin")
        }
        DoorField(label: "Email (optional)", hint: emailHint, focused: focus.wrappedValue == .email, focus: { focus.wrappedValue = .email }) {
            TextField("", text: $draft.email, prompt: .standIn("you@example.com"))
                .keyboardType(.emailAddress)
                .textContentType(.emailAddress)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .focused(focus, equals: .email)
                .submitLabel(last)
                .onSubmit(done)
                .accessibilityIdentifier("profileEmail")
        }
    }
}

/// Asked once, in the place of the app's pages (`Session.isAskingProfile`). It changes nothing about how the owner signs in.
struct FinishAccountView: View {
    @Environment(Session.self) private var session
    @State private var draft: ProfileDraft
    @State private var busy = false
    @State private var problem: String?
    /// It couldn't be saved. Only then can it be put off.
    @State private var hasFailed = false
    @FocusState private var focus: ProfileField?

    init(of me: Me?) { _draft = State(initialValue: ProfileDraft(of: me)) }

    var body: some View {
        Door(title: "Finish your account", line: "You're signed in, and this is asked once. Nasby now has a proper account for you, the owner.") {
            VStack(alignment: .leading, spacing: 16) {
                ProfileFields(draft: $draft, focus: $focus, last: .go, done: save)
                if let problem {
                    DoorNote(icon: "exclamationmark.triangle.fill", text: problem).accessibilityIdentifier("problem")
                }
            }
            .card(padding: 20)
            Text("**Your password stays the same.** You can still sign in with just your password, as you do today. Your passkeys and signed-in devices keep working.")
                .font(.footnote).foregroundStyle(Theme.muted)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, 6)
            DoorButton(title: "Save", busy: busy, action: save)
                .disabled(busy)
                .accessibilityIdentifier("saveProfile")
            if hasFailed {
                VStack(spacing: 0) {
                    Button("Continue for now") { session.finishLater() }
                        .buttonStyle(.doorLink)
                        .accessibilityIdentifier("continueForNow")
                    Text("You'll be asked again when you next sign in.")
                        .font(.footnote).foregroundStyle(Theme.muted)
                        .multilineTextAlignment(.center)
                }
            }
        }
        .animation(.snappy(duration: 0.25), value: problem)
        .animation(.snappy(duration: 0.25), value: hasFailed)
    }

    private func save() {
        guard !busy else { return }
        (busy, problem, focus) = (true, nil, nil)       // without the keyboard over what comes of it
        Task {
            problem = await session.save(draft.profile)
            hasFailed = hasFailed || problem != nil
            busy = false
        }
    }
}

extension Session {
    /// Tells the NAS who its owner is, and returns why it wouldn't have that, in its own words.
    func save(_ profile: Profile) async -> String? {
        await attempt { adopt(try await $0.change(me: profile), from: $0) }
    }
}
