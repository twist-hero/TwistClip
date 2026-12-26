// TwistClip.app: starts TwistClip and stays open while it runs.
// The real work is in scripts/start_mac.py, so new versions reach it without a new download.
// The window looks and speaks like the Windows one (setup/src/Shell.cs and Launcher.cs).
import AppKit

func shade(_ hex: Int) -> NSColor {
    NSColor(srgbRed: CGFloat(hex >> 16 & 255) / 255, green: CGFloat(hex >> 8 & 255) / 255, blue: CGFloat(hex & 255) / 255, alpha: 1)
}

let ink = shade(0x08090B), bright = shade(0xF4F4F6), soft = shade(0xB9BBC4), faint = shade(0x8D909C)

func face(_ name: String, _ size: CGFloat, _ weight: NSFont.Weight) -> NSFont {
    NSFont(name: name, size: size) ?? .systemFont(ofSize: size, weight: weight)
}

func styled(_ text: String, _ font: NSFont, _ color: NSColor, line: CGFloat = 0) -> NSAttributedString {
    let paragraph = NSMutableParagraphStyle()
    if line > 0 { paragraph.minimumLineHeight = line; paragraph.maximumLineHeight = line }
    return NSAttributedString(string: text, attributes: [.font: font, .foregroundColor: color, .paragraphStyle: paragraph])
}

// ---- the window ----------------------------------------------------------- //

final class PillButton: NSButton {
    var fill: NSColor?
    var tint = ink
    private var inside = false

    convenience init(fill: NSColor?, tint: NSColor) {
        self.init(frame: .zero)
        self.fill = fill
        self.tint = tint
        isBordered = false
        wantsLayer = true
        layer?.cornerRadius = 12
        setButtonType(.momentaryChange)
        focusRingType = .exterior
    }

    func say(_ text: String) {
        title = text
        paint()
    }

    private func paint() {
        let color = fill == nil && inside ? NSColor.white : tint
        let font = fill == nil ? face("PlusJakartaSans-SemiBold", 14, .semibold) : face("PlusJakartaSans-Bold", 15, .bold)
        let text = NSMutableAttributedString(attributedString: styled(title, font, color))
        text.setAlignment(.center, range: NSRange(location: 0, length: text.length))
        attributedTitle = text
        layer?.backgroundColor = (inside ? fill?.blended(withFraction: 0.14, of: ink) : fill)?.cgColor
    }

    override var intrinsicContentSize: NSSize {
        let text = ceil(attributedTitle.size().width)
        return NSSize(width: fill == nil ? text + 28 : max(168, text + 52), height: 48)
    }

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        trackingAreas.forEach(removeTrackingArea)
        addTrackingArea(NSTrackingArea(rect: bounds, options: [.mouseEnteredAndExited, .activeInKeyWindow], owner: self))
    }

    override func mouseEntered(with event: NSEvent) { inside = true; paint() }
    override func mouseExited(with event: NSEvent) { inside = false; paint() }
    override func resetCursorRects() { addCursorRect(bounds, cursor: .pointingHand) }
    override func drawFocusRingMask() { NSBezierPath(roundedRect: bounds, xRadius: 12, yRadius: 12).fill() }
    override var focusRingMaskBounds: NSRect { bounds }
}

/// The logo, 5 times its drawing size. Its wave runs on across the window and is the progress bar.
final class Stage: NSView {
    let title = NSTextField(wrappingLabelWithString: ""), body = NSTextField(wrappingLabelWithString: "")
    let note = NSTextField(wrappingLabelWithString: ""), name = NSTextField(labelWithString: "")
    let main = PillButton(fill: .white, tint: ink), quiet = PillButton(fill: nil, tint: soft)
    private let wave = CAShapeLayer()

    override var isFlipped: Bool { true }
    override var mouseDownCanMoveWindow: Bool { true }

    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        layer?.backgroundColor = ink.cgColor
        let circle = CAShapeLayer()
        circle.path = CGPath(ellipseIn: CGRect(x: 555, y: 135, width: 280, height: 280), transform: nil)
        circle.fillColor = NSColor.white.cgColor
        let play = CGMutablePath()
        play.addLines(between: [CGPoint(x: 660, y: 230), CGPoint(x: 750, y: 275), CGPoint(x: 660, y: 320)])
        play.closeSubpath()
        let triangle = line(play, ink, 15)
        triangle.fillColor = ink.cgColor
        triangle.lineJoin = .round
        let cut = CGMutablePath()
        cut.move(to: CGPoint(x: 545, y: 320))
        cut.addCurve(to: CGPoint(x: 845, y: 230), control1: CGPoint(x: 645, y: 405), control2: CGPoint(x: 735, y: 145))
        let whole = CGMutablePath()
        whole.move(to: CGPoint(x: -4, y: 404))
        whole.addCurve(to: CGPoint(x: 350, y: 318), control1: CGPoint(x: 140, y: 384), control2: CGPoint(x: 250, y: 356))
        whole.addCurve(to: CGPoint(x: 545, y: 320), control1: CGPoint(x: 420, y: 292), control2: CGPoint(x: 478, y: 263))
        whole.addCurve(to: CGPoint(x: 845, y: 230), control1: CGPoint(x: 645, y: 405), control2: CGPoint(x: 735, y: 145))
        whole.addLine(to: CGPoint(x: 868, y: 248))
        let track = line(whole, shade(0x2B2D35), 3)
        wave.path = whole
        wave.fillColor = nil
        wave.strokeColor = NSColor.white.cgColor
        wave.lineWidth = 3
        wave.lineCap = .round
        wave.strokeEnd = 0
        wave.isHidden = true
        for part in [circle, triangle, line(cut, ink, 20), track, wave] { layer?.addSublayer(part) }

        let mark = NSMutableAttributedString(attributedString: styled("twist", face("PlusJakartaSans-Bold", 20, .bold), bright))
        mark.append(styled("clip", face("PlusJakartaSans-Regular", 20, .regular), faint))
        name.attributedStringValue = mark
        main.keyEquivalent = "\r"
        [name, title, body, note, main, quiet].forEach(addSubview)
    }

    required init?(coder: NSCoder) { nil }

    private func line(_ path: CGPath, _ color: NSColor, _ width: CGFloat) -> CAShapeLayer {
        let shape = CAShapeLayer()
        shape.path = path
        shape.fillColor = nil
        shape.strokeColor = color.cgColor
        shape.lineWidth = width
        return shape
    }

    override func layout() {
        super.layout()
        name.sizeToFit()
        name.setFrameOrigin(NSPoint(x: 54, y: 46))
        func tall(_ field: NSTextField, _ width: CGFloat) -> CGFloat {
            field.stringValue.isEmpty ? 0 : ceil(field.sizeThatFits(NSSize(width: width, height: 1000)).height)
        }
        let big = tall(title, 440)
        title.frame = NSRect(x: 54, y: 112, width: 440, height: big)
        body.frame = NSRect(x: 54, y: 112 + big + 18, width: 388, height: tall(body, 388))
        let small = tall(note, 480)
        note.frame = NSRect(x: 54, y: bounds.height - 40 - small, width: 480, height: small)
        let row = bounds.height - 40 - 48 - (small > 0 ? small + 16 : 0)
        let wide = main.intrinsicContentSize.width
        main.frame = NSRect(x: 56, y: row, width: wide, height: 48)
        quiet.frame = NSRect(x: main.isHidden ? 42 : 56 + wide + 10, y: row, width: quiet.intrinsicContentSize.width, height: 48)
    }

    func head(_ text: String) {
        title.attributedStringValue = styled(text, face("Sora-Bold", 40, .bold), bright, line: 48)
        needsLayout = true
    }

    func detail(_ text: String) {
        body.attributedStringValue = styled(text, face("PlusJakartaSans-Regular", 16, .regular), soft, line: 25)
        needsLayout = true
    }

    /// Change what the window says. A missing button text hides that button.
    func say(_ big: String, _ text: String, _ button: String? = nil, _ other: String? = nil, _ small: String = "") {
        head(big)
        detail(text)
        note.attributedStringValue = styled(small, face("PlusJakartaSans-Regular", 13, .regular), faint, line: 19)
        main.isHidden = button == nil
        quiet.isHidden = other == nil
        main.say(button ?? "")
        quiet.say(other ?? "")
        if let window = window {
            window.makeFirstResponder(button == nil ? nil : main)
            NSAccessibility.post(element: window, notification: .announcementRequested, userInfo: [
                .announcement: big + ". " + text, .priority: NSAccessibilityPriorityLevel.high.rawValue,
            ])
        }
    }

    /// Fill the wave up to a part from 0 to 1. A long time slows down towards the end, for waiting without a known end.
    func progress(_ to: CGFloat, over seconds: Double = 0) {
        let from = wave.presentation()?.strokeEnd ?? wave.strokeEnd
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        wave.removeAllAnimations()
        wave.isHidden = to <= 0
        wave.strokeEnd = to
        CATransaction.commit()
        guard seconds > 0, !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion else { return }
        let move = CABasicAnimation(keyPath: "strokeEnd")
        move.fromValue = from
        move.toValue = to
        move.duration = seconds
        move.timingFunction = CAMediaTimingFunction(controlPoints: 0.1, 0.8, 0.3, 1)
        wave.add(move, forKey: "fill")
    }
}

// ---- starting and stopping ------------------------------------------------ //

final class Launcher: NSObject, NSApplicationDelegate, NSWindowDelegate {
    private let stage = Stage(frame: NSRect(x: 0, y: 0, width: 860, height: 540))
    private var window: NSWindow!
    private var engine: Process?
    private var hold: Pipe? // TwistClip stops when this closes, so it never outlives the window
    private var said: [String] = []
    private var address = ""
    private var leaving = false, asking = false
    private var run = 0
    private var onMain: () -> Void = {}, onQuiet: () -> Void = {}
    // For tests: the same choices start_mac.py has.
    private let extra = CommandLine.arguments.dropFirst().filter { $0 == "--skip-update" || $0 == "--port" || Int($0) != nil }
    private let mayOpenBrowser = ProcessInfo.processInfo.environment["TWISTCLIP_NO_BROWSER"] == nil

    func applicationDidFinishLaunching(_ note: Notification) {
        window = NSWindow(contentRect: stage.frame, styleMask: [.titled, .closable, .miniaturizable, .fullSizeContentView],
                          backing: .buffered, defer: false)
        window.title = "TwistClip"
        window.titleVisibility = .hidden
        window.titlebarAppearsTransparent = true
        window.isMovableByWindowBackground = true
        window.isReleasedWhenClosed = false
        window.appearance = NSAppearance(named: .darkAqua)
        window.backgroundColor = ink
        window.contentView = stage
        window.delegate = self
        window.center()
        stage.main.target = self
        stage.main.action = #selector(mainPressed)
        stage.quiet.target = self
        stage.quiet.action = #selector(quietPressed)
        begin()
        show()
    }

    @objc private func mainPressed() { onMain() }
    @objc private func quietPressed() { onQuiet() }

    private func begin() {
        run += 1
        let mine = run
        said = []
        address = ""
        asking = false
        stage.progress(0)
        stage.progress(0.9, over: 14)
        stage.say("Opening TwistClip", "This takes a few seconds.")
        let parts = Bundle.main.resourceURL!
        let python = parts.appendingPathComponent("python/bin/python3")
        let script = parts.appendingPathComponent("app/scripts/start_mac.py")
        let files = FileManager.default
        guard files.isExecutableFile(atPath: python.path), files.fileExists(atPath: script.path) else {
            failed("Some of TwistClip's files are missing. Download it again from twistclip.site.")
            return
        }
        let program = Process(), out = Pipe(), hold = Pipe()
        program.executableURL = python
        program.arguments = ["-X", "utf8", script.path, "--tools", parts.appendingPathComponent("ffmpeg").path] + extra
        program.currentDirectoryURL = parts
        program.standardInput = hold
        program.standardOutput = out
        program.standardError = out
        var rest = Data()
        out.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            if data.isEmpty { handle.readabilityHandler = nil; return }
            rest.append(data)
            while let end = rest.firstIndex(of: 10) {
                let line = String(decoding: rest[rest.startIndex..<end], as: UTF8.self)
                rest = Data(rest[rest.index(after: end)...])
                DispatchQueue.main.async { self?.heard(mine, line) }
            }
        }
        // A moment later, so the last lines are read first.
        program.terminationHandler = { [weak self] _ in
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { self?.ended(mine) }
        }
        do { try program.run() } catch {
            failed("Your Mac said: " + error.localizedDescription)
            return
        }
        engine = program
        self.hold = hold
    }

    private func heard(_ mine: Int, _ line: String) {
        guard !line.trimmingCharacters(in: .whitespaces).isEmpty, mine == run else { return }
        said.append(line)
        FileHandle.standardError.write(Data((line + "\n").utf8))
        if said.count > 300 { said.removeFirst() }
        if let port = first(#"TWISTCLIP_READY .*"port": ?([0-9]+)"#, line) {
            address = "http://localhost:\(port)/"
            running()
            if mayOpenBrowser { browse() }
        } else if let other = first(#"already running at (http://localhost:[0-9]+/)"#, line) {
            address = other
        } else if !address.isEmpty {
            return
        } else if line.contains("UPGRADING TWISTCLIP") || line.contains("Downloading update") {
            stage.head("Getting the new version")
            stage.detail("Your projects and settings stay as they are.")
        } else if line.contains("Installing Python packages") {
            stage.detail("Adding what the new version needs. This can take a minute.")
        } else if line.contains("Starting server") {
            stage.head("Opening TwistClip")
            stage.detail("Almost there.")
        }
    }

    private func first(_ pattern: String, _ text: String) -> String? {
        guard let rule = try? NSRegularExpression(pattern: pattern),
              let found = rule.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)),
              let range = Range(found.range(at: 1), in: text) else { return nil }
        return String(text[range])
    }

    private func running() {
        asking = false
        stage.progress(1, over: 0.5)
        stage.say("TwistClip is open", "It is in your browser. Keep this window while you use it. You can minimise it.",
                  "Open in browser", "Quit", address)
        onMain = { [weak self] in self?.browse() }
        onQuiet = { NSApp.terminate(nil) }
    }

    private func browse() {
        if let url = URL(string: address) { NSWorkspace.shared.open(url) }
    }

    /// The person opened TwistClip again while it is already open.
    func applicationShouldHandleReopen(_ app: NSApplication, hasVisibleWindows: Bool) -> Bool {
        show()
        if !address.isEmpty && !asking && mayOpenBrowser { browse() }
        return false
    }

    private func show() {
        if window.isMiniaturized { window.deminiaturize(nil) }
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    // ---- stopping --------------------------------------------------------- //

    func windowShouldClose(_ window: NSWindow) -> Bool {
        NSApp.terminate(nil)
        return false
    }

    func applicationShouldTerminate(_ app: NSApplication) -> NSApplication.TerminateReply {
        // 'why?' is there when the Mac shuts down, restarts or signs out: do not hold that up.
        let reason = NSAppleEventManager.shared().currentAppleEvent?.attributeDescriptor(forKeyword: AEKeyword(0x7768_793F))
        if leaving || address.isEmpty || reason != nil { return .terminateNow }
        asking = true
        show()
        stage.say("Quit TwistClip?", "Anything it is still making will stop. Your projects are saved.", "Quit", "Keep it open")
        onMain = { [weak self] in self?.leave() }
        onQuiet = { [weak self] in self?.running() }
        return .terminateCancel
    }

    private func leave() {
        leaving = true
        NSApp.terminate(nil)
    }

    func applicationWillTerminate(_ note: Notification) { stop() }

    /// Ask everything TwistClip started to stop, and end what is left after a moment.
    private func stop() {
        run += 1
        guard let program = engine else { return }
        engine = nil
        let group = program.processIdentifier
        guard group > 1 else { return }
        if kill(-group, SIGTERM) != 0 { kill(group, SIGTERM) }
        for _ in 0..<30 where kill(-group, 0) == 0 { usleep(100_000) }
        kill(-group, SIGKILL)
        if program.isRunning { kill(group, SIGKILL) }
        hold = nil
    }

    private func ended(_ mine: Int) {
        guard mine == run else { return }
        // Another copy of TwistClip is open: show that one.
        if said.contains(where: { $0.contains("already running at") }) {
            if mayOpenBrowser { browse() }
            leave()
            return
        }
        failed(address.isEmpty ? reason() : "TwistClip stopped by itself. Your projects are saved.")
    }

    private func reason() -> String {
        for line in said.reversed() {
            if let why = first(#"^\s*\[?XX\]?\s+(.+)$"#, line) { return why }
        }
        return "Something stopped it while it was starting."
    }

    private func failed(_ why: String) {
        address = ""
        asking = false
        stop()
        show()
        stage.progress(0)
        let help = "The details help when you ask for support."
        stage.say("TwistClip did not open", why, "Try again", "Copy the details", help)
        onMain = { [weak self] in self?.begin() }
        onQuiet = { [weak self] in
            guard let self = self else { return }
            NSPasteboard.general.clearContents()
            NSPasteboard.general.setString(self.said.joined(separator: "\n"), forType: .string)
            self.stage.say("TwistClip did not open", why, "Try again", "Copied", help)
        }
    }
}

// ---- the menu every Mac app has ------------------------------------------- //

func menus() -> NSMenu {
    let bar = NSMenu(), app = NSMenu(), view = NSMenu(title: "Window")
    app.addItem(withTitle: "About TwistClip", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
    app.addItem(.separator())
    app.addItem(withTitle: "Hide TwistClip", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
    app.addItem(.separator())
    app.addItem(withTitle: "Quit TwistClip", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
    view.addItem(withTitle: "Minimise", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
    view.addItem(withTitle: "Close", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
    for menu in [app, view] {
        let item = NSMenuItem()
        item.submenu = menu
        bar.addItem(item)
    }
    return bar
}

let app = NSApplication.shared
let launcher = Launcher()
app.setActivationPolicy(.regular)
app.mainMenu = menus()
app.delegate = launcher
app.run()
