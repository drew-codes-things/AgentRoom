import Foundation

enum Trouble: Equatable {
    case unreachable, down, insecure, noRoom, moved, stopped

    var title: String {
        switch self {
        case .unreachable: return "Can't reach the room"
        case .down: return "The room is down"
        case .insecure: return "This connection is not safe"
        case .noRoom: return "No room here"
        case .moved: return "This address leads somewhere else"
        case .stopped: return "The page stopped"
        }
    }

    var message: String {
        switch self {
        case .unreachable:
            return "Check your connection. If other pages open, the room itself may be off for a while."
        case .down:
            return "Your connection works, but the room is not answering right now. Try again in a few minutes."
        case .insecure:
            return "The room could not prove that it is the real one, so nothing was opened. Check the date and time on this phone and the room's address."
        case .noRoom:
            return "There is a website at this address, but no room. Check the address in the settings."
        case .moved:
            return "The room sent this app to another address, and the app stays with the one you chose. If the room has moved, type its new address in the settings."
        case .stopped:
            return "The page used too much memory or ran into a fault. Your sign-in is still there."
        }
    }
}

private let firstServerFault = 500
private let notFound = 404
private let certificateFaults: Set<Int> = [
    NSURLErrorSecureConnectionFailed, NSURLErrorServerCertificateHasBadDate, NSURLErrorServerCertificateUntrusted,
    NSURLErrorServerCertificateHasUnknownRoot, NSURLErrorServerCertificateNotYetValid, NSURLErrorAppTransportSecurityRequiresSecureConnection,
]

func troubleOfStatus(_ status: Int, isRoomPage: Bool) -> Trouble? {
    if status >= firstServerFault { return .down }
    return status == notFound && isRoomPage ? .noRoom : nil
}

func troubleOfLoadError(_ domain: String, code: Int) -> Trouble? {
    guard domain == NSURLErrorDomain, code != NSURLErrorCancelled else { return nil }
    return certificateFaults.contains(code) ? .insecure : .unreachable
}
