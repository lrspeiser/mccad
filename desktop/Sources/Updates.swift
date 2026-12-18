import SwiftUI
#if canImport(Sparkle)
import Combine
import Sparkle

final class AppUpdates: NSObject, ObservableObject, SPUUpdaterDelegate {
    static let shared = AppUpdates()
    private(set) lazy var controller = SPUStandardUpdaterController(
        startingUpdater: false, updaterDelegate: self, userDriverDelegate: nil
    )
    @Published private(set) var canCheck = false
    @Published private(set) var checksAutomatically = false
    @Published private(set) var installsAutomatically = false

    @Published private(set) var availableVersion: String?

    override init() {
        super.init()
        controller.startUpdater()
        let updater = controller.updater
        updater.publisher(for: \.canCheckForUpdates).assign(to: &$canCheck)
        updater.publisher(for: \.automaticallyChecksForUpdates).assign(to: &$checksAutomatically)
        updater.publisher(for: \.automaticallyDownloadsUpdates).assign(to: &$installsAutomatically)
        if updater.automaticallyChecksForUpdates && updater.canCheckForUpdates {
            updater.checkForUpdatesInBackground()
        }
    }

    func updater(_ updater: SPUUpdater, didFindValidUpdate item: SUAppcastItem) {
        // Sparkle has already checked the signed feed, current build and OS compatibility.
        availableVersion = item.isInformationOnlyUpdate || item.fileURL == nil
            ? nil : "\(item.displayVersionString) (\(item.versionString))"
    }

    func updaterDidNotFindUpdate(_ updater: SPUUpdater) {
        availableVersion = nil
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
            UnitsPicker()
            Toggle("Check for updates automatically", isOn: Binding(
                get: { updates.checksAutomatically }, set: updates.setAutomaticChecks))
            Toggle("Download and install updates automatically", isOn: Binding(
                get: { updates.installsAutomatically }, set: updates.setAutomaticInstall))
                .disabled(!updates.checksAutomatically)
            Text("Outpace installs downloaded updates when you quit.")
                .foregroundStyle(.secondary)
            Button("Check for Updates…", action: updates.check)
                .disabled(!updates.canCheck)
        }
        .padding(18)
        .frame(minWidth: 390)
    }
}
#endif

struct OutpaceIdentity: View {
    #if canImport(Sparkle)
    @ObservedObject private var updates = AppUpdates.shared
    #endif
    static let version: String = {
        let info = Bundle.main.infoDictionary
        guard let version = info?["CFBundleShortVersionString"] as? String else { return "Development" }
        guard let build = info?["CFBundleVersion"] as? String else { return version }
        return "\(version) (\(build))"
    }()

    var body: some View {
        HStack(spacing: 6) {
            Image(nsImage: NSApplication.shared.applicationIconImage).resizable().scaledToFit()
                .frame(width:30,height:30).accessibilityHidden(true)
            VStack(alignment:.leading,spacing:1) {
                Text("Outpace").font(.headline)
                Text(Self.version).font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                    .accessibilityIdentifier("app-version")
            }
            #if canImport(Sparkle)
            if let target = updates.availableVersion {
                Button(action: updates.check) {
                    Image(systemName: "arrow.down.circle.fill").font(.title2).foregroundStyle(Color.accentColor)
                        .frame(width: 24, height: 24)
                }
                .buttonStyle(.plain)
                .disabled(!updates.canCheck)
                .accessibilityIdentifier("install-update")
                .accessibilityLabel("Update Outpace to " + target)
                .help("Update Outpace to " + target + "…")
            }
            #endif
        }.fixedSize()
    }
}
