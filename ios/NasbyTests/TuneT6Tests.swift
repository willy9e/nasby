import AVFoundation
import Network
import XCTest
@testable import Nasby

/// Music after a call or an alarm. The notice iOS gives is posted by hand, as the simulator has neither.
@MainActor final class TuneT6Tests: XCTestCase {
    private var music: Nasby.MusicPlayer { .shared }
    private var listener: NWListener!

    /// A NAS that takes the call and never answers, so a song stays on its way: playing, and not failed.
    override func setUp() async throws {
        listener = try NWListener(using: .tcp, on: .any)
        listener.newConnectionHandler = { $0.start(queue: .global()) }
        listener.start(queue: .global())
        try await until { (self.listener.port?.rawValue ?? 0) != 0 }
        music.stop()
        let nas = NasbyClient(base: URL(string: "http://127.0.0.1:\(listener.port!.rawValue)")!, token: "abc")
        music.play([Item(id: 1, path: "Music/a.mp3", name: "a.mp3")], at: 0, from: nas)
        XCTAssertTrue(music.isPlaying)
    }

    override func tearDown() async throws {
        music.standAside(false)
        music.stop()
        listener.cancel()
    }

    private func until(_ done: () -> Bool) async throws {
        for _ in 0..<200 where !done() { try await Task.sleep(for: .milliseconds(10)) }
        XCTAssertTrue(done())
    }

    /// iOS stops the player itself: nothing in the app has asked for it.
    private func systemPauses() async throws {
        let player = try XCTUnwrap(Mirror(reflecting: music).children.compactMap { $0.value as? AVPlayer }.first)
        player.pause()
        try await until { !self.music.isPlaying }
    }

    private func call(_ type: AVAudioSession.InterruptionType, resume: Bool = false) {
        var info: [String: Any] = [AVAudioSessionInterruptionTypeKey: type.rawValue]
        if type == .ended { info[AVAudioSessionInterruptionOptionKey] = resume ? AVAudioSession.InterruptionOptions.shouldResume.rawValue : 0 }
        NotificationCenter.default.post(name: AVAudioSession.interruptionNotification, object: AVAudioSession.sharedInstance(), userInfo: info)
    }

    func testItGoesOnAfterACall() async throws {
        call(.began)
        try await systemPauses()
        call(.ended, resume: true)
        XCTAssertTrue(music.isPlaying)
    }

    func testItGoesOnWhenIOSPausedItBeforeSayingSo() async throws {
        try await systemPauses()
        call(.began)
        call(.ended, resume: true)
        XCTAssertTrue(music.isPlaying)
    }

    func testItStaysQuietWhenIOSDoesntAskForItBack() async throws {
        call(.began)
        try await systemPauses()
        call(.ended)
        XCTAssertFalse(music.isPlaying)
        // Nor does a later "you may go on" bring back what that one left
        call(.ended, resume: true)
        XCTAssertFalse(music.isPlaying)
    }

    func testMusicPausedByHandStaysPaused() {
        // Just before the call, and during it
        music.pause()
        call(.began)
        call(.ended, resume: true)
        XCTAssertFalse(music.isPlaying)
        music.resume()
        call(.began)
        music.pause()
        call(.ended, resume: true)
        XCTAssertFalse(music.isPlaying)
    }

    func testAClosedPlayerStaysClosed() {
        call(.began)
        music.stop()
        call(.ended, resume: true)
        XCTAssertFalse(music.isPlaying)
        XCTAssertNil(music.current)
    }

    func testMusicStandingAsideForAFilmStaysQuiet() {
        music.standAside(true)
        call(.began)
        call(.ended, resume: true)
        XCTAssertFalse(music.isPlaying)
        // Nor when the film starts while the call is on
        music.standAside(false)
        music.resume()
        call(.began)
        music.standAside(true)
        call(.ended, resume: true)
        XCTAssertFalse(music.isPlaying)
    }

    func testWhatWasntPlayingDoesntStart() async throws {
        // Headphones out some while before the alarm
        try await systemPauses()
        try await Task.sleep(for: .seconds(2.2))
        call(.began)
        call(.ended, resume: true)
        XCTAssertFalse(music.isPlaying)
    }
}
