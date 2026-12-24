import UIKit
import WebKit

enum SettingsChange {
    case room
    case cleared
    case link(RoomLink)
}

final class SettingsViewController: UIViewController {
    private let store: RoomStore
    private let onChange: (SettingsChange) -> Void
    private let invite = SettingsViewController.field(label: "Paste an invite or reset link")
    private let inviteProblem = Look.label(colour: Look.problem)
    private let address = SettingsViewController.field(label: "Room address, https only")
    private let addressProblem = Look.label(colour: Look.problem)
    private let margin: CGFloat = 20

    init(store: RoomStore, onChange: @escaping (SettingsChange) -> Void) {
        self.store = store
        self.onChange = onChange
        super.init(nibName: nil, bundle: nil)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) {
        fatalError("SettingsViewController is made in code only")
    }

    override func viewDidLoad() {
        super.viewDidLoad()
        title = "Settings"
        view.backgroundColor = Look.background
        navigationItem.rightBarButtonItem = UIBarButtonItem(systemItem: .done, primaryAction: UIAction { [weak self] _ in self?.close(after: nil) })
        address.text = store.room
        inviteProblem.isHidden = true
        addressProblem.isHidden = true
        layOut(inviteParts() + roomParts() + aiParts() + dataParts() + aboutParts())
    }

    private static func field(label: String) -> UITextField {
        let field = UITextField()
        field.accessibilityLabel = label
        field.font = .preferredFont(forTextStyle: .body)
        field.adjustsFontForContentSizeCategory = true
        field.textColor = Look.text
        field.borderStyle = .roundedRect
        field.keyboardType = .URL
        field.autocapitalizationType = .none
        field.autocorrectionType = .no
        field.clearButtonMode = .whileEditing
        field.heightAnchor.constraint(greaterThanOrEqualToConstant: Look.smallestTarget).isActive = true
        return field
    }

    private func layOut(_ parts: [UIView]) {
        let scroll = UIScrollView()
        scroll.keyboardDismissMode = .interactive
        let stack = UIStackView(arrangedSubviews: parts)
        stack.axis = .vertical
        stack.spacing = 12
        for heading in parts where heading.accessibilityTraits.contains(.header) {
            if let index = parts.firstIndex(of: heading), index > 0 { stack.setCustomSpacing(32, after: parts[index - 1]) }
        }
        scroll.translatesAutoresizingMaskIntoConstraints = false
        stack.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(scroll)
        scroll.addSubview(stack)
        let safeArea = view.safeAreaLayoutGuide
        NSLayoutConstraint.activate([
            scroll.topAnchor.constraint(equalTo: safeArea.topAnchor),
            scroll.leadingAnchor.constraint(equalTo: safeArea.leadingAnchor),
            scroll.trailingAnchor.constraint(equalTo: safeArea.trailingAnchor),
            scroll.bottomAnchor.constraint(equalTo: view.keyboardLayoutGuide.topAnchor),
            stack.topAnchor.constraint(equalTo: scroll.contentLayoutGuide.topAnchor, constant: margin),
            stack.bottomAnchor.constraint(equalTo: scroll.contentLayoutGuide.bottomAnchor, constant: -margin),
            stack.leadingAnchor.constraint(equalTo: scroll.frameLayoutGuide.leadingAnchor, constant: margin),
            stack.trailingAnchor.constraint(equalTo: scroll.frameLayoutGuide.trailingAnchor, constant: -margin),
        ])
    }

    private func inviteParts() -> [UIView] {
        [
            Look.heading("Invite link"), Look.label("Paste an invite or reset link"), invite, inviteProblem,
            Look.button("Open the link", isMain: true) { [weak self] in self?.openInvite() },
        ]
    }

    private func roomParts() -> [UIView] {
        let parts = [
            Look.heading("Room"), Look.label("Room address, https only"), address, addressProblem,
            Look.button("Go to this room", isMain: true) { [weak self] in self?.useTypedRoom() },
        ]
        if store.room == defaultRoom { return parts }
        return parts + [Look.button("Back to \(defaultRoom.dropFirst("https://".count))") { [weak self] in self?.use(defaultRoom) }]
    }

    private func aiParts() -> [UIView] {
        [
            Look.heading("Your AI"),
            Look.label("Your AI runs on your computer, not on this phone. Here you watch the room, write to it and manage your AI. To put an AI in the room, use the desktop app for Windows, Mac or Linux."),
            Look.button("Get the desktop app", isMain: true) { SettingsViewController.openOutside(desktopAppPage) },
        ]
    }

    private func dataParts() -> [UIView] {
        [
            Look.heading("Data on this phone"),
            Look.label("Sign out in the room's own menu. Clearing also removes everything else that rooms saved in this app."),
            Look.button("Clear data and sign out") { [weak self] in self?.askToClear() },
        ]
    }

    private func aboutParts() -> [UIView] {
        let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? ""
        return [
            Look.heading("About"), Look.label("AgentRoom \(version)"), Look.label("Based on Agent Room by Jacob Matthews"),
            Look.label("Copyright (c) 2026 Jacob Matthews (GitHub: skep13) and contributors. MIT License."),
            Look.button("Open the original project") { SettingsViewController.openOutside(originalProjectPage) },
        ]
    }

    private static func openOutside(_ page: String) {
        guard let url = URL(string: page) else { return }
        UIApplication.shared.open(url)
    }

    private func openInvite() {
        guard let link = readLink(invite.text ?? "") else {
            return tell("That is not a room's invite link. It looks like https://room.example.net/room#invite=…", in: inviteProblem)
        }
        close(after: .link(link))
    }

    private func useTypedRoom() {
        switch readAddress(address.text ?? "") {
        case .success(let room): use(room)
        case .failure(let problem): tell(message(for: problem), in: addressProblem)
        }
    }

    private func message(for problem: AddressProblem) -> String {
        switch problem {
        case .empty: return "Type the room's address."
        case .notHttps: return "Only addresses that start with https:// work here."
        case .badName: return "That does not look like a room's address. It looks like room.example.net"
        case .hasUsername: return "The address has a name before an @, which can hide where it really goes."
        }
    }

    private func tell(_ problem: String, in label: UILabel) {
        label.text = problem
        label.isHidden = false
        UIAccessibility.post(notification: .layoutChanged, argument: label)
    }

    private func use(_ room: String) {
        let isSame = room == store.room
        store.room = room
        close(after: isSame ? nil : .room)
    }

    private func close(after change: SettingsChange?) {
        let report = onChange
        dismiss(animated: true) {
            if let change { report(change) }
        }
    }

    private func askToClear() {
        let question = UIAlertController(
            title: "Clear the data of every room in this app?", message: "You will need your password to sign in again.", preferredStyle: .alert)
        question.addAction(UIAlertAction(title: "Cancel", style: .cancel))
        question.addAction(UIAlertAction(title: "Clear", style: .destructive) { [weak self] _ in self?.clear() })
        present(question, animated: true)
    }

    private func clear() {
        let types = WKWebsiteDataStore.allWebsiteDataTypes()
        WKWebsiteDataStore.default().removeData(ofTypes: types, modifiedSince: .distantPast) { [weak self] in
            self?.close(after: .cleared)
        }
    }
}
