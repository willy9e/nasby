import SwiftUI

// The one line at the top of a page: its name, or a switch between its parts that says as much, a field to search it, and its
// buttons. On an iPhone Duo the clock stands in the same line, so the page itself begins right under it.

/// What a page's field looks through.
struct BarSearch {
    var text: Binding<String>
    var prompt: String
    /// The page is there for searching: its field is always in the bar, and says as much as a name would.
    var leads = false
    /// The Search key of the keyboard was tapped. A page that follows the typing needs nothing done.
    var submit: () -> Void = {}
}

#if os(iOS)
private struct PageBar<Head: View>: ViewModifier {
    var search: BarSearch?
    /// The page has something else in its bar for now, like the count of what's selected.
    var isOff: Bool
    /// How far the bar has to run for the field to stand beside the rest.
    var roomy: CGFloat
    /// The head says what page it is. Only the Mac has to know: its window shows a name besides.
    var namesItself = false
    @ViewBuilder var head: Head
    @Environment(TabRowState.self) private var row: TabRowState?
    /// The page was opened from another: there's a Back beside its name.
    @Environment(\.isPresented) private var isOpened
    /// The field was asked for, where it's a button until then.
    @State private var isOpen = false
    /// The keyboard is to come with the field: the button for it was tapped.
    @State private var isWanted = false
    /// How far the bar ran where somebody typed in the field last, and when that ended.
    @State private var typedIn: CGFloat?
    @State private var ended: Date?

    /// There's room for the field beside everything else.
    private var isRoomy: Bool { (row?.place.bar ?? 0) >= roomy }
    private var leads: Bool { search?.leads == true }
    private var showsField: Bool { search != nil && (leads || isRoomy || isOpen || goesOn || search?.text.wrappedValue.isEmpty == false) }
    /// The bar is made anew when an iPhone is folded, opened or turned, and its field with it. Whoever is typing goes on in the
    /// new one. The old one may have gone a moment before the bar is another. On the way back to a page that was left while
    /// typing that's long ago, and there's no keyboard for it.
    private var goesOn: Bool {
        guard let typedIn, typedIn != row?.place.bar else { return false }
        return ended.map { $0.timeIntervalSinceNow > -1 } ?? true
    }
    /// Beside Back and two buttons, a folded iPhone Duo that's held upright has little left before the clock. iOS leaves any
    /// heading of ours out there, and finds room for a page's own title.
    private var isLeftToTitle: Bool { isOpened && !showsField && !PageBarRoom.holds(PageBarRoom.forAHeading) }

    private func told(_ now: Bool, by bar: CGFloat?) {
        if now {
            (isWanted, isOpen, typedIn, ended) = (false, !isRoomy, bar, nil)
        } else if bar == row?.place.bar {
            ended = .now
            // Left without a word, it goes back to being a button
            if search?.text.wrappedValue.isEmpty != false { isOpen = false }
        }
    }

    func body(content: Content) -> some View {
        content
            .toolbar {
                if !isOff {
                    if !isLeftToTitle {
                        ToolbarItem(placement: .principal) {
                            HStack(spacing: 14) {
                                if !leads, isRoomy || !showsField { head.layoutPriority(1) }
                                #if os(iOS)
                                if showsField, let search {
                                    let bar = row?.place.bar
                                    BarField(search: search, isAsked: isWanted || goesOn, hasRoom: isRoomy, tell: { told($0, by: bar) },
                                             close: isRoomy || leads ? nil : { isOpen = false })
                                        .frame(maxWidth: leads ? 640 : 420)
                                }
                                #endif
                            }
                            // It takes what's free in the bar and stands at the left of it. It asks for little: the bar leaves
                            // out altogether what asks for more than there is.
                            .frame(idealWidth: 60, maxWidth: .infinity, alignment: .leading)
                            // iOS measures it once: folded, or opened, while the app runs, it would keep the width it had,
                            // or be given no more than it asks for
                            .id(row?.place.bar)
                        }
                    }
                    if search != nil, !showsField {
                        ToolbarItem(placement: .topBarTrailing) {
                            Button("Search", systemImage: "magnifyingglass") { (isOpen, isWanted) = (true, true) }.accessibilityIdentifier("barSearch")
                        }
                    }
                }
            }
            // Moving the page is reading it: the keyboard makes way
            .scrollDismissesKeyboard(search == nil ? .automatic : .immediately)
            .onChange(of: isOff) { _, off in if off { isOpen = false } }
            // Asked for where it's a button. Where it's always there, that has been answered
            .onChange(of: isRoomy) { _, now in if now { isOpen = false } }
    }
}

#endif

/// What a bar has room for, by how far it runs before the clock.
enum PageBarRoom {
    /// From here on a page's name, a field and two buttons stand side by side.
    nonisolated static let forTheField: CGFloat = 480
    /// The same with five tabs in place of the name.
    nonisolated static let forTabsAndField: CGFloat = 700
    /// Under this there's none for a heading of ours beside Back and two buttons.
    nonisolated static let forAHeading: CGFloat = 300

    /// Whether what's chosen about a page stands in its bar, beside its name. Where it doesn't, the page opens with it.
    @MainActor static func holds(_ needed: CGFloat = forTheField) -> Bool { Space.shared.bar >= needed }

    /// Whether a whole name has room there beside Back and a button. A page that opens with a cover and its name leaves the
    /// name to the bar then, which would be empty: the page has that line for something else.
    @MainActor static func fits(_ name: String) -> Bool {
        #if os(iOS)
        guard Space.shared.isTight, !UIApplication.shared.preferredContentSizeCategory.isAccessibilityCategory else { return false }
        return (name as NSString).size(withAttributes: [.font: UIFont.preferredFont(forTextStyle: .headline)]).width <= Space.shared.bar - 150
        #else
        return false        // the window's bar always shows the name
        #endif
    }
}

#if os(iOS)
/// The field itself. In a bar SwiftUI neither tells who has the keyboard nor gives it to anyone, so iOS's own field is asked.
private struct BarField: View {
    var search: BarSearch
    /// It has just been asked for, or was typed in when it was made anew: the keyboard comes with it.
    var isAsked: Bool
    /// It stands beside other things in a long bar. In a short one, what's typed gets the room of the magnifying glass, and that
    /// of the button to clear it when nobody types.
    var hasRoom: Bool
    /// Tells that somebody types in it, or doesn't any more.
    var tell: (Bool) -> Void
    /// Puts the field away. Nil where it's always there.
    var close: (() -> Void)?
    @State private var isTyped = false
    @State private var spot = ViewSpot()

    private func hears(_ note: Notification, _ now: Bool) {
        guard let field = note.object as? UITextField, field === spot.field else { return }
        isTyped = now
        tell(now)
    }

    var body: some View {
        let text = search.text, clears = close != nil || !text.wrappedValue.isEmpty && (hasRoom || isTyped || !Space.shared.isTight)
        HStack(spacing: 7) {
            if hasRoom || text.wrappedValue.isEmpty {
                Image(systemName: "magnifyingglass").font(.system(size: 15, weight: .medium)).foregroundStyle(Theme.muted).accessibilityHidden(true)
            }
            TextField(search.prompt, text: text)
                .font(.system(size: 16))
                .submitLabel(.search)
                .autocorrectionDisabled()               // names of films, people and files aren't in its dictionary
                .textInputAutocapitalization(.never)
                .onSubmit(search.submit)
                .accessibilityAddTraits(.isSearchField)
                .accessibilityIdentifier("barField")
            if clears {
                Button {
                    text.wrappedValue = ""
                    if let close {
                        spot.field?.resignFirstResponder()
                        close()
                    }
                } label: {
                    Image(systemName: "xmark.circle.fill").font(.system(size: 16)).foregroundStyle(Theme.muted)
                        .frame(width: 30, height: 38).contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(close == nil ? "Clear" : "Close the search")
                .accessibilityIdentifier("barFieldClear")
            }
        }
        .padding(.leading, 12)
        .padding(.trailing, clears ? 4 : 12)
        .frame(height: 38)
        .background(Theme.field, in: Capsule())
        .overlay { Capsule().stroke(Theme.line, lineWidth: 0.5) }
        .contentShape(Capsule())
        .onTapGesture { spot.field?.becomeFirstResponder() }
        .background { ViewFinder(spot: spot).accessibilityHidden(true) }
        .onReceive(NotificationCenter.default.publisher(for: UITextField.textDidBeginEditingNotification)) { hears($0, true) }
        .onReceive(NotificationCenter.default.publisher(for: UITextField.textDidEndEditingNotification)) { hears($0, false) }
        .task {
            // The bar has it in place a moment later
            guard isAsked else { return }
            for _ in 0..<20 {
                if spot.field?.becomeFirstResponder() == true { return }
                do { try await Task.sleep(for: .milliseconds(30)) } catch { return }
            }
        }
    }
}
#endif

/// A page's parts side by side in its bar, as one piece with the open one marked. They say what page it is, so its name
/// doesn't stand beside them.
struct BarTabs<Tab: Hashable>: View {
    var tabs: [Tab]
    @Binding var tab: Tab
    /// For a page that has a row of them itself where the bar has no room: its name stands here then, and the page is told.
    var name: String?
    var fits: Binding<Bool>?
    /// A part that's a symbol and not a word, filled while it's on. Its title is what's said for it.
    var icon: ((Tab) -> String?)?
    var title: (Tab) -> String

    var body: some View {
        #if os(macOS)
        // A window's bar asks for a row's whole width and drops what comes after it, the search field and the
        // account's button, when that doesn't fit: in a narrow window the menu stands here instead
        if isCramped { short } else { fitting }
        #else
        fitting
        #endif
    }

    #if os(macOS)
    private var isCramped: Bool {
        let page = Space.shared.width
        let row = tabs.reduce(6) { $0 + 26 + 6.3 * CGFloat(icon?($1) == nil ? title($1).count : 3) }
        // Beside the row: the page's own button, the field and the account's button, with the room between them
        return page > 0 && row + MacBar.fieldWidth(beside: page) + 118 > page
    }
    #endif

    @ViewBuilder private var short: some View {
        if let name { BarName(name: name).onAppear { tell(false) } } else { menu }
    }

    private var fitting: some View {
        // Beside a folded iPhone Duo's clock three parts are more than there's room for: one button there, with a menu
        ViewThatFits(in: .horizontal) {
            row(inside: 13).onAppear { tell(true) }
            row(inside: 9).onAppear { tell(true) }
            short
        }
        .dynamicTypeSize(...DynamicTypeSize.xLarge)              // the bar doesn't grow with the type: hold it to see it large
    }

    private func tell(_ now: Bool) { if fits?.wrappedValue != now { fits?.wrappedValue = now } }

    private func row(inside: CGFloat) -> some View {
        HStack(spacing: 0) {
            ForEach(tabs, id: \.self) { one in
                let isOn = one == tab
                Button { tab = one } label: {
                    ZStack {
                        if let symbol = icon?(one) {
                            Image(systemName: isOn ? "\(symbol).fill" : symbol)
                        } else {
                            // The bold word holds the width, so choosing one doesn't nudge the others along
                            Text(title(one)).fontWeight(.semibold).hidden()
                            Text(title(one)).fontWeight(isOn ? .semibold : .medium)
                        }
                    }
                    .font(.subheadline)
                    .foregroundStyle(isOn ? Theme.ink : Theme.muted)
                    .lineLimit(1)
                    .padding(.horizontal, inside)
                    .frame(height: 32)
                    .background { if isOn { Capsule().fill(Theme.ink.opacity(0.16)) } }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(isOn ? .isSelected : [])
                .accessibilityShowsLargeContentViewer { Text(title(one)) }
                .accessibilityLabel(title(one))
            }
        }
        .padding(3)
        .background(Theme.field, in: Capsule())
        .overlay { Capsule().stroke(Theme.line, lineWidth: 0.5) }
        .fixedSize()
        .accessibilityElement(children: .contain)
        .accessibilityAddTraits(.isTabBar)
    }

    private var menu: some View {
        Menu {
            Picker("Show", selection: $tab) { ForEach(tabs, id: \.self) { Text(title($0)).tag($0) } }
        } label: {
            HStack(spacing: 5) {
                Text(title(tab)).font(.headline).lineLimit(1)
                Image(systemName: "chevron.down").font(.system(size: 11, weight: .bold)).foregroundStyle(Theme.muted)
            }
            .foregroundStyle(Theme.ink)
            .frame(minHeight: 38)
            .contentShape(Rectangle())
        }
        .wholeLabel()
        .accessibilityLabel("Show")
        .accessibilityValue(title(tab))
    }
}

/// A page's name in its bar.
struct BarName: View {
    var name: String

    var body: some View {
        // A little smaller before anything is left out of it, and only then: told that it may be smaller, iOS made some names so
        // that had all the room they need, and pages next to each other had names of two sizes
        ViewThatFits(in: .horizontal) {
            Text(name).font(.headline).lineLimit(1)
            Text(name).font(.headline).lineLimit(1).truncationMode(.middle).minimumScaleFactor(0.8)
        }
            .foregroundStyle(Theme.ink)
            .dynamicTypeSize(...DynamicTypeSize.xLarge)
            .accessibilityAddTraits(.isHeader)
            .accessibilityShowsLargeContentViewer { Text(name) }
    }
}

extension View {
    /// To its bar a page is one, whatever it shows at the moment. Put on each thing that it can show, the bar would be made anew
    /// with every change, and the keyboard would go away in the middle of a word: Search shows other things from the second letter on.
    private func under(_ bar: PageBar<some View>) -> some View { ZStack { self }.modifier(bar) }

    /// A page's bar with something other than its name at the left of it, and a field to search the page.
    func pageBar(search: BarSearch?, isOff: Bool = false, roomy: CGFloat = PageBarRoom.forTheField, @ViewBuilder head: () -> some View) -> some View {
        under(PageBar(search: search, isOff: isOff, roomy: roomy, namesItself: true, head: head))
    }

    #if os(macOS)
    /// A folder's on a Mac. With a file beside the list its buttons follow the path, so that they stand over the list.
    /// Otherwise they stand at the bar's end, and the page makes the room before them itself.
    func folderBar(isOff: Bool, buttonsFollow: Bool, @ViewBuilder head: () -> some View) -> some View {
        under(PageBar(search: nil, isOff: isOff, roomy: PageBarRoom.forTheField, namesItself: true, buttonsFollow: buttonsFollow, head: head))
    }
    #endif

    /// A page's bar with its name, and a field to search the page.
    func pageBar(_ name: String, search: BarSearch?, isOff: Bool = false) -> some View {
        #if os(iOS)
        under(PageBar(search: search, isOff: isOff, roomy: PageBarRoom.forTheField) { BarName(name: name) })
        #else
        under(PageBar(search: search, isOff: isOff, roomy: PageBarRoom.forTheField) { EmptyView() })
        #endif
    }

    /// A page's bar with its name and, from a width on, what's chosen about the page: see `PageBarRoom.holds`.
    func pageBar(_ name: String, search: BarSearch? = nil, isOff: Bool = false, from needed: CGFloat = PageBarRoom.forTheField,
                 @ViewBuilder choices: () -> some View) -> some View {
        under(PageBar(search: search, isOff: isOff, roomy: PageBarRoom.forTheField) {
            HStack(spacing: 12) {
                #if os(iOS)
                BarName(name: name)
                #endif
                if PageBarRoom.holds(needed) { choices() }
            }
        })
    }
}
