import AppKit
import SwiftUI

extension Insight {
    /// A log: small fixed-width type that can be selected and copied, opened at its newest lines, which are
    /// at the bottom. It scrolls by itself, so it goes in a box of a set height.
    struct LogText: NSViewRepresentable {
        var text: String

        func makeNSView(context: Context) -> Box {
            let scroll = Box()
            scroll.hasVerticalScroller = true
            scroll.drawsBackground = false
            // The older way to lay text out measures all of it at once, so "the end" is the end
            let view = NSTextView(usingTextLayoutManager: false)
            view.isEditable = false
            view.isSelectable = true
            view.drawsBackground = false
            view.textContainerInset = NSSize(width: 10, height: 10)
            view.textContainer?.lineFragmentPadding = 0
            view.textContainer?.widthTracksTextView = true
            view.isVerticallyResizable = true
            view.autoresizingMask = [.width]
            view.maxSize = NSSize(width: CGFloat.greatestFiniteMagnitude, height: .greatestFiniteMagnitude)
            view.font = .monospacedSystemFont(ofSize: 12, weight: .regular)
            view.setAccessibilityIdentifier("appDetailLog")
            scroll.documentView = view
            return scroll
        }

        func updateNSView(_ scroll: Box, context: Context) {
            guard let view = scroll.documentView as? NSTextView else { return }
            // Follows the app going light or dark by itself
            view.textColor = NSColor(Theme.ink)
            guard scroll.shown != text else { return }
            scroll.shown = text
            view.string = text
            scroll.opensAtEnd = true
            scroll.needsLayout = true
        }

        /// Goes to the last line once it has both its words and its room.
        final class Box: NSScrollView {
            /// The words it was last given.
            var shown: String?
            var opensAtEnd = false

            override func layout() {
                super.layout()
                guard opensAtEnd, bounds.height > 0, bounds.width > 0, let view = documentView as? NSTextView,
                      let container = view.textContainer else { return }
                opensAtEnd = false
                view.layoutManager?.ensureLayout(for: container)
                view.sizeToFit()
                view.scrollToEndOfDocument(nil)
            }
        }
    }
}

/// A calendar to pick a day in. "No end" is the page's own row above it.
struct DayCalendar: View {
    @Binding var day: String?
    /// The first that can be picked.
    var first: Date

    var body: some View {
        DatePicker("Last day", selection: Binding {
            max(day.flatMap { Dates.day($0) } ?? .now, first)
        } set: { picked in
            day = LastDay.text(Calendar.current.dateComponents([.era, .year, .month, .day], from: picked))
        }, in: first..., displayedComponents: .date)
        .datePickerStyle(.graphical)
        .labelsHidden()
        .frame(maxWidth: .infinity)
    }
}
