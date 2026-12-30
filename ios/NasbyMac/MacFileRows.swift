import SwiftUI

// A list of files as a Mac has it: one line to a file, its date and size in columns under their names.

private enum MacColumns {
    static let thumb: CGFloat = 20
    static let day: CGFloat = 74
    static let size: CGFloat = 54
}

/// One file's line.
struct MacFileFace: View {
    var item: Item
    /// What more is said after the name, where there's room: where the file is, or the words that matched.
    var note: AnyView?
    /// The list has room to say when the file needs you in words. A narrower one has a clock that says it when pointed at.
    var wide: Bool

    var body: some View {
        HStack(spacing: 8) {
            ItemThumb(item: item, size: MacColumns.thumb)
            Text(item.displayName).foregroundStyle(Theme.ink).lineLimit(1).truncationMode(.middle).layoutPriority(1)
            if let note { note.font(.caption).foregroundStyle(Theme.muted).lineLimit(1) }
            Spacer(minLength: 0)
            if let expires = item.expires {
                if wide {
                    DueChip(expires: expires, daysLeft: Words.daysUntil(expires)).fixedSize()
                } else {
                    Image(systemName: "clock").font(.caption).foregroundStyle(Theme.muted)
                        .help("Ends or is due \(expires.asDay)")
                        .accessibilityLabel("Ends or is due \(expires.asDay)")
                }
            }
            Group {
                Text(Words.day(item.mtime) ?? "").frame(width: MacColumns.day, alignment: .trailing)
                Text(Words.size(item.size) ?? "").frame(width: MacColumns.size, alignment: .trailing)
            }
            .font(.caption).monospacedDigit().foregroundStyle(Theme.muted).lineLimit(1)
        }
        .frame(height: 22)
        .help(item.displayName)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }
}

/// The columns' names, over the first file.
struct MacFileHeading: View {
    var body: some View {
        HStack(spacing: 8) {
            Text("Name").padding(.leading, MacColumns.thumb + 8)
            Spacer(minLength: 0)
            Text("Date").frame(width: MacColumns.day, alignment: .trailing)
            Text("Size").frame(width: MacColumns.size, alignment: .trailing)
        }
        .font(.caption.weight(.medium))
        .foregroundStyle(Theme.muted)
        .padding(.vertical, 5)
        .accessibilityHidden(true)
    }
}
