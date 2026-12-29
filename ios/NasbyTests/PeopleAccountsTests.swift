import SwiftUI
import XCTest
@testable import Nasby

/// Other people's accounts, for whoever runs Nasby: the list, somebody's page and a new account. What the NAS is told, what it isn't, and what
/// stays when it says no.
extension AccountsTests {
    // ---------------------------------------------------------------- a NAS from before accounts had switches

    /// There the list and the form are what they were, and so is what they send.
    func testAnOlderNASHasTheListAndTheFormItHad() async throws {
        let ann = Account(id: 7, name: "Ann", role: "viewer", folders: ["Photos", "Taxes"]), ben = Account(id: 8, name: "Ben", role: "editor", folders: [], lastLogin: .now)
        XCTAssertEqual(AccountsView.detail(ann), "Can look · only Photos, Taxes · hasn't signed in yet")
        XCTAssertEqual(AccountsView.detail(ben), "Can look and file · every folder · last signed in today")
        XCTAssertEqual(AccountsView.shared(Account(id: 9, name: "Bo", role: "viewer", sameFolder: ["Bo."])),
                       "Has the same private folder as Bo., so each can open what the other keeps there. Give one of them another name: "
                           + "that one gets a new folder, and all that's in this one stays with the other.")

        FakeNAS.there.value = [home: nas(FakeNAS.owner)]
        FakeNAS.there.value[home]?.accounts = #"[{"id": 7, "name": "Ann", "role": "viewer", "folders": ["Photos"], "disabled": false}]"#
        let session = await FakeApp(for: self).opened()
        _ = try await page(AccountsView(), of: session)
        await until { self.asked().contains("/api/accounts") }
        try await Task.sleep(for: .milliseconds(400))
        XCTAssertEqual(asked(), ["/api/accounts"], "Nothing that only a newer NAS has")
    }

    func testAnOlderNASIsToldWhatItWasTold() async throws {
        FakeNAS.there.value = [home: nas(FakeNAS.owner)]
        let session = await FakeApp(for: self).opened()
        var changes = 0

        // A new account, as the form is when it's opened: it may look at everything
        var window = try await page(AccountEditor(account: nil) { changes += 1 }, of: session)
        await until { self.fields(window).count == 2 }
        XCTAssertEqual(fields(window).map(\.placeholder), ["Name", "Password"])
        XCTAssertEqual(fields(window)[1].textContentType, .newPassword)
        await write("Ann", in: fields(window)[0])
        await write("Violet-Kettle-91-Lantern", in: fields(window)[1])
        try await press("Add", in: window)
        await until { changes == 1 }
        XCTAssertEqual(sent(), ["POST /api/accounts": ["name": "Ann", "password": "Violet-Kettle-91-Lantern", "role": "viewer", "folders": []]])

        // One that's there keeps its password, and all of it is sent again
        let ann = Account(id: 7, name: "Ann", role: "editor", folders: ["Photos"], disabled: true)
        FakeNAS.there.value[home]?.accounts = #"[{"id": 7, "name": "Ann", "role": "editor", "folders": ["Photos"], "disabled": true}]"#
        for (typed, more) in [("", [:]), ("Copper-Kettle-73-Meadow", ["password": "Copper-Kettle-73-Meadow"])] as [(String, [String: J])] {
            FakeNAS.sent.value = []
            window = try await page(AccountEditor(account: ann) { changes += 1 }, of: session)
            await until { self.fields(window).first?.text == "Ann" }
            XCTAssertEqual(fields(window).last?.placeholder, "New password (leave empty to keep it)")
            XCTAssertTrue(fields(window)[0].becomeFirstResponder())
            fields(window)[0].insertText("a")
            if !typed.isEmpty { await write(typed, in: fields(window)[1]) }
            let before = changes
            try await press("Save", in: window)
            await until { changes == before + 1 }
            XCTAssertEqual(sent(), ["PUT /api/accounts/7": .o(["name": "Anna", "role": "editor", "folders": ["Photos"], "disabled": true].merging(more) { $1 })])
        }
    }

    // ---------------------------------------------------------------- what the NAS says of somebody

    func testAnAccountSaysAllThatTheNASSaysOfIt() throws {
        let mira = try NasbyClient.decoder.decode(Account.self, from: Data(#"""
            {"id": 4, "name": "mira", "display": "Mira Okafor", "role": "viewer", "level": "contributor", "rights": ["add", "ask"], "folders": ["Photos", "House"],
             "disabled": false, "ends_on": "2027-01-31", "ended": false, "created_at": "2026-12-20T09:00:00Z", "last_login": null, "twofa": true, "signed_in": 0}
            """#.utf8))
        XCTAssertEqual(mira.shownName, "Mira Okafor")
        XCTAssertEqual([mira.name, mira.level, mira.endsOn], ["mira", "contributor", "2027-01-31"])
        XCTAssertEqual([mira.ended, mira.twofa], [false, true])
        XCTAssertEqual(mira.rights, ["add", "ask"])
        // Without a name of their own, or from a NAS that knows none, it's the one they sign in with
        XCTAssertEqual(try account(#", "display": """#).shownName, "Kim")
        let before = try account()
        XCTAssertEqual(before.shownName, "Kim")
        XCTAssertNil(before.level); XCTAssertNil(before.endsOn); XCTAssertNil(before.ended); XCTAssertNil(before.twofa)
    }

    func testARowSaysWhatSomebodySeesAndWhenTheyWereHere() throws {
        let day = try XCTUnwrap(Calendar.current.date(byAdding: .day, value: -7, to: .now))
        var mira = Account(id: 4, name: "mira", role: "viewer", folders: ["Photos", "House"], lastLogin: day, level: "contributor", rights: ["add", "ask"])
        XCTAssertEqual(OtherPeopleView.detail(mira), "Photos, House · signed in \(AccountWords.day(day))")
        mira.lastLogin = .now
        XCTAssertEqual(OtherPeopleView.detail(mira), "Photos, House · signed in today")
        (mira.lastLogin, mira.folders) = (nil, [])
        XCTAssertEqual(OtherPeopleView.detail(mira), "Everything · hasn't signed in yet")
        // Folders that the NAS didn't tell of aren't all of them
        mira.folders = nil
        XCTAssertEqual(OtherPeopleView.detail(mira), "hasn't signed in yet")
        XCTAssertEqual(OtherPeopleView.detail(Account(id: 2, name: "alex", role: "editor", level: "admin", rights: every)), "Everything · hasn't signed in yet")

        XCTAssertNil(OtherPeopleView.state(mira))
        let end = try XCTUnwrap(Calendar.current.date(byAdding: .day, value: 40, to: .now))
        mira.endsOn = Dates.dayText(end)
        XCTAssertEqual(OtherPeopleView.state(mira), "Ends " + Words.unbroken(end.formatted(.dateTime.month(.abbreviated).day())))
        mira.ended = true
        XCTAssertEqual(OtherPeopleView.state(mira), "Ended")
        mira.disabled = true
        XCTAssertEqual(OtherPeopleView.state(mira), "Off")
        XCTAssertNil(OtherPeopleView.shared(mira))
        mira.sameFolder = ["Mira."]
        XCTAssertEqual(OtherPeopleView.shared(mira), "Shares a private folder with Mira.")
    }

    /// An Admin can't change another Admin's account, or their own here (accounts.not_an_admin). What a later NAS has that this app doesn't
    /// know would be undone by saving it, so that's only for looking at.
    func testWhoCanChangeWhom() throws {
        func kind(_ level: String?, _ rights: [String]? = ["ask"], to me: Me) -> AccountForm.Kind {
            AccountForm.kind(of: Account(id: 2, name: "bo", role: "viewer", folders: [], level: level, rights: rights), to: me)
        }
        for level in Level.allCases { XCTAssertEqual(kind(level.rawValue, to: owner), .open, level.rawValue) }
        XCTAssertEqual(kind("editor", to: admin), .open)
        XCTAssertEqual(kind("admin", to: admin), .shut)
        for me in [owner, admin] {
            XCTAssertEqual(kind("helper", to: me), .unknown)
            XCTAssertEqual(kind("viewer", ["ask", "fly"], to: me), .unknown)
            XCTAssertEqual(kind("viewer", nil, to: me), .unknown)
            XCTAssertEqual(kind(nil, to: me), .unknown, "It has no switches, and the older form is the one for it")
        }
        XCTAssertEqual(RoleView.roles(for: owner), [.viewer, .contributor, .editor, .admin])
        XCTAssertEqual(RoleView.roles(for: admin), [.viewer, .contributor, .editor])
    }

    // ---------------------------------------------------------------- what's filled in

    private var secret: String { "Violet-Kettle-91-Lantern" }

    /// Nothing is taken for granted that would open anything, and the page says what's missing in the web app's order.
    func testNothingIsChosenForSomebodyNew() {
        var draft = AccountDraft(nil)
        XCTAssertNil(draft.everything); XCTAssertNil(draft.level); XCTAssertNil(draft.lastDay)
        XCTAssertEqual(draft.rights, [])
        XCTAssertEqual(draft.trouble(isNew: true), "Fill in their name")
        draft.display = "  "
        XCTAssertEqual(draft.trouble(isNew: true), "Fill in their name")
        draft.display = "Mira Okafor"
        XCTAssertEqual(draft.trouble(isNew: true), "Choose their password")
        draft.password = secret
        XCTAssertEqual(draft.trouble(isNew: true), "Choose which folders they can see")
        draft.everything = false
        XCTAssertEqual(draft.trouble(isNew: true), "Choose at least one folder, or Everything")
        draft.add("Photos")
        XCTAssertEqual(draft.trouble(isNew: true), "Choose what they can do")
        // Whatever isn't chosen isn't sent: an empty list of folders would open them all
        XCTAssertEqual(draft.body(isNew: true).keys.sorted(), ["display", "ends_on", "everything", "folders", "name", "password"])
        draft.folders = []
        XCTAssertEqual(draft.body(isNew: true).keys.sorted(), ["display", "ends_on", "name", "password"])
        draft.everything = nil
        XCTAssertEqual(draft.body(isNew: true).keys.sorted(), ["display", "ends_on", "name", "password"])
        draft.choose(.viewer)
        XCTAssertEqual(draft.trouble(isNew: true), "Choose which folders they can see")
        draft.everything = true
        XCTAssertNil(draft.trouble(isNew: true))
    }

    func testWhatTheNASIsToldOfSomebodyNew() {
        var draft = AccountDraft(nil)
        draft.display = " Mira Okafor "
        XCTAssertEqual(draft.name, "mira", "It goes along with their name")
        (draft.password, draft.everything) = (secret, false)
        draft.add("Photos"); draft.add("House"); draft.add("Photos")
        draft.choose(.contributor)
        XCTAssertEqual(draft.body(isNew: true), ["name": "mira", "display": "Mira Okafor", "password": .s(secret), "level": "contributor", "rights": ["add", "ask"],
                                                 "folders": ["Photos", "House"], "everything": false, "ends_on": .null])
        // What they're called is left empty where it's what they sign in with, and all folders are an empty list that says so
        draft.name = "Mira Okafor"
        (draft.everything, draft.lastDay) = (true, "2027-01-31")
        XCTAssertEqual(draft.body(isNew: true), ["name": "Mira Okafor", "display": "", "password": .s(secret), "level": "contributor", "rights": ["add", "ask"],
                                                 "folders": [], "everything": true, "ends_on": "2027-01-31"])
        draft.display = "Mira"
        XCTAssertEqual(draft.name, "Mira Okafor", "Somebody typed that one themselves")
        draft.name = ""
        draft.display = "Mira O"
        XCTAssertEqual(draft.name, "mira", "Emptied, it goes along again")
    }

    private var mira: Account {
        Account(id: 4, name: "mira", role: "viewer", folders: ["Photos", "House"], level: "contributor", rights: ["add", "ask"], display: "Mira")
    }

    func testAnEditSendsWhatThePageDecidesAndNothingElse() {
        var draft = AccountDraft(mira)
        XCTAssertNil(draft.trouble(isNew: false))
        XCTAssertEqual(draft.body(isNew: false), ["level": "contributor", "rights": ["add", "ask"], "folders": ["Photos", "House"], "everything": false, "ends_on": .null])
        XCTAssertFalse(draft.isChanged(from: AccountDraft(mira)))
        // One switch
        draft.rights.insert(.delete)
        XCTAssertEqual(AccountWords.level(draft.level?.rawValue ?? "", rights: draft.rights.map(\.rawValue)), "Contributor, changed")
        XCTAssertTrue(draft.isChanged(from: AccountDraft(mira)))
        XCTAssertEqual(draft.body(isNew: false)["rights"], ["add", "delete", "ask"])
        // The same folders in another order are the same, and so is a list that nobody goes by
        draft = AccountDraft(mira)
        draft.folders = ["House", "Photos"]
        XCTAssertFalse(draft.isChanged(from: AccountDraft(mira)))
        draft.folders = []
        XCTAssertTrue(draft.isChanged(from: AccountDraft(mira)))
        XCTAssertEqual(draft.trouble(isNew: false), "Choose at least one folder, or Everything")
        XCTAssertNil(draft.body(isNew: false)["folders"]); XCTAssertNil(draft.body(isNew: false)["everything"])
    }

    /// Whoever was to be an Admin and isn't after all, or was one until now, doesn't keep all the folders because of it.
    func testNobodySeesEverythingForHavingBeenAnAdmin() {
        var draft = AccountDraft(mira)
        draft.choose(.admin)
        XCTAssertEqual(draft.everything, true); XCTAssertEqual(draft.folders, [])
        XCTAssertEqual(draft.body(isNew: false), ["level": "admin", "rights": .strings(every), "folders": [], "everything": true, "ends_on": .null])
        draft.choose(.editor)
        XCTAssertEqual(draft.everything, false); XCTAssertEqual(draft.folders, ["Photos", "House"])
        XCTAssertEqual(draft.rights, Level.editor.starts)

        draft = AccountDraft(Account(id: 2, name: "alex", role: "editor", folders: [], level: "admin", rights: every))
        XCTAssertNil(draft.trouble(isNew: false))
        draft.choose(.editor)
        XCTAssertEqual(draft.trouble(isNew: false), "Choose which folders they can see")
        XCTAssertNil(draft.body(isNew: false)["folders"])
    }

    func testFoldersThatDidntComeAlongAreNeitherAllNorNone() {
        var hidden = mira
        hidden.folders = nil
        let draft = AccountDraft(hidden)
        XCTAssertNil(draft.everything)
        XCTAssertEqual(draft.trouble(isNew: false), "Choose which folders they can see")
        XCTAssertNil(draft.body(isNew: false)["folders"])
    }

    /// What's changed here stays, and all the rest is as the NAS has it by now.
    func testWhatIsntSavedStaysAndTheRestFollowsTheNAS() {
        let was = AccountDraft(mira)
        var now = mira, draft = was
        (now.folders, now.level, now.rights, now.endsOn) = (["Photos"], "viewer", ["ask"], "2027-06-30")
        draft.lastDay = "2027-01-31"
        draft.follow(AccountDraft(now), since: was)
        XCTAssertEqual(draft.body(isNew: false), ["level": "viewer", "rights": ["ask"], "folders": ["Photos"], "everything": false, "ends_on": "2027-01-31"])
        draft = was
        draft.rights.insert(.delete)
        draft.add("Taxes")
        draft.follow(AccountDraft(now), since: was)
        XCTAssertEqual(draft.body(isNew: false), ["level": "contributor", "rights": ["add", "delete", "ask"], "folders": ["Photos", "House", "Taxes"], "everything": false,
                                                  "ends_on": "2027-06-30"])
    }

    /// Somebody who was made an Admin while the page was open. All the folders that an Admin has aren't theirs once the role that's chosen here holds.
    func testARoleChosenHereDoesntBringAnAdminsFolders() {
        let was = AccountDraft(mira)
        var now = mira, draft = was
        (now.folders, now.level, now.rights) = ([], "admin", every)
        draft.choose(.editor)
        draft.follow(AccountDraft(now), since: was)
        XCTAssertEqual(draft.body(isNew: false), ["level": "editor", "rights": .strings(every), "folders": ["Photos", "House"], "everything": false, "ends_on": .null])
        // With nothing chosen here they're an Admin, as the NAS has it
        draft = was
        draft.follow(AccountDraft(now), since: was)
        XCTAssertEqual(draft, AccountDraft(now))
        // And folders that were chosen here meanwhile aren't dropped without a word: the NAS says that an Admin can't be kept to them
        draft = was
        draft.folders = ["Photos"]
        draft.follow(AccountDraft(now), since: was)
        XCTAssertEqual(draft.body(isNew: false), ["level": "admin", "rights": .strings(every), "folders": ["Photos"], "everything": false, "ends_on": .null])
        // The page still asks which folders then, or the change could be neither seen nor taken back
        XCTAssertTrue(draft.asksFolders)
        draft.everything = true
        XCTAssertFalse(draft.asksFolders)
        XCTAssertFalse(draft.isChanged(from: AccountDraft(now)))
    }

    /// They were to be an Admin here, and aren't after all. Their folders were changed on the web between the two, and that's what comes back.
    func testFoldersThatComeBackAreThoseOfTheNAS() {
        let was = AccountDraft(mira)
        var now = mira, draft = was
        now.folders = ["House"]
        draft.choose(.admin)
        draft.follow(AccountDraft(now), since: was)
        XCTAssertEqual(draft.body(isNew: false)["everything"], true)
        draft.choose(.contributor)
        XCTAssertEqual(draft.folders, ["House"]); XCTAssertEqual(draft.everything, false)
        XCTAssertFalse(draft.isChanged(from: AccountDraft(now)))
        // Those that were chosen here before are what comes back
        draft = was
        draft.folders = ["Photos"]
        draft.choose(.admin)
        draft.follow(AccountDraft(now), since: was)
        draft.choose(.contributor)
        XCTAssertEqual(draft.folders, ["Photos"])
    }

    /// It's a day on the calendar, whatever that is on this iPhone, and wherever that is.
    func testTheLastDayIsTheDayThatWasPicked() throws {
        for id in [Calendar.Identifier.gregorian, .buddhist, .japanese, .persian, .islamicUmmAlQura, .hebrew, .chinese] {
            for zone in ["America/New_York", "Pacific/Kiritimati", "Pacific/Honolulu", "America/Santiago", "Africa/Cairo", "Asia/Beirut"] {
                var calendar = Calendar(identifier: id)
                calendar.timeZone = try XCTUnwrap(TimeZone(identifier: zone))
                // Among them the days on which clocks go forward at midnight there
                for day in ["2027-01-31", "2026-12-27", "2028-02-29", "2026-09-06", "2026-04-24", "2026-03-29"] {
                    let parts = try XCTUnwrap(LastDay.parts(day, in: calendar), "\(id) \(zone) \(day)")
                    XCTAssertEqual(LastDay.text(parts, in: calendar), day, "\(id) \(zone)")
                }
            }
        }
        var thai = Calendar(identifier: .buddhist)
        thai.timeZone = try XCTUnwrap(TimeZone(identifier: "Asia/Bangkok"))
        XCTAssertEqual(LastDay.text(DateComponents(year: 2570, month: 1, day: 31), in: thai), "2027-01-31")
        XCTAssertEqual(LastDay.parts("2027-01-31", in: thai)?.year, 2570)
        XCTAssertNil(LastDay.parts(nil)); XCTAssertNil(LastDay.parts("soon"))
    }

    // ---------------------------------------------------------------- the list and somebody's page, at a NAS

    /// Somebody as the NAS lists them for whoever runs it.
    private func listed(_ id: Int, _ login: String, _ shown: String, _ level: Level, _ folders: [String] = [], _ more: [String: J] = [:]) -> [String: J] {
        ["id": .i(id), "name": .s(login), "display": .s(shown), "role": level.starts.contains(.organize) ? "editor" : "viewer", "level": .s(level.rawValue),
         "rights": .strings(Right.allCases.filter(level.starts.contains).map(\.rawValue)), "folders": .strings(folders), "disabled": false, "ends_on": .null, "ended": false,
         "twofa": false, "signed_in": 0, "last_login": .null].merging(more) { $1 }
    }

    private var everybody: [[String: J]] {
        [listed(2, "alex", "Alex", .admin), listed(3, "kim", "", .editor), listed(4, "mira", "Mira", .contributor, ["Photos", "House"], ["signed_in": 2, "twofa": true])]
    }

    /// The app, opened by somebody who runs this NAS.
    private func opened(as me: String = FakeNAS.sam, _ people: [[String: J]]? = nil) async throws -> Session {
        FakeNAS.there.value = [home: nas(me)]
        try put(people ?? everybody)
        return await FakeApp(for: self).opened()
    }

    /// The NAS has these people from now on.
    private func put(_ people: [[String: J]]) throws { FakeNAS.there.value[home]?.accounts = String(decoding: try JSONEncoder().encode(people), as: UTF8.self) }

    /// How the NAS has somebody.
    private func there(_ id: Int) throws -> [String: J]? {
        try JSONDecoder().decode([[String: J]].self, from: Data((FakeNAS.there.value[home]?.accounts ?? "").utf8)).first { $0["id"] == .i(id) }
    }

    /// Somebody's page, opened from the list. What was asked for until then is forgotten.
    private func opening(_ id: Int, in session: Session) async throws -> (form: AccountForm, people: OtherPeople) {
        let people = OtherPeople()
        await people.load(session)
        let form = AccountForm(of: try XCTUnwrap(people.all.value?.first { $0.id == id }), among: people)
        await form.load(session)
        (FakeNAS.asked.value, FakeNAS.sent.value) = ([], [])
        return (form, people)
    }

    /// The NAS tells another Admin nothing more of an Admin, and of an account that the app can't change it needn't.
    func testAPageAsksOnlyForWhatItShows() async throws {
        let people = everybody + [listed(6, "bo", "Bo", .admin), listed(7, "ida", "Ida", .viewer, [], ["level": "helper"])]
        func all(_ id: Int) -> [String] { ["/api/accounts", "/api/accounts/\(id)/prefs", "/api/accounts/\(id)/sessions"] }
        for (me, id, kind, wanted) in [(FakeNAS.sam, 4, .open, all(4)), (FakeNAS.sam, 6, .open, all(6)), (FakeNAS.sam, 7, .unknown, ["/api/accounts"]), (FakeNAS.alex, 4, .open, all(4)),
                                       (FakeNAS.alex, 6, .shut, ["/api/accounts"]), (FakeNAS.alex, 2, .shut, ["/api/accounts"])] as [(String, Int, AccountForm.Kind, [String])] {
            let session = try await opened(as: me, people), (form, _) = try await opening(id, in: session)
            await form.load(session)
            XCTAssertEqual(asked().sorted(), wanted, "\(id)")
            let now = try XCTUnwrap(form.now.value), account = try XCTUnwrap(now.account)
            XCTAssertEqual(AccountForm.kind(of: account, to: session.config?.me), kind, "\(id)")
            XCTAssertEqual(now.signIns.count, id == 4 ? 2 : 0)
            XCTAssertEqual(now.sensitive, kind == .open ? "" : nil)
        }
        // What's done with their photos couldn't be had. That isn't "They choose"
        let session = try await opened()
        FakeNAS.there.value[home]?.trouble = ["/api/accounts/4/prefs"]
        let (form, _) = try await opening(4, in: session)
        XCTAssertEqual(form.now.value?.account?.name, "mira")
        XCTAssertNil(form.now.value?.sensitive)
    }

    func testSavingSendsWhatsDecidedAndTheListKnowsIt() async throws {
        let session = try await opened(), (form, people) = try await opening(4, in: session)
        XCTAssertFalse(form.isChanged)
        form.draft.rights.insert(.delete)
        form.draft.folders = ["Photos"]
        form.draft.lastDay = "2027-06-30"
        XCTAssertTrue(form.isChanged); XCTAssertFalse(form.makesAdmin)
        await form.save(session)
        XCTAssertEqual(sent(), ["PUT /api/accounts/4": ["level": "contributor", "rights": ["add", "delete", "ask"], "folders": ["Photos"], "everything": false, "ends_on": "2027-06-30"]])
        XCTAssertEqual(form.said?.words, "Saved")
        XCTAssertNil(form.trouble); XCTAssertFalse(form.isChanged); XCTAssertFalse(form.isBusy)
        let row = try XCTUnwrap(people.all.value?.first { $0.id == 4 })
        XCTAssertEqual(row.folders, ["Photos"]); XCTAssertEqual(row.endsOn, "2027-06-30")
        XCTAssertEqual(AccountWords.level(row.level ?? "", rights: row.rights ?? []), "Contributor, changed")
        // Everything, because somebody said so
        FakeNAS.sent.value = []
        form.draft.everything = true
        form.draft.lastDay = nil
        await form.save(session)
        XCTAssertEqual(sent(), ["PUT /api/accounts/4": ["level": "contributor", "rights": ["add", "delete", "ask"], "folders": [], "everything": true, "ends_on": .null]])
    }

    func testNothingIsSentWhileItIsntSaidWhichFolders() async throws {
        let session = try await opened(), (form, _) = try await opening(4, in: session)
        for (everything, folders, why) in [(false, [], "Choose at least one folder, or Everything"), (nil, [], "Choose which folders they can see"),
                                           (nil, ["Photos"], "Choose which folders they can see")] as [(Bool?, [String], String)] {
            (form.draft.everything, form.draft.folders) = (everything, folders)
            let before = form.troubles
            await form.save(session)
            XCTAssertEqual(form.trouble, why)
            XCTAssertEqual(form.troubles, before + 1, "The page goes to where it says so")
            form.draft.lastDay = "2027-01-\(before + 10)"
            XCTAssertNil(form.trouble, "Something is done about it")
        }
        XCTAssertEqual(asked(), []); XCTAssertEqual(try there(4)?["folders"], ["Photos", "House"])
    }

    /// The NAS says no. The account is as it was there, and what was filled in stands here still, with the NAS's own words.
    func testANoLeavesTheAccountAndWhatWasFilledIn() async throws {
        let session = try await opened(), (form, people) = try await opening(4, in: session)
        form.draft.add("Nowhere")
        form.draft.choose(.editor)
        await form.save(session)
        XCTAssertEqual(form.trouble, "not a folder in Nasby: Nowhere")
        XCTAssertNil(form.said)
        XCTAssertEqual(form.draft.folders, ["Photos", "House", "Nowhere"]); XCTAssertEqual(form.draft.level, .editor); XCTAssertTrue(form.isChanged)
        XCTAssertEqual(try there(4)?["level"], "contributor")
        XCTAssertEqual(people.all.value?.first { $0.id == 4 }?.folders, ["Photos", "House"])
        // Put right, it's taken, and nothing is said against it any more
        form.draft.folders.removeLast()
        await form.save(session)
        XCTAssertNil(form.trouble); XCTAssertEqual(form.said?.words, "Saved"); XCTAssertEqual(try there(4)?["level"], "editor")

        // It isn't there at all
        form.draft.rights.remove(.delete)
        FakeNAS.there.value = [:]
        await form.save(session)
        XCTAssertNotNil(form.trouble); XCTAssertTrue(form.isChanged); XCTAssertEqual(form.draft.rights, Set(Right.allCases).subtracting([.delete]))
        XCTAssertNotNil(form.now.value?.account, "What the page shows stays")
    }

    /// The NAS did it, and only its answer got lost.
    func testWhatWasDoneIsSaidAlsoWithoutAnAnswer() async throws {
        let session = try await opened(), (form, _) = try await opening(4, in: session)
        FakeNAS.there.value[home]?.loses = ["/api/accounts/4"]
        form.draft.rights.insert(.delete)
        await form.save(session)
        XCTAssertNil(form.trouble); XCTAssertEqual(form.said?.words, "Saved"); XCTAssertFalse(form.isChanged)
        XCTAssertEqual(try there(4)?["rights"], ["add", "delete", "ask"])

        // Nor could it be asked how the account is. Once it can be, the page doesn't go on saying that it went wrong
        FakeNAS.there.value[home]?.loses = ["/api/accounts/4", "/api/health"]
        form.draft.lastDay = "2027-01-31"
        await form.save(session)
        XCTAssertNotNil(form.trouble); XCTAssertTrue(form.isChanged)
        FakeNAS.there.value[home]?.loses = []
        await form.load(session)
        XCTAssertEqual(try there(4)?["ends_on"], "2027-01-31")
        XCTAssertFalse(form.isChanged); XCTAssertNil(form.trouble)
    }

    /// What's sent by itself has nothing in it of what's changed on the page and not saved, and loses none of it.
    func testWhatIsDoneAtOnceLeavesTheRestAlone() async throws {
        let session = try await opened(), (form, people) = try await opening(4, in: session)
        form.draft.add("Taxes")
        form.draft.rights.insert(.delete)
        form.draft.lastDay = "2027-06-30"
        let filled = form.draft.body(isNew: false)
        func check(_ what: String, _ body: J, _ said: String, _ line: UInt = #line) throws {
            XCTAssertEqual(sent(), [what: body], line: line)
            XCTAssertEqual(form.said?.words, said, line: line); XCTAssertNil(form.problem, line: line); XCTAssertNil(form.trouble, line: line)
            XCTAssertEqual(form.draft.body(isNew: false), filled, line: line); XCTAssertTrue(form.isChanged, line: line); XCTAssertFalse(form.isBusy, line: line)
            let now = try XCTUnwrap(try there(4), line: line)
            XCTAssertEqual([now["folders"], now["rights"], now["ends_on"]], [["Photos", "House"], ["add", "ask"], .null], line: line)
            FakeNAS.sent.value = []
        }
        let isNamed = await form.change(names: Profile(name: " Mira Okafor ", login: " mira.o "), session)
        XCTAssertTrue(isNamed.done); XCTAssertNil(isNamed.why)
        try check("PUT /api/accounts/4", ["name": "mira.o", "display": "Mira Okafor"], "Saved")
        XCTAssertEqual(form.who, "Mira Okafor"); XCTAssertEqual(people.all.value?.first { $0.id == 4 }?.name, "mira.o")
        let isSet = await form.set(password: secret, session)
        XCTAssertTrue(isSet.done)
        try check("PUT /api/accounts/4", ["password": .s(secret)], "Password set")
        for (what, value) in [("blur", "blur"), ("hide", "hide"), ("", .null)] as [(String, J)] {
            await form.fix(sensitive: what, session)
            try check("PUT /api/accounts/4/prefs", ["locked": ["photos.sensitive": value]], "Saved")
            XCTAssertEqual(form.now.value?.sensitive, what); XCTAssertEqual(form.sensitive, what)
        }
        await form.turn(on: false, session)
        try check("PUT /api/accounts/4", ["disabled": true], "Turned off")
        XCTAssertEqual(form.now.value?.account?.disabled, true)
        await form.turn(on: true, session)
        try check("PUT /api/accounts/4", ["disabled": false], "Turned on")
        XCTAssertEqual(form.now.value?.account?.twofa, true)
        await form.endTwoStep(session)
        try check("PUT /api/accounts/4", ["twofa": false], "Two-step sign-in is off for them")
        XCTAssertEqual(form.now.value?.account?.twofa, false); XCTAssertEqual(form.now.value?.signIns.count, 2)
        await form.signOut(session)
        try check("POST /api/accounts/4/signout", [:], "Signed out")
        XCTAssertEqual(form.now.value?.signIns.count, 0)
    }

    /// An empty name to be called by is the one they sign in with.
    func testTheirNamesAsTheNASKeepsThem() async throws {
        let session = try await opened(), (form, _) = try await opening(4, in: session)
        for (name, login, body) in [("mira", "mira", ["name": "mira", "display": ""]), ("", "mira", ["name": "mira", "display": ""])] as [(String, String, J)] {
            FakeNAS.sent.value = []
            let how = await form.change(names: Profile(name: name, login: login), session)
            XCTAssertTrue(how.done)
            XCTAssertEqual(sent(), ["PUT /api/accounts/4": body])
            XCTAssertEqual(form.who, "mira")
        }
        // One that somebody else has is refused, and all is as it was
        let how = await form.change(names: Profile(name: "Mira", login: "Kim"), session)
        XCTAssertFalse(how.done); XCTAssertEqual(how.why, "There's already an account with that name"); XCTAssertEqual(form.account?.name, "mira")
    }

    /// The account has its new name, and its folder is to follow: the NAS says so with a no, and the page and the list have to know the name.
    func testANoCanHaveChangedSomething() async throws {
        let session = try await opened(), (form, people) = try await opening(4, in: session)
        FakeNAS.there.value[home]?.isStuck = true
        let how = await form.change(names: Profile(name: "Mira", login: "mira.o"), session)
        XCTAssertFalse(how.done)
        XCTAssertEqual(how.why, "The account is mira.o now, but its folder Users/mira couldn't be renamed on the NAS yet (Permission denied). Nasby goes on trying.")
        XCTAssertNil(form.said)
        XCTAssertEqual(form.account?.name, "mira.o"); XCTAssertEqual(people.all.value?.first { $0.id == 4 }?.name, "mira.o")
    }

    func testWhatCouldntBeDoneAtOnceIsSaid() async throws {
        let session = try await opened(), (form, people) = try await opening(4, in: session)
        FakeNAS.there.value[home]?.refuses = ["/api/accounts/4": (409, "Not today"), "/api/accounts/4/signout": (409, "Not today"), "/api/accounts/4/prefs": (409, "Not today")]
        for work in [{ await form.turn(on: false, $0) }, { await form.endTwoStep($0) }, { await form.signOut($0) }, { await form.fix(sensitive: "hide", $0) },
                     { _ = await form.delete($0) }] as [@MainActor (Session) async -> Void] {
            form.problem = nil
            await work(session)
            XCTAssertEqual(form.problem, "Not today"); XCTAssertNil(form.said); XCTAssertNil(people.said)
        }
        let how = await form.set(password: secret, session)
        XCTAssertFalse(how.done); XCTAssertEqual(how.why, "Not today")
        XCTAssertEqual(form.now.value?.account?.disabled, false); XCTAssertNotNil(try there(4))
    }

    func testDeletingIsTheEndOfThePage() async throws {
        let session = try await opened(), (form, people) = try await opening(4, in: session)
        let isGone = await form.delete(session)
        XCTAssertTrue(isGone)
        XCTAssertEqual(sent(), ["DELETE /api/accounts/4": [:]])
        XCTAssertEqual(people.said?.words, "Account deleted"); XCTAssertEqual(people.all.value?.map(\.id), [2, 3]); XCTAssertNil(form.problem)
    }

    /// Somebody else deleted the account while its page was open here. Nothing is sent for it any more.
    func testSomebodyWhoIsGoneIsntSaved() async throws {
        let session = try await opened(), (form, people) = try await opening(4, in: session)
        form.draft.rights.insert(.delete)
        try put(everybody.filter { $0["id"] != 4 })
        await form.save(session)
        XCTAssertEqual(sent(), [:]); XCTAssertNil(form.said)
        XCTAssertNotNil(form.now.value); XCTAssertNil(form.now.value?.account); XCTAssertEqual(form.who, "Mira")
        XCTAssertEqual(people.all.value?.map(\.id), [2, 3])
    }

    /// An Admin has somebody's page open, and isn't one any more. That's said in place of what was there, and it's no reason to sign out.
    func testWhoeverMayNotBeHereAnyMoreIsToldSo() async throws {
        let session = try await opened(as: FakeNAS.alex), (form, people) = try await opening(4, in: session)
        form.draft.rights.insert(.delete)
        FakeNAS.there.value[home]?.people["abc"] = FakeNAS.person("Alex", level: "editor")
        await form.save(session)
        XCTAssertEqual(sent(), [:])
        guard case .failed("Your account can't do that") = form.now else { return XCTFail("\(form.now)") }
        await people.load(session)
        guard case .failed("Your account can't do that") = people.all else { return XCTFail("\(people.all)") }
        XCTAssertEqual(session.phase, .signedIn)
    }

    /// What's on the NAS by the time it's saved is what counts, and not what the page read when it was opened.
    func testSavingGoesByHowTheAccountIsByThen() async throws {
        // The owner made them an Admin meanwhile, and that's not for another one to change
        var session = try await opened(as: FakeNAS.alex), (form, _) = try await opening(4, in: session)
        let asAdmin = everybody.map { $0["id"] == 4 ? $0.merging(["level": "admin", "rights": .strings(every), "folders": []]) { $1 } : $0 }
        form.draft.rights.insert(.delete)
        try put(asAdmin)
        await form.save(session)
        XCTAssertEqual(sent(), [:]); XCTAssertNil(form.said)
        XCTAssertEqual(form.now.value?.account.map { AccountForm.kind(of: $0, to: session.config?.me) }, .shut)

        // The owner is who can. What was chosen here holds, and all the folders of an Admin aren't part of it
        session = try await opened()
        (form, _) = try await opening(4, in: session)
        form.draft.choose(.editor)
        try put(asAdmin)
        await form.save(session)
        XCTAssertEqual(sent(), ["PUT /api/accounts/4": ["level": "editor", "rights": .strings(every), "folders": ["Photos", "House"], "everything": false, "ends_on": .null]])

        // A folder was taken from them on the web. It isn't given back by a switch that's saved here, and nothing is saved unseen
        session = try await opened()
        (form, _) = try await opening(4, in: session)
        form.draft.rights.insert(.delete)
        try put(everybody.map { $0["id"] == 4 ? $0.merging(["folders": ["Photos"], "ends_on": "2027-01-31"]) { $1 } : $0 })
        await form.save(session)
        XCTAssertEqual(sent(), [:]); XCTAssertNil(form.said)
        XCTAssertEqual(form.trouble, "This account was changed meanwhile, so nothing was saved. Look it over, then save again.")
        XCTAssertEqual(form.draft.folders, ["Photos"]); XCTAssertEqual(form.draft.lastDay, "2027-01-31"); XCTAssertTrue(form.draft.rights.contains(.delete))
        await form.save(session)
        XCTAssertNil(form.trouble); XCTAssertEqual(form.said?.words, "Saved")
        XCTAssertEqual(sent(), ["PUT /api/accounts/4": ["level": "contributor", "rights": ["add", "delete", "ask"], "folders": ["Photos"], "everything": false, "ends_on": "2027-01-31"]])
    }

    /// A switch chosen for some folders isn't saved on top of all of them, which somebody else gave meanwhile: it was never on the screen.
    func testNothingIsSavedThatWasNeverOnTheScreen() async throws {
        let session = try await opened(), (form, _) = try await opening(4, in: session)
        form.draft.rights.insert(.delete)
        try put(everybody.map { $0["id"] == 4 ? $0.merging(["folders": []]) { $1 } : $0 })
        await form.save(session)
        XCTAssertEqual(sent(), [:]); XCTAssertNil(form.said); XCTAssertNotNil(form.trouble)
        XCTAssertEqual(form.draft.everything, true); XCTAssertTrue(form.draft.rights.contains(.delete)); XCTAssertTrue(form.isChanged)
    }

    /// What stands on the page and asks, once it's there.
    private func question(over window: UIWindow, line: UInt = #line) async throws -> UIAlertController {
        func asking() -> UIAlertController? {
            var top = window.rootViewController
            while let over = top?.presentedViewController { top = over }
            return top as? UIAlertController
        }
        await until(line) { asking() != nil }
        return try XCTUnwrap(asking(), line: line)
    }

    /// The pages themselves ask, not only the words for it are there: before the yes the NAS is told nothing.
    func testThePageAsksBeforeItDoesWhatCantBeTakenBack() async throws {
        let session = try await opened(everybody.map { $0["id"] == 4 ? $0.merging(["twofa": true]) { $1 } : $0 })
        let (form, _) = try await opening(4, in: session)
        var window = try await page(AccountPage(form), of: session)
        await until { self.asked().contains("/api/accounts/4/sessions") && !form.isBusy }
        form.draft.choose(.admin)
        try await press("Save", in: window)
        var asks = try await question(over: window)
        XCTAssertEqual(asks.title, AccountQuestion.makeAdmin.words(about: form.who).question)
        XCTAssertTrue(asks.actions.contains { $0.title == "Make them an Admin" })
        try await Task.sleep(for: .milliseconds(400))
        XCTAssertEqual(sent(), [:])
        window.rootViewController = nil

        // Their two-step sign-in: the row that does it at once, the third under Save
        // A SwiftUI row can only be found and pressed the way VoiceOver does it, and a simulator where nothing has asked for
        // that yet tells nothing of its rows. It's asked for here, and put back as it was
        let accessibility = dlopen("/usr/lib/libAccessibility.dylib", RTLD_NOW)
        let isOn = unsafeBitCast(try XCTUnwrap(dlsym(accessibility, "_AXSAutomationEnabled")), to: (@convention(c) () -> Int32).self)
        let turn = unsafeBitCast(try XCTUnwrap(dlsym(accessibility, "_AXSSetAutomationEnabled")), to: (@convention(c) (Int32) -> Void).self)
        let was = isOn()
        turn(1)
        defer { turn(was) }
        // On a wide page the cards stand in two lists beside each other, so the row is looked for in both
        func lists(_ view: UIView) -> [UICollectionView] { (view as? UICollectionView).map { [$0] } ?? view.subviews.flatMap(lists) }
        window = try await page(AccountPage(form), of: session)
        await until { lists(window).contains { $0.numberOfSections > 0 } }
        try await Task.sleep(for: .milliseconds(400))
        // A list's row isn't chosen by code, so it's pressed the way VoiceOver does
        func element(_ one: NSObject) -> NSObject? {
            if one.accessibilityLabel == "Turn off their two-step sign-in" { return one }
            let below = (one.accessibilityElements as? [NSObject]) ?? (one as? UIView)?.subviews ?? []
            return below.lazy.compactMap(element).first
        }
        var row: NSObject?
        for list in lists(window) {
            for section in 0..<list.numberOfSections {
                for item in 0..<list.numberOfItems(inSection: section) where row == nil {
                    let at = IndexPath(item: item, section: section)
                    list.scrollToItem(at: at, at: .centeredVertically, animated: false)
                    try await Task.sleep(for: .milliseconds(50))
                    row = list.cellForItem(at: at).flatMap(element)
                }
            }
        }
        XCTAssertEqual(row?.accessibilityActivate(), true)
        asks = try await question(over: window)
        XCTAssertEqual(asks.title, "Turn off their two-step sign-in?")
        XCTAssertTrue(asks.actions.contains { $0.title == "Turn it off" })
        try await Task.sleep(for: .milliseconds(400))
        XCTAssertEqual(sent(), [:])
    }

    /// Before somebody becomes an Admin it's asked. One who is one already is only saved.
    func testWhatIsAskedInTheWebsWords() async throws {
        let session = try await opened()
        for (id, role, asks) in [(4, .admin, true), (4, .editor, false), (2, .admin, false), (2, .editor, false)] as [(Int, Level, Bool)] {
            let (form, _) = try await opening(id, in: session)
            form.draft.choose(role)
            XCTAssertEqual(form.makesAdmin, asks, "\(id) \(role)")
        }
        let new = AccountForm(of: nil, among: OtherPeople())
        XCTAssertFalse(new.makesAdmin)
        new.draft.choose(.admin)
        XCTAssertTrue(new.makesAdmin)

        func asked(_ what: AccountQuestion) -> String { [what.words(about: "Mira").question, what.words(about: "Mira").detail].joined(separator: " ") }
        XCTAssertEqual(asked(.makeAdmin), "Make Mira an Admin? They'll see everything, private folders included, and run Nasby with you.")
        XCTAssertEqual(asked(.turnOff), "Turn off Mira's account? They're signed out, and links they made stop working until you turn it on again. Nothing is deleted.")
        XCTAssertEqual(asked(.signOut), "Sign Mira out everywhere? They can sign in again.")
        XCTAssertEqual(asked(.endTwoStep), "Turn off their two-step sign-in? Do this when they lost their phone and their recovery codes. They then sign in with just the password.")
        XCTAssertEqual(asked(.delete), "Delete Mira's account? They're signed out everywhere, and the links they made stop working. Their files stay on the NAS.")
    }

    // ---------------------------------------------------------------- somebody new

    func testSomebodyNewIsMadeOnceAllIsChosen() async throws {
        let session = try await opened(), people = OtherPeople(), form = AccountForm(of: nil, among: people)
        await form.load(session)
        FakeNAS.asked.value = []
        XCTAssertFalse(form.isChanged)
        var isMade = await form.make(session)
        XCTAssertFalse(isMade); XCTAssertEqual(form.trouble, "Fill in their name"); XCTAssertEqual(asked(), [], "Nothing is asked of the NAS for that")

        form.draft.display = "Tax helper"
        form.draft.name = "kim"
        (form.draft.password, form.draft.everything) = (secret, false)
        form.draft.add("Documents")
        form.draft.choose(.viewer)
        form.draft.lastDay = "2027-01-31"
        XCTAssertTrue(form.isChanged)
        isMade = await form.make(session)
        XCTAssertFalse(isMade); XCTAssertEqual(form.trouble, "There's already an account with that name"); XCTAssertNil(people.said)
        XCTAssertEqual([form.draft.display, form.draft.password], ["Tax helper", secret], "All that was filled in stays")

        form.draft.name = "tax"
        FakeNAS.sent.value = []
        isMade = await form.make(session)
        XCTAssertTrue(isMade)
        XCTAssertEqual(sent(), ["POST /api/accounts": ["name": "tax", "display": "Tax helper", "password": .s(secret), "level": "viewer", "rights": ["ask"], "folders": ["Documents"],
                                                       "everything": false, "ends_on": "2027-01-31"]])
        XCTAssertEqual(people.said?.words, "Account made. Tax helper signs in as tax.")
        XCTAssertEqual(form.draft.password, "", "It's never shown again")
    }

    /// The NAS was put back to one without switches while the form was open. It would make an account that looks and never ends.
    func testNobodyIsMadeOnANASThatLostItsSwitches() async throws {
        let session = try await opened(), people = OtherPeople(), form = AccountForm(of: nil, among: people)
        form.draft.display = "Tax helper"
        (form.draft.password, form.draft.everything) = (secret, true)
        form.draft.choose(.viewer)
        form.draft.lastDay = "2027-01-31"
        let filled = form.draft
        FakeNAS.there.value[home]?.people["abc"] = FakeNAS.owner
        let isMade = await form.make(session)
        XCTAssertFalse(isMade); XCTAssertEqual(sent(), [:]); XCTAssertNil(people.said)
        XCTAssertEqual(form.trouble, "This NAS has an older Nasby now, so no account was made.")
        XCTAssertEqual(form.draft, filled)
    }

    /// Put back between that question and the account itself: it's there, without what was chosen, and that's said.
    func testAnAccountMadeWithoutWhatWasChosenIsSaidToBe() async throws {
        let session = try await opened(), people = OtherPeople(), form = AccountForm(of: nil, among: people)
        form.draft.display = "Tax helper"
        (form.draft.name, form.draft.password, form.draft.everything) = ("tax", secret, true)
        form.draft.choose(.viewer)
        FakeNAS.there.value[home]?.makesAsBefore = true
        let isMade = await form.make(session)
        XCTAssertFalse(isMade); XCTAssertNil(people.said); XCTAssertEqual(form.draft.password, "")
        XCTAssertEqual(form.trouble, "Account made, but without the role, switches and last day chosen here: this NAS has an older Nasby now. Look in the list.")
    }

    func testANewAccountWhoseAnswerIsLostIsntMadeTwice() async throws {
        let session = try await opened(), people = OtherPeople(), form = AccountForm(of: nil, among: people)
        form.draft.display = "Tax helper"
        (form.draft.password, form.draft.everything) = (secret, true)
        form.draft.choose(.viewer)
        FakeNAS.there.value[home]?.loses = ["/api/accounts"]
        let isMade = await form.make(session)
        XCTAssertFalse(isMade); XCTAssertNil(people.said)
        XCTAssertTrue(form.trouble?.hasSuffix(" It may have been made all the same: look in the list before you try again.") == true, form.trouble ?? "")
    }

    /// iOS is to offer neither one of this iPhone's own passwords nor a new one to keep here: they're somebody else's. With a name beside them it does that
    /// also for fields that don't say what they're for, so a password is typed on a page without one.
    func testAPasswordForSomebodyElseIsntKeptOnThisIPhone() async throws {
        let session = try await opened(), (form, _) = try await opening(4, in: session), new = AccountForm(of: nil, among: OtherPeople())
        for (page, titles) in [(AnyView(AccountPage(new)), ["Their name", "Name they sign in with"]), (AnyView(AccountPasswordView(form: new)), ["New password", "Type it again"]),
                               (AnyView(AccountPasswordView(form: form)), ["New password", "Type it again"]),
                               (AnyView(AccountNamesView(of: try XCTUnwrap(form.account), form: form)), ["Name shown", "Name they sign in with"])] {
            let window = try await self.page(page, of: session)
            await until { self.fields(window).count == titles.count }
            XCTAssertEqual(fields(window).map(\.textContentType), titles.map { _ in nil }, titles[0])
            XCTAssertEqual(fields(window).map(\.isSecureTextEntry), titles.map { $0.contains("assword") || $0 == "Type it again" }, titles[0])
        }
    }

    /// It's typed on a page of its own, and goes to the NAS with the rest of the account. What's wrong with it is said right there: the NAS would say so only
    /// once all the rest is filled in.
    func testAPasswordForSomebodyNewWaitsForTheRest() async throws {
        let session = try await opened(), new = AccountForm(of: nil, among: OtherPeople())
        FakeNAS.asked.value = []
        var how = await new.set(password: "Harbor-7", session)
        XCTAssertFalse(how.done); XCTAssertEqual(how.why, "4 more characters"); XCTAssertEqual(new.draft.password, "")
        how = await new.set(password: secret, session)
        XCTAssertTrue(how.done); XCTAssertNil(how.why); XCTAssertNil(new.said)
        XCTAssertEqual(asked(), [], "There's nobody yet to have it")
        XCTAssertEqual(new.draft.password, secret)
        XCTAssertTrue(new.isChanged, "It isn't left without a word")
    }

    /// The NAS is told it, in what's sent and not in an address, and nothing here has it afterwards.
    func testAPasswordForSomebodyElseIsKeptNowhere() async throws {
        FakeNAS.there.value = [home: nas(FakeNAS.sam)]
        try put(everybody)
        let app = FakeApp(for: self), session = await app.opened(), new = AccountForm(of: nil, among: OtherPeople()), later = "Copper-Kettle-73-Meadow"
        (new.draft.display, new.draft.name, new.draft.password, new.draft.everything) = ("Tax helper", "tax", secret, true)
        new.draft.choose(.viewer)
        FakeNAS.asked.value = []
        let isMade = await new.make(session), asked = FakeNAS.asked.value
        XCTAssertTrue(isMade)
        guard case .o(let made)? = sent()["POST /api/accounts"] else { return XCTFail("Nothing was sent") }
        XCTAssertEqual(made["password"], .s(secret))
        let (form, _) = try await opening(4, in: session), how = await form.set(password: later, session)
        XCTAssertTrue(how.done); XCTAssertEqual(sent(), ["PUT /api/accounts/4": ["password": .s(later)]])
        await app.files.last?.value         // what's left for the Files app is written by then
        for kept in [try XCTUnwrap(app.defaults.persistentDomain(forName: app.name)), UserDefaults.standard.dictionaryRepresentation()] {
            for word in [secret, later] { XCTAssertFalse(inWords(kept).contains(word), word) }
        }
        for one in asked + FakeNAS.asked.value { for word in [secret, later] { XCTAssertFalse((one.removingPercentEncoding ?? one).contains(word), one) } }
        var all = ""
        for one in [new, form] { dump(one.draft, to: &all) }
        XCTAssertTrue(all.contains("Tax helper"), "Something was looked through")
        for word in [secret, later] { XCTAssertFalse(all.contains(word), word) }
    }

    // ---------------------------------------------------------------- the rest of it

    /// Nobody's private folder is on offer, wherever the NAS keeps them.
    func testThePrivateFoldersArentAmongThoseToChooseFrom() async throws {
        for (homes, wanted) in [("Users", "Users"), ("Family/People", "Family/People"), ("", "Users")] {
            let session = try await opened(), (form, _) = try await opening(4, in: session)
            FakeNAS.there.value[home]?.homes = homes
            let found = await form.privateFolders(session)
            XCTAssertEqual(found.homes, wanted); XCTAssertNil(found.why); XCTAssertEqual(asked(), ["/api/settings"])
        }
        // An Admin has one of their own beside them
        var session = try await opened(as: FakeNAS.alex), (form, _) = try await opening(4, in: session)
        var found = await form.privateFolders(session)
        XCTAssertEqual(found.homes, "Users"); XCTAssertEqual(asked(), [])
        // It couldn't be had. Then none can be chosen, and it's said why
        session = try await opened()
        (form, _) = try await opening(4, in: session)
        FakeNAS.there.value[home]?.trouble = ["/api/settings"]
        found = await form.privateFolders(session)
        XCTAssertNil(found.homes); XCTAssertEqual(found.why, "Not just now")
    }

    /// In the largest text the cards of a page go under each other, an open iPhone's too, a word in a row stays whole and a long title has a shorter form.
    func testTheLargestTextHasRoomForItsWords() async throws {
        let session = try await opened()
        func height(_ view: some View, _ type: DynamicTypeSize, width: CGFloat) -> CGFloat {
            UIHostingController(rootView: view.dynamicTypeSize(type).environment(session)).sizeThatFits(in: CGSize(width: width, height: 4000)).height
        }
        // Two cards of 100: beside each other, or one under the other with the gap between
        let cards = FoldedCards(fits: true) { Color.clear.frame(height: 100); Color.clear.frame(height: 100) }
        XCTAssertEqual(height(cards, .large, width: 669), 100)
        XCTAssertEqual(height(cards, .accessibility5, width: 669), 200 + Space.gap)
        // The row as wide as it is in its card on a folded iPhone Duo and on an 18 Pro Max
        let row = InBrowserRow(title: "Passkeys", icon: "person.badge.key", detail: "", page: "me")
        for width: CGFloat in [330, 368] {
            XCTAssertEqual(height(row, .accessibility5, width: width), height(row, .accessibility5, width: 2000), "\(width) wide")
        }
        XCTAssertEqual(SettingPart.reset.heading(isLarge: false), "Password reset by email")
        XCTAssertEqual(SettingPart.reset.heading(isLarge: true), "Password reset")
    }

    /// In the largest text too a row is as high as what's in it: no word is cut at its edge.
    func testNoRowIsLowerThanItsWords() async throws {
        func list(_ view: UIView) -> UICollectionView? {
            if let one = view as? UICollectionView { return one }
            for below in view.subviews { if let one = list(below) { return one } }
            return nil
        }
        let session = try await opened(), (form, _) = try await opening(4, in: session), how = UIGraphicsImageRendererFormat()
        (how.scale, how.opaque, how.preferredRange) = (1, true, .standard)
        for (name, page) in [("Mira's page", AnyView(AccountPage(form))), ("Only some folders", AnyView(SomeFoldersView(form: form))), ("Role", AnyView(RoleView(form: form))),
                             ("Add someone", AnyView(AccountPage(AccountForm(of: nil, among: OtherPeople()))))] {
            let window = try await self.page(page.dynamicTypeSize(.accessibility5), of: session)
            window.traitOverrides.preferredContentSizeCategory = .accessibilityExtraExtraExtraLarge
            // As wide as this iPhone is, and high enough for many rows at once
            window.frame.size.height = 2400
            await until { (list(window)?.visibleCells.count ?? 0) > 1 }
            let all = try XCTUnwrap(list(window))
            var isEnd = false
            while !isEnd {
                try await Task.sleep(for: .milliseconds(600))
                let picture = UIGraphicsImageRenderer(bounds: window.bounds, format: how).image { _ in window.drawHierarchy(in: window.bounds, afterScreenUpdates: true) }
                let drawn = try XCTUnwrap(picture.cgImage), bytes = try XCTUnwrap(drawn.dataProvider?.data as Data?), size = drawn.bitsPerPixel / 8
                /// Nothing but the card at this height, between its round corners.
                func isPlain(_ y: CGFloat, in card: CGRect) -> Bool {
                    let row = Int(y) * drawn.bytesPerRow, across = Int(card.minX) + 48..<Int(card.maxX) - 48
                    return across.allSatisfy { x in (0..<3).allSatisfy { abs(Int(bytes[row + x * size + $0]) - Int(bytes[row + across.lowerBound * size + $0])) < 16 } }
                }
                for cell in all.visibleCells {
                    let at = cell.convert(cell.bounds, to: window)
                    guard at.minY > 130, at.maxY < window.bounds.height else { continue }
                    XCTAssertEqual([at.minY + 1, at.minY + 3, at.maxY - 5, at.maxY - 3].filter { !isPlain($0, in: at) }, [], "\(name), row \(all.indexPath(for: cell)?.description ?? "") at \(at)")
                }
                let end = all.contentSize.height - all.bounds.height + all.adjustedContentInset.bottom
                isEnd = all.contentOffset.y >= end - 1
                all.setContentOffset(CGPoint(x: 0, y: min(all.contentOffset.y + 1700, end)), animated: false)
            }
        }
    }

    /// A long list of people goes on where it was when the iPhone is opened and folded again, or turned.
    func testManyPeopleGoOnWhereTheyWere() async throws {
        let all = (10..<70).map { #"{"id": \#($0), "name": "p\#($0)", "display": "Person \#($0)", "role": "viewer", "level": "viewer", "rights": ["ask"], "folders": ["Photos"], "disabled": false}"# }
        FakeNAS.there.value = [home: nas(FakeNAS.sam)]
        FakeNAS.there.value[home]?.accounts = "[" + all.joined(separator: ", ") + "]"
        try await goesOnWhereItWas(OtherPeopleView(), of: await FakeApp(for: self).opened(), rows: all.count)
    }

    /// Which list there is goes by what the NAS says now: it may have been updated since the app was opened, or put back.
    func testTheListFollowsTheNAS() async throws {
        var session = try await opened()
        FakeNAS.there.value[home]?.people["abc"] = FakeNAS.owner
        FakeNAS.there.value[home]?.accounts = #"[{"id": 7, "name": "Ann", "role": "viewer", "folders": ["Photos"], "disabled": false}]"#
        _ = try await page(AccountsView(), of: session)
        await until { session.config?.me.hasSwitches == false }

        FakeNAS.there.value = [home: nas(FakeNAS.owner)]
        session = await FakeApp(for: self).opened()
        XCTAssertEqual(session.config?.me.hasSwitches, false)
        FakeNAS.there.value[home]?.people["abc"] = FakeNAS.sam
        try put(everybody)
        _ = try await page(AccountsView(), of: session)
        await until { session.config?.me.hasSwitches == true }
    }

    /// The app calls somebody by the name the list has, also where their options are changed. Their folder goes by the other one.
    func testTheirOptionsAreCalledAfterTheShownName() async throws {
        let session = try await opened(), client = FakeNAS.client(at: try XCTUnwrap(URL(string: home)), with: "abc")
        var account = mira
        account.display = "Mira Okafor"
        let theirs = AccountOptions(try await client.options(of: 4), of: account, session: session, client: client)
        XCTAssertEqual(theirs.me.home, "Users/mira")
        FakeNAS.there.value[home]?.refuses = ["/api/accounts/4/prefs": (409, "Not today")]
        theirs.choose("photos.group", "year")
        await until { session.optionTrouble != nil }
        XCTAssertEqual(session.optionTrouble, "Mira Okafor's options weren't changed. Not today")
    }

    func testWhatThePageSays() throws {
        XCTAssertEqual(String(AccountWords.admin(hasTwoStep: false).characters),
                       "Only for someone you fully trust. An Admin sees everything, other people's private folders included. They can't change your account, open locked folders, "
                           + "or download or restore a backup. Ask them to turn on two-step sign-in.")
        XCTAssertTrue(String(AccountWords.admin(hasTwoStep: true).characters).hasSuffix("or download or restore a backup."))
        XCTAssertEqual(AccountWords.under(.contributor, [.add, .ask]), "In their own private folder they can always add, change and delete.")
        XCTAssertEqual(AccountWords.under(.contributor, [.add, .ask, .delete]),
                       "Changed from what Contributor starts with. In their own private folder they can always add, change and delete.")
        var mira = mira
        XCTAssertEqual(AccountWords.signsIn(mira), "Signs in as mira · hasn't signed in yet")
        mira.lastLogin = .now
        XCTAssertEqual(AccountWords.signsIn(mira), "Signs in as mira · last today \(Date.now.asTime)")
        let day = try XCTUnwrap(Calendar.current.date(byAdding: .day, value: -7, to: .now))
        mira.lastLogin = day
        XCTAssertEqual(AccountWords.signsIn(mira), "Signs in as mira · last on \(AccountWords.day(day)) \(day.asTime)")
        XCTAssertEqual(Level.allCases.map(AccountWords.does), ["Opens and searches files. Changes nothing.", "Also adds files. Can't move or delete what's there.",
                                                              "Also organizes, edits, deletes and shares.",
                                                              "Runs Nasby with you: settings, accounts, backups, updates. Only you can give this role."])
        XCTAssertEqual(Right.allCases.map(AccountWords.name), ["Add files", "Organize and edit", "Delete", "Share", "Use Ask", "Open add-on pages"])
        XCTAssertEqual(Right.allCases.map(AccountWords.about),
                       ["Upload, scan, and send from a phone", "Rename, move, tag, edit documents, and answer Review", "Goes to the Trash, so it can be put back",
                        "Links that people without an account can open, and with others here", "Answers come only from files they can open", "Such as Taxes or Rentals"])
    }

    /// A day is picked with a tap in iOS's own calendar. Nothing is ticked that nobody picked, and for somebody new it begins today.
    func testTheLastDayIsPickedInACalendar() async throws {
        func find(_ view: UIView) -> UICalendarView? {
            if let one = view as? UICalendarView { return one }
            for below in view.subviews { if let one = find(below) { return one } }
            return nil
        }
        let session = try await opened(), (theirs, _) = try await opening(4, in: session)
        let today = Calendar.current.startOfDay(for: .now), before = try XCTUnwrap(Calendar.current.date(byAdding: .day, value: -30, to: today))
        for form in [AccountForm(of: nil, among: OtherPeople()), theirs] {
            let window = try await page(LastDayView(form: form), of: session)
            await until { find(window) != nil }
            let calendar = try XCTUnwrap(find(window)), choice = try XCTUnwrap(calendar.selectionBehavior as? UICalendarSelectionSingleDate)
            XCTAssertNil(choice.selectedDate)
            XCTAssertEqual(calendar.availableDateRange.start <= before, form.id != nil)
            XCTAssertTrue(calendar.availableDateRange.contains(today))
            let day = Calendar.current.dateComponents([.era, .year, .month, .day], from: today.addingTimeInterval(40 * 86400 + 43200))
            choice.setSelected(day, animated: false)
            choice.delegate?.dateSelection(choice, didSelectDate: day)
            XCTAssertEqual(form.draft.lastDay, Dates.dayText(try XCTUnwrap(Calendar.current.date(from: day))))
            // Tapped once more it isn't taken away: that's what "No end" is for
            XCTAssertNotNil(choice.delegate)
            choice.delegate?.dateSelection(choice, didSelectDate: nil)
            XCTAssertNotNil(form.draft.lastDay)
        }
        // One that's over stays as it is, and is shown
        theirs.draft.lastDay = "2026-05-06"
        let window = try await page(LastDayView(form: theirs), of: session)
        await until { find(window) != nil }
        let choice = try XCTUnwrap(find(window)?.selectionBehavior as? UICalendarSelectionSingleDate)
        XCTAssertEqual([choice.selectedDate?.year, choice.selectedDate?.month, choice.selectedDate?.day], [2026, 5, 6])
    }

    // ---------------------------------------------------------------- the steps

    /// What the NAS was told about the accounts since, by what was asked for.
    func sent() -> [String: J] { Dictionary(FakeNAS.sent.value.filter { $0.what.contains("/api/accounts") }.map { ($0.what, $0.body) }) { $1 } }

    /// A button in the bar at the top, once it can be tapped.
    func press(_ title: String, in window: UIWindow, line: UInt = #line) async throws {
        func bar(_ one: UIViewController?) -> UINavigationItem? {
            guard let one else { return nil }
            if let stack = one as? UINavigationController { return stack.topViewController?.navigationItem }
            for below in one.children { if let found = bar(below) { return found } }
            return nil
        }
        func button() -> UIBarButtonItem? {
            let item = bar(window.rootViewController)
            return ((item?.trailingItemGroups ?? []) + (item?.leadingItemGroups ?? [])).flatMap(\.barButtonItems).first { $0.title == title && $0.isEnabled }
        }
        await until(line) { button() != nil }
        let one = try XCTUnwrap(button(), line: line)
        if let action = one.primaryAction { action.performWithSender(nil, target: nil) } else {
            _ = UIApplication.shared.sendAction(try XCTUnwrap(one.action, line: line), to: one.target, from: one, for: nil)
        }
    }
}

extension FakeNAS.NAS {
    /// What whoever runs Nasby asks about the accounts and has done with them, by the rules of accounts.py. `path` is what follows "/api/accounts".
    mutating func manage(_ method: String, _ path: [String], _ body: J, isOwners: Bool) -> (status: Int, text: String) {
        typealias Row = [String: J]
        func json(_ what: some Encodable) -> String { String(decoding: (try? JSONEncoder().encode(what)) ?? Data(), as: UTF8.self) }
        func no(_ status: Int, _ why: String) -> (Int, String) { (status, json(["detail": why])) }
        var all = (try? JSONDecoder().decode([Row].self, from: Data(accounts.utf8))) ?? []
        defer { accounts = json(all) }
        guard case .o(let told) = body == .null ? [:] : body else { return no(400, "bad body") }
        let onlyOwners = no(403, "Only the owner can make an Admin, or change one")

        /// Why it can't be like this.
        func trouble(_ row: Row, new: Bool) -> (Int, String)? {
            if told["name"] != nil || new, !(1...40).contains(row["name"]?.text.count ?? 0) { return no(400, "Use a name of 1 to 40 letters, numbers, spaces, dots or dashes") }
            if all.contains(where: { $0["id"] != row["id"] && $0["name"]?.text.lowercased() == row["name"]?.text.lowercased() }) { return no(409, "There's already an account with that name") }
            if let secret = told["password"]?.text, secret.count < 12 { return no(400, "Use at least 12 characters") }
            if new, told["level"] != nil, told["folders"]?.list.isEmpty != false, told["everything"] != true { return no(400, "Say what the account may see: everything, or some folders") }
            if told["folders"]?.list.contains("Nowhere") == true { return no(400, "not a folder in Nasby: Nowhere") }
            return row["level"] == "admin" && !isOwners ? onlyOwners : nil
        }
        /// With what's sent of it. An older app sends the role and the newer the level.
        func with(_ changes: Row, _ row: Row) -> Row {
            var row = row.merging(changes.filter { !["password", "everything"].contains($0.key) }) { $1 }
            if row["display"] == row["name"] { row["display"] = "" }
            return row
        }

        guard let id = path.first.flatMap(Int.init) else {
            guard method == "POST" else { return (200, json(all)) }
            let empty: Row = ["display": "", "role": "viewer", "folders": [], "disabled": false, "ends_on": .null, "ended": false, "twofa": false, "signed_in": 0, "last_login": .null]
            var made = with(told, empty.merging(["id": .i((all.compactMap { $0["id"].map { Int($0.number) } }.max() ?? 1) + 1)]) { $1 })
            if let why = trouble(made, new: true) { return why }
            if makesAsBefore { (made["level"], made["rights"]) = (nil, nil) }
            all.append(made)
            return (200, json(made))
        }
        guard let at = all.firstIndex(where: { $0["id"] == .i(id) }) else { return method == "DELETE" ? (200, #"{"ok": true}"#) : no(404, "no such account") }
        guard isOwners || all[at]["level"] != "admin" else { return onlyOwners }
        let shown = all[at]["display"]?.text, name = all[at]["name"]?.text ?? ""
        switch (method, path.dropFirst().first) {
        case ("GET", "sessions"):
            let count = Int(all[at]["signed_in"]?.number ?? 0)
            return (200, json((0..<count).map { ["id": .s("\($0)"), "ip": "192.168.1.20", "agent": "Safari on Mac", "current": false] as Row }))
        case ("POST", "signout"):
            let count = all[at]["signed_in"] ?? 0
            all[at]["signed_in"] = 0
            return (200, json(["ended": count]))
        case (_, "prefs"):
            var fixed: Row = [:]
            if case .o(let now) = all[at]["fixed"] { fixed = now }
            if method == "PUT", case .o(let new) = told["locked"] {
                fixed = fixed.merging(new) { $1 }.filter { $0.value != .null }
                all[at]["fixed"] = .o(fixed)
            }
            return (200, json(["prefs": .o([:]), "defaults": .o([:]), "locked": .o(fixed), "name": .s(shown?.isEmpty == false ? shown ?? "" : name)] as Row))
        case ("DELETE", nil):
            all.remove(at: at)
            return (200, #"{"ok": true}"#)
        case ("PUT", nil):
            let changed = with(told, all[at])
            if let why = trouble(changed, new: false) { return why }
            all[at] = changed
            if let new = told["name"]?.text, new != name, isStuck {
                return no(409, "The account is \(new) now, but its folder \(homes)/\(name) couldn't be renamed on the NAS yet (Permission denied). Nasby goes on trying.")
            }
            return (200, json(changed))
        default: return no(404, "Not Found")
        }
    }
}
