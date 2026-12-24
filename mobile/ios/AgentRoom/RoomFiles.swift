import Foundation

enum RoomFiles {
    private static let folder = FileManager.default.temporaryDirectory.appendingPathComponent("room-files", isDirectory: true)
    private static let webFolders = ["WebKit", "Cookies", "HTTPStorages"]

    static func newPlace(for suggestedName: String) throws -> URL {
        let place = folder.appendingPathComponent(UUID().uuidString, isDirectory: true)
        try FileManager.default.createDirectory(at: place, withIntermediateDirectories: true)
        let name = (suggestedName as NSString).lastPathComponent
        return place.appendingPathComponent(name.isEmpty || name == "/" || name == ".." ? "file" : name)
    }

    static func remove(_ file: URL) {
        try? FileManager.default.removeItem(at: file.deletingLastPathComponent())
    }

    static func removeAll() {
        try? FileManager.default.removeItem(at: folder)
    }

    static func keepSignInOutOfBackups() {
        guard let library = FileManager.default.urls(for: .libraryDirectory, in: .userDomainMask).first else { return }
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        for name in webFolders {
            var place = library.appendingPathComponent(name, isDirectory: true)
            try? place.setResourceValues(values)
        }
    }
}
