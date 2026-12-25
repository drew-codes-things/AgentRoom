import Network
import WebKit
import XCTest
@testable import AgentRoom

private final class SilentServer {
    private let listener: NWListener
    private var callers: [NWConnection] = []
    var port: UInt16? { listener.port?.rawValue }
    var hasCaller: Bool { !callers.isEmpty }

    init() throws {
        listener = try NWListener(using: .tcp)
        listener.newConnectionHandler = { [weak self] caller in
            self?.callers.append(caller)
            caller.start(queue: .main)
        }
        listener.start(queue: .main)
    }

    func hangUp() {
        listener.cancel()
        callers.forEach { $0.cancel() }
    }
}

@MainActor
final class RoomViewControllerTests: XCTestCase {
    private let roomThatIsNotThere = "https://room.invalid"
    private let settingsName = "RoomViewControllerTests"
    private let secondsForASlowMac = 120.0
    private var window: UIWindow?

    private func openApp() throws -> (RoomViewController, RoomStore) {
        let saved = try XCTUnwrap(UserDefaults(suiteName: settingsName))
        saved.removePersistentDomain(forName: settingsName)
        let store = RoomStore(saved: saved, key: settingsName)
        store.room = roomThatIsNotThere
        let screen = RoomViewController(store: store)
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.first as? UIWindowScene)
        let window = UIWindow(windowScene: scene)
        window.rootViewController = screen
        window.makeKeyAndVisible()
        self.window = window
        return (screen, store)
    }

    private func wait(for condition: @escaping () -> Bool) async throws {
        let end = Date().addingTimeInterval(secondsForASlowMac)
        while !condition() && Date() < end { try await Task.sleep(nanoseconds: 100_000_000) }
        XCTAssertTrue(condition())
    }

    private func wait(until condition: String, in page: WKWebView) async throws {
        let end = Date().addingTimeInterval(secondsForASlowMac)
        var isMet = false
        while !isMet && Date() < end {
            isMet = try await page.evaluateJavaScript(condition) as? Bool ?? false
            try await Task.sleep(nanoseconds: 100_000_000)
        }
        let sizes = try await page.evaluateJavaScript("innerHeight + \" high, field ends at \" + document.activeElement.getBoundingClientRect().bottom")
        XCTAssertTrue(isMet, "\(condition): \(sizes ?? "")")
    }

    func testTheFirstLoadSaysThatItIsConnecting() throws {
        let (screen, _) = try openApp()
        XCTAssertFalse(screen.troubleView.isHidden)
        XCTAssertEqual(screen.troubleView.title.text, "Connecting…")
        XCTAssertFalse(screen.troubleView.retry.isEnabled)
    }

    func testARoomOutOfReachShowsAPageWithARetryButton() async throws {
        let (screen, _) = try openApp()
        try await wait { screen.trouble == .unreachable }
        XCTAssertFalse(screen.troubleView.isHidden)
        XCTAssertTrue(screen.troubleView.retry.isEnabled)
        XCTAssertEqual(screen.troubleView.title.text, "Can't reach the room")
    }

    func testTryAgainAnswersAlsoAfterAnInviteWasOpened() async throws {
        let (screen, _) = try openApp()
        try await wait { screen.trouble == .unreachable }
        let invite = roomThatIsNotThere + "/room#invite=abc"
        screen.page.loadSimulatedRequest(URLRequest(url: try XCTUnwrap(URL(string: invite))), responseHTML: "<p>The room</p>")
        try await wait { screen.trouble == nil && screen.troubleView.isHidden }
        _ = try await screen.page.evaluateJavaScript("history.replaceState(null, '', '/room'); location.reload(); 1")
        try await wait { screen.trouble == .unreachable }
        screen.troubleView.retry.sendActions(for: .primaryActionTriggered)
        try await wait { screen.trouble == nil }
        try await wait { screen.trouble == .unreachable }
        XCTAssertTrue(screen.troubleView.retry.isEnabled)
    }

    func testPagesGetNoWayIntoTheApp() async throws {
        let (screen, _) = try openApp()
        let kind = try await screen.page.evaluateJavaScript("typeof window.webkit") as? String
        XCTAssertEqual(kind, "undefined")
    }

    func testALinkForAnotherRoomAsksFirst() async throws {
        let (screen, store) = try openApp()
        screen.open(try XCTUnwrap(readLink("https://other.invalid/room#invite=abc")))
        try await wait { screen.presentedViewController is UIAlertController }
        XCTAssertEqual(store.room, roomThatIsNotThere)
        XCTAssertEqual(screen.room, roomThatIsNotThere)
    }

    func testAnInviteForTheOpenRoomLoadsItsPageAgain() async throws {
        let (screen, _) = try openApp()
        try await wait { screen.trouble == .unreachable }
        let address = try XCTUnwrap(URL(string: startPage(of: roomThatIsNotThere)))
        screen.page.loadSimulatedRequest(URLRequest(url: address), responseHTML: "<p>The room</p>")
        try await wait { screen.trouble == nil && screen.troubleView.isHidden }
        screen.open(try XCTUnwrap(readLink(roomThatIsNotThere + "/room#invite=abc")))
        try await wait { screen.trouble == .unreachable }
    }

    func testAPageThatWaitsForItsStylesheetIsNotShownEmpty() async throws {
        let (screen, _) = try openApp()
        try await wait { screen.trouble == .unreachable }
        let server = try SilentServer()
        try await wait { (server.port ?? 0) != 0 }
        let stylesheet = "https://127.0.0.1:\(try XCTUnwrap(server.port))/fonts.css"
        let address = try XCTUnwrap(URL(string: startPage(of: roomThatIsNotThere)))
        screen.page.loadSimulatedRequest(
            URLRequest(url: address),
            responseHTML: "<link rel=stylesheet href=\"\(stylesheet)\"><script>document.title = \"Room\"</script><p>The room</p>")
        try await wait { screen.trouble == nil && server.hasCaller }
        try await Task.sleep(nanoseconds: 1_000_000_000)
        XCTAssertFalse(screen.troubleView.isHidden)
        server.hangUp()
        try await wait { screen.troubleView.isHidden }
    }

    func testTheFocusedFieldStaysInViewWhenTheKeyboardTakesSpace() async throws {
        try await showFieldInShrinkingPage(style: "position:fixed;inset:0;overflow:auto", script: "")
    }

    func testTheFocusedFieldStaysInViewWhenThePartsShrinkAfterThePage() async throws {
        try await showFieldInShrinkingPage(
            style: "position:fixed;top:0;left:0;right:0;height:700px;overflow:auto",
            script: "addEventListener('resize', () => setTimeout(() => { document.querySelector('div').style.height = '300px'; }, 1500))")
    }

    private func showFieldInShrinkingPage(style: String, script: String) async throws {
        let (screen, _) = try openApp()
        try await wait { screen.trouble == .unreachable }
        let address = try XCTUnwrap(URL(string: startPage(of: roomThatIsNotThere)))
        let form = "<div style=\"\(style)\"><input style=\"display:block;margin:400px 0\"></div><script>\(script)</script>"
        screen.page.loadSimulatedRequest(
            URLRequest(url: address), responseHTML: "<meta name=viewport content=\"width=device-width\">" + form)
        try await wait { screen.trouble == nil && screen.troubleView.isHidden }
        screen.page.autoresizingMask = []
        try await wait(until: "innerHeight > 500", in: screen.page)
        _ = try await screen.page.evaluateJavaScript("document.querySelector(\"input\").focus(); 1")
        screen.page.frame.size.height = 300
        try await wait(until: "innerHeight === 300", in: screen.page)
        try await wait(until: "document.activeElement.getBoundingClientRect().bottom <= innerHeight + 1", in: screen.page)
    }

    func testTheRoomSurvivesARestartAndABrokenSettingFallsBack() throws {
        let (_, store) = try openApp()
        XCTAssertEqual(store.room, roomThatIsNotThere)
        store.room = "http://room.invalid"
        XCTAssertEqual(store.room, defaultRoom)
    }
}
