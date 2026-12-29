import SwiftUI

// Browse's and Search's lists as the web app has them: two lines to a file, and what needs doing
// about it at the end. Where the list is wide, when it needs you, its size and its date stand in
// columns. And for an iPhone Duo that's open, a file's page beside its folder's list.

/// A file in Browse's or Search's list.
struct FileListRow: View {
    @Environment(\.dynamicTypeSize) private var typeSize
    var item: Item
    /// Among search results: the words that matched are the second line, else where the file is.
    var found = false
    /// The account's option "search.snippets".
    var snippets = true
    /// The list is wide: when it needs you, its size and its date stand in columns.
    var columns = false
    @ScaledMetric(relativeTo: .footnote) private var dueColumn: CGFloat = 112
    @ScaledMetric(relativeTo: .footnote) private var sizeColumn: CGFloat = 70
    @ScaledMetric(relativeTo: .footnote) private var dateColumn: CGFloat = 92

    /// The narrowest a list may be for columns, at the usual text size.
    static let wide: CGFloat = 600

    #if os(macOS)
    var body: some View {
        MacFileFace(item: item, note: found ? matched : nil, wide: columns)
    }

    /// Among search results, what matched or else where the file is.
    private var matched: AnyView? {
        if snippets, let snippet = item.snippet, !snippet.isEmpty { return AnyView(ResultRow.matched(Self.cut(snippet))) }
        let place = Upkeep.place(item.folder)
        return place.isEmpty ? nil : AnyView(Text(place))
    }
    #else
    var body: some View {
        let compact = Prefs.shared.compact, large = typeSize.isAccessibilitySize
        HStack(spacing: 12) {
            ItemThumb(item: item, size: compact ? 32 : 40)
            VStack(alignment: .leading, spacing: 2) {
                Text(item.displayName).foregroundStyle(Theme.ink).lineLimit(large ? 3 : 1)
                second.font(.footnote).foregroundStyle(Theme.muted).lineLimit(large ? 3 : 1)
                // Very large text has no room for it beside the name
                if large, !columns { due }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            // The line under a row starts at its name
            .alignmentGuide(.listRowSeparatorLeading) { $0[.leading] }
            if columns {
                due.frame(width: dueColumn, alignment: .leading)
                Group {
                    Text(Words.size(item.size) ?? "").frame(width: sizeColumn, alignment: .trailing)
                    Text(Words.day(item.mtime) ?? "").frame(width: dateColumn, alignment: .trailing)
                }
                .font(.footnote).monospacedDigit().foregroundStyle(Theme.muted).lineLimit(1)
            } else if !large {
                due
            }
        }
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }

    @ViewBuilder private var due: some View {
        if let expires = item.expires { DueChip(expires: expires, daysLeft: Words.daysUntil(expires)) }
    }

    @ViewBuilder private var second: some View {
        if found, snippets, let snippet = item.snippet, !snippet.isEmpty {
            ResultRow.matched(Self.cut(snippet))
        } else {
            let line = Self.line(item, found: found, columns: columns)
            if !line.isEmpty { Text(line) }
        }
    }
    #endif

    /// The second line without matched words. In a narrow list it's the size and the day. In columns
    /// those are at the side already, and it's the web's line: what Nasby read in the file, or the
    /// file's name where a title stands in for it. What's found comes from all over, so it says where.
    nonisolated static func line(_ item: Item, found: Bool, columns: Bool) -> String {
        let place = found ? Upkeep.place(item.folder) : nil
        guard columns else {
            return [place, Words.size(item.size), Words.day(item.mtime)].compactMap { $0 }.joined(separator: " · ")
        }
        let type = item.docType.flatMap { $0.isEmpty ? nil : DocTypes.name($0) }
        var facts = [type.map { $0.prefix(1).uppercased() + $0.dropFirst() }, item.correspondent, Words.money(item.amount)]
            .compactMap { $0 }.filter { !$0.isEmpty }
        if facts.isEmpty, item.title?.isEmpty == false { facts = [item.name] }
        return (facts + [place].compactMap { $0 }).joined(separator: " · ")
    }

    /// The line is cut at its end, so what comes long before the first matched word is left out.
    nonisolated static func cut(_ snippet: String) -> String {
        guard let mark = snippet.range(of: "<mark>") else { return snippet }
        let before = snippet[..<mark.lowerBound]
        guard before.count > 30 else { return snippet }
        // Only what's before the match is looked through for a place to cut
        let tail = before.suffix(24)
        let start = tail.firstIndex(where: \.isWhitespace).map { tail.index(after: $0) } ?? mark.lowerBound
        return String(snippet[start...])
    }
}

/// A file's page beside its folder's list, on an iPhone Duo that's open.
enum SideFile {
    /// Room for both: a screen that's wide and tall. An iPhone on its side is wide and low.
    nonisolated static func fits(width: CGFloat, across: UserInterfaceSizeClass?, height: UserInterfaceSizeClass?) -> Bool {
        #if os(iOS)
        across == .regular && height == .regular && width >= 700
        #else
        width >= 700        // a Mac's window has no sizes of an iPhone's kind
        #endif
    }

    /// How wide the list stays. The file has the rest.
    nonisolated static func listWidth(in width: CGFloat) -> CGFloat { min(440, max(330, (width * 0.42).rounded())) }

    /// Whether the file's page heard something that its row in the list doesn't say.
    nonisolated static func isNews(_ now: Item, to listed: Item) -> Bool {
        now.path != listed.path || now.title != listed.title || now.expires != listed.expires || now.size != listed.size
    }
}

/// What a file's page is told where it isn't a page of its own.
struct ItemPane {
    /// The folder's name, which the bar keeps while its list is beside the file.
    var title: String?
    /// The file went to the Trash. There's no page to go back from.
    var trashed: () -> Void
    /// The NAS said how the file is now.
    var heard: (Item) -> Void
}
