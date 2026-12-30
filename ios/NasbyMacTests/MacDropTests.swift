import Foundation
import Testing
import UniformTypeIdentifiers
@testable import Nasby

@MainActor
struct MacDropTests {
    private func place() throws -> URL {
        let url = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
        try FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        return url
    }

    private func item(_ name: String, sensitive: Bool = false) throws -> Item {
        let json = "{\"id\":7,\"name\":\"\(name)\",\"path\":\"House/\(name)\",\"kind\":\"pdf\",\"size\":3,\"sensitive\":\(sensitive)}"
        return try JSONDecoder().decode(Item.self, from: Data(json.utf8))
    }

    @Test func aFolderIsRefusedInWordsAndTheFilesGoOn() throws {
        let here = try place()
        let file = here.appendingPathComponent("a.txt"), folder = here.appendingPathComponent("Plans", isDirectory: true)
        try Data("abc".utf8).write(to: file)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let what = MacDrop.sorted([file, folder])
        #expect(what.files == [file])
        #expect(MacDrop.refusal(what.folders) == "Only files can be sent. “Plans” is a folder.")
        #expect(MacDrop.refusal(["a", "b"]) == "Only files can be sent. 2 of these are folders.")
        #expect(MacDrop.refusal([]) == nil)
    }

    @Test func noCopyLeavesWhereTheAccountMayNotGetItOrThePictureIsVeiled() throws {
        #expect(MacDrop.mayTakeOut(try item("a.pdf"), mayGet: true, mode: .blur))
        #expect(!MacDrop.mayTakeOut(try item("a.pdf"), mayGet: false, mode: .show))
        #expect(!MacDrop.mayTakeOut(try item("a.pdf", sensitive: true), mayGet: true, mode: .blur))
        #expect(!MacDrop.mayTakeOut(try item("a.pdf", sensitive: true), mayGet: true, mode: .hide))
        let provider = MacDrop.provider(for: try item("a.pdf"), copy: nil)
        #expect(provider.registeredTypeIdentifiers == [MacDrop.ownType.identifier])
    }

    @Test func aDraggedFileCarriesItsNumberAndIsFetchedWhole() async throws {
        let file = try place().appendingPathComponent("a.pdf")
        try Data("abc".utf8).write(to: file)
        let provider = MacDrop.provider(for: try item("a.pdf"), copy: { file })
        #expect(await MacDrop.own(in: [provider]) == 7)
        let got: Data? = await withCheckedContinuation { done in
            _ = provider.loadFileRepresentation(forTypeIdentifier: UTType.pdf.identifier) { url, _ in done.resume(returning: url.flatMap { try? Data(contentsOf: $0) }) }
        }
        #expect(got == Data("abc".utf8))
    }
}
