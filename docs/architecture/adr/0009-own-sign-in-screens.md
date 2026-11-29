# ADR-0009: Own sign-in screens on the web and on iOS

Status: accepted · Date: 2026-11-26 · Changed: 2026-11-30 (iOS uses its own screens too)

## Context

The web app sent people to the Cognito hosted UI. On the Lite feature plan the
hosted UI is a plain white form. It does not look like LetterLens, it is English
only, and its error texts are technical. The sign-in screen is the first screen
a new user sees. The branded "managed login" needs the Essentials plan.

## Decision

1. The web app and the iOS app draw their own screens: sign in, create account, confirm email,
   forgot password, authenticator code (MFA) and "new password required".
2. The screens call the public Cognito user-pool API (`web/src/lib/cognito.ts`,
   `ios/Packages/LetterLensCore/Sources/LetterLensCore/Cognito.swift`):
   `InitiateAuth` with `USER_PASSWORD_AUTH`, `SignUp`, `ConfirmSignUp`,
   `ResendConfirmationCode`, `ForgotPassword`, `ConfirmForgotPassword`,
   `RespondToAuthChallenge`, `REFRESH_TOKEN_AUTH` and `RevokeToken`.
3. The web client and the iOS client have no OAuth settings and no callback URLs.
   They allow only `USER_PASSWORD_AUTH` and `REFRESH_TOKEN_AUTH`.
4. The iOS app first kept the hosted UI with PKCE in `ASWebAuthenticationSession`.
   On 2026-11-30 it changed to its own screens (`ios/LetterLens/Views/AuthView.swift`):
   the hosted UI opened as a plain white web page inside the app.

## Alternatives

| Option | Why not |
| --- | --- |
| Hosted UI with CSS | The Lite plan allows only a few CSS classes; no logo in CloudFormation |
| Managed login (Essentials plan) | Costs money above the free tier and still looks like Cognito |
| SRP (`USER_SRP_AUTH`) | Needs a large library or own big-number code; the password still only goes to Cognito over TLS |

## Consequences

- The password goes from the browser or the app to `cognito-idp.<region>.amazonaws.com` over TLS.
  It never reaches the LetterLens API, the logs or the database.
- Cognito still enforces the password policy, the lockout after failed attempts,
  email verification and "prevent user existence errors". The screen shows one
  message for "wrong password" and "no such account".
- The password rules exist three times: in the user pool, in `passwordProblems()` (web)
  and in `PasswordRules` (iOS). Tests keep both clients equal to the policy in the stack.
- Sign-out revokes the refresh token on the server.
- Neither app has "Sign in with Google/Apple". Social sign-in would need the hosted UI again.
- The Cognito domain stays. No client uses it now; the iOS app reads the region from its name.
