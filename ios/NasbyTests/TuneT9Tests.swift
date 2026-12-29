import Network
import XCTest
@testable import Nasby

/// A NAS that gives every request the same reply, over a real connection.
private final class Sending: Sendable {
    /// What becomes of the body: all of it, or a part and then the line is dropped, or a part and then nothing more.
    enum Ending: Sendable { case whole, cut(at: Int), stalls(at: Int) }

    private let listener: NWListener
    private let lines = Locked<[NWConnection]>([])

    init(status: String = "200 OK", body: Data, ending: Ending = .whole, silent: Bool = false) async throws {
        listener = try NWListener(using: .tcp, on: .any)
        listener.newConnectionHandler = { [lines] line in
            lines.value.append(line)
            line.start(queue: .global())
            line.receive(minimumIncompleteLength: 1, maximumLength: 1 << 14) { _, _, _, _ in
                guard !silent else { return }
                let head = "HTTP/1.1 \(status)\r\nContent-Type: application/octet-stream\r\nContent-Length: \(body.count)\r\nConnection: close\r\n\r\n"
                let part = switch ending {
                case .whole: body
                case .cut(let at), .stalls(let at): body.prefix(at)
                }
                line.send(content: Data(head.utf8), completion: .contentProcessed { _ in })
                line.send(content: part, completion: .contentProcessed { _ in
                    switch ending {
                    case .whole: line.send(content: nil, isComplete: true, completion: .contentProcessed { _ in })
                    case .cut: line.cancel()
                    case .stalls: break
                    }
                })
            }
        }
        await withCheckedContinuation { (ready: CheckedContinuation<Void, Never>) in
            listener.stateUpdateHandler = { if case .ready = $0 { ready.resume() } }
            listener.start(queue: .global())
        }
    }

    var client: NasbyClient { NasbyClient(base: URL(string: "http://127.0.0.1:\(listener.port?.rawValue ?? 9)")!, token: "abc") }

    func close() {
        listener.cancel()
        lines.value.forEach { $0.cancel() }
    }
}

/// A file on its way from the NAS to this iPhone.
final class TuneT9Tests: XCTestCase {
    private var folder = FileManager.default.temporaryDirectory

    override func setUpWithError() throws {
        folder = FileManager.default.temporaryDirectory.appendingPathComponent("TuneT9Tests-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    }

    override func tearDownWithError() throws { try FileManager.default.removeItem(at: folder) }

    private var left: [String] { get throws { try FileManager.default.contentsOfDirectory(atPath: folder.path) } }

    /// Bytes that don't repeat in step with any piece they could come in.
    private static func varying(_ count: Int) -> Data {
        var data = Data(count: count)
        data.withUnsafeMutableBytes { raw in
            var seed: UInt64 = 0x9E37_79B9
            for i in raw.indices {
                seed = seed &* 6_364_136_223_846_793_005 &+ 1
                raw[i] = UInt8(truncatingIfNeeded: seed >> 33)
            }
        }
        return data
    }

    func testAFileArrivesByteForByteWhereItWasAskedFor() async throws {
        let sent = Self.varying(30 << 20)
        let nas = try await Sending(body: sent)
        defer { nas.close() }
        let client = nas.client, told = Locked<[Double]>([]), heard = Locked<[Int]>([])
        let file = try await client.download(client.fileURL(1), into: folder, progress: { told.value.append($0) },
                                             answered: { heard.value.append($0.statusCode) })
        XCTAssertEqual(file.deletingLastPathComponent().standardizedFileURL.path, folder.standardizedFileURL.path)
        XCTAssertEqual(try left, [file.lastPathComponent])
        XCTAssertTrue(try Data(contentsOf: file) == sent)
        XCTAssertEqual(heard.value, [200])
        let steps = told.value
        XCTAssertGreaterThan(steps.count, 5)
        XCTAssertLessThanOrEqual(steps.count, 50)
        XCTAssertTrue(zip(steps, steps.dropFirst()).allSatisfy { $1 - $0 >= 0.0199 }, "\(steps)")
        XCTAssertGreaterThan(steps.last ?? 0, 0.97)
        XCTAssertLessThanOrEqual(steps.last ?? 2, 1)
    }

    func testTheExpectedSizeCountsForMoreThanTheNASs() async throws {
        let nas = try await Sending(body: Self.varying(4 << 20))
        defer { nas.close() }
        let client = nas.client, told = Locked<[Double]>([])
        _ = try await client.download(client.fileURL(1), expecting: 8 << 20, into: folder, progress: { told.value.append($0) })
        XCTAssertEqual(told.value.last ?? 0, 0.5, accuracy: 0.03)
        told.value = []
        _ = try await client.download(client.fileURL(1), expecting: 1 << 20, into: folder, progress: { told.value.append($0) })
        XCTAssertEqual(told.value.max(), 1)
    }

    func testARefusalGivesTheNASsWordsAndLeavesNoFile() async throws {
        // Longer than what's read of a refusal, too
        for padding in [0, 1 << 16] {
            let body = Data((#"{"detail": "Not for you."}"# + String(repeating: " ", count: padding)).utf8)
            let nas = try await Sending(status: "403 Forbidden", body: body)
            defer { nas.close() }
            let client = nas.client, heard = Locked(0)
            do {
                _ = try await client.download(client.fileURL(1), into: folder, answered: { _ in heard.value += 1 })
                XCTFail("It wasn't given")
            } catch {
                // Cut off in the middle of its spaces, the long one is still JSON
                XCTAssertEqual(error as? APIError, .notAllowed("Not for you."), "\(error)")
            }
            XCTAssertEqual(heard.value, 0)
            XCTAssertEqual(try left, [])
        }
    }

    func testAConnectionThatBreaksOffHalfwayLeavesNoFile() async throws {
        let nas = try await Sending(body: Self.varying(4 << 20), ending: .cut(at: 2 << 20))
        defer { nas.close() }
        let client = nas.client
        do {
            _ = try await client.download(client.fileURL(1), into: folder)
            XCTFail("Half a file isn't the file")
        } catch {
            guard case .unreachable = error as? APIError else { return XCTFail("\(error)") }
        }
        XCTAssertEqual(try left, [])
    }

    func testACancelMidwayStopsAtOnceAndLeavesNoFile() async throws {
        let nas = try await Sending(body: Self.varying(8 << 20), ending: .stalls(at: 4 << 20))
        defer { nas.close() }
        let client = nas.client, into = folder, part = Locked(0.0)
        let load = Task { try await client.download(client.fileURL(1), into: into, progress: { part.value = $0 }) }
        for _ in 0..<500 where part.value < 0.2 { try await Task.sleep(for: .milliseconds(10)) }
        XCTAssertGreaterThanOrEqual(part.value, 0.2)
        try await assertCancelled(load)
    }

    func testACancelBeforeAnyAnswerStopsAtOnce() async throws {
        let nas = try await Sending(body: Data(), silent: true)
        defer { nas.close() }
        let client = nas.client, into = folder
        let load = Task { try await client.download(client.fileURL(1), into: into) }
        try await Task.sleep(for: .milliseconds(300))
        try await assertCancelled(load)
    }

    private func assertCancelled(_ load: Task<URL, Error>) async throws {
        let from = ContinuousClock.now
        load.cancel()
        do {
            _ = try await load.value
            XCTFail("It was called off")
        } catch {
            XCTAssertTrue(error is CancellationError, "\(error)")
        }
        XCTAssertLessThan(ContinuousClock.now - from, .seconds(3))
        XCTAssertEqual(try left, [])
    }

    /// A full disk, as near as a test can have one: for a moment no file may grow past 1 MB.
    func testAWriteThatFailsSaysSoAndLeavesNoFile() async throws {
        let nas = try await Sending(body: Self.varying(8 << 20))
        defer { nas.close() }
        let client = nas.client
        var was = rlimit()
        getrlimit(RLIMIT_FSIZE, &was)
        let before = signal(SIGXFSZ, SIG_IGN)
        var small = rlimit(rlim_cur: 1 << 20, rlim_max: was.rlim_max)
        setrlimit(RLIMIT_FSIZE, &small)
        defer {
            setrlimit(RLIMIT_FSIZE, &was)
            signal(SIGXFSZ, before)
        }
        do {
            _ = try await client.download(client.fileURL(1), into: folder)
            XCTFail("There was no room")
        } catch {
            XCTAssertFalse(error is CancellationError, "\(error)")
            XCTAssertNil(error as? APIError, "\(error)")
        }
        XCTAssertEqual(try left, [])
    }

    /// Taking a file byte by byte keeps a whole processor core busy for as long as it lasts.
    func testAFileCostsTheProcessorLittle() async throws {
        let nas = try await Sending(body: Data(count: 100 << 20))
        defer { nas.close() }
        let client = nas.client
        func busy() -> Double {
            var use = rusage()
            getrusage(RUSAGE_SELF, &use)
            return [use.ru_utime, use.ru_stime].reduce(0) { $0 + Double($1.tv_sec) + Double($1.tv_usec) / 1e6 }
        }
        let (from, began) = (busy(), ContinuousClock.now)
        _ = try await client.download(client.fileURL(1), into: folder)
        let (used, took) = (busy() - from, ContinuousClock.now - began)
        print("TuneT9: 100 MB took \(took), processor \(used) s")
        XCTAssertLessThan(used, 1)
    }
}
