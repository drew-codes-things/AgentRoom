import UIKit

@MainActor
enum Look {
    static let background = colour(light: 0xF6F4EF, dark: 0x101113)
    static let text = colour(light: 0x1B1C20, dark: 0xECEBE7)
    static let quietText = colour(light: 0x55534E, dark: 0xA9A7A1)
    static let accent = colour(light: 0x7A5600, dark: 0xE9C46A)
    static let onAccent = colour(light: 0xFFFFFF, dark: 0x101113)
    static let problem = colour(light: 0xB3261E, dark: 0xF28B88)
    static let smallestTarget: CGFloat = 44

    static func label(_ text: String = "", style: UIFont.TextStyle = .body, colour: UIColor? = nil) -> UILabel {
        let label = UILabel()
        label.text = text
        label.font = .preferredFont(forTextStyle: style)
        label.adjustsFontForContentSizeCategory = true
        label.textColor = colour ?? Look.text
        label.numberOfLines = 0
        return label
    }

    static func heading(_ text: String = "") -> UILabel {
        let heading = label(text, style: .title2)
        heading.accessibilityTraits = .header
        return heading
    }

    static func button(_ title: String, isMain: Bool = false, action: @escaping () -> Void) -> UIButton {
        var shape: UIButton.Configuration = isMain ? .filled() : .bordered()
        shape.title = title
        shape.baseForegroundColor = isMain ? onAccent : text
        if isMain { shape.baseBackgroundColor = accent }
        let button = UIButton(configuration: shape, primaryAction: UIAction { _ in action() })
        button.titleLabel?.numberOfLines = 0
        button.heightAnchor.constraint(greaterThanOrEqualToConstant: smallestTarget).isActive = true
        return button
    }

    private nonisolated static func colour(light: UInt32, dark: UInt32) -> UIColor {
        UIColor { $0.userInterfaceStyle == .dark ? fromHex(dark) : fromHex(light) }
    }

    private nonisolated static func fromHex(_ value: UInt32) -> UIColor {
        let parts = [16, 8, 0].map { CGFloat((value >> $0) & 0xFF) / 255 }
        return UIColor(red: parts[0], green: parts[1], blue: parts[2], alpha: 1)
    }
}
