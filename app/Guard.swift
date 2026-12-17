// When a stranger is alone with the Mac: cats cover every screen and take the keyboard, then the Mac locks.
import AppKit
import SwiftUI

/// Takes the keyboard without activating the app, and drops every key and click.
final class CoverPanel: NSPanel {
    var lostKeyboard: () -> Void = {}

    init(frame: NSRect, view: NSView) {
        super.init(contentRect: frame, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        level = .screenSaver
        collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary]
        hidesOnDeactivate = false
        isReleasedWhenClosed = false
        contentView = view
        setFrame(frame, display: true)
    }

    override var canBecomeKey: Bool { true }
    override func performKeyEquivalent(with event: NSEvent) -> Bool { true }  // Cmd+Q must not quit the guard
    override func sendEvent(_ event: NSEvent) {
        switch event.type {
        case .keyDown, .keyUp, .flagsChanged, .leftMouseDown, .rightMouseDown, .otherMouseDown, .scrollWheel: break
        default: super.sendEvent(event)
        }
    }
    override func resignKey() {
        super.resignKey()
        DispatchQueue.main.async { self.lostKeyboard() }
    }
}

/// Locks at once. `pmset displaysleepnow` would not: it waits for the "require password after" delay.
/// shortcut: private macOS function, if an update removes it the cats stay up until the stranger leaves.
func lockMac() -> Bool {
    typealias Lock = @convention(c) () -> Int32
    guard let library = dlopen("/System/Library/PrivateFrameworks/login.framework/login", RTLD_LAZY),
          let symbol = dlsym(library, "SACLockScreenImmediate") else { return false }
    return unsafeBitCast(symbol, to: Lock.self)() == 0
}

/// One line in history.log, in the same form the camera script writes.
func history(_ message: String, _ fields: [String: Any] = [:]) {
    var line: [String: Any] = ["@timestamp": ISO8601DateFormatter().string(from: Date()), "level": "INFO", "message": message,
                               "service": "face-alert", "env": "local", "request_id": NSNull(), "logger": "cat_app"]
    line.merge(fields) { $1 }
    guard let data = try? JSONSerialization.data(withJSONObject: line),
          let file = FileHandle(forWritingAtPath: folder.appending(path: "history.log").path) else { return }
    file.seekToEndOfFile()
    file.write(data + Data("\n".utf8))
    try? file.close()
}

@MainActor final class Guard {
    private let lockAfter = 2.0  // the cats fill the screen in 1.5 s, then it locks; your face in this time cancels it
    private let trustAfterUnlock = 60.0  // you just proved it is you, so a misread face does not lock you out again
    private var panels: [CoverPanel] = []
    private var lockTimer: Timer?
    private var trustedUntil = Date.distantPast
    /// alone: a stranger at the Mac; touched: someone used it while you were away; covered: with the camera covered;
    /// away: you left. Only alone and touched can be your face misread, so only they wait after you unlock.
    enum Threat { case none, alone, touched, covered, away }
    var threat = Threat.none { didSet { if threat != oldValue { update() } } }

    init() {
        DistributedNotificationCenter.default().addObserver(
            forName: Notification.Name("com.apple.screenIsUnlocked"), object: nil, queue: .main
        ) { _ in MainActor.assumeIsolated { self.unlocked() } }
    }

    private func unlocked() {
        history("unlocked")
        trustedUntil = Date(timeIntervalSinceNow: trustAfterUnlock)
        uncover()
        Timer.scheduledTimer(withTimeInterval: trustAfterUnlock + 0.1, repeats: false) { _ in
            MainActor.assumeIsolated { self.update() }  // still a stranger? then guard again
        }
    }

    private func update() {
        let trusted = threat == .covered || threat == .away
        guard threat != .none, trusted || Date() >= trustedUntil else { return uncover() }
        guard panels.isEmpty else { return }
        let start = Date()
        panels = NSScreen.screens.map { screen in
            CoverPanel(frame: screen.frame, view: NSHostingView(rootView: TimelineView(.animation(minimumInterval: 1 / 20)) { time in
                SwarmView(size: screen.frame.size, t: time.date.timeIntervalSince(start))
            }))
        }
        for panel in panels {
            panel.lostKeyboard = { [weak self] in self?.keepKeyboard() }
            panel.orderFrontRegardless()
        }
        panels.first?.makeKey()
        lockTimer = Timer.scheduledTimer(withTimeInterval: lockAfter, repeats: false) { _ in
            MainActor.assumeIsolated { history("locked", ["ok": lockMac(), "why": "\(self.threat)"]) }
        }
    }

    private func keepKeyboard() {
        if !panels.contains(where: \.isKeyWindow) { panels.first?.makeKey() }
    }

    private func uncover() {
        lockTimer?.invalidate()
        let old = panels
        panels = []
        old.forEach { $0.orderOut(nil) }
    }
}
