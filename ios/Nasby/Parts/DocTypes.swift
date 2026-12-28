import SwiftUI

/// The NAS's document types, named and sorted as in the web app.
enum DocTypes {
    /// "other" isn't a kind of document: none was found for the file, so that's what's shown.
    nonisolated static func name(_ type: String) -> String { type == "other" ? "Uncategorized" : type }

    /// The same where it stands by itself: "Vital Record".
    nonisolated static func title(_ type: String) -> String { name(type).capitalized }

    /// Some types under one heading.
    struct Group: Identifiable, Hashable {
        /// Empty for those that stand under none.
        var label: String
        var types: [String]
        var id: String { label }
    }

    /// `types` under the NAS's headings, in the headings' order; within each they stay in the order they came in. What's
    /// under none of them (a type of one's own, one from before) comes last. A NAS up to 0.24.0 has no headings.
    nonisolated static func sorted(_ types: [String], by groups: [ServerConfig.DocTypeGroup]?) -> [Group] {
        let groups = groups ?? [], had = Set(groups.flatMap(\.types))
        let under = groups.map { group in Group(label: group.label, types: types.filter(Set(group.types).contains)) }
        return (under + [Group(label: "", types: types.filter { !had.contains($0) })]).filter { !$0.types.isEmpty }
    }

    /// All of the NAS's types to choose from, as it orders them, and `now` too if it isn't among them.
    nonisolated static func all(on nas: ServerConfig?, with now: String = "") -> [Group] {
        let groups = nas?.docTypeGroups ?? [], types = nas?.docTypes ?? [], inGroups = groups.flatMap(\.types)
        let known = inGroups + types.filter { !inGroups.contains($0) }
        return sorted(now.isEmpty || known.contains(now) ? known : known + [now], by: groups)
    }

    /// Their rows in a picker, under their headings. `tag` is what the picker knows a type by.
    struct Options<Value: Hashable>: View {
        var groups: [Group]
        var tag: (String) -> Value

        var body: some View {
            ForEach(groups) { group in
                if group.label.isEmpty { rows(group) } else { Section(group.label) { rows(group) } }
            }
        }

        private func rows(_ group: Group) -> some View {
            ForEach(group.types, id: \.self) { Text(DocTypes.title($0)).tag(tag($0)) }
        }
    }
}

extension DocTypes.Options where Value == String {
    init(groups: [DocTypes.Group]) { self.init(groups: groups) { $0 } }
}
