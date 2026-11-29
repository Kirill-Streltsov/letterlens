import Foundation
import LetterLensCore
import Security

enum AuthError: LocalizedError {
    case misconfigured
    var errorDescription: String? { "Sign-in is not configured in this build." }
}

struct StoredTokens: Codable {
    var accessToken: String
    var refreshToken: String?
    var expiresAt: Date
}

/// Keeps the session. The app draws its own sign-in screens (AuthView) and talks to the Cognito
/// user-pool API directly, like the web app (ADR-0009). Tokens are kept in the Keychain (this device
/// only). Debug builds against a local API use the dev header instead.
actor AuthService: AuthHeaderProvider {
    private let config: AppConfig
    private let keychain = Keychain(service: "app.letterlens.auth")
    private var tokens: StoredTokens?
    private var refreshing: Task<Void, Never>?
    private let cognito: CognitoClient?

    init(config: AppConfig) {
        self.config = config
        if let region = CognitoClient.region(fromAuthDomain: config.authDomain), !config.clientId.isEmpty {
            cognito = CognitoClient(region: region, clientId: config.clientId)
        } else {
            cognito = nil
        }
    }

    /// The user-pool client for the sign-in screens.
    func client() throws -> CognitoClient {
        guard let cognito else { throw AuthError.misconfigured }
        return cognito
    }

    func isSignedIn() -> Bool {
        if config.usesDevAuth { return keychain.read("dev") != nil }
        tokens = tokens ?? keychain.read("tokens").flatMap { try? JSONDecoder().decode(StoredTokens.self, from: $0) }
        return tokens != nil
    }

    func headers() async throws -> [String: String] {
        if config.usesDevAuth { return ["X-Dev-User": config.devUser] }
        guard let current = tokens else { return [:] }
        if current.expiresAt.timeIntervalSinceNow < 60, current.refreshToken != nil {
            await refresh()
        }
        // An ended session sends no token: the API answers 401 and the app signs out. Offline, the old
        // token goes out and the request fails with a connection error instead.
        guard let latest = tokens else { return [:] }
        return ["Authorization": "Bearer \(latest.accessToken)"]
    }

    /// Called by the sign-in screens when Cognito returns tokens.
    func store(_ result: CognitoTokens) {
        save(StoredTokens(accessToken: result.accessToken, refreshToken: result.refreshToken,
                          expiresAt: Date().addingTimeInterval(result.expiresIn)))
    }

    func signInDev() {
        keychain.write("dev", Data(config.devUser.utf8))
    }

    /// Forgets the tokens on this device and revokes the refresh token on the server.
    func signOut() async {
        let refreshToken = tokens?.refreshToken
        tokens = nil
        keychain.delete("tokens")
        keychain.delete("dev")
        if let refreshToken, let cognito { try? await cognito.revoke(refreshToken) }
    }

    private enum RefreshOutcome {
        case renewed(CognitoTokens)
        /// No connection: keep the session and try again on the next call.
        case offline
        /// The session ended on the server (revoked, expired, or the account was deleted).
        case ended
    }

    /// One refresh at a time: parallel API calls wait for the same result.
    private func refresh() async {
        if let refreshing { return await refreshing.value }
        guard let refreshToken = tokens?.refreshToken, let cognito else { return }
        let task = Task<Void, Never> { [self] in
            let outcome: RefreshOutcome
            do {
                outcome = .renewed(try await cognito.refresh(refreshToken))
            } catch let error as CognitoError where error.code == .network {
                outcome = .offline
            } catch {
                outcome = .ended
            }
            apply(outcome)
        }
        refreshing = task
        await task.value
        refreshing = nil
    }

    private func apply(_ outcome: RefreshOutcome) {
        switch outcome {
        case let .renewed(result):
            store(result)
        case .offline:
            break
        case .ended:
            tokens = nil
            keychain.delete("tokens")
        }
    }

    private func save(_ stored: StoredTokens) {
        tokens = stored
        if let data = try? JSONEncoder().encode(stored) { keychain.write("tokens", data) }
    }
}

struct Keychain {
    let service: String

    func read(_ account: String) -> Data? {
        var result: AnyObject?
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service,
            kSecAttrAccount as String: account, kSecReturnData as String: true,
        ]
        return SecItemCopyMatching(query as CFDictionary, &result) == errSecSuccess ? result as? Data : nil
    }

    func write(_ account: String, _ data: Data) {
        delete(account)
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service,
            kSecAttrAccount as String: account, kSecValueData as String: data,
            kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly,
        ]
        SecItemAdd(query as CFDictionary, nil)
    }

    func delete(_ account: String) {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service,
            kSecAttrAccount as String: account,
        ]
        SecItemDelete(query as CFDictionary)
    }
}
