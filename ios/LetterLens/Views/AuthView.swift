import LetterLensCore
import SwiftUI

// The app's own sign-in screens (ADR-0009), the native twin of web/src/app/signin/page.tsx:
// sign in, create account, confirm email, forgot password, new password, authenticator code.

// MARK: - Welcome

/// The first screen without a session: what LetterLens does, then "Create account" or "Sign in".
struct SignInView: View {
    @Environment(AppModel.self) private var model
    @State private var path: [AuthFlow.Step] = []
    @State private var busy = false

    private let points: [LocalizedStringKey] = [
        "Summaries in English, Turkish, Arabic, Ukrainian, Russian or plain German",
        "Dates and amounts are checked against the letter itself",
        "Text recognition runs on this iPhone; letters are deleted after 30 days",
    ]

    var body: some View {
        NavigationStack(path: $path) {
            welcome
                .toolbar(.hidden, for: .navigationBar)
                .navigationDestination(for: AuthFlow.Step.self) { start in
                    AuthFormView(start: start)
                }
        }
    }

    private var welcome: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 30) {
                HStack(spacing: 10) {
                    LogoMark(size: 34)
                    Text("LetterLens").font(Theme.title(22).weight(.bold)).foregroundStyle(Theme.ink)
                }
                .rise(0)

                WelcomeHeadline().rise(0.1)

                LetterDemo().padding(.horizontal, 4).rise(0.25)

                VStack(alignment: .leading, spacing: 14) {
                    ForEach(Array(points.enumerated()), id: \.offset) { index, point in
                        HStack(alignment: .firstTextBaseline, spacing: 12) {
                            CheckDisc()
                                .alignmentGuide(.firstTextBaseline) { $0[VerticalAlignment.center] + 5 }
                            Text(point).foregroundStyle(Theme.inkSoft)
                        }
                        .rise(0.9 + Double(index) * 0.1)
                    }
                }
            }
            .padding(.horizontal, 24).padding(.top, 20).padding(.bottom, 12)
        }
        .scrollBounceBehavior(.basedOnSize)
        .safeAreaInset(edge: .bottom) {
            VStack(spacing: 10) {
                if model.config.usesDevAuth {
                    Button {
                        busy = true
                        Task { await model.signInDev(); busy = false }
                    } label: {
                        HStack(spacing: 10) {
                            if busy { ProgressView().tint(Theme.card) }
                            Text("Continue (local demo)")
                        }
                    }
                    .buttonStyle(InkButtonStyle())
                    .disabled(busy)
                } else {
                    Button("Create a free account") { path = [.signUp] }
                        .buttonStyle(InkButtonStyle())
                    Button("I have an account") { path = [.signIn] }
                        .buttonStyle(InkButtonStyle(kind: .ghost))
                }
                Text("General information, not legal advice.").font(.footnote).foregroundStyle(Theme.inkFaint)
                LegalLinks()
            }
            .padding(.horizontal, 24).padding(.top, 16).padding(.bottom, 8)
            .background {
                LinearGradient(colors: [Theme.paper.opacity(0), Theme.paper], startPoint: .top, endPoint: .init(x: 0.5, y: 0.35))
                    .ignoresSafeArea()
            }
            .rise(1.2)
        }
        .paperBackground()
        .sensoryFeedback(.impact(weight: .light), trigger: path) { _, new in !new.isEmpty }
    }
}

/// "Official post, in plain words." with "plain words" marked. The marked words stay on one line (a
/// highlighter stroke over a wrapped phrase looks broken), so the whole headline steps down in size until
/// the longest line fits. The words around the mark come from the format key "in %@.", whose translation
/// is never empty: an empty translation falls back to the English key ("in " showed in Russian).
private struct WelcomeHeadline: View {
    @Environment(\.locale) private var locale

    var body: some View {
        let parts = L10n.string("in %@.", L10n.language(of: locale)).components(separatedBy: "%@")
        let before = parts.first ?? "", after = parts.count > 1 ? parts[1] : ""
        ViewThatFits(in: .horizontal) {
            ForEach([40, 36, 32, 28] as [CGFloat], id: \.self) { size in
                lines(size, before: before, after: after).fixedSize(horizontal: true, vertical: false)
            }
            lines(26, before: before, after: after)
        }
        .foregroundStyle(Theme.ink)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
    }

    private func lines(_ size: CGFloat, before: String, after: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text("Official post,")
            HStack(spacing: 0) {
                if !before.isEmpty { Text(verbatim: before) }
                Text("plain words").markerSweep(delay: 0.7)
                if !after.isEmpty { Text(verbatim: after) }
            }
        }
        .font(Theme.title(size))
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// The highlighter disc with a tick, as in the welcome list.
private struct CheckDisc: View {
    var size: CGFloat = 22
    var body: some View {
        Image(systemName: "checkmark")
            .font(.system(size: size * 0.45, weight: .heavy))
            .foregroundStyle(Color(UIColor(hex: 0x1B2540)))
            .frame(width: size, height: size)
            .background(Theme.highlighter, in: Circle())
    }
}

// MARK: - Flow

@MainActor
@Observable
final class AuthFlow {
    enum Step: Hashable {
        case signIn, signUp, confirm, forgot, reset
        case mfa(session: String)
        case newPassword(session: String)
    }

    private(set) var step: Step
    var email = ""
    var password = ""
    var code = ""
    private(set) var busy = false
    /// An English catalog key (Cognito errors come from LetterLensCore in English).
    private(set) var error: String?
    private(set) var info: LocalizedStringKey?
    private(set) var cooldown = 0
    /// Counts failed submits, so the form can shake and buzz on each one.
    private(set) var failures = 0

    private let auth: AuthService
    private let onSignedIn: (CognitoTokens) async -> Void
    private var cooldownTask: Task<Void, Never>?
    static let resendCooldown = 30

    init(start: Step, auth: AuthService, onSignedIn: @escaping (CognitoTokens) async -> Void) {
        step = start
        self.auth = auth
        self.onSignedIn = onSignedIn
    }

    var mail: String { email.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() }

    var showsTabs: Bool { step == .signIn || step == .signUp }
    var showsEmail: Bool { [.signIn, .signUp, .forgot].contains(step) }
    var showsPassword: Bool {
        switch step {
        case .signIn, .signUp, .reset, .newPassword: true
        default: false
        }
    }
    var choosesPassword: Bool { step != .signIn }
    var showsCode: Bool {
        switch step {
        case .confirm, .reset, .mfa: true
        default: false
        }
    }
    var canResend: Bool { step == .confirm || step == .reset }

    var canSubmit: Bool {
        if busy { return false }
        if showsEmail && !mail.contains("@") { return false }
        if showsPassword && password.isEmpty { return false }
        if showsCode && code.count != 6 { return false }
        return true
    }

    var title: LocalizedStringKey {
        switch step {
        case .signIn: "Welcome back"
        case .signUp: "Create your account"
        case .confirm: "Check your email"
        case .forgot: "Reset your password"
        case .reset, .newPassword: "Choose a new password"
        case .mfa: "Two-step verification"
        }
    }

    var lead: LocalizedStringKey {
        switch step {
        case .signIn: "Sign in to see your letters and deadlines."
        case .signUp: "It is free. You only need an email address."
        case .confirm: "We sent a 6-digit code to \(mail). It can take a minute to arrive."
        case .forgot: "Enter your email address. If an account exists, we send you a code."
        case .reset: "Enter the code we sent to \(mail) and your new password."
        case .mfa: "Enter the 6-digit code from your authenticator app."
        case .newPassword: "Your account needs a new password before you can continue."
        }
    }

    var action: LocalizedStringKey {
        switch step {
        case .signIn: "Sign in"
        case .signUp: "Create account"
        case .confirm: "Confirm email"
        case .forgot: "Send code"
        case .reset: "Save password and sign in"
        case .mfa: "Verify"
        case .newPassword: "Save password"
        }
    }

    var symbol: String? {
        switch step {
        case .signIn, .signUp: nil
        case .confirm: "envelope.open"
        case .forgot: "key"
        case .reset, .newPassword: "lock.rotation"
        case .mfa: "lock.shield"
        }
    }

    var codeLabel: LocalizedStringKey { if case .mfa = step { "Authenticator code" } else { "Code from the email" } }

    func go(_ next: Step, info: LocalizedStringKey? = nil) {
        withAnimation(Motion.spring) {
            step = next
            error = nil
            self.info = info
            code = ""
        }
    }

    func switchTab(to next: Step) {
        guard next != step, !busy else { return }
        go(next)
    }

    func submit() async {
        guard canSubmit else { return }
        if choosesPassword, showsPassword, !PasswordRules.problems(password).isEmpty {
            fail(PasswordRules.message)
            return
        }
        await run { [self] client in
            switch step {
            case .signIn:
                try await finish(client.signIn(email: mail, password: password))
            case .signUp:
                if try await client.signUp(email: mail, password: password) {
                    try await finish(client.signIn(email: mail, password: password))
                } else {
                    startCooldown()
                    go(.confirm)
                }
            case .confirm:
                try await client.confirmSignUp(email: mail, code: code)
                if password.isEmpty {
                    go(.signIn, info: "Your email address is confirmed. Sign in now.")
                } else {
                    try await finish(client.signIn(email: mail, password: password))
                }
            case .forgot:
                try await client.forgotPassword(email: mail)
                password = ""
                startCooldown()
                go(.reset)
            case .reset:
                try await client.confirmForgotPassword(email: mail, code: code, password: password)
                try await finish(client.signIn(email: mail, password: password))
            case let .mfa(session):
                try await finish(client.answerMFA(email: mail, session: session, code: code))
            case let .newPassword(session):
                try await finish(client.setNewPassword(email: mail, session: session, password: password))
            }
        }
    }

    func resend() async {
        guard cooldown == 0 else { return }
        await run { [self] client in
            if step == .reset {
                try await client.forgotPassword(email: mail)
            } else {
                try await client.resendCode(email: mail)
            }
            startCooldown()
            withAnimation(Motion.spring) { info = "We sent a new code to \(mail)." }
        }
    }

    private func finish(_ next: SignInStep) async {
        switch next {
        case let .done(tokens):
            // Stay busy: the welcome screen goes away when the profile has loaded.
            await onSignedIn(tokens)
        case let .mfa(session):
            go(.mfa(session: session))
        case let .newPassword(session):
            password = ""
            go(.newPassword(session: session), info: "Please choose a new password for your account.")
        }
    }

    private func run(_ action: (CognitoClient) async throws -> Void) async {
        busy = true
        defer { busy = false }
        withAnimation(Motion.spring) { error = nil }
        do {
            try await action(auth.client())
        } catch let error as CognitoError where error.code == .userNotConfirmed {
            try? await auth.client().resendCode(email: mail)
            startCooldown()
            go(.confirm, info: "Confirm your email address first. We sent a new code to \(mail).")
        } catch {
            fail(error.localizedDescription)
        }
    }

    private func fail(_ message: String) {
        withAnimation(Motion.spring) {
            error = message
            failures += 1
        }
    }

    private func startCooldown() {
        cooldownTask?.cancel()
        cooldown = Self.resendCooldown
        cooldownTask = Task { [weak self] in
            while let self, self.cooldown > 0 {
                try? await Task.sleep(for: .seconds(1))
                if Task.isCancelled { return }
                self.cooldown -= 1
            }
        }
    }
}

// MARK: - Form

enum AuthField: Hashable { case email, password, code }

struct AuthFormView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    let start: AuthFlow.Step
    @State private var flow: AuthFlow?

    var body: some View {
        Group {
            if let flow {
                AuthForm(flow: flow)
            } else {
                Color.clear
            }
        }
        .paperBackground()
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .principal) {
                HStack(spacing: 8) {
                    LogoMark(size: 22)
                    Text("LetterLens").font(Theme.title(17).weight(.bold)).foregroundStyle(Theme.ink)
                }
                .accessibilityElement(children: .combine)
            }
        }
        .onAppear {
            if flow == nil {
                flow = AuthFlow(start: start, auth: model.auth) { tokens in await model.didSignIn(tokens) }
            }
        }
    }
}

private struct AuthForm: View {
    @Bindable var flow: AuthFlow
    @FocusState private var focus: AuthField?
    @State private var shake = 0

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 22) {
                if flow.showsTabs {
                    AuthTabs(step: flow.step) { flow.switchTab(to: $0) }
                        .transition(.opacity)
                }

                header
                    .id(flow.step)
                    .transition(.asymmetric(insertion: .move(edge: .trailing).combined(with: .opacity),
                                            removal: .opacity))

                if let info = flow.info {
                    Banner(text: Text(info), kind: .info).transition(.move(edge: .top).combined(with: .opacity))
                }
                if let error = flow.error {
                    Banner(text: Text(catalog: error), kind: .error).transition(.move(edge: .top).combined(with: .opacity))
                }

                fields
                    .card(padding: 18)
                    .modifier(Shake(animatableData: CGFloat(shake)))

                Button {
                    Task { await flow.submit() }
                } label: {
                    HStack(spacing: 10) {
                        if flow.busy { ProgressView().tint(Theme.card) }
                        Text(flow.busy ? "Please wait…" : flow.action)
                            .contentTransition(.opacity)
                    }
                }
                .buttonStyle(InkButtonStyle())
                .disabled(!flow.canSubmit)

                links
            }
            .padding(.horizontal, 24).padding(.top, 12).padding(.bottom, 32)
            .animation(Motion.spring, value: flow.step)
        }
        .scrollDismissesKeyboard(.interactively)
        .scrollBounceBehavior(.basedOnSize)
        .onAppear { focusFirstField() }
        .onChange(of: flow.step) { _, _ in focusFirstField() }
        .onChange(of: flow.failures) { _, _ in
            withAnimation(.linear(duration: 0.4)) { shake += 1 }
        }
        .sensoryFeedback(.error, trigger: flow.failures)
    }

    // MARK: Pieces

    private var header: some View {
        VStack(alignment: .leading, spacing: 10) {
            if let symbol = flow.symbol {
                Image(systemName: symbol)
                    .font(.system(size: 24, weight: .semibold))
                    .foregroundStyle(Theme.ink)
                    .frame(width: 56, height: 56)
                    .background(Theme.marker.opacity(0.85), in: Circle())
                    .overlay(Circle().stroke(Theme.ink.opacity(0.08)))
                    .symbolEffect(.bounce, value: flow.step)
                    .padding(.bottom, 4)
                    .accessibilityHidden(true)
            }
            Text(flow.title)
                .font(Theme.title(32))
                .foregroundStyle(Theme.ink)
                .accessibilityAddTraits(.isHeader)
            Text(flow.lead)
                .foregroundStyle(Theme.inkSoft)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    @ViewBuilder private var fields: some View {
        VStack(alignment: .leading, spacing: 18) {
            if flow.showsEmail {
                InputField(label: "Email address", focused: focus == .email) {
                    TextField("", text: $flow.email,
                              // Verbatim: a localized key would turn the address into a blue mail link.
                              prompt: Text(verbatim: "name@example.com").foregroundStyle(Theme.inkFaint))
                        .textContentType(.username)
                        .keyboardType(.emailAddress)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .focused($focus, equals: .email)
                        .submitLabel(flow.showsPassword ? .next : .send)
                        .onSubmit { flow.showsPassword ? (focus = .password) : submit() }
                }
            }

            if flow.showsCode {
                VStack(alignment: .leading, spacing: 8) {
                    FieldLabel(text: flow.codeLabel)
                    CodeBoxes(code: $flow.code, label: flow.codeLabel, focus: $focus)
                    if flow.canResend {
                        Button {
                            Task { await flow.resend() }
                        } label: {
                            Text(flow.cooldown > 0 ? "Send a new code in \(flow.cooldown) s" : "Send a new code")
                                .monospacedDigit()
                                .contentTransition(.numericText(countsDown: true))
                        }
                        .buttonStyle(LinkStyle())
                        .disabled(flow.cooldown > 0 || flow.busy)
                        .animation(.default, value: flow.cooldown)
                    }
                }
            }

            if flow.showsPassword {
                VStack(alignment: .leading, spacing: 10) {
                    PasswordInput(label: flow.choosesPassword ? "New password" : "Password",
                                  text: $flow.password, isNew: flow.choosesPassword, focus: $focus) { submit() }
                    if flow.choosesPassword {
                        PasswordChecklist(password: flow.password)
                    } else {
                        Button("Forgot password?") {
                            flow.go(.forgot)
                        }
                        .buttonStyle(LinkStyle())
                        .frame(maxWidth: .infinity, alignment: .trailing)
                    }
                }
            }
        }
    }

    @ViewBuilder private var links: some View {
        switch flow.step {
        case .signIn:
            EmptyView()
        case .signUp:
            // Consent to the terms and disclosure of the AI provider (App Review 5.1.1, 5.1.2).
            VStack(alignment: .leading, spacing: 8) {
                Text("By creating an account, you agree to the Terms of Use and the Privacy Policy. To write the explanation, the text of your letters is processed by our AI provider Mistral AI in the EU.")
                    .font(.footnote).foregroundStyle(Theme.inkSoft)
                    .fixedSize(horizontal: false, vertical: true)
                LegalLinks()
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        default:
            Button {
                flow.password = ""
                flow.go(.signIn)
            } label: {
                Label("Back to sign in", systemImage: "chevron.left").font(.subheadline.weight(.semibold))
            }
            .buttonStyle(ChipButtonStyle())
        }
    }

    private func submit() {
        Task { await flow.submit() }
    }

    private func focusFirstField() {
        let target: AuthField = flow.showsCode ? .code : flow.showsEmail && flow.email.isEmpty ? .email
            : flow.showsPassword ? .password : .email
        Task {
            // Wait for the push or step animation, so the keyboard does not fight it.
            try? await Task.sleep(for: .milliseconds(450))
            focus = target
        }
    }
}

// MARK: - Controls

/// "Sign in | Create account" switch with a sliding card, like `.auth-tabs` on the web.
private struct AuthTabs: View {
    let step: AuthFlow.Step
    let select: (AuthFlow.Step) -> Void
    @Namespace private var namespace

    var body: some View {
        HStack(spacing: 0) {
            tab("Sign in", .signIn)
            tab("Create account", .signUp)
        }
        .padding(4)
        .background(Theme.paperDeep, in: Capsule())
        .overlay(Capsule().stroke(Theme.line))
        .accessibilityElement(children: .contain)
    }

    private func tab(_ title: String, _ target: AuthFlow.Step) -> some View {
        let active = step == target
        return Button {
            select(target)
        } label: {
            Text(title)
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(active ? Theme.ink : Theme.inkSoft)
                .frame(maxWidth: .infinity)
                .padding(.vertical, 10)
                .background {
                    if active {
                        Capsule().fill(Theme.card)
                            .shadow(color: Theme.ink.opacity(0.10), radius: 6, y: 3)
                            .matchedGeometryEffect(id: "tab", in: namespace)
                    }
                }
                .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(active ? [.isSelected, .isButton] : .isButton)
    }
}

private struct FieldLabel: View {
    let text: LocalizedStringKey
    var body: some View {
        Text(text).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.inkSoft)
    }
}

/// A labelled input on card paper. Focus draws an ink border and a highlighter ring, as on the web.
private struct InputField<Content: View>: View {
    let label: LocalizedStringKey
    let focused: Bool
    @ViewBuilder let content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            FieldLabel(text: label)
            HStack(spacing: 8) { content }
                .font(.body)
                .foregroundStyle(Theme.ink)
                .padding(.horizontal, 14)
                .frame(minHeight: 52)
                .background {
                    // Opaque, so the highlighter ring stays a ring.
                    RoundedRectangle(cornerRadius: 12, style: .continuous).fill(Theme.card)
                        .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(Theme.paper.opacity(0.55)))
                }
                .overlay {
                    RoundedRectangle(cornerRadius: 12, style: .continuous)
                        .stroke(focused ? Theme.ink : Theme.line, lineWidth: focused ? 1.5 : 1)
                }
                .background {
                    RoundedRectangle(cornerRadius: 16, style: .continuous)
                        .fill(Theme.marker.opacity(focused ? 0.7 : 0))
                        .padding(-4)
                }
                .animation(.easeOut(duration: 0.15), value: focused)
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel(label)
    }
}

private struct PasswordInput: View {
    let label: LocalizedStringKey
    @Binding var text: String
    let isNew: Bool
    var focus: FocusState<AuthField?>.Binding
    let onSubmit: () -> Void
    @State private var shown = false

    var body: some View {
        InputField(label: label, focused: focus.wrappedValue == .password) {
            Group {
                if shown {
                    TextField("", text: $text)
                } else {
                    SecureField("", text: $text)
                }
            }
            .textContentType(isNew ? .newPassword : .password)
            .textInputAutocapitalization(.never)
            .autocorrectionDisabled()
            .focused(focus, equals: .password)
            .submitLabel(.go)
            .onSubmit(onSubmit)
            .accessibilityLabel(label)

            Button {
                shown.toggle()
                focus.wrappedValue = .password
            } label: {
                if shown { Text("Hide") } else { Text("Show") }
            }
            .font(.footnote.weight(.semibold))
            .foregroundStyle(Theme.inkSoft)
            .padding(.horizontal, 10).padding(.vertical, 6)
            .background(Theme.paperDeep, in: Capsule())
            .buttonStyle(.plain)
            .accessibilityLabel(shown ? Text("Hide password") : Text("Show password"))
        }
    }
}

/// The password rules, each ticked off while typing.
private struct PasswordChecklist: View {
    let password: String

    var body: some View {
        let problems = PasswordRules.problems(password)
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 16) { items(problems) }
            VStack(alignment: .leading, spacing: 6) { items(problems) }
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("Password rules")
    }

    @ViewBuilder private func items(_ problems: [String]) -> some View {
        ForEach(PasswordRules.rules, id: \.self) { rule in
            let ok = !password.isEmpty && !problems.contains(rule)
            HStack(spacing: 6) {
                Image(systemName: ok ? "checkmark.circle.fill" : "circle")
                    .foregroundStyle(ok ? Theme.ok : Theme.inkFaint)
                    .contentTransition(.symbolEffect(.replace))
                Text(catalog: rule)
                    .foregroundStyle(ok ? Theme.ok : Theme.inkSoft)
                    .fontWeight(ok ? .semibold : .regular)
            }
            .font(.footnote)
            .animation(Motion.snappy, value: ok)
            .accessibilityValue(ok ? Text("done") : Text("missing"))
        }
    }
}

/// Six boxes over one hidden text field, so the one-time code from Mail fills in with one tap.
private struct CodeBoxes: View {
    @Binding var code: String
    let label: LocalizedStringKey
    var focus: FocusState<AuthField?>.Binding

    private var focused: Bool { focus.wrappedValue == .code }

    var body: some View {
        ZStack {
            TextField("", text: $code)
                .keyboardType(.numberPad)
                .textContentType(.oneTimeCode)
                .focused(focus, equals: .code)
                .foregroundStyle(.clear)
                .tint(.clear)
                .onChange(of: code) { _, new in
                    let digits = String(new.filter { $0.isASCII && $0.isNumber }.prefix(6))
                    if digits != new { code = digits }
                }
                .accessibilityLabel(label)
                .accessibilityValue(code.isEmpty ? Text("empty") : Text(verbatim: code.map(String.init).joined(separator: " ")))

            HStack(spacing: 8) {
                ForEach(0..<6, id: \.self) { index in box(index) }
            }
            .allowsHitTesting(false)
            .accessibilityHidden(true)
        }
        .frame(height: 58)
        .contentShape(Rectangle())
        .onTapGesture { focus.wrappedValue = .code }
    }

    private func box(_ index: Int) -> some View {
        let digits = Array(code)
        let filled = index < digits.count
        let current = focused && index == min(digits.count, 5)
        return Text(filled ? String(digits[index]) : "")
            .font(.system(size: 26, weight: .semibold, design: .monospaced))
            .foregroundStyle(Theme.ink)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(filled ? Theme.markerSoft : Theme.paper.opacity(0.55),
                        in: RoundedRectangle(cornerRadius: 12, style: .continuous))
            .overlay {
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .stroke(current ? Theme.ink : Theme.line, lineWidth: current ? 1.5 : 1)
            }
            .scaleEffect(filled && index == digits.count - 1 ? 1.04 : 1)
            .animation(Motion.snappy, value: code)
    }
}

private struct Banner: View {
    enum Kind { case info, error }
    let text: Text
    let kind: Kind

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Image(systemName: kind == .error ? "exclamationmark.circle.fill" : "checkmark.circle.fill")
                .foregroundStyle(kind == .error ? Theme.danger : Theme.ok)
            text
                .font(.subheadline)
                .foregroundStyle(Theme.ink)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(kind == .error ? Theme.checkBg : Theme.okBg,
                    in: RoundedRectangle(cornerRadius: 12, style: .continuous))
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.updatesFrequently)
    }
}

/// Underlined link text, like `.auth-link` on the web.
private struct LinkStyle: ButtonStyle {
    @Environment(\.isEnabled) private var isEnabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.subheadline.weight(.medium))
            .foregroundStyle(isEnabled ? Theme.link : Theme.inkFaint)
            .underline(isEnabled)
            .opacity(configuration.isPressed ? 0.6 : 1)
            .contentShape(Rectangle())
    }
}

/// A short horizontal shake for a rejected form.
private struct Shake: GeometryEffect {
    var animatableData: CGFloat
    func effectValue(size: CGSize) -> ProjectionTransform {
        ProjectionTransform(CGAffineTransform(translationX: 8 * sin(animatableData * .pi * 4), y: 0))
    }
}
