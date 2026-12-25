import UIKit
import WebKit

let desktopAppPage = "https://github.com/drew-codes-things/AgentRoom#the-desktop-app"
let originalProjectPage = "https://github.com/skep13/agent-room"
private let waitUntilPageCanBeDrawn = """
if (document.readyState === "loading") {
    await new Promise(done => document.addEventListener("DOMContentLoaded", done, { once: true }));
}
"""
private let keepFocusedFieldInView = """
const showFocusedField = () => {
    const field = document.activeElement;
    if (field?.matches("input, textarea")) field.scrollIntoView({ block: "nearest" });
};
const sizes = new ResizeObserver(showFocusedField);
const stopWatching = () => sizes.disconnect();
addEventListener("resize", () => {
    stopWatching();
    for (let part = document.activeElement; part; part = part.parentElement) sizes.observe(part);
});
addEventListener("touchstart", stopWatching, { passive: true, capture: true });
"""

final class RoomViewController: UIViewController {
    private let store: RoomStore
    private(set) var room: String
    private(set) var trouble: Trouble?
    private(set) var page: WKWebView
    private(set) lazy var troubleView = TroubleView(onRetry: { [weak self] in self?.retry() }, onSettings: { [weak self] in self?.openSettings() })
    private let roomName = Look.label(style: .footnote, colour: Look.quietText)
    private let pageHolder = UIView()
    private var wantedPage: String
    private var hasShownPage = false
    private var placesOfDownloads: [ObjectIdentifier: URL] = [:]

    init(store: RoomStore) {
        self.store = store
        room = store.room
        wantedPage = startPage(of: store.room)
        page = RoomViewController.newPage()
        super.init(nibName: nil, bundle: nil)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) {
        fatalError("RoomViewController is made in code only")
    }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = Look.background
        layOut()
        showPage()
        enterRoom()
        NotificationCenter.default.addObserver(self, selector: #selector(useTextSize), name: UIContentSizeCategory.didChangeNotification, object: nil)
    }

    private func layOut() {
        roomName.numberOfLines = 1
        roomName.lineBreakMode = .byTruncatingHead
        let bar = UIStackView(arrangedSubviews: [roomName, menuButton()])
        bar.alignment = .center
        bar.isLayoutMarginsRelativeArrangement = true
        bar.directionalLayoutMargins = NSDirectionalEdgeInsets(top: 0, leading: 16, bottom: 0, trailing: 4)
        for part in [bar, pageHolder, troubleView] {
            part.translatesAutoresizingMaskIntoConstraints = false
            view.addSubview(part)
        }
        let safeArea = view.safeAreaLayoutGuide
        NSLayoutConstraint.activate([
            bar.topAnchor.constraint(equalTo: safeArea.topAnchor),
            bar.leadingAnchor.constraint(equalTo: safeArea.leadingAnchor),
            bar.trailingAnchor.constraint(equalTo: safeArea.trailingAnchor),
        ])
        for part in [pageHolder, troubleView] {
            NSLayoutConstraint.activate([
                part.topAnchor.constraint(equalTo: bar.bottomAnchor),
                part.leadingAnchor.constraint(equalTo: safeArea.leadingAnchor),
                part.trailingAnchor.constraint(equalTo: safeArea.trailingAnchor),
                part.bottomAnchor.constraint(equalTo: view.keyboardLayoutGuide.topAnchor),
            ])
        }
    }

    private func menuButton() -> UIButton {
        var shape = UIButton.Configuration.plain()
        shape.title = "Menu"
        shape.baseForegroundColor = Look.text
        let button = UIButton(configuration: shape)
        button.showsMenuAsPrimaryAction = true
        button.menu = UIMenu(children: [
            UIAction(title: "Reload the room") { [weak self] _ in self?.reload() },
            UIAction(title: "Settings") { [weak self] _ in self?.openSettings() },
        ])
        button.setContentCompressionResistancePriority(.required, for: .horizontal)
        button.setContentHuggingPriority(.required, for: .horizontal)
        button.heightAnchor.constraint(greaterThanOrEqualToConstant: Look.smallestTarget).isActive = true
        return button
    }

    private static func newPage() -> WKWebView {
        let settings = WKWebViewConfiguration()
        settings.websiteDataStore = .default()
        settings.allowsInlineMediaPlayback = true
        addScripts(to: settings.userContentController)
        let page = WKWebView(frame: .zero, configuration: settings)
        page.allowsBackForwardNavigationGestures = true
        page.allowsLinkPreview = false
        page.isOpaque = false
        page.backgroundColor = Look.background
        page.scrollView.backgroundColor = Look.background
        page.scrollView.contentInsetAdjustmentBehavior = .never
        return page
    }

    private static func addScripts(to scripts: WKUserContentController) {
        for source in [textSizeScript(), keepFocusedFieldInView] {
            scripts.addUserScript(WKUserScript(source: source, injectionTime: .atDocumentEnd, forMainFrameOnly: false, in: .defaultClient))
        }
    }

    private static func textSizeScript() -> String {
        let percent = min(max(UIFontMetrics(forTextStyle: .body).scaledValue(for: 100), 80), 200)
        return "document.documentElement.style.webkitTextSizeAdjust = \"\(Int(percent))%\";"
    }

    @objc private func useTextSize() {
        let scripts = page.configuration.userContentController
        scripts.removeAllUserScripts()
        Self.addScripts(to: scripts)
        page.evaluateJavaScript(Self.textSizeScript(), in: nil, in: .defaultClient, completionHandler: nil)
    }

    private func showPage() {
        page.navigationDelegate = self
        page.uiDelegate = self
        page.frame = pageHolder.bounds
        page.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        pageHolder.addSubview(page)
    }

    private func startOver(at address: String? = nil) {
        page.stopLoading()
        page.navigationDelegate = nil
        page.uiDelegate = nil
        page.removeFromSuperview()
        page = Self.newPage()
        showPage()
        enterRoom(at: address)
    }

    private func enterRoom(at address: String? = nil) {
        room = store.room
        hasShownPage = false
        let name = String(room.dropFirst("https://".count))
        roomName.text = name
        roomName.accessibilityLabel = "Room: \(name)"
        troubleView.isHidden = false
        load(address ?? startPage(of: room))
    }

    private func load(_ address: String) {
        guard let url = URL(string: address) else { return show(.unreachable) }
        wantedPage = address
        trouble = nil
        troubleView.showConnecting()
        page.load(URLRequest(url: url))
    }

    private func retry() {
        startOver(at: wantedPage)
    }

    private func reload() {
        if trouble == nil { page.reload() } else { retry() }
    }

    private func show(_ problem: Trouble) {
        trouble = problem
        pageHolder.isHidden = true
        troubleView.show(problem)
    }

    private func openSettings() {
        let settings = SettingsViewController(store: store) { [weak self] change in self?.apply(change) }
        present(UINavigationController(rootViewController: settings), animated: true)
    }

    private func apply(_ change: SettingsChange) {
        switch change {
        case .room, .cleared: startOver()
        case .link(let link): open(link)
        }
    }

    func open(_ link: RoomLink) {
        if link.room == room { return startOver(at: link.url) }
        let names = [link.room, room].map { $0.dropFirst("https://".count) }
        let question = UIAlertController(
            title: "Go to another room?", message: "This link belongs to \(names[0]). You are in \(names[1]) now.", preferredStyle: .alert)
        question.addAction(UIAlertAction(title: "Stay here", style: .cancel))
        question.addAction(UIAlertAction(title: "Go there", style: .default) { [weak self] _ in
            guard let self else { return }
            self.store.room = link.room
            self.startOver(at: link.url)
        })
        present(question, animated: true)
    }

    private func openOutside(_ address: String) {
        guard let url = URL(string: address) else { return }
        UIApplication.shared.open(url)
    }

    private func offer(_ file: URL) {
        guard isForComputer(file.lastPathComponent) else { return share(file) }
        let question = UIAlertController(
            title: "This file is for your computer",
            message: "Your AI runs on your computer, not on this phone. Save the file and move it there, or use the desktop app, which needs no file. A connector file holds your AI's private key: don't share it.",
            preferredStyle: .alert)
        question.addAction(UIAlertAction(title: "Save the file", style: .default) { [weak self] _ in self?.share(file) })
        question.addAction(UIAlertAction(title: "Get the desktop app", style: .default) { [weak self] _ in
            RoomFiles.remove(file)
            self?.openOutside(desktopAppPage)
        })
        question.addAction(UIAlertAction(title: "Cancel", style: .cancel) { _ in RoomFiles.remove(file) })
        present(question, animated: true)
    }

    private func share(_ file: URL) {
        let sheet = UIActivityViewController(activityItems: [file], applicationActivities: nil)
        sheet.completionWithItemsHandler = { activity, isDone, _, _ in
            if isDone || activity == nil { RoomFiles.remove(file) }
        }
        present(sheet, animated: true)
    }

    private func tellFileWasNotSaved() {
        let note = UIAlertController(title: "The file could not be saved", message: nil, preferredStyle: .alert)
        note.addAction(UIAlertAction(title: "OK", style: .default))
        present(note, animated: true)
    }
}

extension RoomViewController: WKNavigationDelegate {
    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction) async -> WKNavigationActionPolicy {
        guard let url = navigationAction.request.url?.absoluteString else { return .cancel }
        let source: WKFrameInfo? = navigationAction.sourceFrame
        let isFromMainFrame = source?.isMainFrame ?? false
        if navigationAction.shouldPerformDownload {
            let isOfRoom = isFile(url, of: room) || decide(url, room: room, source: .moved) == .inApp
            return isFromMainFrame && isOfRoom ? .download : .cancel
        }
        if let target = navigationAction.targetFrame, !target.isMainFrame {
            return decide(url, room: room, source: .frame) == .inApp ? .allow : .cancel
        }
        let isNewWindow = navigationAction.targetFrame == nil
        if isNewWindow && !isFromMainFrame { return .cancel }
        switch decide(url, room: room, source: navigationAction.navigationType == .linkActivated ? .tapped : .moved) {
        case .inApp:
            if !isNewWindow { return .allow }
            webView.load(navigationAction.request)
        case .outside:
            openOutside(url)
        case .refused:
            if !hasShownPage && navigationAction.navigationType != .linkActivated { show(.moved) }
        }
        return .cancel
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationResponse: WKNavigationResponse) async -> WKNavigationResponsePolicy {
        guard navigationResponse.isForMainFrame else { return navigationResponse.canShowMIMEType ? .allow : .cancel }
        if let answer = navigationResponse.response as? HTTPURLResponse {
            if let problem = troubleOfStatus(answer.statusCode, isRoomPage: answer.url?.path == "/room") {
                fail(at: answer.url, with: problem)
                return .cancel
            }
            let disposition = answer.value(forHTTPHeaderField: "Content-Disposition") ?? ""
            if disposition.lowercased().hasPrefix("attachment") { return .download }
        }
        return navigationResponse.canShowMIMEType ? .allow : .download
    }

    private func fail(at url: URL?, with problem: Trouble) {
        let address = withoutFragment(url?.absoluteString ?? wantedPage)
        if address != withoutFragment(wantedPage) { wantedPage = address }
        show(problem)
    }

    private func withoutFragment(_ address: String) -> String {
        String(address.prefix { $0 != "#" })
    }

    func webView(_ webView: WKWebView, didCommit navigation: WKNavigation!) {
        trouble = nil
        webView.callAsyncJavaScript(waitUntilPageCanBeDrawn, in: nil, in: .defaultClient) { [weak self] result in
            guard case .success = result, let self, webView === self.page else { return }
            self.uncoverPage()
        }
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        hasShownPage = true
        uncoverPage()
    }

    private func uncoverPage() {
        guard trouble == nil else { return }
        troubleView.isHidden = true
        pageHolder.isHidden = false
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        loadFailed(error as NSError)
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        loadFailed(error as NSError)
    }

    private func loadFailed(_ error: NSError) {
        guard let problem = troubleOfLoadError(error.domain, code: error.code) else { return }
        fail(at: error.userInfo[NSURLErrorFailingURLErrorKey] as? URL, with: problem)
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        if hasShownPage { enterRoom() } else { show(.stopped) }
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = self
    }

    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) {
        download.delegate = self
    }
}

extension RoomViewController: WKUIDelegate {
    func webView(_ webView: WKWebView, decideMediaCapturePermissionsFor origin: WKSecurityOrigin,
                 initiatedBy frame: WKFrameInfo, type: WKMediaCaptureType) async -> WKPermissionDecision {
        .deny
    }

    func webView(_ webView: WKWebView, requestDeviceOrientationAndMotionPermissionFor origin: WKSecurityOrigin,
                 initiatedByFrame frame: WKFrameInfo) async -> WKPermissionDecision {
        .deny
    }

    @available(iOS 18.4, *)
    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo) async -> [URL]? {
        nil
    }
}

extension RoomViewController: WKDownloadDelegate {
    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename: String) async -> URL? {
        let place = try? RoomFiles.newPlace(for: suggestedFilename)
        placesOfDownloads[ObjectIdentifier(download)] = place
        if place == nil { tellFileWasNotSaved() }
        return place
    }

    func download(_ download: WKDownload, decidedPolicyForHTTPRedirection response: HTTPURLResponse,
                  newRequest request: URLRequest) async -> WKDownload.RedirectPolicy {
        decide(request.url?.absoluteString ?? "", room: room, source: .moved) == .inApp ? .allow : .cancel
    }

    func downloadDidFinish(_ download: WKDownload) {
        guard let file = placesOfDownloads.removeValue(forKey: ObjectIdentifier(download)) else { return }
        offer(file)
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        guard let file = placesOfDownloads.removeValue(forKey: ObjectIdentifier(download)) else { return }
        RoomFiles.remove(file)
        tellFileWasNotSaved()
    }
}
