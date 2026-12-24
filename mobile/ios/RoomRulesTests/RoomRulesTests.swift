import XCTest
@testable import AgentRoom

final class RoomRulesTests: XCTestCase {
    private let room = "https://room.example.net"

    private func answer(_ kind: String, _ input: String) -> String {
        switch kind {
        case "address":
            switch readAddress(input) {
            case .success(let room): return room
            case .failure(let problem): return problem.rawValue
            }
        case "page": return decide(input, room: room, source: .tapped).rawValue
        case "moved": return decide(input, room: room, source: .moved).rawValue
        case "frame": return decide(input, room: room, source: .frame).rawValue
        case "link": return readLink(input)?.url ?? "NONE"
        case "file": return isForComputer(input) ? "COMPUTER" : "PHONE"
        default: return "unknown kind"
        }
    }

    func testEverySharedCaseHolds() throws {
        let file = URL(fileURLWithPath: #filePath).deletingLastPathComponent().appendingPathComponent("../../address-cases.tsv").standardized
        let cases = try String(contentsOf: file, encoding: .utf8).split(separator: "\n").map {
            $0.split(separator: "\t", omittingEmptySubsequences: false).map(String.init)
        }
        XCTAssertGreaterThan(cases.count, 100)
        for parts in cases {
            XCTAssertEqual(answer(parts[0], parts[1]), parts[2], "\(parts[0]) [\(parts[1])]")
        }
    }

    func testTheStartingRoomIsAValidAddress() {
        XCTAssertEqual(try? readAddress(defaultRoom).get(), defaultRoom)
    }

    func testALinkNamesItsOwnRoom() {
        XCTAssertEqual(readLink("https://other.example.net/room#invite=abc")?.room, "https://other.example.net")
    }

    func testOnlyFilesMadeByTheRoomItselfAreRead() {
        XCTAssertTrue(isFile("blob:https://room.example.net/1234", of: room))
        XCTAssertFalse(isFile("blob:null/1234", of: room))
        XCTAssertFalse(isFile("blob:https://room.example.net.evil.test/1234", of: room))
        XCTAssertFalse(isFile("https://room.example.net/1234", of: room))
    }

    func testAnswersOfTheRoomBecomeTheRightTrouble() {
        for status in [500, 502, 503, 521, 530] { XCTAssertEqual(troubleOfStatus(status, isRoomPage: true), .down) }
        XCTAssertEqual(troubleOfStatus(404, isRoomPage: true), .noRoom)
        XCTAssertNil(troubleOfStatus(404, isRoomPage: false))
        XCTAssertNil(troubleOfStatus(403, isRoomPage: true))
    }

    func testFailedLoadsBecomeTheRightTrouble() {
        XCTAssertEqual(troubleOfLoadError(NSURLErrorDomain, code: NSURLErrorNotConnectedToInternet), .unreachable)
        XCTAssertEqual(troubleOfLoadError(NSURLErrorDomain, code: NSURLErrorServerCertificateUntrusted), .insecure)
        XCTAssertNil(troubleOfLoadError(NSURLErrorDomain, code: NSURLErrorCancelled))
        XCTAssertNil(troubleOfLoadError("WebKitErrorDomain", code: 102))
    }
}
