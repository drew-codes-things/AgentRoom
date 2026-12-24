import UIKit

final class TroubleView: UIScrollView {
    let title = Look.heading()
    let message = Look.label()
    let retry: UIButton
    private let margin: CGFloat = 24

    init(onRetry: @escaping () -> Void, onSettings: @escaping () -> Void) {
        retry = Look.button("Try again", isMain: true, action: onRetry)
        super.init(frame: .zero)
        backgroundColor = Look.background
        let stack = UIStackView(arrangedSubviews: [title, message, retry, Look.button("Settings", action: onSettings)])
        stack.axis = .vertical
        stack.alignment = .leading
        stack.spacing = 16
        stack.translatesAutoresizingMaskIntoConstraints = false
        addSubview(stack)
        NSLayoutConstraint.activate([
            stack.topAnchor.constraint(equalTo: contentLayoutGuide.topAnchor, constant: margin),
            stack.bottomAnchor.constraint(equalTo: contentLayoutGuide.bottomAnchor, constant: -margin),
            stack.leadingAnchor.constraint(equalTo: frameLayoutGuide.leadingAnchor, constant: margin),
            stack.trailingAnchor.constraint(equalTo: frameLayoutGuide.trailingAnchor, constant: -margin),
        ])
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) {
        fatalError("TroubleView is made in code only")
    }

    func show(_ trouble: Trouble) {
        title.text = trouble.title
        message.text = trouble.message
        retry.isEnabled = true
        isHidden = false
        UIAccessibility.post(notification: .screenChanged, argument: title)
    }

    func showConnecting() {
        title.text = "Connecting…"
        message.text = ""
        retry.isEnabled = false
    }
}
