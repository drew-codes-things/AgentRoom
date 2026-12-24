import Foundation

final class RoomStore {
    private let saved: UserDefaults
    private let key = "room"

    init(saved: UserDefaults = .standard) {
        self.saved = saved
    }

    var room: String {
        get { (try? readAddress(saved.string(forKey: key) ?? "").get()) ?? defaultRoom }
        set { saved.set(newValue, forKey: key) }
    }
}
