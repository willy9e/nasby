import SwiftUI

// The NAS's own settings, laid out as the web app's Settings lays them out (app/web/src/settings.ts):
// the same pages under the same names, each with the same parts in the same order and the web's
// own words for every setting. What a page holds is written down here as data; the views below
// draw it.

/// One setting of the NAS, as a form shows it.
struct SettingField: Identifiable {
    enum Kind {
        /// One line of text, with what to show while it's empty.
        case text(String = "")
        /// Many lines of free text.
        case long(String = "")
        /// A whole number, from the least to the most the NAS takes for it. Up to `anyMore` where it has no most.
        case number(ClosedRange<Int>)
        /// 0 to 1 on the NAS, shown as a percentage: from the least to the most the web app offers.
        case percent(ClosedRange<Int>)
        case toggle
        /// Yes or no on the NAS, shown as the web app's words for each.
        case either(on: String, off: String)
        case choice([(String, String)])
        /// One per line, in a box about `lines` tall.
        case list(String = "", lines: Int = 3)
        case checks([(String, String)])
        case secret
        /// Not a setting: a line of small print among them. The label is the line.
        case words
    }

    /// The end of a range of numbers that has none on the NAS: nobody types a longer one.
    static let anyMore = 999_999_999

    var key: String
    var label: String
    var kind: Kind
    /// Shown only while another setting has one of these values.
    var when: (String, [String])?
    /// Small print under it, in the web app's words.
    var note: String
    /// Folded under "More options", as the web app folds it.
    var more: Bool
    /// The add-on it's for. Without that there is nothing for it to do, and it isn't shown.
    var addon: String?
    /// The same setting can be on a page twice under two names (a secret key, or a password).
    var id: String { "\(key)|\(label)" }

    init(_ key: String, _ label: String, _ kind: Kind = .text(), when: (String, [String])? = nil, note: String = "", more: Bool = false,
         addon: String? = nil) {
        self.key = key; self.label = label; self.kind = kind; self.when = when; self.note = note; self.more = more; self.addon = addon
    }
}

/// Settings under one heading: a card.
struct SettingBlock: Identifiable {
    /// What a card shows besides settings.
    enum Extra {
        /// A button that sends a test alert.
        case alertTest
        /// The weekly email as it would read now, and a button that sends one.
        case weekly
        /// The private link to Coming up as a calendar.
        case calendar
        /// The private link and YAML for Home Assistant.
        case homeAssistant
        /// A way to try the speech-to-text server, and how many recordings have a transcript so far.
        case transcripts
        /// How many photos have a description so far.
        case captions
        /// Which version is on the NAS, and a way to look for a newer one.
        case version
        /// The new one, and how installing it goes. The card is there only while there is something to tell.
        case newVersion
        /// The programs Nasby works with, and when they're fetched afresh.
        case tools
        /// Nasby's own restart.
        case restart
        /// A new name for an install from before. The card is there only while it has the old one.
        case rename
        /// Where new versions come from.
        case source
        /// A button that looks for Immich on the NAS itself and fills in its address, and one that tries the connection.
        case findImmich
        /// A way to try the mail server with what's typed.
        case mailTest

        /// Whether it shows something of the links and counts that the NAS keeps beside its settings.
        var showsAround: Bool {
            switch self {
            case .alertTest, .calendar, .homeAssistant, .transcripts, .captions: true
            default: false
            }
        }
        /// How much room the earlier versions that are kept take.
        case versionsRoom

        /// What a search in Settings brings its card up by, on a card without a setting to go to.
        var anchor: String { "extra|\(self)" }
    }

    var title: String
    var note: String
    var extra: Extra?
    var fields: [SettingField]
    var id: String { "\(title)|\(fields.first?.id ?? "")|\(extra?.anchor ?? "")" }
    /// Where a search that found the card's heading takes the page.
    var start: String? { fields.first { !$0.more }?.id ?? extra?.anchor }

    init(_ title: String = "", note: String = "", extra: Extra? = nil, fields: [SettingField] = []) {
        self.title = title; self.note = note; self.extra = extra; self.fields = fields
    }
}

/// A row that leads to one of the web app's Settings pages by its name there. Nearly all of them are pages of
/// this app as well (`withRoutes` names them); the web app's own opens for the few that aren't.
struct WebOnly: Identifiable {
    var title: String
    var icon: String
    var detail: String
    /// Its page in the web app: "settings/cloud".
    var page: String
    /// The page's name over it, when the row says more than fits there.
    var heading: String?
    /// The add-on it comes with. Without that, the row leads to where it's added.
    var addon: String?
    var id: String { page + title }
}

/// A part of one of the web app's Settings pages: "Inbox & email", on Connections.
struct SettingPart: Identifiable {
    /// The web app's own key for it.
    var id: String
    var title: String
    var icon: String
    /// The web app's line about it.
    var note = ""
    /// A shorter line for the list of parts, when the note runs to a paragraph.
    var brief: String?
    var blocks: [SettingBlock]
    /// Pages of this app that hold what the web app shows in this part, and what's there.
    var pages: [(Page, String)] = []
    var web: [WebOnly] = []
    /// The add-on the whole part comes with. A NAS without it has no such page: the part says so, and
    /// leads to where it's added.
    var addon: String?

    /// The page's title. In the largest text a long one is cut off in the bar, and `short` stands there.
    var short: String?
    func heading(isLarge: Bool) -> String { isLarge ? short ?? title : title }
}

/// One of the web app's Settings pages.
struct SettingGroup: Identifiable {
    var id: String
    /// What it's under in the list, as on the web.
    var heading: Heading
    var title: String
    var icon: String
    var note: String
    /// Empty for those whose pages are drawn by themselves: all under Access but Connections.
    var parts: [SettingPart] = []
    /// Pages of this app that the web app's page leads to, and what's there.
    var pages: [(Page, String)] = []
    var web: [WebOnly] = []

    enum Heading: String, CaseIterable {
        case files = "Files", access = "Access", system = "System"

        /// What it's called in the list of whoever is signed in. It holds other pages on a NAS with switches: see `withSwitches`.
        func title(for me: Me?) -> String { self == .access && me?.hasSwitches == true ? "Security" : rawValue }
    }

    /// What its row in the list says, on one line. `note` is the web app's own, longer.
    var brief: String {
        switch id {
        case "drives": "Indexed folders, rescans and the Trash."
        case "filing": "How files are sorted, and your rules."
        case "photos": "Immich, photos, music, movies and books."
        case "ai": "What Nasby recognizes, and the AI add-on."
        case "connections": "Inbox, calendars and remote access."
        case "people": "Accounts, and links that share."
        case "accounts": "Who else uses Nasby, and private folders."
        case "sharing": "Links to share or get files, and phones."
        case "security": title == "Activity" ? "Sign-ins and what happened." : "Password, sign-in and history."
        case "backups": "Backups, off-site copies and old versions."
        case "updates": "New versions of Nasby."
        default: note
        }
    }

    /// Those that were split up or renamed: where links to them go, from an older NAS or a newer one.
    static let old = ["general": "filing", "rules": "filing"]

    /// The web app's pages in the web app's order, as an older NAS has them. Its Personalize is the account's own options, which
    /// this app has in Settings, and how each browser looks: it isn't here.
    static let all: [SettingGroup] = [
        SettingGroup(id: "drives", heading: .files, title: "Drives & folders", icon: "internaldrive",
                     note: "Which volumes and folders Nasby indexes, how often it looks for new files, and when the Trash empties.",
                     parts: [.drives, .scanning, .trash]),
        SettingGroup(id: "filing", heading: .files, title: "Filing", icon: "folder.badge.gearshape",
                     note: "What Nasby should know about you, how it sorts files, and your filing rules.",
                     parts: [.welcome, .organize],
                     pages: [(.rules, "Your own filing rules for where things go."),
                             (.automations, "What Nasby does by itself when a file arrives.")]),
        SettingGroup(id: "photos", heading: .files, title: "Photos & media", icon: "photo.on.rectangle",
                     note: "Immich, your photo folders, music, movies and books.",
                     parts: [.immich, .photos, .music, .library]),
        SettingGroup(id: "ai", heading: .files, title: "AI", icon: "sparkles",
                     note: "What Nasby recognizes by itself, and the AI add-on.",
                     parts: [.smart, .ai]),
        SettingGroup(id: "connections", heading: .access, title: "Connections", icon: "point.3.connected.trianglepath.dotted",
                     note: "The inbox and email, calendars and other apps, cloud drives, and opening Nasby away from home.",
                     parts: [.inbox, .connect],
                     web: [WebOnly(title: "Cloud drives", icon: "icloud", detail: "Copy cloud drives onto the NAS.", page: "settings/cloud"),
                           WebOnly(title: "Remote access", icon: "globe", detail: "Open Nasby away from home, without opening ports on your router.",
                                   page: "remote", addon: "remote")]),
        SettingGroup(id: "people", heading: .access, title: "People & sharing", icon: "person.2",
                     note: "Accounts for family or friends, and links that share a file or folder with anyone."),
        SettingGroup(id: "security", heading: .access, title: "Security", icon: "lock.shield",
                     note: "Your password and how to reset it, two-step sign-in, passkeys, the browsers signed in, and everything that happened."),
        SettingGroup(id: "backups", heading: .system, title: "Backups", icon: "externaldrive.badge.timemachine",
                     note: "Nasby's own backups, off-site copies, the bit-rot check and earlier versions of documents.",
                     parts: [.backups, .offsite, .offfiles, .safety],
                     web: [WebOnly(title: "Move to a new NAS", icon: "shippingbox", detail: "Take everything Nasby knows to new hardware, or put a backup back.", page: "settings/move"),
                           WebOnly(title: "Settings file", icon: "doc.badge.gearshape", detail: "One file with your settings, filing rules, saved searches and playlists: to keep somewhere safe, or to load into a new or rebuilt Nasby.", page: "settings/cfgfile")]),
        SettingGroup(id: "updates", heading: .system, title: "Updates", icon: "arrow.down.circle",
                     note: "New versions of Nasby, and how often to look for them.",
                     parts: [.updates]),
    ]

    /// The same on a NAS with switches, in the order the web app has from 0.29.0 on. What's one's own (the password, two-step sign-in,
    /// passkeys) isn't in any of them: that's "Your account", above the list. The web has it with the others, on Accounts.
    static let withSwitches: [SettingGroup] = {
        let system = all.filter { $0.id == "connections" || $0.heading == .system }.map { group in
            var group = group
            group.heading = .system
            return group
        }
        return all.filter { $0.heading == .files } + [accounts, sharing, activity] + system
    }()

    static let accounts = SettingGroup(id: "accounts", heading: .access, title: "Accounts", icon: "person.2",
                                       note: "Everyone else who can use this Nasby, and where their private folders are.")
    static let sharing = SettingGroup(id: "sharing", heading: .access, title: "Sharing", icon: "square.and.arrow.up",
                                      note: "Links that share a file or folder with anyone, links for getting files from someone, and sending from your phone.")
    /// By the web's name for it, which it has kept from when it was Security: alerts lead there.
    static let activity = SettingGroup(id: "security", heading: .access, title: "Activity", icon: Page.activity.icon,
                                       note: "Who signed in and from where, and what happened in Nasby.")
}

extension SettingGroup {
    /// What whoever is signed in has of them. The owner has all, an Admin all but what's the owner's alone (OWNER_PARTS
    /// in settings.ts, and OWNER_KEYS on the NAS), any other account none. Until the NAS has said who this is, nothing
    /// is held back.
    static func shown(to me: Me?) -> [SettingGroup] {
        guard let me else { return all }
        guard me.runsIt else { return [] }
        guard me.hasSwitches else { return all }
        return withSwitches.map { group in
            var group = group
            group.parts = group.parts.compactMap { $0.shown(to: me) }
            if !me.owner { group.web.removeAll { $0.page == "settings/move" } }
            return group
        }
    }
}

extension SettingPart {
    /// Those that are the owner's alone.
    static let owners = ["reset", "offsite"]

    /// The rows it ends with. On a NAS with switches the page for the recovery address leads on to the account that sends the codes. That one
    /// has no way back to it there, or the two would lead to each other for ever.
    func web(for me: Me?) -> [WebOnly] { id == "reset" && me?.hasSwitches == true ? [] : web }

    /// The part as whoever is signed in has it: with switches in the words that are true there, and for an Admin without the owner's
    /// settings, and with a word about them where they were. Nil when all of it is the owner's.
    func shown(to me: Me?) -> SettingPart? {
        guard let me else { return self }
        guard me.owner || (me.runsIt && !Self.owners.contains(id)) else { return nil }
        guard me.hasSwitches else { return self }
        var part = id == "homes" ? .privateFolders : self
        part.web = part.web(for: me)
        part.blocks = part.blocks.compactMap { block in
            var block = block
            // Sending email goes by the settings of another page, which an Admin hasn't got
            block.note = block.note.replacingOccurrences(of: "account in Security, Password reset by email",
                                                         with: me.owner ? "account under Your account, If you forget your password" : "account the owner set up for resetting the password")
            guard !me.owner else { return block }
            block.note = block.note.replacingOccurrences(of: "go to your browsers", with: "go to the owner's browsers")
            block.fields.removeAll(where: \.isOwners)
            if block.extra == .mailTest { block.extra = nil }
            return block.fields.isEmpty && block.extra == nil ? nil : block
        }
        guard !me.owner else { return part }
        switch id {
        case "inbox":
            part.blocks.append(SettingBlock("Email import", fields: [
                SettingField("inbox_folder", "The owner sets this up: the codes for resetting the owner's password can go through the same account.", .words),
            ]))
        case "offfiles":
            part.blocks.insert(SettingBlock(fields: [
                SettingField("files_offsite", "The owner sets up Off-site copy first (where copies go, and a passphrase). Then choose folders here to send there too.",
                             .words, when: ("offsite_kind", [""])),
            ]), at: 0)
            part.web = [WebOnly(title: "Copy now", icon: "arrow.up.doc", detail: "And how last night's copy went.", page: "settings/offfiles", heading: "Off-site files")]
        default: break
        }
        return part
    }
}

extension SettingField {
    /// Only the owner may change it (OWNER_KEYS in setup.py): the owner's password can be reset with these, and
    /// everybody's app notifications go through the relay.
    var isOwners: Bool { key == "push_relay" || ["mail_", "smtp_", "offsite_"].contains { key.hasPrefix($0) } }
}

extension SettingPart {
    private static let s3: (String, [String]) = ("offsite_kind", ["s3"])
    private static let sftp: (String, [String]) = ("offsite_kind", ["sftp"])
    private static let offsiteOn: (String, [String]) = ("offsite_kind", ["s3", "sftp"])

    // ---------------------------------------------------------------- Filing, and AI

    static let welcome = SettingPart(id: "welcome", title: "About you", icon: "text.quote",
        note: "What Nasby should know about you and your files.", blocks: [
            SettingBlock("About your files", note: "Describe yourself and what's on this NAS. The AI add-on uses this to file things the way you think.", fields: [
                SettingField("about", "About your files", .long("e.g. Family NAS. Household bills, taxes, the kids' school papers, my small business's invoices, and family photos.")),
            ]),
        ])

    static let smart = SettingPart(id: "ai", title: "Smart features", icon: "wand.and.stars",
        note: "What Nasby recognizes by itself: what files are about, and who and what is in photos.", blocks: [
            SettingBlock(note: "These run on the NAS itself, on any processor, while nobody's using Nasby. Nothing leaves your network.", fields: [
                SettingField("faces", "Find faces in photos and group them by person", .toggle),
                SettingField("sensitive_check", "Check photos and videos for nudity", .toggle,
                             note: "So accounts can blur or hide them, in Photos' options. The AI add-on looks at each one once.", addon: "ai"),
            ]),
        ],
        pages: [(.people, "The faces found so far, by person.")],
        web: [WebOnly(title: "Search by meaning, photo search and tags", icon: "sparkle.magnifyingglass",
                      detail: "Each downloads a small model to the NAS first.", page: "settings/ai", heading: "Smart features")])

    /// The AI add-on's own page on the web, which this page of its Settings leads to.
    static let ai = SettingPart(id: "aiaddon", title: "AI add-on", icon: "sparkles",
        note: "Summaries, better details and filing, hard scans, and Ask. Nothing leaves your network.", blocks: [
            SettingBlock("On another computer (Ollama)", note: "Faster, and it can use a bigger model: a Mac with Apple Silicon or a PC with a graphics card works best. Install Ollama there and let it listen on your network.", fields: [
                SettingField("ollama_url", "Its address", .text("http://192.168.1.20:11434")),
            ]),
            SettingBlock("Models", fields: [
                SettingField("ollama_model", "For reading files and Ask"),
                SettingField("vision_model", "For scans and photos", .text("the same one")),
                SettingField("embed_model", "For search by meaning", note: "Not needed when it's on in Smart features."),
            ]),
            SettingBlock(fields: [
                SettingField("vision_mode", "Read scans and photos of documents with the AI",
                             .choice([("scans", "When normal text reading finds little"), ("off", "Never")])),
            ]),
        ],
        web: [WebOnly(title: "Run it on this NAS", icon: "server.rack",
                      detail: "Nasby downloads a small model and sets it up.", page: "ai", heading: "AI add-on")],
        addon: "ai")

    // ---------------------------------------------------------------- Drives & folders

    static let drives = SettingPart(id: "drives", title: "Volumes and folders", icon: "internaldrive",
        note: "Which volumes and folders Nasby indexes, and how the NAS's drives and RAID pools are doing.", blocks: [
            SettingBlock("Folders to leave out", note: "\(IndexedVolumesView.leavingOutWords) To skip names wherever they are (like node_modules), use Scanning.", fields: [
                SettingField("exclude_folders", "Folders Nasby doesn't index", .list("Downloads\nBackups/Old laptop"), note: "From the top of the main folder or a drive, like Backups/Old laptop."),
            ]),
            SettingBlock("Files that belong to apps", note: "Nothing on the disk changes. Photos and documents in an app's folder on the NAS stay, and so does any file whose details you've edited or that's in an album.", fields: [
                SettingField("app_files", "A Mac's Library folder in a backup, Python installs, hidden folders, the data of apps on the NAS",
                             .either(on: "Leave them out of search, tags and filing", off: "Index them like everything else")),
                SettingField("app_files_keep", "App folders to index anyway", .list("Backups/MacBook/Library")),
            ]),
        ],
        pages: [(.status, "How the NAS's drives are doing, and a check of them now."),
                (.pools, "The RAID arrays, the volumes on them and the drives in each.")],
        web: [WebOnly(title: "Drives and volumes", icon: "externaldrive", detail: "Which volumes Nasby indexes.", page: "settings/drives")])

    static let scanning = SettingPart(id: "scanning", title: "Scanning", icon: "doc.text.magnifyingglass",
        note: "How often Nasby looks for new files, how many it reads at once, and names to skip.", blocks: [
            SettingBlock(fields: [
                SettingField("exclude_patterns", "Skip files and folders with these names, wherever they are (* wildcards ok)", .list(),
                             note: "To leave out one particular folder, or a whole drive, use Volumes and folders."),
                SettingField("exclude_patterns", "Always left alone, as one piece: app libraries such as Lightroom catalogs and their previews, Apple Photos and Final Cut libraries, Capture One catalogs, .git and node_modules folders, and Time Machine backups. Moving a file inside one would break the app.",
                             .words, more: true),
                SettingField("scan_interval_min", "Look for new files every (minutes)", .number(5...SettingField.anyMore)),
                SettingField("extract_workers", "Files to read at once", .number(1...16)),
                SettingField("reader_rests", "The document reader (Tika) while there's nothing to read",
                             .either(on: "Stops, and starts again when a file needs it (saves memory; the first file waits half a minute)", off: "Always running"), more: true),
            ]),
        ])

    static let trash = SettingPart(id: "trashdays", title: "Trash", icon: "trash",
        note: "When things in the Trash are deleted for good.", blocks: [
            SettingBlock(fields: [
                SettingField("trash_days", "Empty the Trash of things older than (days; 0 keeps everything)", .number(0...3650)),
            ]),
        ],
        pages: [(.trash, "What's in it now.")])

    // ---------------------------------------------------------------- Photos & media, and Connections

    static let immich = SettingPart(id: "immich", title: "Immich", icon: "photo.on.rectangle",
        note: "Show your Immich library in Photos, Videos and Map.", blocks: [
            SettingBlock(note: "Optional. Shows your Immich photos on the Photos page.", extra: .findImmich, fields: [
                SettingField("immich_url", "Address Nasby uses to reach it", .text("http://host.docker.internal:2283")),
                SettingField("immich_public_url", "Address you open in your browser (for links)", .text("http://{nas}:2283")),
                SettingField("immich_api_key", "API key", .secret, note: "In Immich: profile icon, Account Settings, API Keys, New API Key."),
            ]),
        ])

    static let photos = SettingPart(id: "photoset", title: "Photos and videos", icon: "photo",
        note: "Where your photos are, and how they show.", blocks: [
            SettingBlock(fields: [
                SettingField("photo_folders", "Photo folders (not read as documents)", .list()),
                SettingField("photo_text", "Words in photos", .either(on: "Read them, so search finds receipts and signs you photographed", off: "Don't")),
                SettingField("media_tabs", "Show them as",
                             .choice([("separate", "Separate Photos and Videos tabs"), ("together", "One Photos tab with both (filter with All / Photos / Videos)")])),
            ]),
        ])

    static let inbox = SettingPart(id: "inbox", title: "Inbox & email", icon: "tray.and.arrow.down",
        note: "A drop folder, scans to searchable PDFs, and attachments from email.", blocks: [
            SettingBlock(note: "Drop anything into the inbox folder: scans from your scanner, phone photos of receipts, downloads. Nasby reads it, suggests where it belongs in Review, and turns scans into searchable PDFs.", fields: [
                SettingField("inbox_folder", "Inbox folder (inside your NAS folder)", .text("Inbox"), note: "Leave blank to turn the inbox off. Created if it doesn't exist."),
                SettingField("ocr_inbox", "Turn scans into searchable PDFs", .either(on: "Yes (original kept in _originals)", off: "No")),
                SettingField("ocr_lang", "Language of scans", .text("eng"), more: true),
                SettingField("auto_file", "File inbox items without asking", .either(on: "Yes, when Nasby is sure enough", off: "No, wait for me in Review")),
                SettingField("auto_file_min", "…when it's at least", .percent(75...99), when: ("auto_file", ["true"])),
            ]),
            SettingBlock("Email import", note: "Saves attachments (bills, statements, receipts) from your email into the inbox. Gmail: imap.gmail.com with an app password. iCloud: imap.mail.me.com with an app-specific password. Email is never deleted.", extra: .mailTest, fields: [
                SettingField("mail_enabled", "Import email attachments", .toggle),
                SettingField("mail_host", "Mail server (IMAP)", .text("imap.gmail.com")),
                SettingField("mail_port", "Port", .number(1...65535), more: true),
                SettingField("mail_user", "Email address / username"),
                SettingField("mail_password", "App password", .secret),
                SettingField("mail_folder", "Mail folder to read", .text("INBOX"), more: true),
                SettingField("mail_only_unread", "Which emails", .either(on: "Unread only", off: "Everything from the last 30 days"), more: true),
                SettingField("mail_from", "Only from these senders (optional)", .list("power-company.com\nstatements@bank.com\nduke"),
                             note: "Addresses, domains, or a word in the address. Matched against the sender's address, not their name, and only when your mail provider has verified the sender, so a fake look-alike can't get attachments in.", more: true),
                SettingField("mail_after", "After importing an email", .choice([("read", "Mark it as read"), ("move", "Move it to a folder"), ("none", "Leave it alone")]), more: true),
                SettingField("mail_move_to", "Folder to move it to", .text("Nasby"), when: ("mail_after", ["move"]), more: true),
                SettingField("mail_interval_min", "Check every (minutes)", .number(2...SettingField.anyMore), more: true),
            ]),
        ])

    static let alerts = SettingPart(id: "alerts", title: "Alerts", icon: "bell",
        note: "Notifications on your phone or anywhere else.", blocks: [
            SettingBlock(note: "Alerts go to your browsers and phones that have notifications on, and to what's filled in here, with one short summary a day. Nothing is sent when there's nothing to say.", fields: [
                SettingField("notify_provider", "Another service for alerts",
                             .choice([("off", "Off"), ("ntfy", "ntfy (free phone app)"), ("pushover", "Pushover"), ("telegram", "Telegram"), ("webhook", "Webhook (Home Assistant, Discord, …)")])),
                SettingField("notify_provider", "Free, no account needed. Install the ntfy app on your phone, subscribe to a hard-to-guess topic name, and put https://ntfy.sh/that-topic below (or your own ntfy server).",
                             .words, when: ("notify_provider", ["ntfy"])),
                SettingField("notify_provider", "Create an application at pushover.net. Its API token goes in Token; your user key goes in User / chat.",
                             .words, when: ("notify_provider", ["pushover"])),
                SettingField("notify_provider", "Message @BotFather in Telegram to create a bot and get its token. Send your bot a message, then put your chat id in User / chat (message @userinfobot to see it).",
                             .words, when: ("notify_provider", ["telegram"])),
                SettingField("notify_provider", "Nasby POSTs JSON {title, message, event, url} to this address. A Home Assistant webhook automation works well here.",
                             .words, when: ("notify_provider", ["webhook"])),
                SettingField("notify_url", "Topic or webhook URL", .text("https://ntfy.sh/my-nas-8f3k2"), when: ("notify_provider", ["ntfy", "webhook"])),
                SettingField("notify_token", "Token / API key", .secret, when: ("notify_provider", ["ntfy", "pushover", "telegram"])),
                SettingField("notify_user", "User key / chat id", when: ("notify_provider", ["pushover", "telegram"])),
            ]),
            SettingBlock("Also send the same alerts to", note: "Any you fill in get every alert too, besides the one above: on two phones, say, or on your phone and by email. Email is sent with the account in Security, Password reset by email.", fields: [
                SettingField("ntfy_url", "ntfy topic URL", .text("https://ntfy.sh/my-nas-8f3k2")),
                SettingField("ntfy_token", "ntfy access token (if the topic has one)", .secret),
                SettingField("pushover_token", "Pushover application token", .secret),
                SettingField("pushover_user", "Pushover user key", .secret),
                SettingField("notify_email", "Email address", .text("you@example.com")),
            ]),
            SettingBlock("Tell me about", fields: [
                SettingField("notify_events", "Tell me about", .checks([
                    ("due", "Things coming due"), ("review", "Files waiting in Review or the inbox"), ("backup", "Trouble with backups: one is overdue, didn't go off-site, or can't be restored"),
                    ("disk", "Trouble with the disks: almost full, a drive that's failing, damaged files, or many files changed at once"),
                    ("update", "A Nasby update is out"),
                    ("signin", "Someone signs in from a new browser, or keeps typing a wrong password"),
                ])),
            ]),
            SettingBlock(extra: .alertTest, fields: [
                SettingField("notify_digest_hour", "Daily summary at (hour, 0–23, NAS time)", .number(0...23)),
                SettingField("notify_due_days", "“Coming due” means within (days)", .number(1...90)),
                SettingField("nasby_url", "Address you open Nasby at (for tap-to-open links)", .text("{address}")),
                SettingField("push_relay", "Relay for the iPhone and iPad app", .text("https://push.nasby.app"),
                             note: "Passes the app's notifications to Apple and can't read them. Leave empty and the app gets none, and nothing goes there."),
            ]),
            SettingBlock("Weekly email", note: "Monday morning: new files, what got filed, what's waiting in Review, what's coming up in the next two weeks, backups, drives and free space. It's sent with the email account in Security, Password reset by email.", extra: .weekly, fields: [
                SettingField("weekly_email", "Send me the weekly email", .toggle),
                SettingField("weekly_email_to", "Send it to", .text("Leave blank for the recovery address"), when: ("weekly_email", ["true"])),
            ]),
        ])

    static let connect = SettingPart(id: "connect", title: "Calendars and other apps", icon: "app.connected.to.app.below.fill",
        note: "Calendars, Home Assistant, transcripts and photo descriptions.", blocks: [
            SettingBlock("Calendar feed", note: "Everything in Coming up (lease ends, renewals, bills due) as a calendar you subscribe to. On an iPhone or Mac: Settings, Calendar, Accounts, Add Subscribed Calendar. Google Calendar: Other calendars, From URL. The link is private: anyone who has it can see these dates.", extra: .calendar),
            SettingBlock("Home Assistant", note: "Adds sensors for Review, the inbox, things due, disk space and overdue backups. Paste the YAML into configuration.yaml and restart Home Assistant. For instant events, point Alerts at a Home Assistant webhook.", extra: .homeAssistant),
            SettingBlock("Speech to text", note: "Voice memos, recorded calls and (optionally) videos get a transcript you can search and ask about. Use any OpenAI-compatible speech-to-text server, for example speaches or whisper.cpp's server on a computer with a good CPU or GPU, or OpenAI itself. Music is skipped.", extra: .transcripts, fields: [
                SettingField("transcribe_url", "Server address (ending in /v1)", .text("http://192.168.1.20:8000/v1")),
                SettingField("transcribe_model", "Model", .text("whisper-1")),
                SettingField("transcribe_key", "API key (if the server needs one)", .secret),
                SettingField("transcribe_scope", "Transcribe", .choice([("audio", "Audio recordings"), ("audio+video", "Audio and videos (not in photo folders)"), ("off", "Nothing")])),
                SettingField("transcribe_max_min", "Longest recording to transcribe (minutes)", .number(1...600)),
            ]),
            SettingBlock("Photo descriptions", note: "Your vision model writes a sentence about each Immich photo (“water stain on a ceiling near a light fixture”), so you can find photos by what's in them. Descriptions are kept in Nasby; Immich isn't changed. It works newest first, a few at a time, when the AI is free.", extra: .captions, fields: [
                SettingField("photo_captions", "Describe photos", .toggle),
            ]),
        ])

    // ---------------------------------------------------------------- Filing

    static let organize = SettingPart(id: "organize", title: "Organizing", icon: "folder.badge.gearshape",
        note: "Where things go, and how sure to be.", blocks: [
            SettingBlock(fields: [
                SettingField("categories", "Categories", .list(lines: 8)),
                SettingField("suggest_min_confidence", "Only suggest moves when it's at least", .percent(50...98)),
                SettingField("tidy_names", "Tidy names", .either(on: "Suggest names like “2026-03 Duke Energy bill.pdf” for scan0001.pdf and the like", off: "Leave names alone"),
                             note: "New names go to Review like moves: nothing is renamed until you approve it."),
            ]),
        ])

    static let music = SettingPart(id: "music", title: "Music & audio", icon: "music.note",
        note: "A Music page, and where music and recordings get filed.", blocks: [
            SettingBlock(note: "Tagged music is filed in the music folder as Artist/Album/01 Title.mp3, using the artist, album, track number and title in the file. Audio with no tags (voice memos, recordings) goes to the recordings folder by year. Files already in the music folder, or in iTunes or Apple Music's library, are never moved, and nothing moves until you approve it in Review.", fields: [
                SettingField("music_menu", "Music page", .either(on: "Show Music in the menu", off: "Hide it")),
                SettingField("music_organize", "File music and recordings", .either(on: "Suggest where they go, in Review", off: "Leave audio files alone")),
                SettingField("music_folder", "Music folder", .text("Music")),
                SettingField("recordings_folder", "Recordings folder", .text("Audio/Recordings")),
            ]),
        ])

    static let library = SettingPart(id: "library", title: "Movies & books", icon: "books.vertical",
        note: "Movies, TV, books and audiobooks: which folders they're in, and where posters come from.", blocks: [
            SettingBlock(fields: [
                SettingField("library_menu", "Movies & books page", .either(on: "Show Movies & books in the menu", off: "Hide it")),
                SettingField("movies_organize", "Movies and TV shows in other folders",
                             .either(on: "Find them and suggest where they go, in Review", off: "Leave them alone")),
            ]),
            SettingBlock(note: "Leave these empty to find folders by their usual names. Nothing is moved.", fields: [
                SettingField("movie_folders", "Movies", .list("Any folder named Movies or Films", lines: 2)),
                SettingField("tv_folders", "TV shows", .list("Any folder named TV Shows, TV or Series", lines: 2)),
                SettingField("book_folders", "Books and comics (PDFs count only in here)", .list("Any folder named Books or Comics", lines: 2)),
                SettingField("audiobook_folders", "Audiobooks", .list("Any folder named Audiobooks", lines: 2)),
            ]),
            SettingBlock(note: "Posters: the key is free from themoviedb.org. Only a movie's or show's title and year are sent. Without a key, Nasby uses posters and .nfo files beside your videos (Jellyfin, Plex and Kodi can save them), or a frame of the video. This product uses TMDB and the TMDB APIs but is not endorsed, certified, or otherwise approved by TMDB.", fields: [
                SettingField("tmdb_key", "TMDB key, for posters and descriptions (optional)", .secret),
                SettingField("video_hw", "Converting videos that can't be played as they are",
                             .either(on: "On the graphics chip when there is one (faster)", off: "Always on the processor"), more: true),
            ]),
        ])

    // ---------------------------------------------------------------- Security, People & sharing

    static let reset = SettingPart(id: "reset", title: "Password reset by email", icon: "envelope",
        note: "If you forget your password, “Forgot password?” on the sign-in page emails a one-time code to your recovery address. Every browser is signed out after a reset, and you're told by email.", blocks: [
            SettingBlock("Sending email", note: "Any email account can send the codes. Gmail, iCloud and Outlook need an app password, not your normal one. Blank fields use your email-import account, when there is one. To send from your own domain with Cloudflare, use server smtp.mx.cloudflare.net, port 465, user name api_token, an API token as the password, and fill in Send as.", fields: [
                SettingField("smtp_host", "Server", .text("smtp.gmail.com")),
                SettingField("smtp_port", "Port", .number(1...65535)),
                SettingField("smtp_user", "User name", .text("you@gmail.com")),
                SettingField("smtp_password", "App password", .secret),
                SettingField("smtp_from", "Send as (optional)", .text("same as the user name")),
            ]),
        ],
        web: [WebOnly(title: "Recovery email address", icon: "at", detail: "Where the codes go. It's confirmed with a code sent to it.", page: "settings/reset")], short: "Password reset")

    static let homes = SettingPart(id: "homes", title: "Home folders", icon: "house",
        note: "Each account has its own folder in the folder that's set here (for example Users/Ann). Other accounts can't see what's in it anywhere in Nasby; you, the owner, can see everything. Everything outside it is shared as each account's access allows.", blocks: [
            SettingBlock(fields: [
                SettingField("homes_folder", "Folder for everyone's home folders", .text("Users")),
            ]),
        ])

    /// The same setting on a NAS with switches, in the words the web app has for it from 0.29.0 on. There can be Admins, and they see into them as well.
    static let privateFolders = SettingPart(id: "homes", title: "Private folders", icon: "house",
        note: "Each person has a private folder in the folder that's set here (for example Users/Ann). Other people can't see what's in it anywhere in Nasby; the owner and Admins can.", blocks: [
            SettingBlock(fields: [
                SettingField("homes_folder", "Folder they're kept in", .text("Users")),
            ]),
        ])

    // ---------------------------------------------------------------- Updates

    static let updates = SettingPart(id: "updates", title: "Updates", icon: "arrow.down.circle",
        note: "New versions of Nasby, and how often to look for them.", blocks: [
            SettingBlock(extra: .version),
            SettingBlock(extra: .newVersion),
            SettingBlock(note: "Nasby only tells you about a new version; nothing installs until you \(ThisDevice.tap) Update now.", fields: [
                SettingField("update_check", "Check for updates automatically",
                             .choice([("daily", "Once a day"), ("weekly", "Once a week"), ("monthly", "Once a month"), ("off", "Never (only when I \(ThisDevice.tap) Check now)")])),
            ]),
            SettingBlock("System tools", note: "The programs Nasby uses inside its containers (ffmpeg, LibreOffice, Ghostscript and others) get their security fixes by being fetched again. The new ones are tried first; if anything's wrong, Nasby keeps the ones it has. Nasby is away for under a minute.", extra: .tools),
            SettingBlock("Restart", note: "Restarts Nasby itself: its pages, the background worker and the inbox. Your files, the database and other apps on the NAS aren't touched. It takes about half a minute, and whatever was being read carries on afterwards.", extra: .restart),
            // (no heading of its own, or a search would find it on a NAS where there's nothing to rename)
            SettingBlock(extra: .rename),
            SettingBlock("Update source", extra: .source, fields: [
                SettingField("github_token", "GitHub token (needed for a private repo)", .secret,
                             note: "On GitHub: Settings, Developer settings, Fine-grained tokens, Generate. Repository access: only this repo. Permissions: Contents, Read-only."),
            ]),
        ])

    // ---------------------------------------------------------------- Backups

    static let backups = SettingPart(id: "backups", title: "Backups", icon: "clock.arrow.circlepath",
        note: "Nasby's own backups: how the latest one went, and when one counts as overdue.", blocks: [
            SettingBlock(note: "Where backups go (BACKUP_DIR), when they run (BACKUP_HOUR), how many are kept (BACKUP_KEEP) and how often one is test-restored (BACKUP_VERIFY_DAYS) are set in .env on the NAS. Run install.sh again after changing them.", fields: [
                SettingField("backup_warn_days", "Flag scheduled backups older than (days)", .number(1...90)),
            ]),
        ],
        pages: [(.status, "How the latest backup went, and a way to run or test one now.")])

    static let offsite = SettingPart(id: "offsite", title: "Off-site copy", icon: "externaldrive.badge.icloud",
        note: "Also send each night's backup somewhere that isn't this NAS, so a fire, theft or a failed array doesn't take the backups with it. Everything is encrypted with your passphrase before it leaves, so the storage company can't read it.",
        brief: "Also send each night's backup somewhere that isn't this NAS, encrypted before it leaves.", blocks: [
            SettingBlock(fields: [
                SettingField("offsite_kind", "Send backups to",
                             .choice([("", "Nowhere (off)"), ("s3", "S3-compatible storage (Backblaze B2, Wasabi, Amazon S3, Cloudflare R2, MinIO)"), ("sftp", "Another computer or NAS over SFTP")])),
            ]),
            SettingBlock(note: "Make a bucket just for this, and a key that can only reach that bucket.", fields: [
                SettingField("offsite_endpoint", "Endpoint", .text("s3.us-west-004.backblazeb2.com"), when: s3),
                SettingField("offsite_region", "Region (if it asks)", .text("us-west-004"), when: s3),
                SettingField("offsite_bucket", "Bucket", .text("my-nasby-backups"), when: s3),
                SettingField("offsite_path", "Folder in the bucket", .text("nasby"), when: s3),
                SettingField("offsite_key_id", "Key ID", .text("keyID / access key"), when: s3),
                SettingField("offsite_secret", "Secret key", .secret, when: s3),
            ]),
            SettingBlock(note: "Another NAS at a friend's or family member's house works well, reached over Tailscale.", fields: [
                SettingField("offsite_host", "Computer or NAS", .text("parents-nas.tailnet.ts.net"), when: sftp),
                SettingField("offsite_port", "Port", .number(1...65535), when: sftp),
                SettingField("offsite_user", "User name", .text("backup"), when: sftp),
                SettingField("offsite_secret", "Password", .secret, when: sftp),
                SettingField("offsite_path", "Folder there", .text("nasby-backups"), when: sftp),
            ]),
            SettingBlock(note: "Without the passphrase, the copies can't be opened, by anyone, you included. Save it in your password manager now.", fields: [
                SettingField("offsite_passphrase", "Encryption passphrase (10+ characters)", .secret, when: offsiteOn),
                SettingField("offsite_keep", "Copies to keep there", .number(1...365), when: offsiteOn),
            ]),
        ],
        web: [WebOnly(title: "Test it, or send the newest backup now", icon: "paperplane", detail: "And how last night's copy went.", page: "settings/offsite", heading: "Off-site backup")])

    static let offfiles = SettingPart(id: "offfiles", title: "Your files off-site", icon: "arrow.up.doc",
        note: "Send the folders you choose there too, every night, encrypted with the same passphrase. File and folder names are encrypted as well. Changed and deleted files are kept as they were for the days you set, so one you changed by mistake, or ransomware got to, can be put back.",
        brief: "Send the folders you choose there too, every night.", blocks: [
            SettingBlock(fields: [
                SettingField("offsite_kind", "Set up Off-site copy first (where copies go, and a passphrase). Then choose folders here to send there too.",
                             .words, when: ("offsite_kind", [""])),
            ]),
            SettingBlock(note: "The first copy sends everything and can take a long time; after that only what changed goes, at night. Storage companies charge for what's stored: check your plan.", fields: [
                SettingField("files_offsite", "Folders to copy", .list("Documents\nPhotos/Family"), when: offsiteOn),
                SettingField("files_offsite_days", "Keep earlier versions and deleted files for (days)", .number(1...3650), when: offsiteOn),
            ]),
        ],
        web: [WebOnly(title: "Copy now, or put a folder back", icon: "arrow.uturn.backward", detail: "Bring a folder back as it was on an earlier night.", page: "settings/offfiles", heading: "Off-site files")])

    static let safety = SettingPart(id: "safety", title: "Bit-rot check and versions", icon: "shield.lefthalf.filled",
        note: "Catch files that get damaged, and keep earlier versions of documents to put back.", blocks: [
            SettingBlock(note: "Reads slowly in the background so it never slows the NAS down. Files over 64 MB are checked in three places, as when they were first read.", fields: [
                SettingField("integrity_days", "Re-check every file's contents every (days; 0 turns it off)", .number(0...365)),
            ]),
            SettingBlock("Lots of changes at once", note: "Ransomware and syncs gone wrong change many files fast; names ransomware uses (.locked, .encrypted, “HOW_TO_DECRYPT”) alert you whatever the count.", fields: [
                SettingField("mass_change", "Alert when this many files change or disappear within an hour (0 turns it off)", .number(0...100000)),
                SettingField("hold_on_change", "And when that happens", .either(on: "Hold the off-site copy and clean-ups until I say", off: "Only alert me")),
            ]),
            SettingBlock("Earlier versions of documents", note: "Each content is stored once, so a file in two places or a version that comes back costs nothing extra.", extra: .versionsRoom, fields: [
                SettingField("versions", "Keep earlier versions", .either(on: "Yes, of PDFs and Office documents", off: "No")),
                SettingField("versions_keep", "Versions to keep of each file", .number(1...100), when: ("versions", ["true"])),
                SettingField("versions_max_mb", "Leave out documents bigger than (MB)", .number(1...500), when: ("versions", ["true"]), more: true),
            ]),
        ],
        pages: [(.status, "What the bit-rot check has found.")])
}

// MARK: - Finding a setting

/// Where a found setting is kept.
enum SettingPlace {
    case part(SettingPart)
    case security, password, me, accounts, links, uploads, phones, addons
    /// A page of its own in this app's menu.
    case page(Page)
    /// The web app's own page.
    case web(WebOnly)
    /// One page of the account's own options, by the web's name for it: "photos".
    case options(String)
}

/// One thing "Find a setting" can find: a part of a page, a heading in it, or one setting. As the
/// web app's own search does, the list is read from the pages themselves, so it can't fall behind them.
struct SettingHit: Identifiable {
    var id: String
    var label: String
    /// Where it is: "Connections › Inbox & email".
    var path: String
    var icon: String
    /// Everything it can be found by, in small letters.
    var words: String
    /// A whole part comes before one setting in it.
    var rank: Double
    var place: SettingPlace
    /// The setting itself, when the hit is one: the form unfolds what it's in, and shows it.
    var field: String?
    /// The card, when the hit is a heading: the form comes up at it.
    var block: String?
    /// The add-on it comes with: on a NAS without that, there's no such setting to find.
    var addon: String?

    /// Words people use that aren't on the page: the web app's own list (settings-search.ts).
    private static let also: [String: String] = [
        "ai": "ai smart faces tags meaning semantic", "aiaddon": "ollama llm gpu gemma chatgpt ai smart", "twofa": "2fa mfa otp authenticator google",
        "reset": "forgot forgotten password recover smtp", "phones": "iphone ipad shortcut camera roll upload",
        "offsite": "s3 backblaze b2 dropbox cloud backup rclone", "offfiles": "s3 backblaze b2 cloud backup rclone",
        "cloud": "google drive dropbox onedrive icloud sync", "alerts": "ntfy pushover notifications telegram discord push relay",
        "immich": "photos api key", "inbox": "scanner imap gmail email", "sessions": "devices logged in sign out", "accounts": "users family members",
        "links": "share public", "uploads": "file request drop", "move": "migrate restore new hardware", "cfgfile": "export import json",
        "drives": "raid volumes exclude folders index smart", "scanning": "exclude ignore tika interval", "trashdays": "deleted empty purge", "photoset": "ocr pictures",
        "remote": "vpn tailscale cloudflare pangolin wireguard away from home", "library": "movies plex tmdb posters transcode graphics gpu 4k books",
        "safety": "checksum corruption versions history", "passkeys": "face id touch id fingerprint", "connect": "calendar ics home assistant whisper",
        "addons": "addons add-ons extras rentals taxes remote access", "updates": "upgrade version new release reboot restart",
    ]
    /// Those that go with what a NAS with switches has, and the names that it had before.
    private static let alsoWithSwitches: [String: String] = [
        "password": "sign-in", "twofa": "two-factor", "passkeys": "security key", "signins": "signed-in browsers devices sessions logged in sign out",
        "sessions": "security", "accounts": "role admin permissions rights email name", "homes": "home folders",
    ]

    /// Everything there is to find, in the pages' own order, as the owner of a NAS without switches has it.
    static let all = made(for: nil)

    /// What there is to find for whoever is signed in: only what's shown to them, and as it's shown to them.
    static func all(for me: Me?) -> [SettingHit] {
        guard let me, !me.owner || me.hasSwitches else { return all }
        return made(for: me)
    }

    private static func made(for me: Me?) -> [SettingHit] {
        let groups = SettingGroup.shown(to: me), isOwners = me?.owner != false, hasSwitches = me?.hasSwitches == true
        guard !groups.isEmpty else { return [] }
        var out: [SettingHit] = []

        func also(_ id: String) -> String { [Self.also[id], hasSwitches ? alsoWithSwitches[id] : nil].compactMap(\.self).joined(separator: " ") }

        // A part, then its headings, its settings, and what it leaves to the web app's page. `place` is for one with a page of its own before it.
        func add(_ part: SettingPart, in group: String, _ place: SettingPlace? = nil) {
            let path = group == part.title ? group : "\(group) › \(part.title)"
            let base = "\(group) \(part.title)"
            out.append(SettingHit(id: part.id, label: part.title, path: path, icon: part.icon,
                                  words: "\(base) \(part.note) \(also(part.id))".lowercased(), rank: 1, place: place ?? .part(part)))
            for block in part.blocks {
                // A heading that only names its one setting would be found twice.
                if !block.title.isEmpty, !block.fields.contains(where: { $0.label == block.title }) {
                    out.append(SettingHit(id: "\(part.id)|\(block.title)", label: block.title, path: path, icon: part.icon,
                                          words: "\(base) \(block.title)".lowercased(), rank: 2, place: .part(part), block: block.id, addon: part.addon))
                }
                for field in block.fields {
                    if case .words = field.kind { continue }
                    out.append(SettingHit(id: "\(part.id)|\(field.id)", label: field.label, path: path, icon: part.icon,
                                          words: "\(base) \(field.label) \(field.note) \(field.kind.choices)".lowercased(), rank: 2, place: .part(part), field: field.id,
                                          addon: field.addon ?? part.addon))
                }
            }
            for (page, about) in part.pages { add(page, about, path: path) }
            for web in part.web { add(web, path: path, rank: 2, addon: part.addon) }
        }

        func add(_ page: Page, _ about: String, path: String) {
            out.append(SettingHit(id: "page|\(page.rawValue)|\(path)", label: page.title, path: path, icon: page.icon,
                                  words: "\(path) \(page.title) \(about)".lowercased(), rank: 2, place: .page(page)))
        }

        func add(_ web: WebOnly, path: String, rank: Double, addon: String? = nil) {
            let key = web.page.split(separator: "/").last.map(String.init) ?? ""
            out.append(SettingHit(id: "web|\(web.id)", label: web.title, path: path, icon: web.icon,
                                  words: "\(path) \(web.title) \(web.detail) \(also(key))".lowercased(), rank: rank, place: .web(web), addon: web.addon ?? addon))
        }

        // A page that is drawn by itself, and not from a list of settings.
        func add(_ id: String, _ label: String, _ icon: String, in group: String, _ place: SettingPlace, words: String = "") {
            out.append(SettingHit(id: id, label: label, path: group, icon: icon,
                                  words: "\(group) \(label) \(words) \(also(id))".lowercased(), rank: 1, place: place))
        }

        func addAccounts(in group: String) {
            add("accounts", "Accounts", "person.2", in: group, .accounts)
            if let homes = SettingPart.homes.shown(to: me) { add(homes, in: group) }
        }
        func addLinks(in group: String) {
            add("links", "Share links", "link", in: group, .links)
            add("uploads", "Upload links", "tray.and.arrow.up", in: group, .uploads)
            add("phones", "Send from your phone", "iphone", in: group, .phones)
        }

        // With switches what's one's own is on a page of its own, whoever runs Nasby
        if hasSwitches {
            let own = "Your account"
            add("me", own, "person.crop.circle", in: own, .me, words: isOwners ? "name email" : "name")
            add("password", "Password", "key", in: own, .me, words: "change")
            add("twofa", "Two-step sign-in", "lock.shield", in: own, .me, words: "recovery codes")
            add("passkeys", "Passkeys", "person.badge.key", in: own, .me)
            add("signins", "Where you're signed in", "laptopcomputer", in: own, .me)
            // First where the codes go. The account that sends them is a page further on
            if let reset = SettingPart.reset.shown(to: me) { add(reset, in: own, SettingPart.reset.web.first.map(SettingPlace.web)) }
        }
        // The alerts are on the Notifications page, and not in one of these groups
        if let alerts = SettingPart.alerts.shown(to: me) { add(alerts, in: "Notifications") }
        for group in groups {
            switch group.id {
            case "accounts": addAccounts(in: group.title)
            case "sharing": addLinks(in: group.title)
            case "security" where hasSwitches:
                if isOwners { add("sessions", "Signed-in browsers", "laptopcomputer", in: group.title, .security) }
                add("activity", "What happened", group.icon, in: group.title, .page(.activity), words: "log everything that happened")
            case "security":
                add("password", "Password", "key", in: group.title, .password, words: "change")
                add(.reset, in: group.title)
                add("twofa", "Two-step sign-in", "lock.shield", in: group.title, .security, words: "recovery codes")
                add("passkeys", "Passkeys", "person.badge.key", in: group.title, .security)
                add("sessions", "Signed-in browsers", "laptopcomputer", in: group.title, .security)
                add("activity", "Activity", "clock.arrow.circlepath", in: group.title, .security, words: "log everything that happened")
            case "people":
                addAccounts(in: group.title)
                addLinks(in: group.title)
            default:
                for part in group.parts { add(part, in: group.title) }
                for (page, about) in group.pages { add(page, about, path: group.title) }
                for web in group.web { add(web, path: group.title, rank: 1) }
            }
        }
        add("addons", "Add-ons", "puzzlepiece.extension", in: "Add-ons", .addons)
        return out
    }

    /// The account's own options, which the web app's Settings has under Personalize and this
    /// app one step back: each page of them and each option, so that "blur" leads somewhere here too.
    /// - Parameter reviewCount: the account's "Review's count" is on. Off, the Menu's page leaves out from
    ///   how many it shows, and so does this.
    @MainActor static func own(for config: ServerConfig?, reviewCount: Bool = true) -> [SettingHit] {
        var out: [SettingHit] = []
        for section in Options.sections where section.isOffered(by: config) {
            let path = "Your options › \(section.title)"
            out.append(SettingHit(id: "options|\(section.id)", label: section.heading, path: "Your options", icon: section.icon,
                                  words: "your options \(section.title) \(section.also.joined(separator: " "))".lowercased(), rank: 1,
                                  place: .options(section.id)))
            var shares = false
            for field in section.fields where config?.me.owner == true || !field.isOwners {
                if field.key == "menu.badge_review_min", !reviewCount { continue }
                // The web app's six switches that put pages under one menu item are named for a page each: "Browse",
                // "Photos". As rows of their own they'd read as those pages, so they're one, as in the web's search
                if WebMenu.merges(on: config).contains(where: { $0.key == field.key }) {
                    shares = true
                    continue
                }
                out.append(SettingHit(id: "options|\(section.id)|\(field.key)", label: field.label, path: path, icon: section.icon,
                                      words: "your options \(section.title) \(field.label) \(field.help) \(field.kind.choices)".lowercased(), rank: 2,
                                      place: .options(section.id)))
            }
            if shares {
                out.append(SettingHit(id: "options|\(section.id)|merges", label: "Pages that share one menu item in the web app", path: path, icon: section.icon,
                                      words: "your options \(section.title) pages that share one menu item in the web app tabs at the top merge combine together".lowercased(),
                                      rank: 2, place: .options(section.id)))
            }
        }
        return out
    }

    /// What matches, best first, as the web app finds: every word typed has to be somewhere in a
    /// hit's words, and a name that starts with a word comes before one that only holds it.
    static func find(_ query: String, in hits: [SettingHit] = all) -> [SettingHit] {
        let typed = query.lowercased().split(whereSeparator: \.isWhitespace).map(String.init)
        guard !typed.isEmpty else { return [] }
        func score(_ hit: SettingHit) -> Double {
            let label = hit.label.lowercased()
            let starts = label.split(whereSeparator: { !$0.isLetter && !$0.isNumber })
            return typed.reduce(0) { sum, word in
                sum + (label.hasPrefix(word) ? 4 : starts.contains { $0.hasPrefix(word) } ? 3 : label.contains(word) ? 2 : 0)
            } - hit.rank * 0.1
        }
        return hits.enumerated()
            .filter { _, hit in typed.allSatisfy { hit.words.contains($0) } }
            .map { (score: score($0.element), at: $0.offset, hit: $0.element) }
            .sorted { $0.score != $1.score ? $0.score > $1.score : $0.at < $1.at }
            .prefix(25).map(\.hit)
    }
}

extension Options.Shape {
    /// The words of what can be chosen, for finding an option by one of them.
    var choices: String {
        if case .pick(let all) = self { all.map(\.words).joined(separator: " ") } else { "" }
    }
}

extension SettingField.Kind {
    /// The words of what can be chosen, for finding a setting by one of them.
    var choices: String {
        switch self {
        case .either(let on, let off): "\(on) \(off)"
        case .choice(let options), .checks(let options): options.map(\.1).joined(separator: " ")
        // The web's line ends in "70% sure", which the slider shows under it here
        case .percent: "% sure percent how sure"
        default: ""
        }
    }
}

// MARK: - The pages

/// The NAS's own settings. The owner gets what the web app's Settings holds, page for page, and an Admin the same
/// without what's the owner's alone; any other account gets its own account's page.
struct NASSettingsView: View {
    @Environment(Session.self) private var session
    @State private var query = ""

    var body: some View {
        if session.config?.me.runsIt == true {
            CardList {
                if query.trimmingCharacters(in: .whitespaces).isEmpty { pages } else { SettingHits(query: query, countsReview: session.option("menu.badge_review")) }
            }
            // The web app's box at the top of Settings.
            .pageBar("NAS settings", search: BarSearch(text: $query, prompt: "Find a setting"))
            .textInputAutocapitalization(.never)
            .autocorrectionDisabled()
            .navigationTitle("NAS settings")
            .navigationBarTitleDisplayMode(.inline)
        } else {
            MyAccountView()
        }
    }

    /// The web app's Settings pages, in its order and under its headings, and Add-ons after them.
    @ViewBuilder private var pages: some View {
        let me = session.config?.me, shown = SettingGroup.shown(to: me)
        // An older NAS has this list for its owner alone, whose password is on Security there
        if me?.hasSwitches == true {
            Section {
                PageLink { MyAccountView() } label: {
                    SettingsLabel(title: "Your account", icon: "person.crop.circle", detail: "Password, passkeys and where you're signed in.")
                }
                .accessibilityIdentifier("nasSettings-me")
            }
        }
        ForEach(SettingGroup.Heading.allCases, id: \.self) { heading in
            Section(heading.title(for: me)) {
                ForEach(shown.filter { $0.heading == heading }) { group in
                    PageLink { SettingPageView(name: group.id) } label: {
                        SettingGroupLabel(title: group.title, icon: group.icon, note: group.brief,
                                          chip: group.id == "updates" && session.config?.updateAvailable == true ? session.config?.updateLatest : nil)
                    }
                    .accessibilityIdentifier("nasSettings-\(group.id)")
                }
            }
        }
        Section {
            // On the web, Add-ons is a page of its own in the menu.
            PageLink { AddonsView() } label: {
                SettingGroupLabel(title: "Add-ons", icon: "puzzlepiece.extension", note: "Extra pages, like rentals or taxes.")
            }
        } footer: {
            VStack(alignment: .leading, spacing: 8) {
                if !ThisDevice.isMac { Text("How the menu, the pages and this app look is one step back, in Settings.") }
                if let version = session.config?.version, !version.isEmpty { Text("Nasby v\(version)") }
            }
        }
    }
}

/// What "Find a setting" found: each setting with the page and part it's in.
struct SettingHits: View {
    var query: String
    var countsReview: Bool
    @Environment(Session.self) private var session

    var body: some View {
        // The NAS's settings first, then what's this account's own, as the web app's search has them
        // A NAS that sends nothing to phones has no relay to set
        let theirs = SettingHit.all(for: session.config?.me).filter { session.has(addon: $0.addon) && (session.config?.push == true || $0.field?.hasPrefix("push_relay|") != true) }
        let hits = SettingHit.find(query, in: theirs + SettingHit.own(for: session.config, reviewCount: countsReview))
        if hits.isEmpty {
            Section {
                EmptyNote(icon: "magnifyingglass", title: "No setting matches that",
                              text: ThisDevice.isMac ? "Try another word." : "How this app looks, its tabs and Home's cards are one step back, in Settings.")
            }
        } else {
            Section {
                ForEach(hits) { hit in
                    switch hit.place {
                    case .web(let web):
                        WebPageRow(title: hit.label, icon: hit.icon, detail: "\(hit.path). \(web.detail)", page: web.page, heading: web.heading)
                    case .options(let name):
                        NavigationLink(value: Route.options(name)) { SettingsLabel(title: hit.label, icon: hit.icon, detail: hit.path) }
                    default:
                        PageLink { page(hit) } label: { SettingsLabel(title: hit.label, icon: hit.icon, detail: hit.path == hit.label ? nil : hit.path) }
                    }
                }
            }
        }
    }

    @ViewBuilder private func page(_ hit: SettingHit) -> some View {
        switch hit.place {
        case .part(let part) where part.id == "alerts": NotificationsView(opening: hit.field, block: hit.block)
        case .part(let part): SettingsForm(part: part, opening: hit.field, at: hit.block)
        case .security: SecurityPage()
        case .password: PasswordView()
        case .me: MyAccountView()
        case .accounts: AccountsView()
        case .links: LinksView()
        case .uploads: UploadLinksView()
        case .phones: PhonesView()
        case .addons: AddonsView()
        case .page(.activity): ActivityView(isLog: true)
        case .page(let page): PageView(page: page)
        case .web, .options: EmptyView()      // drawn as rows that open their own pages by a route
        }
    }
}

/// One page of the NAS's settings, or a part of one, by the web app's name for it, old or new: "backups",
/// "immich". Those about accounts, sharing and signing in are pages of their own; a page with one part opens on
/// it, as the web app shows such a page with no headings; the rest list their parts.
struct SettingPageView: View {
    var name: String
    @Environment(Session.self) private var session

    /// What a name leads to.
    enum Way: Equatable {
        case me, accounts, sharing, security
        /// For everybody: what this iPhone and the others get, and the alerts for whoever runs Nasby.
        case notifications
        /// Where the codes for a forgotten password go. The account that sends them is a page further on.
        case recovery
        /// A page of the list, or one part of such a page.
        case group(String), part(String)
        /// It's the owner's alone, and an Admin asked for it.
        case shut
        case nowhere
    }

    var body: some View {
        let me = Self.runner(session.config?.me)
        switch Self.way(name, for: session.config?.me) {
        case .me: MyAccountView()
        case .accounts: AccountsView()
        case .sharing: PeopleSharingView()
        case .security: SecurityPage()
        case .notifications: NotificationsView()
        case .recovery: RecoveryEmailView()
        case .group(let id):
            if let group = Self.group(id, for: me) {
                if group.parts.count == 1, group.pages.isEmpty, group.web.isEmpty, let only = group.parts.first {
                    SettingsForm(part: only, saidBefore: group.note)
                } else {
                    SettingGroupView(group: group)
                }
            }
        case .part(let id):
            if let part = Self.part(id)?.shown(to: me) { SettingsForm(part: part) }
        case .shut:
            Offsite.ShutNote(why: .notOwner)
                .navigationTitle(Self.part(name)?.title ?? "")
                .navigationBarTitleDisplayMode(.inline)
        case .nowhere:
            EmptyNote(icon: "gearshape", title: "No such page", text: "This page isn't in the app. The web app may have it.")
                .frame(maxWidth: .infinity, maxHeight: .infinity).background(Theme.bg.ignoresSafeArea())
        }
    }

    /// Whether there's such a page for somebody. Whose it is only the NAS can say.
    nonisolated static func has(_ name: String) -> Bool { way(name, for: nil) != .nowhere }

    /// Where a name leads whoever is signed in. The web has split some of its pages up and moved others, and a link can still go by a name from
    /// before.
    nonisolated static func way(_ name: String, for me: Me?) -> Way {
        let runner = runner(me)
        switch name {
        // With switches they're on one's own page. On an older NAS the owner has them on Security
        case "password", "twofa", "passkeys": return me.map { $0.hasSwitches || !$0.runsIt } == true ? .me : .security
        case "accounts": return .accounts
        case "sharing", "people": return .sharing
        // A sign-in alert leads here, and only whoever runs Nasby has this page: anybody else's sign-ins are on their own
        case "security", "sessions": return me?.runsIt == false ? .me : .security
        // The web's name for it, and the one the alerts had
        case "notifications", "alerts": return .notifications
        case _ where runner?.owner == false && isOwners(name): return .shut
        case "reset" where runner?.hasSwitches == true: return .recovery
        default:
            if let group = group(name, for: runner) { return .group(group.id) }
            return part(name)?.shown(to: runner) == nil ? .nowhere : .part(name)
        }
    }

    /// Anybody else than whoever runs Nasby isn't led to its settings, and the NAS says so itself.
    nonisolated private static func runner(_ me: Me?) -> Me? { me?.runsIt == true ? me : nil }

    /// One of the parts that are the owner's alone, which a link can ask for all the same.
    nonisolated static func isOwners(_ name: String) -> Bool { SettingPart.owners.contains(name) }

    nonisolated private static func group(_ name: String, for me: Me? = nil) -> SettingGroup? {
        let now = SettingGroup.old[name] ?? name
        return SettingGroup.shown(to: me).first { $0.id == now }
    }
    /// The two at the end aren't on a page's list of parts: the way to them is on Your account and on Accounts, or on Security and People & sharing.
    nonisolated private static func part(_ name: String) -> SettingPart? {
        (SettingGroup.all.flatMap(\.parts) + [.reset, .homes]).first { $0.id == name }
    }
}

/// One of the web app's Settings pages in the list of them: its icon, its name, and a line about it.
private struct SettingGroupLabel: View {
    var title: String
    var icon: String
    var note: String
    /// There's news on it: the version that's out.
    var chip: String?

    var body: some View {
        HStack(spacing: 8) {
            SettingsLabel(title: title, icon: icon, detail: note)
            if let chip {
                Spacer(minLength: 0)
                Chip(text: chip)
            }
        }
    }
}

/// A page of the web app's Settings that has several parts: each part is a row that opens it, in
/// the web app's order, and what only a browser does keeps its place at the end.
struct SettingGroupView: View {
    var group: SettingGroup
    @Environment(Session.self) private var session

    var body: some View {
        CardList {
            // The row that led here has said what the page is for
            Section {
                ForEach(group.parts) { part in
                    PageLink { SettingsForm(part: part, saidBefore: part.brief ?? part.note) } label: { SettingsLabel(title: part.title, icon: part.icon, detail: part.brief ?? part.note) }
                }
                ForEach(group.pages, id: \.0) { SettingsPageRow(page: $0.0, detail: $0.1) }
                ForEach(group.web) { web in
                    if session.has(addon: web.addon) {
                        WebPageRow(title: web.title, icon: web.icon, detail: web.detail, page: web.page, heading: web.heading)
                    } else {
                        PageLink { AddonsView() } label: { SettingsLabel(title: web.title, icon: web.icon, detail: "\(web.detail) It's an add-on: add it here.") }
                    }
                }
            }
        }
        .navigationTitle(group.title)
        .navigationBarTitleDisplayMode(.inline)
    }
}

/// What was changed on a page of settings and isn't saved yet. The NAS hears of it with Save, and
/// never of a number that isn't finished: a field that's empty on the way from 30 to 45 is empty, not
/// the 3 that was left when its last digit went.
/// A connection that was tried, and how it went.
struct Tried {
    var test: ConnectionTest
    var tested: Tested
}

struct UnsavedSettings {
    /// The new value of each setting that was changed.
    private(set) var edits: [String: J] = [:]
    /// The number fields as they were typed in.
    private(set) var typed: [String: String] = [:]
    /// The number fields with something in them that can't be saved, or with nothing.
    private(set) var unfinished: Set<String> = []
    /// What's on its way to the NAS.
    private var sent: [String: J] = [:]
    /// What went there and was never answered: the NAS may have it by now, or not.
    private var inDoubt: Set<String> = []

    /// A setting was given a value; `now` is the one the NAS has. Without a new one it's left as it is.
    mutating func set(_ key: String, _ new: J?, from now: J?) {
        // Going back to the NAS's own value is a change too while another one is on its way there, or may
        // have got there: the Trash's 3 days, with its old 30 back in the field, would still be 3
        let isSure = sent[key] == nil && !inDoubt.contains(key)
        edits[key] = new == now && isSure ? nil : new
    }

    /// Something was typed in a number field.
    mutating func type(_ text: String, for key: String, in range: ClosedRange<Int>, from now: J?) {
        unfinished.remove(key)
        if let now, text == now.text {
            // As the NAS has it, even if that's a number this app wouldn't take
            typed[key] = nil
            set(key, now, from: now)
        } else {
            typed[key] = text
            let number = Self.number(text, in: range)
            if number == nil { unfinished.insert(key) }
            set(key, number.map(J.i), from: now)
        }
    }

    /// What there is to send. Lists go without their empty lines, which are kept only while typing.
    mutating func send() -> [String: J] {
        sent = edits
        return Dictionary(uniqueKeysWithValues: edits.map { ($0.key, Self.tidied($0.value, $0.key)) })
    }

    /// The NAS has said that it has `now`. What it took is no longer a change, nor is what turns out to
    /// be as it has it. What was changed after it was sent still is. True when all that was sent is in.
    @discardableResult
    mutating func settle(with now: [String: J], saved: Bool) -> Bool {
        let isIn = saved || sent.allSatisfy { Self.isThere($0.value, $0.key, now) }
        for (key, new) in edits {
            let arrived = sent[key] == new && (saved || Self.isThere(new, key, now))
            if arrived || new == now[key] { edits[key] = nil }
        }
        (sent, inDoubt) = ([:], [])
        typed = typed.filter { edits[$0.key] != nil || unfinished.contains($0.key) }
        return isIn
    }

    /// The NAS hasn't said what it has. If what was to be sent `went` at all, some of it may be in.
    mutating func lose(went: Bool) {
        if went { inDoubt.formUnion(sent.keys) }
        sent = [:]
    }

    /// How the numbers a field takes are said: "5 to 90", or "5 or more" where the NAS has no most.
    static func span(_ range: ClosedRange<Int>) -> String {
        range.upperBound >= SettingField.anyMore ? "\(range.lowerBound) or more" : "\(range.lowerBound) to \(range.upperBound)"
    }

    /// What's said under a number that can't be saved as it stands.
    static func wanted(_ range: ClosedRange<Int>) -> String {
        range.upperBound >= SettingField.anyMore ? "Type a number of \(range.lowerBound) or more." : "Type a number from \(span(range))."
    }

    /// The number that was typed, or nil when it's none that can be saved, or not yet: nothing typed,
    /// something else among the digits, too low or too high. It's never moved into the range, which
    /// would save a number nobody typed. Digits count in any script, as a keyboard may type them.
    static func number(_ text: String, in range: ClosedRange<Int>) -> Int? {
        let digits = text.trimmingCharacters(in: .whitespaces).map { $0.wholeNumberValue ?? 10 }
        guard !digits.isEmpty, digits.allSatisfy((0...9).contains) else { return nil }
        // Past the range it stays past it, however many digits there are
        let number = digits.reduce(0) { $0 > range.upperBound ? $0 : $0 * 10 + $1 }
        return range.contains(number) ? number : nil
    }

    /// The lists of folders. A folder's name can end with a space, and the one beside it can be called the same
    /// without: the NAS knows which of the two is there, so it's sent each line as it was typed.
    private static let folders: Set = ["exclude_folders", "app_files_keep", "photo_folders", "files_offsite"]

    private static func tidied(_ value: J, _ key: String) -> J {
        guard case .a = value else { return value }
        let lines = value.list.filter { !$0.allSatisfy(\.isWhitespace) }
        return .strings(folders.contains(key) ? lines : lines.map { $0.trimmingCharacters(in: .whitespaces) })
    }

    /// Whether the NAS has what was typed: as it was sent, or with the spaces around each line taken off, as an
    /// older one does with every list.
    private static func isThere(_ value: J, _ key: String, _ now: [String: J]) -> Bool {
        [tidied(value, key), tidied(value, "")].contains { $0 == now[key] }
    }
}

/// One part of a page of settings. Nothing is sent until Save, and only what changed.
struct SettingsForm: View {
    var part: SettingPart
    /// The page's name, where it isn't the part's: the alerts stand on the page called Notifications.
    var titled: String?
    /// Cards that act at once, above the ones that are saved.
    var top: AnyView?
    /// What the row that led here said about the page: it isn't said a second time.
    private var saidBefore: String?
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    @Environment(\.dynamicTypeSize) private var type
    @State private var loaded: Loaded<NasSettings> = .waiting
    /// The page is read again on coming back to it, and a change may be saved meanwhile.
    @State private var round = Round()
    @State private var unsaved = UnsavedSettings()
    @State private var problem: String?
    @State private var saving = false
    @State private var saved = false
    /// The cards whose "More options" are open.
    @State private var more: Set<String> = []
    /// What the part shows besides its settings: the private links and the counts.
    @State private var around: Connections?
    /// The private link that's being changed for a new one.
    @State private var renewing: NasbyClient.PrivateLink?
    @State private var testing = false
    @State private var tested: Tested?
    /// Looking for Immich on the NAS, and what came of it.
    @State private var finding = false
    @State private var found: String?
    /// The connection that's being tried, and how each one went that was.
    @State private var trying: SettingBlock.Extra?
    @State private var tries: [SettingBlock.Extra: Tried] = [:]
    /// How much room the kept versions take, where the part says so.
    @State private var versionsRoom: VersionsRoom?
    /// The weekly email as it would read now, once it's asked for.
    @State private var weekly: String?
    @State private var previewing = false
    @State private var mailing = false
    @State private var mailed = false
    /// Nasby's version, and what's being done about it: the Updates page's.
    @State private var updating = Updating()
    /// The setting that was found by name, or the first one under the heading that was.
    private var target: String?
    /// Only a setting itself is lit up; a heading is seen.
    private var lights: Bool
    /// The page comes up at what was found once, not again on the way back from a page it opened.
    @State private var shownTarget = false
    /// The setting that's lit up at the moment.
    @State private var lit: String?

    /// `opening` is a setting that was found by name: the "More options" it's folded under start
    /// open, and the page comes up with it in the middle, lit for a moment, as on the web. `at` is
    /// the card of a heading that was found.
    init(part: SettingPart, opening: String? = nil, at block: String? = nil, saidBefore: String? = nil, titled: String? = nil, top: AnyView? = nil) {
        self.part = part
        (self.titled, self.top) = (titled, top)
        self.saidBefore = saidBefore
        target = opening ?? part.blocks.first { $0.id == block }?.start
        lights = opening != nil
        _more = State(initialValue: Set(part.blocks.filter { block in block.fields.contains { $0.more && $0.id == opening } }.map(\.id)))
    }

    var body: some View {
        ScrollViewReader { page in
            form.task {
                await load()
                await show(target, on: page)
            }
        }
    }

    /// The page has cards about Nasby's version.
    private var watches: Bool { part.blocks.contains { $0.extra == .version } }

    private var form: some View {
        LoadedView(state: loaded, retry: again, showsWayOut: false, catchesUp: false) { settings in
            // The settings of a page's only card stand in both columns, or half of a wide screen would be empty
            CardForm(flows: part.blocks.count == 1) {
                if let top { top }
                if !part.note.isEmpty, part.note != saidBefore, titled == nil { SettingsIntro(text: part.note) }
                if lacks { without } else { cards(settings) }
            }
            .scrollDismissesKeyboard(.interactively)
        }
        .navigationTitle(titled ?? part.heading(isLarge: type.isAccessibilitySize))
        .navigationBarTitleDisplayMode(.inline)
        .keepsChanges(changed, isBusy: saving)
        .toolbar {
            if !lacks {
                ToolbarItem(placement: .confirmationAction) {
                    if saving { ProgressView() } else {
                        BarButton(saved && !changed ? "Saved" : "Save") { save() }.disabled(!changed || halfTyped)
                    }
                }
            }
        }
        .problem($problem)
        .task(id: updating.round) { if watches { await updating.follow(session) } }
    }

    /// The part's cards, and what else it leads to.
    @ViewBuilder private func cards(_ settings: NasSettings) -> some View {
        ForEach(part.blocks) { block in
            let fields = block.fields.filter { !$0.more && shown($0, settings) }
            let folded = block.fields.filter { $0.more && shown($0, settings) }
            if !fields.isEmpty || !folded.isEmpty || block.extra.map(shows) == true {
                titled(block.title, note: block.note) {
                    ForEach(fields) { lightable($0, settings) }
                    if let extra = block.extra { self.extra(extra) }
                    if !folded.isEmpty {
                        // Folded at the end of its card, as the web app folds them. Not over a number that
                        // isn't finished: Save waits for it, and nothing in sight would say so.
                        DisclosureGroup(isExpanded: Binding(get: { more.contains(block.id) }, set: { open in
                            if open { more.insert(block.id) }
                            else if !folded.contains(where: { unsaved.unfinished.contains($0.key) }) { more.remove(block.id) }
                        })) {
                            ForEach(folded) { lightable($0, settings) }
                        } label: {
                            Text("More options").foregroundStyle(Theme.ink)
                        }
                    }
                }
            }
        }
        let web = part.web(for: session.config?.me)
        if !part.pages.isEmpty || !web.isEmpty {
            Section {
                ForEach(part.pages, id: \.0) { SettingsPageRow(page: $0.0, detail: $0.1) }
                ForEach(web) { WebPageRow(title: $0.title, icon: $0.icon, detail: $0.detail, page: $0.page, heading: $0.heading) }
            }
        }
    }

    private func shows(_ extra: SettingBlock.Extra) -> Bool {
        switch extra {
        case .newVersion: updating.hasNews
        case .rename: updating.now?.rename != nil || updating.renamed
        case .versionsRoom: (versionsRoom?.versions ?? 0) > 0
        default: true
        }
    }

    /// The part comes with an add-on that this NAS hasn't got.
    private var lacks: Bool { !session.has(addon: part.addon) }

    /// What stands there then: the web app's words for it, and the way to Add-ons.
    @ViewBuilder private var without: some View {
        Section {
            EmptyNote(icon: "puzzlepiece.extension", title: "This needs the AI add-on",
                          text: "Nasby reads common bills, receipts and statements by rules. For summaries, messy scans, better filing and Ask, add the AI add-on: it runs on this NAS or on another computer.")
        }
        Section {
            PageLink { AddonsView() } label: { SettingsLabel(title: "Add-ons", icon: "puzzlepiece.extension", detail: "Add it there. Its settings are here once it's on.") }
        }
    }

    /// A card with its title over it and its note under it, where it has them. An empty header or
    /// footer would still take its room.
    @ViewBuilder private func titled<Rows: View>(_ title: String, note: String, @ViewBuilder rows: () -> Rows) -> some View {
        switch (title.isEmpty, note.isEmpty) {
        case (true, true): Section { rows() }
        case (true, false): Section { rows() } footer: { Text(note) }
        case (false, true): Section { rows() } header: { Text(title) }
        case (false, false): Section { rows() } header: { Text(title) } footer: { Text(note) }
        }
    }

    private func value(_ key: String, _ s: NasSettings) -> J { unsaved.edits[key] ?? s.values[key] ?? .null }

    private func shown(_ f: SettingField, _ s: NasSettings) -> Bool {
        // A NAS older than a setting doesn't have it, and refuses to be given it
        guard s.values[f.key] != nil, session.has(addon: f.addon) else { return false }
        guard let (key, values) = f.when else { return true }
        return values.contains(value(key, s).text)
    }

    private func set(_ key: String, _ new: J?, _ s: NasSettings) {
        saved = false
        unsaved.set(key, new, from: s.values[key])
    }

    /// The part's settings that are on the page now.
    private var onPage: [SettingField] {
        guard let settings = loaded.value else { return [] }
        return part.blocks.flatMap(\.fields).filter { shown($0, settings) }
    }

    /// A number on the page can't be saved as it stands. One that another setting has hidden since
    /// it was typed doesn't hold up the rest.
    private var halfTyped: Bool { onPage.contains { unsaved.unfinished.contains($0.key) } }

    /// Something on the page isn't as the NAS has it.
    private var changed: Bool { !unsaved.edits.isEmpty || halfTyped }

    /// An example that names this NAS, as the web app's do with the address it's open at: {nas} is
    /// the NAS's name or number, {address} all of its address.
    private func example(_ hint: String) -> String {
        guard hint.contains("{") else { return hint }
        var address = session.address
        if address.hasSuffix("/") { address.removeLast() }
        return hint.replacingOccurrences(of: "{nas}", with: session.host.isEmpty ? "nas" : session.host)
            .replacingOccurrences(of: "{address}", with: address)
    }

    // ---------------------------------------------------------------- one setting

    /// Brings up what was found, when it isn't at the top already, and lights it for a moment.
    private func show(_ target: String?, on page: ScrollViewProxy) async {
        guard let target, !shownTarget, let settings = loaded.value, let target = standIn(for: target, settings) else { return }
        shownTarget = true
        // The rows have to be there first, and the page to have slid in.
        try? await Task.sleep(for: .milliseconds(450))
        withAnimation(.snappy) { page.scrollTo(target, anchor: .center) }
        guard lights else { return }
        withAnimation(.easeIn(duration: 0.2)) { lit = target }
        try? await Task.sleep(for: .seconds(2.6))
        withAnimation(.easeOut(duration: 0.5)) { lit = nil }
    }

    /// A setting that only shows once another says so isn't on the page yet: then it's that other
    /// one to go to, since that's where it starts.
    private func standIn(for id: String, _ s: NasSettings) -> String? {
        if part.blocks.contains(where: { $0.extra?.anchor == id }) { return id }
        let all = part.blocks.flatMap(\.fields)
        var field = all.first { $0.id == id }
        while let hidden = field, !shown(hidden, s) { field = all.first { $0.key == hidden.when?.0 && $0.key != hidden.key } }
        return field?.id
    }

    private func lightable(_ f: SettingField, _ s: NasSettings) -> some View {
        row(f, s)
            .id(f.id)
            .listRowBackground(Theme.card.overlay(lit == f.id ? Theme.shared.soft : .clear))
    }

    @ViewBuilder private func row(_ f: SettingField, _ s: NasSettings) -> some View {
        let now = value(f.key, s)
        switch f.kind {
        case .words:
            Text(f.label).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true)
        case .toggle:
            Toggle(isOn: Binding(get: { now.flag }, set: { set(f.key, .b($0), s) })) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(f.label).foregroundStyle(Theme.ink)
                    if !f.note.isEmpty { Text(f.note).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true) }
                }
            }
        case .either(let on, let off):
            under(f) {
                menu(f, showing: now.flag ? on : off) {
                    Picker(f.label, selection: Binding(get: { now.flag }, set: { set(f.key, .b($0), s) })) {
                        Text(on).tag(true)
                        Text(off).tag(false)
                    }
                }
            }
        case .text(let hint):
            under(f) {
                TextField(f.label, text: Binding(get: { now.text }, set: { set(f.key, .s($0), s) }),
                          prompt: .standIn(hint.isEmpty ? "Not set" : example(hint)))
                    .textInputAutocapitalization(.never).autocorrectionDisabled()
                    .foregroundStyle(Theme.ink)
                    .accessibilityLabel(f.label)
            }
        case .long(let hint):
            under(f, named: false) {
                box(f.label, Binding(get: { now.text }, set: { set(f.key, .s($0), s) }), hint: hint, height: 150)
            }
        case .secret:
            under(f) {
                SecureField(f.label, text: Binding(get: { unsaved.edits[f.key]?.text ?? "" }, set: { set(f.key, $0.isEmpty ? nil : .s($0), s) }),
                            prompt: .standIn(now.isSet || s.values[f.key]?.isSet == true ? "Saved. Leave blank to keep it" : "Paste it here"))
                    .textContentType(.password)
                    .foregroundStyle(Theme.ink)
                    .accessibilityLabel(f.label)
            }
        case .number(let range):
            under(f) {
                TextField(f.label, text: Binding(get: { typed(f, s) }, set: { text in
                    // A field gives what it holds again when it's tapped or left: nothing was typed
                    guard text != typed(f, s) else { return }
                    saved = false
                    unsaved.type(text, for: f.key, in: range, from: s.values[f.key])
                }), prompt: .standIn(UnsavedSettings.span(range)))
                .keyboardType(.numberPad)
                .foregroundStyle(Theme.ink)
                .accessibilityLabel(f.label)
                if unsaved.unfinished.contains(f.key) {
                    let wanted = UnsavedSettings.wanted(range)
                    Text(wanted).font(.caption).foregroundStyle(Theme.warn).fixedSize(horizontal: false, vertical: true).aloud(wanted)
                }
            }
        case .percent(let range):
            let percent = Self.percent(now), own = s.values[f.key] ?? .null
            // A slider that stops at every percent, as the web app's does
            under(f) {
                VStack(alignment: .leading, spacing: 5) {
                    Text("\(percent)% sure").font(.subheadline.monospacedDigit()).foregroundStyle(Theme.ink)
                    Slider(value: Binding(get: { Self.slid(percent, in: range) }, set: { set(f.key, Self.sure($0, own: own), s) }),
                           in: Double(range.lowerBound)...Double(range.upperBound), step: 1)
                        .tint(Theme.shared.fill)
                }
                // Read by itself, a slider says how far along it is ("42%" for 70% sure, of 50 to 98), and
                // it keeps saying so whatever value it's given. So the two are one thing that's read here.
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(f.label)
                .accessibilityValue(Text(verbatim: "\(percent)% sure"))
                .accessibilityAdjustableAction { way in
                    let to = Self.slid(percent, in: range) + (way == .increment ? 1 : -1)
                    if range.contains(Int(to)) { set(f.key, Self.sure(to, own: own), s) }
                }
            }
        case .choice(let options):
            under(f) {
                menu(f, showing: options.first { $0.0 == now.text }?.1 ?? (now.text.isEmpty ? "Choose" : now.text)) {
                    Picker(f.label, selection: Binding(get: { now.text }, set: { set(f.key, .s($0), s) })) {
                        ForEach(options, id: \.0) { Text($0.1).tag($0.0) }
                    }
                }
            }
        case .list(let hint, let tall):
            under(f, small: "One per line.") {
                box(f.label, Binding(get: { value(f.key, s).list.joined(separator: "\n") }, set: { text in
                    let lines = text.components(separatedBy: "\n")
                    // What's typed is kept line for line while editing; blanks go when it's saved.
                    set(f.key, .strings(lines), s)
                }), hint: hint, height: CGFloat(tall) * 22 + 18)
                .textInputAutocapitalization(.never).autocorrectionDisabled()
            }
        case .checks(let options):
            ForEach(options, id: \.0) { option in
                Toggle(isOn: Binding(get: { now.list.contains(option.0) }, set: { on in
                    var list = now.list.filter { $0 != option.0 }
                    if on { list.append(option.0) }
                    set(f.key, .strings(list), s)
                })) {
                    Text(option.1).foregroundStyle(Theme.ink)
                }
            }
        }
    }

    /// What a number field shows: what was typed, until that's saved, or else the number.
    private func typed(_ f: SettingField, _ s: NasSettings) -> String { unsaved.typed[f.key] ?? value(f.key, s).text }

    nonisolated static func percent(_ value: J) -> Int { Int((value.number * 100).rounded()) }

    /// Where the slider stands for a percentage. The NAS can have one that's past either end, which stays as it
    /// is until the slider is moved.
    nonisolated static func slid(_ percent: Int, in range: ClosedRange<Int>) -> Double {
        Double(min(max(percent, range.lowerBound), range.upperBound))
    }

    /// What the setting is with the slider there: the NAS's `own` value once it's back at that, so that nothing
    /// counts as changed, and else the percentage as the part of 1 the NAS keeps.
    nonisolated static func sure(_ slid: Double, own: J) -> J {
        let to = Int(slid.rounded())
        return to == percent(own) ? own : .d(Double(to) / 100)
    }

    /// A setting with its name over it, as the web app's fields have theirs, and its small print under.
    private func under(_ f: SettingField, named: Bool = true, small: String = "", @ViewBuilder _ control: () -> some View) -> some View {
        let print = [small, f.note].filter { !$0.isEmpty }.joined(separator: " ")
        return VStack(alignment: .leading, spacing: 5) {
            if named { Text(f.label).font(.footnote).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true) }
            control()
            if !print.isEmpty { Text(print).font(.caption).foregroundStyle(Theme.muted).fixedSize(horizontal: false, vertical: true) }
        }
        .padding(.vertical, 2)
    }

    private func menu(_ f: SettingField, showing current: String, @ViewBuilder _ choices: () -> some View) -> some View {
        ChoiceMenu(name: f.label, now: current, choices: choices)
    }

    /// A well for text that runs to several lines, with what to show while it's empty.
    private func box(_ name: String, _ text: Binding<String>, hint: String, height: CGFloat) -> some View {
        WordsEditor(name: name, text: text, hint: hint, least: height)
            .padding(.horizontal, 6)
            .padding(.vertical, 2)
            .background(Theme.field, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
    }

    // ---------------------------------------------------------------- what a card has besides settings

    @ViewBuilder private func extra(_ what: SettingBlock.Extra) -> some View {
        switch what {
        case .alertTest:
            sender("Send a test", working: testing) { test() }
            if let tested {
                outcome(Self.words(sent: tested), ok: tested.went)
            } else if let error = around?.notifyError, !error.isEmpty {
                SettingsWarning(text: "Last error: \(error)")
            }
        case .weekly:
            Button { preview() } label: {
                HStack(spacing: 8) {
                    SettingsLabel(title: "Preview", icon: "doc.text.magnifyingglass")
                    Spacer(minLength: 8)
                    if previewing { ProgressView() }
                }
            }
            .disabled(previewing)
            if let weekly { well(weekly, font: .caption.monospaced()) }
            sender("Send one now", working: mailing) { sendWeekly() }
            if mailed { outcome("Sent. Check your inbox (and spam).", ok: true) }
        case .version: UpdatePieces.Version(updating: updating, problem: $problem)
        case .newVersion: UpdatePieces.New(updating: updating, problem: $problem)
        case .tools: UpdatePieces.Tools(updating: updating, anchor: what.anchor, problem: $problem)
        case .restart: UpdatePieces.Restart(updating: updating, anchor: what.anchor, problem: $problem)
        case .rename: UpdatePieces.Rename(updating: updating, problem: $problem)
        case .source: UpdatePieces.Source(updating: updating)
        case .calendar:
            link(around?.calendarUrl, send: "Send or copy the link").id(what.anchor)
            if let subscribe = Self.subscription(around?.calendarUrl) {
                Link(destination: subscribe) { SettingsLabel(title: "Add to this \(ThisDevice.name)'s calendar", icon: "calendar.badge.plus") }
            }
            newLink(.calendar)
        case .homeAssistant:
            link(around?.haUrl, send: "Send or copy the link").id(what.anchor)
            if let yaml = around?.haYaml, !yaml.isEmpty {
                ShareLink(item: yaml) { SettingsLabel(title: "Send or copy the YAML", icon: "doc.on.doc") }
            }
            newLink(.homeAssistant)
        case .mailTest: tester(what)
        case .transcripts:
            tester(what)
            if let counts = around?.transcripts {
                Text(Self.transcribed(counts)).font(.footnote).foregroundStyle(Theme.muted)
            }
        case .captions:
            if let count = around?.captions {
                Text("\(count.formatted()) photos described so far.").font(.footnote).foregroundStyle(Theme.muted)
            }
        case .findImmich:
            Button { findImmich() } label: {
                HStack(spacing: 8) {
                    SettingsLabel(title: "Find it on this NAS", icon: "dot.radiowaves.left.and.right", detail: found)
                    Spacer(minLength: 8)
                    if finding { ProgressView() }
                }
            }
            .disabled(finding)
            .accessibilityIdentifier("findImmich")
            tester(what)
        case .versionsRoom:
            if let words = versionsRoom?.words(in: Before.versionsFolder(on: session.config?.version)) {
                Text(words).font(.footnote).foregroundStyle(Theme.muted)
            }
        }
    }

    /// The web app's "Test connection": tried with what's in the fields now, saved or not, so that a wrong
    /// address or key is found before it's saved.
    @ViewBuilder private func tester(_ what: SettingBlock.Extra) -> some View {
        if let test = connection(what) {
            let stops = cantTry(what)
            Button { attempt(test, for: what) } label: {
                HStack(spacing: 8) {
                    SettingsLabel(title: "Test connection", icon: "cable.connector",
                                  detail: trying == what ? test.waiting : stops ?? "With what's in the fields now.")
                    Spacer(minLength: 8)
                    if trying == what { ProgressView() }
                }
            }
            .disabled(trying != nil || stops != nil)
            .opacity(stops == nil ? 1 : 0.55)
            .accessibilityIdentifier("test|\(what)")
            // Only while the fields still hold what was tried: how another address did says nothing of this one,
            // and an answer that comes after a field was changed is about what stood there before. Not under a
            // port that's no port either: what was tried then was the saved one
            if stops == nil, let tried = tries[what], tried.test == test {
                outcome(ConnectionTest.words(tried.tested), ok: tried.tested.ok)
            }
        }
    }

    /// Why a card's connection can't be tried as its fields stand: a port that's no port. The NAS would be
    /// tried with the one it has saved, under a field that says something else.
    private func cantTry(_ what: SettingBlock.Extra) -> String? {
        guard what == .mailTest, unsaved.unfinished.contains("mail_port"), Self.port(typed: unsaved.typed["mail_port"]) == nil else { return nil }
        return "The port has to be a number from 1 to 65535."
    }

    /// The mail server's port as it stands in its field: an empty field is the usual 993, as on the web (0 here,
    /// which is sent as that). Nil for a field that wasn't typed in, or holds something that's no port.
    nonisolated static func port(typed text: String?) -> Int? {
        guard let text else { return nil }
        return text.trimmingCharacters(in: .whitespaces).isEmpty ? 0 : UnsavedSettings.number(text, in: 1...65535)
    }

    /// The connection a card can try, made of its fields as they stand. A key or password counts only as it
    /// was typed here: what's saved never leaves the NAS.
    private func connection(_ what: SettingBlock.Extra) -> ConnectionTest? {
        guard let s = loaded.value else { return nil }
        func typed(_ key: String) -> String { value(key, s).text }
        func secret(_ key: String) -> String { unsaved.edits[key]?.text ?? "" }
        switch what {
        case .findImmich: return .immich(url: typed("immich_url"), key: secret("immich_api_key"))
        case .mailTest:
            return .mail(host: typed("mail_host"), port: Self.port(typed: unsaved.typed["mail_port"]) ?? Int(value("mail_port", s).number),
                         user: typed("mail_user"), password: secret("mail_password"), folder: typed("mail_folder"))
        case .transcripts: return .speech(url: typed("transcribe_url"), model: typed("transcribe_model"), key: secret("transcribe_key"))
        default: return nil
        }
    }

    private func attempt(_ test: ConnectionTest, for what: SettingBlock.Extra) {
        trying = what
        tries[what] = nil
        Task {
            var reply: Tested?
            // What the NAS refuses outright ("Enter the server's address first") is said in the same place
            let refused = await session.attempt { reply = try await $0.test(test) }
            trying = nil
            guard let tested = reply ?? refused.map({ Tested(ok: false, message: $0) }) else { return }
            tries[what] = Tried(test: test, tested: tested)
            // It can come minutes after the tap, under the row VoiceOver is on: said once, when it comes, and
            // only if it's on the page (the fields may hold something else by now). Not at once, or VoiceOver
            // drops it for the row's own change
            guard connection(what) == test, cantTry(what) == nil, (try? await Task.sleep(for: .milliseconds(700))) != nil else { return }
            AccessibilityNotification.Announcement(ConnectionTest.words(tested)).post()
        }
    }

    /// A row that sends something with the settings as they're saved, so it waits while there are
    /// changes that aren't.
    private func sender(_ title: String, working: Bool, _ send: @escaping () -> Void) -> some View {
        Button(action: send) {
            HStack(spacing: 8) {
                SettingsLabel(title: title, icon: "paperplane", detail: changed ? "Save first: it's sent with what's saved." : "With what's saved here.")
                Spacer(minLength: 8)
                if working { ProgressView() }
            }
        }
        .disabled(working || changed)
        // The row's own colors don't fade by themselves while it can't be tapped.
        .opacity(changed ? 0.55 : 1)
    }

    /// How sending went, in the NAS's words.
    private func outcome(_ words: String, ok: Bool) -> some View {
        Label {
            Text(words).font(.footnote).foregroundStyle(ok ? Theme.ink : Theme.warn).fixedSize(horizontal: false, vertical: true)
        } icon: {
            Image(systemName: ok ? "checkmark.circle.fill" : "exclamationmark.triangle.fill").foregroundStyle(ok ? Theme.good : Theme.caution)
        }
    }

    /// Text to read all of and to copy, set into the card.
    private func well(_ text: String, font: Font = .footnote.monospaced()) -> some View {
        Text(text)
            .font(font)
            .foregroundStyle(Theme.ink)
            .textSelection(.enabled)
            .padding(10)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Theme.field, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
    }

    @ViewBuilder private func newLink(_ which: NasbyClient.PrivateLink) -> some View {
        if around != nil { NewLinkButton(making: renewing == which) { renew(which) } }
    }

    /// The links go off the page meanwhile, however it goes: with the answer lost on the way, only the NAS
    /// knows whether the old one still works.
    private func renew(_ which: NasbyClient.PrivateLink) {
        renewing = which
        Task {
            problem = await session.attempt { try await $0.renewLink(which) }
            around = nil
            await lookAround()
            renewing = nil
        }
    }

    /// A private link, to read and to send on: in a well, since it's long and all of it matters.
    @ViewBuilder private func link(_ text: String?, send: String) -> some View {
        if let text, !text.isEmpty {
            well(text)
            if let url = URL(string: text) {
                ShareLink(item: url) { SettingsLabel(title: send, icon: "square.and.arrow.up") }
            }
        } else {
            Text("The link shows here when the NAS answers.").font(.footnote).foregroundStyle(Theme.muted)
        }
    }

    /// The calendar's link as Calendar takes a subscription, and as the web app offers it: webcal,
    /// for https as well. There is a webcals, but no app on an iPhone opens it.
    nonisolated static func subscription(_ link: String?) -> URL? {
        guard let link, var parts = URLComponents(string: link), let scheme = parts.scheme?.lowercased(),
              scheme == "http" || scheme == "https" else { return nil }
        parts.scheme = "webcal"
        return parts.url
    }

    /// "12 transcribed · 3 waiting · 1 failed"
    nonisolated static func transcribed(_ counts: [String: Int]) -> String {
        var parts = ["\((counts["done"] ?? 0).formatted()) transcribed"]
        if let n = counts["waiting"], n > 0 { parts.append("\(n.formatted()) waiting") }
        if let n = counts["failed"], n > 0 { parts.append("\(n.formatted()) failed") }
        return parts.joined(separator: " · ")
    }

    // ---------------------------------------------------------------- saving and loading

    private func save() {
        let client = session.client
        let changes = unsaved.send()
        saving = true
        Task {
            defer { saving = false }
            var now: NasSettings?, went = false
            let why = await session.attempt {
                went = true
                now = try await $0.save(settings: changes)
            }
            let took = now != nil
            if went, !took, session.client === client {
                // The NAS stores one change after another until it comes to one it refuses, and one whose
                // answer got lost on the way may have stored them all: it's asked what it has now
                _ = await session.attempt { now = try await $0.nasSettings() }
            }
            // Signed out, or gone to another NAS, while it was being saved
            guard session.client === client else { return }
            var isIn = false
            if let now {
                _ = round.ask()         // what the page asked before this isn't to be shown over it
                loaded = .here(now)
                isIn = unsaved.settle(with: now.values, saved: took)
                // What the NAS has saved is part of what's tried: a key it has goes only to the address it was
                // saved with. "Enter the API key to test this address" isn't true of that address once it's saved
                tries = [:]
                // The menu, the tabs, Photos and where uploads go follow what the settings say
                Task { await session.refreshConfig() }
            } else {
                unsaved.lose(went: went)
            }
            saved = isIn
            // All of it may be in whatever came back, and then nothing is wrong
            problem = isIn ? nil : why.map {
                Self.refusal($0, of: onPage + part.blocks.flatMap(\.fields))
                    + (went && now == nil ? " Some of your changes may be saved all the same." : "")
            }
        }
    }

    /// What the NAS said about a setting it couldn't use, with the name the setting has on the page
    /// instead of its own: "bad value for ntfy_url".
    nonisolated static func refusal(_ words: String, of fields: [SettingField]) -> String {
        let opening = "bad value for "
        guard words.hasPrefix(opening) else { return words }
        let key = words.dropFirst(opening.count)
        let field = fields.first {
            if case .words = $0.kind { false } else { $0.key == key }
        }
        guard let field else { return words }
        return "Nasby can't use what's in “\(field.label)”. Change it, then save again."
    }

    /// The web's "Find it on this NAS": the NAS looks on the ports Immich usually has, and the
    /// address it finds goes into the field, to be saved with the rest.
    private func findImmich() {
        guard loaded.value != nil else { return }
        finding = true
        found = nil
        Task {
            defer { finding = false }
            var hit: FoundService?
            var asked = false
            problem = await session.attempt { hit = try await $0.findImmich(); asked = true }
            // The settings as they are now: a Save that came back meanwhile may have put an address for links there
            guard asked, let settings = loaded.value else { return }
            if let hit {
                set("immich_url", .s(hit.url), settings)
                // As the web does: where no address for links is set, it's this NAS's own with Immich's port
                if value("immich_public_url", settings).text.isEmpty, let open = hit.forLinks(reaching: session.client?.base) {
                    set("immich_public_url", .s(open), settings)
                }
            }
            found = FoundService.words(hit)
        }
    }

    private func test() {
        testing = true
        tested = nil
        Task {
            var reply: Tested?
            problem = await session.attempt { reply = try await $0.testAlerts() }
            tested = reply
            await lookAround()
            testing = false
            // Said once, when it comes: the row VoiceOver is on only gets a line under it
            guard let reply, (try? await Task.sleep(for: .milliseconds(700))) != nil else { return }
            AccessibilityNotification.Announcement(Self.words(sent: reply)).post()
        }
    }

    /// How sending a test alert went, in the NAS's words where it gave any.
    nonisolated static func words(sent tested: Tested) -> String {
        if let said = tested.message, !said.isEmpty { return said }
        return tested.ok ? "Sent. Check your phone." : "It couldn't be sent."
    }

    private func preview() {
        previewing = true
        Task {
            defer { previewing = false }
            var reply: WeeklyEmail?
            problem = await session.attempt { reply = try await $0.weeklyEmail() }
            if let reply { weekly = reply.text }
        }
    }

    private func sendWeekly() {
        mailing = true
        mailed = false
        Task {
            defer { mailing = false }
            var done = false
            problem = await session.attempt {
                try await $0.sendWeeklyEmail()
                done = true
            }
            mailed = done
        }
    }

    private func load() async {
        await session.load($loaded, round: $round) { try await $0.nasSettings() }
        await lookAround()
    }

    /// After the page couldn't be had: everything on it once more.
    private func again() async {
        await load()
        if watches { updating.wake() }
    }

    /// The links and counts beside the settings, for the parts that show any. A NAS that doesn't
    /// answer this leaves them out; the settings are still there to change.
    private func lookAround() async {
        guard !watches, let client = session.client else { return }
        if part.blocks.contains(where: { $0.extra == .versionsRoom }) {
            if let got = try? await client.versionsRoom() { versionsRoom = got }
        }
        if part.blocks.contains(where: { $0.extra?.showsAround == true }) {
            if let got = try? await client.connections() { around = got }
        }
    }
}
