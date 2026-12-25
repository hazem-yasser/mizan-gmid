// Mizan in its own Mac window instead of a browser tab. Started by `./run.sh --window`.
// Usage: MizanWindow http://127.0.0.1:8130
import Cocoa
import WebKit

final class Window: NSObject, NSApplicationDelegate, NSWindowDelegate {
    let url: URL
    let web = WKWebView(frame: .zero)
    var window: NSWindow!
    var title: NSKeyValueObservation?

    init(_ url: URL) { self.url = url }

    func applicationDidFinishLaunching(_ note: Notification) {
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1360, height: 880),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.title = "Mizan"
        window.contentView = web
        window.delegate = self
        window.center()
        window.makeKeyAndOrderFront(nil)
        title = web.observe(\.title) { [weak self] web, _ in
            if let t = web.title, !t.isEmpty { self?.window.title = t }
        }
        web.load(URLRequest(url: url))
        NSApp.activate(ignoringOtherApps: true)
    }

    func windowWillClose(_ note: Notification) { NSApp.terminate(nil) }
}

let app = NSApplication.shared
app.setActivationPolicy(.regular)
let menu = NSMenu(), item = NSMenuItem()
item.submenu = NSMenu()
item.submenu!.addItem(withTitle: "Quit Mizan", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
menu.addItem(item)
app.mainMenu = menu
let main = Window(URL(string: CommandLine.arguments.dropFirst().first ?? "http://127.0.0.1:8130")!)
app.delegate = main
app.run()
