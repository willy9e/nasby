import SwiftUI
import UniformTypeIdentifiers

// Drag and drop. Files from the Finder are sent the way picked ones are, so the NAS names a second one of the same
// name as it does for any upload. A file dragged out is fetched when it's let go. A file dragged onto a folder of
// Nasby's is the folder page's own Move, after its question.

@MainActor @Observable
final class MacDrop {
    static let shared = MacDrop()
    /// What couldn't be taken, in words.
    var problem: String?

    /// A file of Nasby's on its way over its own window. Nothing outside the app is told of it.
    nonisolated static let ownType = UTType(exportedAs: "app.nasby.dragged-file")

    /// What was dropped, apart: folders aren't sent.
    nonisolated static func sorted(_ urls: [URL]) -> (files: [URL], folders: [String]) {
        var files: [URL] = [], folders: [String] = []
        for url in urls {
            let scoped = url.startAccessingSecurityScopedResource()
            defer { if scoped { url.stopAccessingSecurityScopedResource() } }
            if (try? url.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) == true { folders.append(url.lastPathComponent) } else { files.append(url) }
        }
        return (files, folders)
    }

    nonisolated static func refusal(_ folders: [String]) -> String? {
        switch folders.count {
        case 0: nil
        case 1: "Only files can be sent. “\(folders[0])” is a folder."
        default: "Only files can be sent. \(folders.count) of these are folders."
        }
    }

    /// Sends what was dropped. Nil for the folder is the inbox.
    static func send(_ urls: [URL], to folder: String?, with session: Session) {
        let what = sorted(urls)
        if !what.files.isEmpty { Uploads.shared.send(files: what.files, to: folder, with: session) }
        shared.problem = refusal(what.folders)
    }

    static func urls(in providers: [NSItemProvider]) async -> [URL] {
        var urls: [URL] = []
        for provider in providers where provider.canLoadObject(ofClass: URL.self) {
            let url: URL? = await withCheckedContinuation { done in
                _ = provider.loadObject(ofClass: URL.self) { url, _ in done.resume(returning: url) }
            }
            if let url, url.isFileURL { urls.append(url) }
        }
        return urls
    }

    /// Whether a copy of this file may leave the app: not where the account may not get files, and not of a picture
    /// that's veiled for it.
    nonisolated static func mayTakeOut(_ item: Item, mayGet: Bool, mode: SensitiveMode) -> Bool { mayGet && !mode.veils(item.sensitive) }

    /// What a dragged row carries. `copy` brings the file here; without one the drag stays in the window.
    nonisolated static func provider(for item: Item, copy: (@Sendable () async throws -> URL)?) -> NSItemProvider {
        let provider = NSItemProvider()
        let id = Data("\(item.id)".utf8)
        provider.registerDataRepresentation(forTypeIdentifier: ownType.identifier, visibility: .ownProcess) { done in
            done(id, nil)
            return nil
        }
        guard let copy else { return provider }
        provider.suggestedName = item.name
        let type = UTType(filenameExtension: (item.name as NSString).pathExtension) ?? .data
        provider.registerFileRepresentation(forTypeIdentifier: type.identifier, fileOptions: [], visibility: .all) { done in
            // The completion handler is called once, from the task
            nonisolated(unsafe) let done = done
            Task {
                do { done(try await copy(), false, nil) } catch { done(nil, false, error) }
            }
            return nil
        }
        return provider
    }

    static func provider(for item: Item, in folder: String, session: Session) -> NSItemProvider {
        let client = session.client
        let may = mayTakeOut(item, mayGet: session.mayGetFiles(in: folder), mode: session.config?.sensitiveMode ?? .blur)
        return provider(for: item, copy: may ? client.map { client in
            { @Sendable in try await Opened.shared.file(for: item, from: client) { _ in } }
        } : nil)
    }

    /// The number of the file of Nasby's that's being dropped.
    static func own(in providers: [NSItemProvider]) async -> Int? {
        for provider in providers where provider.hasItemConformingToTypeIdentifier(ownType.identifier) {
            let data: Data? = await withCheckedContinuation { done in
                _ = provider.loadDataRepresentation(forTypeIdentifier: ownType.identifier) { data, _ in done.resume(returning: data) }
            }
            return data.flatMap { String(data: $0, encoding: .utf8) }.flatMap { Int($0) }
        }
        return nil
    }
}

/// A place files can be dropped on. It lights up while they're over it.
struct MacDropTarget: ViewModifier {
    /// Takes files from outside; nil where this account may not add.
    var send: (([URL]) -> Void)?
    /// Takes a file of Nasby's own; nil where nothing can be moved to.
    var move: ((Int) -> Void)?
    var corner = Theme.corner
    @State private var isOver = false

    private var types: [UTType] { (send == nil ? [] : [.fileURL]) + (move == nil ? [] : [MacDrop.ownType]) }

    func body(content: Content) -> some View {
        content
            .onDrop(of: types, isTargeted: $isOver) { providers in
                Task {
                    if providers.contains(where: { $0.hasItemConformingToTypeIdentifier(MacDrop.ownType.identifier) }) {
                        if let id = await MacDrop.own(in: providers) { move?(id) }
                    } else {
                        send?(await MacDrop.urls(in: providers))
                    }
                }
                return true
            }
            .overlay {
                if isOver && !types.isEmpty {
                    RoundedRectangle(cornerRadius: corner, style: .continuous)
                        .strokeBorder(Theme.shared.accent, lineWidth: 2)
                        .allowsHitTesting(false)
                }
            }
    }
}

extension View {
    /// A file's row or tile can be dragged.
    func macDrags(_ item: Item) -> some View { modifier(MacDrags(item: item)) }
}

private struct MacDrags: ViewModifier {
    var item: Item
    @Environment(\.fileClicks) private var clicks

    func body(content: Content) -> some View {
        if let drag = clicks?.drag { content.onDrag { drag(item) } } else { content }
    }
}
