import Foundation
import LetterLensCore
import Observation

/// Build-time configuration from Info.plist (values come from Config/*.xcconfig).
struct AppConfig {
    let apiBaseURL: URL
    let authDomain: String
    let clientId: String
    let devUser: String

    static let current: AppConfig = {
        let info = Bundle.main.infoDictionary ?? [:]
        func value(_ key: String) -> String { (info[key] as? String)?.trimmingCharacters(in: .whitespaces) ?? "" }
        return AppConfig(
            apiBaseURL: URL(string: value("LLApiBaseURL")) ?? URL(string: "http://localhost:8000")!,
            authDomain: value("LLAuthDomain"),
            clientId: value("LLClientId"),
            devUser: value("LLDevUser")
        )
    }()

    var usesDevAuth: Bool { !devUser.isEmpty }

    /// The web site is served from the same CloudFront origin as the API (web/src/app/privacy, terms).
    var privacyURL: URL { apiBaseURL.appending(path: "privacy/") }
    var termsURL: URL { apiBaseURL.appending(path: "terms/") }
}

@MainActor
@Observable
final class AppModel {
    enum Phase { case loading, signedOut, signedIn }

    var phase: Phase = .loading
    var me: Me?
    var languages: [LanguageInfo] = []
    var error: String?

    let config = AppConfig.current
    let auth: AuthService
    let api: APIClient
    let store = StoreService()

    init() {
        auth = AuthService(config: AppConfig.current)
        api = APIClient(baseURL: AppConfig.current.apiBaseURL, auth: auth)
    }

    func start() async {
        store.onVerifiedTransaction = { [weak self] jws in
            guard let self else { return }
            Task { await self.submitTransaction(jws) }
        }
        store.listenForTransactions()
        if await auth.isSignedIn() {
            await loadProfile()
        } else {
            phase = .signedOut
        }
    }

    /// Local demo builds: the dev header stands in for a session.
    func signInDev() async {
        await auth.signInDev()
        await loadProfile()
    }

    /// Called by the sign-in screens when Cognito returns tokens.
    func didSignIn(_ tokens: CognitoTokens) async {
        await auth.store(tokens)
        await loadProfile()
    }

    func signOut() async {
        await auth.signOut()
        me = nil
        phase = .signedOut
    }

    func loadProfile() async {
        do {
            async let profile = api.me()
            async let langs = api.languages()
            (me, languages) = try await (profile, langs)
            if let preferred = me?.preferredLanguage, L10n.supported.contains(preferred) { L10n.stored = preferred }
            phase = .signedIn
        } catch let apiError as APIError where apiError.status == 401 {
            await signOut()
        } catch {
            show(error)
            phase = .signedOut
        }
    }

    func submitTransaction(_ jws: String) async {
        do {
            _ = try await api.submitAppStoreTransaction(jws: jws)
            await loadProfile()
        } catch {
            show(error)
        }
    }

    /// Shows an error to the reader. A cancelled request (the screen went away) is not an error.
    func show(_ error: Error) {
        if error is CancellationError { return }
        if let urlError = error as? URLError, urlError.code == .cancelled { return }
        self.error = error.localizedDescription
    }

    /// The language of the app's own texts: the reader's preferred language.
    var uiLanguage: String {
        if let preferred = me?.preferredLanguage, L10n.supported.contains(preferred) { return preferred }
        return L10n.stored
    }

    func languageName(_ code: String) -> String {
        languages.first { $0.code == code }?.nativeName ?? code
    }
}
