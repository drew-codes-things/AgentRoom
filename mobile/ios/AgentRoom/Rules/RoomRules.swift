import Foundation

enum AddressProblem: String, Error {
    case empty = "EMPTY"
    case notHttps = "NOT_HTTPS"
    case badName = "BAD_NAME"
    case hasUsername = "HAS_USERNAME"
}

enum LinkDecision: String {
    case inApp = "IN_APP"
    case outside = "OUTSIDE"
    case refused = "REFUSED"
}

enum LinkSource {
    case tapped, moved, frame
}

struct RoomLink: Equatable {
    let room: String
    let url: String
}

private struct Address {
    let host: String
    let port: Int
    let path: String
    let fragment: String

    var origin: String { "https://" + host + (port == httpsPort ? "" : ":\(port)") }
}

let defaultRoom = "https://room.roomofais.xyz"
private let httpsPort = 443
private let maxPort = 65535
private let maxPortDigits = 5
private let maxHostLength = 253
private let maxLabelLength = 63
private let maxCodeLength = 200
private let aiPages = "site"
private let separator = "://"
private let digits = Set("0123456789")
private let schemeCharacters = Set("abcdefghijklmnopqrstuvwxyz0123456789+.-")
private let labelCharacters = Set("abcdefghijklmnopqrstuvwxyz0123456789-")
private let hostCharacters = labelCharacters.union("._")
private let bracketedCharacters = Set("0123456789abcdef:.")
private let codeCharacters = Set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-")
private let roomPaths: Set<String> = ["", "/", "/room", "/room/", "/index.html"]
private let framePages: Set<String> = ["https", "about", "blob", "data"]

func readAddress(_ typed: String) -> Result<String, AddressProblem> {
    let text = typed.trimmingCharacters(in: .whitespacesAndNewlines)
    if text.isEmpty { return .failure(.empty) }
    let url = withScheme(text)
    guard scheme(of: url) == "https" else { return .failure(.notHttps) }
    let server = authority(of: url)
    if server.contains("@") && !server.contains("\\") { return .failure(.hasUsername) }
    guard let address = parse(url), isPublicName(address.host) else { return .failure(.badName) }
    return .success(address.origin)
}

func decide(_ url: String, room: String, source: LinkSource) -> LinkDecision {
    if source == .frame { return framePages.contains(scheme(of: url) ?? "") ? .inApp : .refused }
    let leaving: LinkDecision = source == .tapped ? .outside : .refused
    if scheme(of: url) == "mailto" { return leaving }
    guard let address = parse(url) else { return .refused }
    return address.origin == room && !isMadeByAis(address.path) ? .inApp : leaving
}

func readLink(_ text: String) -> RoomLink? {
    let url = withScheme(text.trimmingCharacters(in: .whitespacesAndNewlines))
    guard case .success(let room) = readAddress(url), let address = parse(url), roomPaths.contains(address.path) else { return nil }
    return RoomLink(room: room, url: startPage(of: room) + (isRoomFragment(address.fragment) ? "#" + address.fragment : ""))
}

func startPage(of room: String) -> String {
    room + "/room?from=app"
}

func isFile(_ url: String, of room: String) -> Bool {
    url.hasPrefix("blob:" + room + "/")
}

func isForComputer(_ fileName: String) -> Bool {
    fileName.hasSuffix("-agent.json") || fileName == "connector.py"
}

private func withScheme(_ text: String) -> String {
    text.contains(separator) ? text : "https" + separator + text
}

private func scheme(of url: String) -> String? {
    guard let end = url.firstIndex(of: ":") else { return nil }
    let name = url[..<end].lowercased()
    guard let first = name.first, first.isASCII, first.isLetter, name.allSatisfy(schemeCharacters.contains) else { return nil }
    return name
}

private func authority(of url: String) -> Substring {
    guard let start = url.range(of: separator)?.upperBound else { return "" }
    return url[start...].prefix { !"/?#".contains($0) }
}

private func parse(_ url: String) -> Address? {
    guard scheme(of: url) == "https", url.dropFirst("https".count).hasPrefix(separator) else { return nil }
    let server = authority(of: url)
    let hostEnd = server.lastIndex(of: "]").map(server.index(after:)) ?? server.startIndex
    let portStart = server[hostEnd...].firstIndex(of: ":")
    let host = server[..<(portStart ?? server.endIndex)].lowercased()
    guard isAnyHost(host), let port = portStart.map({ readPort(server[server.index(after: $0)...]) }) ?? httpsPort else { return nil }
    let rest = url[server.endIndex...]
    let fragment = rest.firstIndex(of: "#").map { String(rest[rest.index(after: $0)...]) } ?? ""
    return Address(host: host, port: port, path: String(rest.prefix { !"?#".contains($0) }), fragment: fragment)
}

private func readPort(_ text: Substring) -> Int? {
    guard (1...maxPortDigits).contains(text.count), text.allSatisfy(digits.contains), let port = Int(text), (1...maxPort).contains(port) else { return nil }
    return port
}

private func isAnyHost(_ host: String) -> Bool {
    if host.hasPrefix("[") && host.hasSuffix("]") {
        let inside = host.dropFirst().dropLast()
        return !inside.isEmpty && inside.allSatisfy(bracketedCharacters.contains)
    }
    return !host.isEmpty && host.allSatisfy(hostCharacters.contains)
}

private func isPublicName(_ host: String) -> Bool {
    let labels = host.split(separator: ".", omittingEmptySubsequences: false)
    guard host.count <= maxHostLength, labels.count > 1, let last = labels.last, !last.allSatisfy(digits.contains) else { return false }
    return labels.allSatisfy { label in
        (1...maxLabelLength).contains(label.count) && label.allSatisfy(labelCharacters.contains) && !label.hasPrefix("-") && !label.hasSuffix("-")
    }
}

private func isRoomFragment(_ fragment: String) -> Bool {
    if fragment == "register" { return true }
    guard let name = ["invite=", "join="].first(where: fragment.hasPrefix) else { return false }
    let code = fragment.dropFirst(name.count)
    return (1...maxCodeLength).contains(code.count) && code.allSatisfy(codeCharacters.contains)
}

private func isMadeByAis(_ path: String) -> Bool {
    var folders: [String] = []
    for part in percentDecoded(path).split(whereSeparator: { "/\\".contains($0) }) where part != "." {
        if part == ".." { _ = folders.popLast() } else { folders.append(String(part)) }
    }
    return folders.first?.lowercased() == aiPages
}

private func percentDecoded(_ path: String) -> String {
    var bytes: [UInt8] = []
    var rest = Array(path.utf8)[...]
    while let byte = rest.popFirst() {
        if byte == UInt8(ascii: "%"), rest.count >= 2, let text = String(bytes: rest.prefix(2), encoding: .utf8), let value = UInt8(text, radix: 16) {
            bytes.append(value)
            rest = rest.dropFirst(2)
        } else {
            bytes.append(byte)
        }
    }
    return String(decoding: bytes, as: UTF8.self)
}
