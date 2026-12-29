import SwiftUI

@main
struct NasbyMacApp: App {
    var body: some Scene {
        // One window: how wide a page is, and the like, is kept once for the app
        Window("Nasby", id: "main") {
            Text("Nasby").frame(minWidth: 760, minHeight: 480)
        }
    }
}
