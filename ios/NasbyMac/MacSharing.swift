import AppKit
import SwiftUI

// What iOS's share sheet does on an iPhone, under the same names: a small sheet with what's to be
// handed on, the Mac's own share menu and a way to save it.

/// A file, or several.
struct ShareSheet: View {
    var files: [URL]
    /// Those of them that this account has blurred: nothing here draws their picture.
    var veiled: Set<URL>
    /// They went somewhere: the sheet wasn't just closed.
    var shared: @MainActor () -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var problem: String?

    init(files: [URL], veiled: Set<URL> = [], shared: @escaping @MainActor () -> Void = {}) {
        (self.files, self.veiled, self.shared) = (files, veiled, shared)
    }
    init(file: URL, isVeiled: Bool = false) { self.init(files: [file], veiled: isVeiled ? [file] : []) }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            ScrollView {
                VStack(alignment: .leading, spacing: 8) {
                    ForEach(files, id: \.self) { file in
                        Label(file.lastPathComponent, systemImage: veiled.contains(file) ? "eye.slash" : "doc")
                            .lineLimit(1).truncationMode(.middle).textSelection(.enabled)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            if let problem { Text(problem).font(.footnote).foregroundStyle(Theme.warn) }
            HStack {
                SharingButton(items: { files.map(item) }, shared: went)
                Button("Save…") { save() }
                Spacer()
                Button("Done") { dismiss() }.keyboardShortcut(.cancelAction)
            }
            .buttonStyle(.bordered)
        }
        .padding(20)
    }

    /// A blurred picture goes with its name and a mark: the share menu draws what it's given, sharp.
    private func item(_ file: URL) -> Any {
        guard veiled.contains(file), let mark = NSImage(systemSymbolName: "eye.slash", accessibilityDescription: nil) else { return file }
        return NSPreviewRepresentingActivityItem(item: file as NSURL, title: file.lastPathComponent, image: mark, icon: mark)
    }

    private func went() {
        shared()
        dismiss()
    }

    private func save() {
        do {
            guard try Saving.save(files) else { return }
            went()
        } catch {
            problem = error.localizedDescription
        }
    }
}

/// Several pictures at once.
struct ShareFiles: View {
    var copies: [ShotCopy]

    var body: some View { ShareSheet(files: copies.map(\.file), veiled: Set(copies.filter(\.isVeiled).map(\.file))) }
}

/// The steps for adding a phone, as plain words.
struct StepsSheet: View {
    var words: String
    /// They went somewhere: the sheet wasn't just closed.
    var sent: @MainActor () -> Void
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            ScrollView { Text(words).textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading) }
            HStack {
                SharingButton(items: { [words] }, shared: went)
                Button("Copy") {
                    Clipboard.copy(words)
                    went()
                }
                Spacer()
                Button("Done") { dismiss() }.keyboardShortcut(.cancelAction)
            }
            .buttonStyle(.bordered)
        }
        .padding(20)
    }

    private func went() {
        sent()
        dismiss()
    }
}

/// "Share…", which opens the Mac's share menu. It says when something went out, which a `ShareLink` doesn't.
private struct SharingButton: View {
    var items: () -> [Any]
    var shared: @MainActor () -> Void
    @State private var spot = ViewSpot()
    @State private var listener = Listener()

    var body: some View {
        Button("Share…") {
            guard let view = spot.view else { return }
            listener.shared = shared
            let menu = NSSharingServicePicker(items: items())
            menu.delegate = listener
            menu.show(relativeTo: view.bounds, of: view, preferredEdge: .minY)
        }
        .background { ViewFinder(spot: spot).accessibilityHidden(true) }
    }

    @MainActor private final class Listener: NSObject, @preconcurrency NSSharingServicePickerDelegate, @preconcurrency NSSharingServiceDelegate {
        var shared: @MainActor () -> Void = {}

        func sharingServicePicker(_ picker: NSSharingServicePicker, delegateFor service: NSSharingService) -> (any NSSharingServiceDelegate)? { self }

        func sharingService(_ service: NSSharingService, didShareItems items: [Any]) { shared() }
    }
}

/// Saving copies where the person says. Nothing is ever written over without the panel's own question.
@MainActor
enum Saving {
    /// False when it was called off.
    static func save(_ files: [URL]) throws -> Bool {
        if files.count == 1, let file = files.first {
            let panel = NSSavePanel()
            panel.nameFieldStringValue = file.lastPathComponent
            guard panel.runModal() == .OK, let place = panel.url else { return false }
            try put(file, at: place)        // the panel has asked about one that's there already
            return true
        }
        let panel = NSOpenPanel()
        (panel.canChooseFiles, panel.canChooseDirectories, panel.canCreateDirectories) = (false, true, true)
        panel.prompt = "Save"
        guard panel.runModal() == .OK, let folder = panel.url else { return false }
        for file in files { try FileManager.default.copyItem(at: file, to: free(file.lastPathComponent, in: folder)) }
        return true
    }

    /// Copies to a place the person has agreed to. What's there stays until the copy is whole.
    static func put(_ file: URL, at place: URL) throws {
        let files = FileManager.default
        guard files.fileExists(atPath: place.path) else { return try files.copyItem(at: file, to: place) }
        let aside = try files.url(for: .itemReplacementDirectory, in: .userDomainMask, appropriateFor: place, create: true)
        defer { try? files.removeItem(at: aside) }
        let copy = aside.appendingPathComponent(place.lastPathComponent)
        try files.copyItem(at: file, to: copy)
        _ = try files.replaceItemAt(place, withItemAt: copy)
    }

    /// The name, or with a number after it when something in the folder has it.
    static func free(_ name: String, in folder: URL) -> URL {
        let stem = (name as NSString).deletingPathExtension, type = (name as NSString).pathExtension
        var place = folder.appendingPathComponent(name), number = 1
        while FileManager.default.fileExists(atPath: place.path) {
            number += 1
            place = folder.appendingPathComponent(type.isEmpty ? "\(stem) \(number)" : "\(stem) \(number).\(type)")
        }
        return place
    }
}
