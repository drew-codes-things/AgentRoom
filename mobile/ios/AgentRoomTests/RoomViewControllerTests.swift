import WebKit
import XCTest
@testable import AgentRoom

@MainActor
final class RoomViewControllerTests: XCTestCase {
    private let roomThatIsNotThere = "https://room.invalid"
    private let settingsName = "RoomViewControllerTests"
    private var window: UIWindow?

    private func openApp() throws -> (RoomViewController, RoomStore) {
        let saved = try XCTUnwrap(UserDefaults(suiteName: settingsName))
        saved.removePersistentDomain(forName: settingsName)
        let store = RoomStore(saved: saved, key: settingsName)
        store.room = roomThatIsNotThere
        let screen = RoomViewController(store: store)
        let window = UIWindow(frame: UIScreen.main.bounds)
        window.rootViewController = screen
        window.makeKeyAndVisible()
        self.window = window
        return (screen, store)
    }

    private func wait(for condition: @escaping () -> Bool) async throws {
        let end = Date().addingTimeInterval(30)
        while !condition() && Date() < end { try await Task.sleep(nanoseconds: 100_000_000) }
        XCTAssertTrue(condition())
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

    func testTheRoomSurvivesARestartAndABrokenSettingFallsBack() throws {
        let (_, store) = try openApp()
        XCTAssertEqual(store.room, roomThatIsNotThere)
        store.room = "http://room.invalid"
        XCTAssertEqual(store.room, defaultRoom)
    }
}
