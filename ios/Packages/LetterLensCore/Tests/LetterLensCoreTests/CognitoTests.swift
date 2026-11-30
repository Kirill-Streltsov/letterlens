import Foundation
import Testing
@testable import LetterLensCore

/// Records requests and answers each with a canned status and JSON body.
private final class FakeCognito: @unchecked Sendable {
    private let lock = NSLock()
    private var replies: [(Int, String)]
    private(set) var requests: [URLRequest] = []

    init(_ replies: [(Int, String)]) { self.replies = replies }

    var transport: CognitoClient.Transport {
        { request in
            let (status, body) = self.lock.withLock {
                self.requests.append(request)
                return self.replies.removeFirst()
            }
            let response = HTTPURLResponse(url: request.url!, statusCode: status, httpVersion: nil, headerFields: nil)!
            return (Data(body.utf8), response)
        }
    }

    func body(_ index: Int) throws -> [String: Any] {
        try JSONSerialization.jsonObject(with: requests[index].httpBody ?? Data()) as? [String: Any] ?? [:]
    }
}

private let tokens = #"{"AuthenticationResult":{"AccessToken":"a","RefreshToken":"r","ExpiresIn":3600}}"#

@Suite("Cognito user-pool client")
struct CognitoTests {
    @Test func signInSendsPasswordAuthToTheRegionalEndpoint() async throws {
        let fake = FakeCognito([(200, tokens)])
        let client = CognitoClient(region: "eu-central-1", clientId: "client-1", transport: fake.transport)
        let step = try await client.signIn(email: "a@b.de", password: "secret12345")
        #expect(step == .done(CognitoTokens(accessToken: "a", refreshToken: "r", expiresIn: 3600)))
        let request = fake.requests[0]
        #expect(request.url?.absoluteString == "https://cognito-idp.eu-central-1.amazonaws.com/")
        #expect(request.value(forHTTPHeaderField: "X-Amz-Target") == "AWSCognitoIdentityProviderService.InitiateAuth")
        #expect(request.value(forHTTPHeaderField: "Content-Type") == "application/x-amz-json-1.1")
        let body = try fake.body(0)
        #expect(body["ClientId"] as? String == "client-1")
        #expect(body["AuthFlow"] as? String == "USER_PASSWORD_AUTH")
        #expect((body["AuthParameters"] as? [String: String])?["USERNAME"] == "a@b.de")
    }

    @Test func challengesBecomeSteps() async throws {
        let fake = FakeCognito([
            (200, #"{"ChallengeName":"SOFTWARE_TOKEN_MFA","Session":"s1"}"#),
            (200, #"{"ChallengeName":"NEW_PASSWORD_REQUIRED","Session":"s2"}"#),
            (200, #"{"ChallengeName":"SMS_MFA","Session":"s3"}"#),
        ])
        let client = CognitoClient(region: "eu-central-1", clientId: "c", transport: fake.transport)
        #expect(try await client.signIn(email: "a@b.de", password: "x") == .mfa(session: "s1"))
        #expect(try await client.signIn(email: "a@b.de", password: "x") == .newPassword(session: "s2"))
        await #expect(throws: CognitoError(.unknown)) { try await client.signIn(email: "a@b.de", password: "x") }
    }

    @Test func signUpCheckRefusalsMapToTheirOwnMessages() async throws {
        let fake = FakeCognito([
            (400, #"{"__type":"UserLambdaValidationException","message":"PreSignUp failed with error disposable_email: use a permanent email address."}"#),
            (400, #"{"__type":"UserLambdaValidationException","message":"PreSignUp failed with error signup_limit: too many new accounts right now, try again later."}"#),
            (400, #"{"__type":"UserLambdaValidationException","message":"PreSignUp failed with error Task timed out."}"#),
            (400, #"{"__type":"DisposableEmail"}"#),
        ])
        let client = CognitoClient(region: "eu-central-1", clientId: "c", transport: fake.transport)
        await #expect(throws: CognitoError(.disposableEmail)) { _ = try await client.signUp(email: "a@mailinator.com", password: "x") }
        await #expect(throws: CognitoError(.signUpLimit)) { _ = try await client.signUp(email: "a@b.de", password: "x") }
        await #expect(throws: CognitoError(.unknown)) { _ = try await client.signUp(email: "a@b.de", password: "x") }
        // Only the sign-up check can produce these codes, not a raw error type.
        await #expect(throws: CognitoError(.unknown)) { _ = try await client.signUp(email: "a@b.de", password: "x") }
        #expect(CognitoError(.signUpLimit).localizedDescription.contains("in an hour"))
    }

    @Test func errorsMapToFriendlyMessages() async throws {
        let fake = FakeCognito([
            (400, #"{"__type":"NotAuthorizedException","message":"Incorrect username or password."}"#),
            (400, #"{"__type":"com.amazonaws#UsernameExistsException"}"#),
            (400, #"{"__type":"SomethingNewException"}"#),
            (400, #"{"__type":"NetworkError"}"#),
        ])
        let client = CognitoClient(region: "eu-central-1", clientId: "c", transport: fake.transport)
        do {
            _ = try await client.signIn(email: "a@b.de", password: "x")
            Issue.record("expected an error")
        } catch let error as CognitoError {
            #expect(error.code == .notAuthorized)
            #expect(error.localizedDescription == "The email address or the password is not correct.")
        }
        await #expect(throws: CognitoError(.usernameExists)) { _ = try await client.signUp(email: "a@b.de", password: "x") }
        await #expect(throws: CognitoError(.unknown)) { try await client.forgotPassword(email: "a@b.de") }
        // A server can not fake a local network failure.
        await #expect(throws: CognitoError(.unknown)) { try await client.resendCode(email: "a@b.de") }
    }

    @Test func transportFailureIsANetworkError() async {
        let client = CognitoClient(region: "eu-central-1", clientId: "c") { _ in throw URLError(.notConnectedToInternet) }
        await #expect(throws: CognitoError(.network)) { _ = try await client.signIn(email: "a@b.de", password: "x") }
    }

    @Test func refreshKeepsTheOldRefreshToken() async throws {
        let fake = FakeCognito([(200, #"{"AuthenticationResult":{"AccessToken":"new","ExpiresIn":3600}}"#)])
        let client = CognitoClient(region: "eu-central-1", clientId: "c", transport: fake.transport)
        let refreshed = try await client.refresh("old-refresh")
        #expect(refreshed.accessToken == "new")
        #expect(refreshed.refreshToken == "old-refresh")
        #expect(try fake.body(0)["AuthFlow"] as? String == "REFRESH_TOKEN_AUTH")
    }

    @Test func signUpAndCodeOperations() async throws {
        let fake = FakeCognito([(200, #"{"UserConfirmed":false,"UserSub":"u"}"#), (200, "{}"), (200, "{}"), (200, "{}")])
        let client = CognitoClient(region: "eu-central-1", clientId: "c", transport: fake.transport)
        #expect(try await client.signUp(email: "a@b.de", password: "secret12345") == false)
        try await client.confirmSignUp(email: "a@b.de", code: "123456")
        try await client.confirmForgotPassword(email: "a@b.de", code: "654321", password: "newsecret123")
        try await client.revoke("r")
        let attributes = try fake.body(0)["UserAttributes"] as? [[String: String]]
        #expect(attributes == [["Name": "email", "Value": "a@b.de"]])
        #expect(try fake.body(1)["ConfirmationCode"] as? String == "123456")
        #expect(try fake.body(2)["Password"] as? String == "newsecret123")
        #expect(fake.requests[3].value(forHTTPHeaderField: "X-Amz-Target") == "AWSCognitoIdentityProviderService.RevokeToken")
    }

    @Test func regionComesFromTheAuthDomain() {
        #expect(CognitoClient.region(fromAuthDomain: "letterlens-ks26.auth.eu-central-1.amazoncognito.com") == "eu-central-1")
        #expect(CognitoClient.region(fromAuthDomain: "") == nil)
    }

    @Test func passwordRules() {
        #expect(PasswordRules.problems("") == PasswordRules.rules)
        #expect(PasswordRules.problems("abcdefghij") == ["at least one digit"])
        #expect(PasswordRules.problems("abc1") == ["at least 10 characters"])
        #expect(PasswordRules.problems("abcdefghi1").isEmpty)
        #expect(PasswordRules.problems("abcdefghi½") == ["at least one digit"])
    }

    /// The app checks passwords before Cognito does; the rules must stay equal to the user pool's policy.
    @Test func passwordRulesMatchTheUserPoolPolicy() throws {
        let stack = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("infra/letterlens_infra/stack.py")
        let source = try String(contentsOf: stack, encoding: .utf8)
        #expect(source.contains("min_length=\(PasswordRules.minimumLength)"))
        #expect(source.contains("require_digits=True"))
        #expect(source.contains("require_symbols=False"))
        #expect(source.contains("require_uppercase=False"))
        #expect(source.contains("require_lowercase") == false)
    }
}
