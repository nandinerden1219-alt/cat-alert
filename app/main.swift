// A cat that sits on top of every window and shows what face_alert.py sees.
import AppKit
import AVFoundation
import SwiftUI

let folder = FileManager.default.homeDirectoryForCurrentUser.appending(path: "Desktop/face-alert")

@MainActor final class Watcher: ObservableObject {
    @Published var mood = Mood.asleep
    @Published var note = ""
    private let screenGuard = Guard()
    private var pausedForLock = false

    init() {  // a locked Mac needs no cat: camera off, no alarm, and the Mac may sleep
        let center = DistributedNotificationCenter.default()
        center.addObserver(forName: .init("com.apple.screenIsLocked"), object: nil, queue: .main) { _ in
            MainActor.assumeIsolated {
                guard self.running else { return }
                self.pausedForLock = true
                self.stop()
                history("paused", ["why": "locked"])
            }
        }
        center.addObserver(forName: .init("com.apple.screenIsUnlocked"), object: nil, queue: .main) { _ in
            MainActor.assumeIsolated {
                guard self.pausedForLock else { return }  // you had stopped it yourself: leave it stopped
                self.pausedForLock = false
                history("resumed")
                Task { await self.start() }
            }
        }
    }
    private var process: Process?
    var running: Bool { process != nil }

    func start() async {
        guard !running else { return }
        guard await AVCaptureDevice.requestAccess(for: .video) else {
            note = "Камер хаалттай: System Settings → Privacy & Security → Camera"
            return
        }
        guard !running else { return }
        note = "Камер асааж байна…"
        let child = Process(), output = Pipe()
        child.executableURL = folder.appending(path: ".venv/bin/python")
        child.arguments = [folder.appending(path: "face_alert.py").path]
        child.standardOutput = output
        child.standardError = output
        do { try child.run() } catch {
            note = "Асаагүй: \(error.localizedDescription)"
            return
        }
        process = child
        let awake = ProcessInfo.processInfo.beginActivity(options: .idleSystemSleepDisabled, reason: "Watching the camera")
        var last = ""
        do {
            for try await line in output.fileHandleForReading.bytes.lines {
                last = line
                if process === child { hear(line) }
            }
        } catch { last = error.localizedDescription }
        // the output ended, so the script did too
        ProcessInfo.processInfo.endActivity(awake)
        guard process === child else { return }  // stopped from the menu
        process = nil
        show(.asleep, note: "Зогссон: \(last)")
    }

    private func hear(_ line: String) {
        guard let json = try? JSONSerialization.jsonObject(with: Data(line.utf8)) as? [String: Any],
              let message = json["message"] as? String else { return }
        switch message {
        case "watching": show(.happy)
        case "stranger alone": show(.angry, .alone)
        case "touched while away": show(.angry, .touched)
        case "camera covered": show(.angry, .covered)
        case "owner away": screenGuard.threat = .away
        case "owner back" where screenGuard.threat == .away: screenGuard.threat = .none
        case let m where m.hasPrefix("photo not sent"): note = "Discord руу зураг илгээгдсэнгүй"
        default: break
        }
    }

    private func show(_ mood: Mood, _ threat: Guard.Threat = .none, note: String = "") {
        self.mood = mood
        self.note = note
        screenGuard.threat = threat
    }

    func stop() {
        process?.interrupt()  // like Ctrl+C: a photo being sent still finishes
        process = nil
        show(.asleep)
    }
}

struct Screen: View {
    @ObservedObject var watcher: Watcher
    @Environment(\.accessibilityReduceMotion) private var still

    var body: some View {
        VStack(spacing: 2) {
            TimelineView(.animation(minimumInterval: watcher.mood == .angry ? 1 / 20 : 1 / 8, paused: still)) { time in
                PetView(mood: watcher.mood, t: still ? 1 : time.date.timeIntervalSinceReferenceDate.truncatingRemainder(dividingBy: 3600))
            }
            if !watcher.note.isEmpty {
                Text(watcher.note).font(.system(size: 11, weight: .medium)).foregroundStyle(.black)
                    .multilineTextAlignment(.center).lineLimit(4)
                    .padding(.horizontal, 8).padding(.vertical, 4)
                    .background(.white, in: RoundedRectangle(cornerRadius: 8))
            }
            Spacer(minLength: 0)
        }
        .frame(width: 200, height: 250)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Face Alert: " + ["унтаа", "тайван", "танихгүй хүн байна"][[.asleep, .happy, .angry].firstIndex(of: watcher.mood)!] + " " + watcher.note)
    }
}

final class DragView: NSHostingView<Screen> {
    override func hitTest(_ point: NSPoint) -> NSView? { frame.contains(point) ? self : nil }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func mouseDown(with event: NSEvent) {
        // a drag moves the cat, a plain click opens its menu
        let next = window?.nextEvent(matching: [.leftMouseDragged, .leftMouseUp])
        if next?.type == .leftMouseDragged { window?.performDrag(with: event) } else { showMenu(event) }
    }
    override func rightMouseDown(with event: NSEvent) { showMenu(event) }
    private func showMenu(_ event: NSEvent) {  // by hand: NSHostingView ignores its `menu`
        if let menu { NSMenu.popUpContextMenu(menu, with: event, for: self) }
    }
}

@MainActor final class App: NSObject, NSApplicationDelegate, NSMenuDelegate {
    let watcher = Watcher()
    let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 200, height: 250),
                          styleMask: .borderless, backing: .buffered, defer: false)

    func applicationDidFinishLaunching(_ notification: Notification) {
        let icon = ImageRenderer(content: PetView(mood: .happy, t: 1))
        icon.scale = 3
        NSApp.applicationIconImage = icon.nsImage

        let menu = NSMenu()
        menu.delegate = self
        let view = DragView(rootView: Screen(watcher: watcher))
        view.menu = menu
        window.contentView = view
        window.isOpaque = false
        window.backgroundColor = .clear
        window.hasShadow = false
        window.level = .floating
        window.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        if let area = NSScreen.main?.visibleFrame {
            window.setFrameOrigin(NSPoint(x: area.maxX - 220, y: area.minY + 10))
        }
        window.setFrameAutosaveName("cat")  // remembers where you left it
        window.orderFrontRegardless()

        let bar = NSMenu(), item = NSMenuItem(), appMenu = NSMenu()
        appMenu.addItem(withTitle: "Гарах", action: #selector(NSApplication.terminate), keyEquivalent: "q")
        item.submenu = appMenu
        bar.addItem(item)
        NSApp.mainMenu = bar

        Task { await watcher.start() }
    }

    func menuNeedsUpdate(_ menu: NSMenu) {
        menu.removeAllItems()
        menu.addItem(withTitle: watcher.running ? "Зогсоох" : "Асаах", action: #selector(toggle), keyEquivalent: "").target = self
        menu.addItem(withTitle: "Гарах", action: #selector(NSApplication.terminate), keyEquivalent: "")
    }

    @objc func toggle() {
        if watcher.running { watcher.stop() } else { Task { await watcher.start() } }
    }

    func applicationWillTerminate(_ notification: Notification) { watcher.stop() }
}

MainActor.assumeIsolated {
    let delegate = App()
    NSApplication.shared.delegate = delegate
    NSApp.setActivationPolicy(.regular)
    withExtendedLifetime(delegate) { NSApp.run() }
}
