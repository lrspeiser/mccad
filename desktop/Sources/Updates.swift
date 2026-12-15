#if canImport(Sparkle)
import Combine
import Sparkle
import SwiftUI

final class AppUpdates: ObservableObject {
    let controller = SPUStandardUpdaterController(
        startingUpdater: false, updaterDelegate: nil, userDriverDelegate: nil
    )
    @Published private(set) var canCheck = false
    @Published private(set) var checksAutomatically = false
    @Published private(set) var installsAutomatically = false

    init() {
        controller.startUpdater()
        let updater = controller.updater
        updater.publisher(for: \.canCheckForUpdates).assign(to: &$canCheck)
        updater.publisher(for: \.automaticallyChecksForUpdates).assign(to: &$checksAutomatically)
        updater.publisher(for: \.automaticallyDownloadsUpdates).assign(to: &$installsAutomatically)
        if updater.automaticallyChecksForUpdates && updater.canCheckForUpdates {
            updater.checkForUpdatesInBackground()
        }
    }

    func check() {
        controller.checkForUpdates(nil)
    }

    func setAutomaticChecks(_ enabled: Bool) {
        controller.updater.automaticallyChecksForUpdates = enabled
    }

    func setAutomaticInstall(_ enabled: Bool) {
        controller.updater.automaticallyDownloadsUpdates = enabled
    }
}

struct UpdateSettings: View {
    @ObservedObject var updates: AppUpdates

    var body: some View {
        Form {
            Toggle("Check for updates automatically", isOn: Binding(
                get: { updates.checksAutomatically }, set: updates.setAutomaticChecks))
            Toggle("Download and install updates automatically", isOn: Binding(
                get: { updates.installsAutomatically }, set: updates.setAutomaticInstall))
                .disabled(!updates.checksAutomatically)
            Text("Outpace CAD installs downloaded updates when you quit.")
                .foregroundStyle(.secondary)
            Button("Check for Updates…", action: updates.check)
                .disabled(!updates.canCheck)
        }
        .padding(18)
        .frame(minWidth: 390)
    }
}
#endif
