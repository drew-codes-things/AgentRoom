import Foundation

final class RoomStore {
    private let saved: UserDefaults
    private let key: String

    init(saved: UserDefaults = .standard, key: String = "room") {
        self.saved = saved
        self.key = key
    }

    var room: String {
        get { (try? readAddress(saved.string(forKey: key) ?? "").get()) ?? defaultRoom }
        set { saved.set(newValue, forKey: key) }
    }
}
