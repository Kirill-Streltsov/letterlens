import Foundation

// A small client for the public Amazon Cognito user-pool API (JSON over HTTPS), the Swift twin of
// web/src/lib/cognito.ts. The app draws its own sign-in screens with it instead of the hosted UI
// (ADR-0009). Only unauthenticated operations are used; no AWS credentials are needed. The password
// goes over TLS to Cognito only, never to the LetterLens API.

public struct CognitoTokens: Equatable, Sendable {
    public let accessToken: String
    public let refreshToken: String?
    public let expiresIn: Double

    public init(accessToken: String, refreshToken: String?, expiresIn: Double) {
        self.accessToken = accessToken
        self.refreshToken = refreshToken
        self.expiresIn = expiresIn
    }
}

/// Sign-in either finishes or asks for one more step.
public enum SignInStep: Equatable, Sendable {
    case done(CognitoTokens)
    case mfa(session: String)
    case newPassword(session: String)
}

public enum CognitoErrorCode: String, Sendable, CaseIterable {
    case notAuthorized = "NotAuthorizedException"
    case userNotConfirmed = "UserNotConfirmedException"
    case usernameExists = "UsernameExistsException"
    case codeMismatch = "CodeMismatchException"
    case expiredCode = "ExpiredCodeException"
    case invalidPassword = "InvalidPasswordException"
    case invalidParameter = "InvalidParameterException"
    case limitExceeded = "LimitExceededException"
    case tooManyRequests = "TooManyRequestsException"
    case tooManyFailedAttempts = "TooManyFailedAttemptsException"
    case passwordResetRequired = "PasswordResetRequiredException"
    case userNotFound = "UserNotFoundException"
    /// The server's sign-up check refused the address (a throwaway mailbox).
    case disposableEmail = "DisposableEmail"
    /// The server's sign-up check: too many new accounts in this hour, for everyone together.
    case signUpLimit = "SignUpLimit"
    case network = "NetworkError"
    case unknown = "Unknown"
}

public struct CognitoError: Error, Equatable, LocalizedError, Sendable {
    public let code: CognitoErrorCode
    public init(_ code: CognitoErrorCode) { self.code = code }

    /// Messages for people, not for developers. Cognito's own texts are technical and English-only.
    public var errorDescription: String? {
        switch code {
        case .notAuthorized, .userNotFound: "The email address or the password is not correct."
        case .usernameExists: "An account with this email address already exists. Sign in instead."
        case .codeMismatch: "The code is not correct. Check the newest email from us."
        case .expiredCode: "The code has expired. Ask for a new one."
        case .invalidPassword: PasswordRules.message
        case .invalidParameter: "Please check the email address and the password."
        case .limitExceeded, .tooManyRequests, .tooManyFailedAttempts:
            "Too many attempts. Wait a few minutes, then try again."
        case .passwordResetRequired: "You must set a new password. Use “Forgot password”."
        case .userNotConfirmed: "Confirm your email address first. We sent you a code."
        case .disposableEmail: "Please use a permanent email address. Addresses from throwaway mailbox services can't be used."
        case .signUpLimit: "Many new accounts are being created right now. Please try again in an hour."
        case .network: "No connection. Check your internet connection and try again."
        case .unknown: "Something went wrong. Please try again."
        }
    }

    /// Cognito names the error in `__type` as "Name" or "aws.prefix#Name", sometimes with ":detail".
    /// A refusal by the sign-up check (UserLambdaValidationException) carries its code in the message,
    /// for example "PreSignUp failed with error disposable_email: use a permanent email address.".
    static func from(type raw: String, message: String = "") -> CognitoError {
        let name = raw.split(separator: "#").last.map { String($0.split(separator: ":").first ?? "") } ?? ""
        if name == "UserLambdaValidationException" {
            if message.contains("disposable_email") { return CognitoError(.disposableEmail) }
            if message.contains("signup_limit") { return CognitoError(.signUpLimit) }
            return CognitoError(.unknown)
        }
        let local: Set<CognitoErrorCode> = [.network, .disposableEmail, .signUpLimit]
        return CognitoError(CognitoErrorCode(rawValue: name).flatMap { local.contains($0) ? nil : $0 } ?? .unknown)
    }
}

/// The same rules as the user pool's password policy (infra/letterlens_infra/stack.py).
public enum PasswordRules {
    public static let minimumLength = 10
    public static let rules = ["at least 10 characters", "at least one digit"]
    public static let message = "Choose a password with at least 10 characters and at least one digit."

    /// The rules from `rules` that the password does not meet yet.
    public static func problems(_ password: String) -> [String] {
        var problems: [String] = []
        if password.count < minimumLength { problems.append(rules[0]) }
        if !password.contains(where: { $0.isASCII && $0.isNumber }) { problems.append(rules[1]) }
        return problems
    }
}

public final class CognitoClient: Sendable {
    public typealias Transport = @Sendable (URLRequest) async throws -> (Data, URLResponse)

    public let region: String
    public let clientId: String
    private let transport: Transport

    public init(region: String, clientId: String,
                transport: @escaping Transport = { try await URLSession.shared.data(for: $0) }) {
        self.region = region
        self.clientId = clientId
        self.transport = transport
    }

    /// "name.auth.eu-central-1.amazoncognito.com" → "eu-central-1".
    public static func region(fromAuthDomain domain: String) -> String? {
        let parts = domain.split(separator: ".")
        guard let auth = parts.firstIndex(of: "auth"), auth + 1 < parts.count else { return nil }
        return String(parts[auth + 1])
    }

    // MARK: Operations

    public func signIn(email: String, password: String) async throws -> SignInStep {
        try Self.step(from: await call("InitiateAuth", [
            "AuthFlow": "USER_PASSWORD_AUTH",
            "AuthParameters": ["USERNAME": email, "PASSWORD": password],
        ]))
    }

    public func answerMFA(email: String, session: String, code: String) async throws -> SignInStep {
        try Self.step(from: await call("RespondToAuthChallenge", [
            "ChallengeName": "SOFTWARE_TOKEN_MFA",
            "Session": session,
            "ChallengeResponses": ["USERNAME": email, "SOFTWARE_TOKEN_MFA_CODE": code],
        ]))
    }

    public func setNewPassword(email: String, session: String, password: String) async throws -> SignInStep {
        try Self.step(from: await call("RespondToAuthChallenge", [
            "ChallengeName": "NEW_PASSWORD_REQUIRED",
            "Session": session,
            "ChallengeResponses": ["USERNAME": email, "NEW_PASSWORD": password],
        ]))
    }

    public func refresh(_ refreshToken: String) async throws -> CognitoTokens {
        let step = try Self.step(from: await call("InitiateAuth", [
            "AuthFlow": "REFRESH_TOKEN_AUTH",
            "AuthParameters": ["REFRESH_TOKEN": refreshToken],
        ]))
        guard case let .done(tokens) = step else { throw CognitoError(.unknown) }
        // Cognito does not send a new refresh token on refresh; keep the old one.
        return CognitoTokens(accessToken: tokens.accessToken, refreshToken: tokens.refreshToken ?? refreshToken,
                             expiresIn: tokens.expiresIn)
    }

    /// Returns true when the account needs no email confirmation.
    public func signUp(email: String, password: String) async throws -> Bool {
        let json = try await call("SignUp", [
            "Username": email,
            "Password": password,
            "UserAttributes": [["Name": "email", "Value": email]],
        ])
        return json["UserConfirmed"] as? Bool ?? false
    }

    public func confirmSignUp(email: String, code: String) async throws {
        _ = try await call("ConfirmSignUp", ["Username": email, "ConfirmationCode": code])
    }

    public func resendCode(email: String) async throws {
        _ = try await call("ResendConfirmationCode", ["Username": email])
    }

    public func forgotPassword(email: String) async throws {
        _ = try await call("ForgotPassword", ["Username": email])
    }

    public func confirmForgotPassword(email: String, code: String, password: String) async throws {
        _ = try await call("ConfirmForgotPassword", ["Username": email, "ConfirmationCode": code, "Password": password])
    }

    /// Ends the session on the server: the refresh token and the tokens made from it stop working.
    public func revoke(_ refreshToken: String) async throws {
        _ = try await call("RevokeToken", ["Token": refreshToken])
    }

    // MARK: Transport

    func request(_ operation: String, _ body: [String: Any]) throws -> URLRequest {
        var request = URLRequest(url: URL(string: "https://cognito-idp.\(region).amazonaws.com/")!)
        request.httpMethod = "POST"
        request.timeoutInterval = 20
        request.setValue("application/x-amz-json-1.1", forHTTPHeaderField: "Content-Type")
        request.setValue("AWSCognitoIdentityProviderService.\(operation)", forHTTPHeaderField: "X-Amz-Target")
        request.httpBody = try JSONSerialization.data(withJSONObject: body.merging(["ClientId": clientId]) { $1 })
        return request
    }

    private func call(_ operation: String, _ body: [String: Any]) async throws -> [String: Any] {
        let request = try request(operation, body)
        let data: Data, response: URLResponse
        do {
            (data, response) = try await transport(request)
        } catch {
            throw CognitoError(.network)
        }
        let json = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] ?? [:]
        let http = response as? HTTPURLResponse
        guard let http, (200..<300).contains(http.statusCode) else {
            let type = json["__type"] as? String ?? http?.value(forHTTPHeaderField: "x-amzn-errortype") ?? ""
            let message = json["message"] as? String ?? json["Message"] as? String ?? ""
            throw CognitoError.from(type: type, message: message)
        }
        return json
    }

    static func step(from json: [String: Any]) throws -> SignInStep {
        if let result = json["AuthenticationResult"] as? [String: Any], let access = result["AccessToken"] as? String {
            return .done(CognitoTokens(accessToken: access, refreshToken: result["RefreshToken"] as? String,
                                       expiresIn: (result["ExpiresIn"] as? NSNumber)?.doubleValue ?? 3600))
        }
        if let session = json["Session"] as? String {
            switch json["ChallengeName"] as? String {
            case "SOFTWARE_TOKEN_MFA": return .mfa(session: session)
            case "NEW_PASSWORD_REQUIRED": return .newPassword(session: session)
            default: break
            }
        }
        throw CognitoError(.unknown)
    }
}
