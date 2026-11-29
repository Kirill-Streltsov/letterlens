import LetterLensCore
import SwiftUI

struct LetterDetailView: View {
    let letterId: String
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    @State private var letter: LetterView?
    /// The language the screen asks the server for. Only `pick` (the reader) and `load` (following
    /// the letter's own language) change it.
    @State private var language = "en"
    @State private var userPickedLanguage = false
    /// Languages this screen asked the server to write. A run that ends without one of them means
    /// the explanation could not be written in that language.
    @State private var requested: Set<String> = []
    /// Set to open the original letter; carries the lines to highlight. A sheet opened with
    /// `isPresented` can read a stale `highlighted`, so the lines travel with the request.
    @State private var original: OriginalRequest?
    @State private var confirmDelete = false
    @State private var toast: Toast?

    /// The screen speaks the language of the explanation it shows, so "Deadlines" matches the text below it.
    private var screenLanguage: String { L10n.code(letter?.explanation?.language ?? language) }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                if let letter {
                    content(letter)
                } else {
                    VStack(spacing: 14) {
                        VStack(alignment: .leading, spacing: 12) {
                            SkeletonBar(width: 120, height: 10)
                            SkeletonBar(height: 22).frame(maxWidth: .infinity)
                            SkeletonBar(width: 200, height: 22)
                            ForEach(0..<3, id: \.self) { _ in SkeletonBar(height: 12).frame(maxWidth: .infinity) }
                        }
                        .shimmer().card()
                        SkeletonRow()
                    }
                    .rise(0)
                }
            }
            .padding(.horizontal).padding(.top, 8).padding(.bottom, 32)
            .animation(Motion.spring, value: letter?.status)
        }
        .paperBackground()
        // A plain string: the navigation bar resolves catalog keys with the app's locale, not this screen's.
        .navigationTitle(L10n.string(LetterTypes.names[letter?.classification?.letterType ?? "other"] ?? "Letter",
                                     screenLanguage))
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .primaryAction) {
                Menu {
                    Picker(selection: Binding(get: { language }, set: { pick($0) })) {
                        ForEach(model.languages) { Text(verbatim: $0.nativeName).tag($0.code) }
                    } label: { Label("Language", systemImage: "globe") }
                    .pickerStyle(.menu)
                    Button { original = OriginalRequest(highlighted: []) } label: { Label("Original letter", systemImage: "doc.text") }
                    Divider()
                    Button(role: .destructive) { confirmDelete = true } label: { Label("Delete letter", systemImage: "trash") }
                } label: { Image(systemName: "ellipsis") }
            }
        }
        .sheet(item: $original) { request in
            OriginalSheet(lines: letter?.lines ?? [], highlighted: request.highlighted,
                          photos: model.me.map { PhotoStore.pages(user: $0.id, letter: letterId) } ?? [])
        }
        .confirmationDialog("Delete this letter and its results?", isPresented: $confirmDelete, titleVisibility: .visible) {
            Button("Delete", role: .destructive) {
                Task {
                    do {
                        try await model.api.deleteLetter(id: letterId)
                        if let user = model.me?.id { PhotoStore.delete(user: user, letter: letterId) }
                        dismiss()
                    } catch {
                        model.show(error)
                    }
                }
            }
        }
        .toast($toast)
        .task {
            // Only a start value: the reader has not picked anything yet.
            if letter == nil { language = model.me?.preferredLanguage ?? "en" }
            await load()
        }
        .environment(\.locale, L10n.locale(screenLanguage))
        .environment(\.layoutDirection, L10n.direction(screenLanguage))
    }

    @ViewBuilder
    private func content(_ letter: LetterView) -> some View {
        if letter.status != .ready {
            ProcessingCard(failed: letter.status == .failed, translating: letter.explanation != nil)
                .transition(.scale(scale: 0.95).combined(with: .opacity))
                .task(id: letter.status) {
                    // Polls until the status changes (which restarts this task) or the card goes away.
                    // A run can take a minute, so one check is not enough.
                    guard letter.status != .failed else { return }
                    while !Task.isCancelled {
                        try? await Task.sleep(for: .seconds(1.5))
                        if Task.isCancelled { return }
                        await load()
                    }
                }
        }
        if letter.degraded {
            Notice(icon: "exclamationmark.triangle.fill",
                   text: "The assistant was not fully available. This result uses simple rules; please check everything carefully.")
                .rise(0.05)
        }
        if let explanation = letter.explanation {
            SummaryCard(explanation: explanation, sender: letter.facts?.sender.value,
                        letterType: letter.classification?.letterType) { ids in
                original = OriginalRequest(highlighted: Set(ids))
            }
            .rise(0.05)
            .id(explanation.language)
            .transition(.opacity)
        }
        if let facts = letter.facts {
            if !facts.deadlines.isEmpty {
                SectionTitle(text: "Deadlines", count: facts.deadlines.count, icon: "calendar").rise(0.12)
                ForEach(Array(facts.deadlines.enumerated()), id: \.element.id) { index, deadline in
                    DeadlineCard(deadline: deadline, label: letter.explanation?.deadlineLabels[deadline.id] ?? deadline.description,
                                 letterId: letter.id) { toast = $0 }
                        .rise(index: index, base: 0.16)
                }
            }
            if !facts.amounts.isEmpty {
                AmountsCard(amounts: facts.amounts, labels: letter.explanation?.amountLabels ?? [:]).rise(0.22)
            }
        }
        if let explanation = letter.explanation, !explanation.nextSteps.isEmpty {
            NextStepsCard(explanation: explanation).rise(0.28)
        }
        if letter.status == .ready {
            QuestionCard(letterId: letter.id, language: language).rise(0.32)
        }
        if let disclaimer = letter.explanation?.disclaimer {
            Text(disclaimer).font(.footnote).foregroundStyle(Theme.inkFaint).padding(.horizontal, 4).rise(0.4)
        }
    }

    /// The reader picked a language in the menu.
    private func pick(_ code: String) {
        guard code != language else { return }
        userPickedLanguage = true
        language = code
        Task { await load() }
    }

    private func load() async {
        let asked = language
        let loaded: LetterView
        do {
            loaded = try await model.api.letter(id: letterId, language: asked)
        } catch {
            model.show(error)
            return
        }
        // The reader picked another language while this request was on its way: a newer load shows it.
        guard asked == language else { return }
        withAnimation(Motion.spring) { letter = loaded }
        // Until the reader picks a language, follow the one chosen when the letter was added. The
        // pipeline writes English first and translates after that, so the explanation that exists
        // now can be a different language from the one that is on its way.
        if !userPickedLanguage, loaded.language != asked {
            language = loaded.language
            await load()
            return
        }
        guard userPickedLanguage, loaded.status == .ready, !loaded.explanationLanguages.contains(asked) else { return }
        if requested.contains(asked) {
            // The run for this language ended without it: go back to the explanation on screen.
            requested.remove(asked)
            let shown = loaded.explanation?.language ?? loaded.language
            language = shown
            toast = Toast(text: L10n.format("The explanation could not be written in %@. Please try again later.",
                                            L10n.code(shown), model.languageName(asked)),
                          icon: "exclamationmark.triangle.fill", isError: true)
        } else {
            await requestExplanation(asked)
        }
    }

    /// Asks the server to write the explanation in a new language. While another language is being
    /// written the server answers 409; the polling then tries again once that run is done.
    private func requestExplanation(_ code: String) async {
        do {
            try await model.api.requestExplanation(id: letterId, language: code)
            requested.insert(code)
        } catch let error as APIError where error.status == 409 {
            // Busy with another run: keep polling, the next ready load asks again.
        } catch {
            model.show(error)
            return
        }
        guard code == language else { return }
        withAnimation(Motion.spring) { letter?.status = .processing }
    }
}

// MARK: - Cards

struct ProcessingCard: View {
    let failed: Bool
    var translating = false

    var body: some View {
        VStack(spacing: 14) {
            if failed {
                Image(systemName: "exclamationmark.triangle.fill").font(.system(size: 36)).foregroundStyle(Theme.check)
                Text("Processing failed.").font(Theme.title(20)).foregroundStyle(Theme.ink)
                Text("Please try again with a new scan, or paste the text.")
                    .font(.subheadline).foregroundStyle(Theme.inkSoft).multilineTextAlignment(.center)
            } else {
                ReadingArt(width: 190)
                Text(translating ? "Writing the explanation…" : "Reading the letter…")
                    .font(Theme.title(20)).foregroundStyle(Theme.ink)
                Text("Dates and amounts are checked against the letter itself.")
                    .font(.subheadline).foregroundStyle(Theme.inkSoft).multilineTextAlignment(.center)
            }
        }
        .frame(maxWidth: .infinity)
        .card(padding: 22)
        .accessibilityElement(children: .combine)
    }
}

struct Notice: View {
    let icon: String
    let text: LocalizedStringKey

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: icon)
            Text(text).fixedSize(horizontal: false, vertical: true)
        }
        .font(.callout.weight(.medium))
        .foregroundStyle(Theme.check)
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Theme.checkBg, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
    }
}

struct SummaryCard: View {
    let explanation: Explanation
    let sender: String?
    var letterType: String?
    let showSource: ([String]) -> Void
    @State private var tapped: Int?

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(spacing: 12) {
                TypeBadge(letterType: letterType, size: 38)
                VStack(alignment: .leading, spacing: 1) {
                    if let sender { Text(sender).font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink).lineLimit(1) }
                    Text(explanation.letterKind).font(.caption).foregroundStyle(Theme.inkSoft).lineLimit(2)
                }
            }
            Text(explanation.headline).font(Theme.title(25)).foregroundStyle(Theme.ink)
                .fixedSize(horizontal: false, vertical: true)
            VStack(alignment: .leading, spacing: 6) {
                ForEach(Array(explanation.summary.enumerated()), id: \.offset) { index, sentence in
                    let linked = !sentence.lineIds.isEmpty
                    Button {
                        guard linked else { return }
                        withAnimation(Motion.snappy) { tapped = index }
                        Task {
                            try? await Task.sleep(for: .milliseconds(220))
                            showSource(sentence.lineIds)
                            try? await Task.sleep(for: .milliseconds(600))
                            withAnimation(.easeOut) { tapped = nil }
                        }
                    } label: {
                        HStack(alignment: .firstTextBaseline, spacing: 10) {
                            Circle().fill(linked ? Theme.marker : Theme.line).frame(width: 9, height: 9)
                                .overlay(Circle().stroke(Theme.ink.opacity(0.12)))
                            Text(sentence.text).multilineTextAlignment(.leading)
                                .foregroundStyle(linked ? Theme.ink : Theme.inkSoft)
                                .fixedSize(horizontal: false, vertical: true)
                            Spacer(minLength: 0)
                        }
                        .padding(.horizontal, 8).padding(.vertical, 6)
                        .background(tapped == index ? Theme.markerSoft : .clear, in: RoundedRectangle(cornerRadius: 8))
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(PressableStyle())
                    .padding(.horizontal, -8)
                    .accessibilityHint(linked ? Text("Shows this sentence in the original letter") : Text(verbatim: ""))
                }
            }
            if explanation.summary.contains(where: { !$0.lineIds.isEmpty }) {
                Label("Tap a sentence to see it in the letter", systemImage: "hand.point.up.left")
                    .font(.caption).foregroundStyle(Theme.inkFaint)
            }
        }
        .environment(\.layoutDirection, explanation.language == "ar" ? .rightToLeft : .leftToRight)
        .card(padding: 18)
        .sensoryFeedback(.selection, trigger: tapped) { _, new in new != nil }
    }
}

struct DeadlineCard: View {
    let deadline: VerifiedDeadline
    let label: String
    let letterId: String
    let notify: (Toast) -> Void
    @State private var showRule = false
    @Environment(\.locale) private var locale

    private var accent: Color { deadline.status == .verified ? Theme.ok : Theme.check }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 6) {
                Pill(text: deadline.status == .verified ? "Found in the letter" : "Please check",
                     kind: deadline.status == .verified ? .ok : .check,
                     icon: deadline.status == .verified ? "checkmark" : "questionmark")
                if let pill = Pill.deadline(iso: deadline.dueDate, status: deadline.status.rawValue) { pill }
            }
            Text(formatDate(deadline.dueDate, locale: locale)).font(Theme.title(24)).foregroundStyle(Theme.ink)
            Text(label).foregroundStyle(Theme.ink).fixedSize(horizontal: false, vertical: true)
            if let note = deadline.note { Text(note).font(.caption).foregroundStyle(Theme.inkSoft) }
            if let rule = deadline.rule {
                Button {
                    withAnimation(Motion.spring) { showRule.toggle() }
                } label: {
                    HStack(spacing: 4) {
                        Text("How this date was estimated")
                        Image(systemName: "chevron.down").rotationEffect(.degrees(showRule ? 180 : 0))
                    }
                    .font(.caption.weight(.semibold)).foregroundStyle(Theme.link)
                }
                .buttonStyle(.plain)
                if showRule {
                    Text(rule).font(.caption).foregroundStyle(Theme.inkSoft)
                        .padding(10).frame(maxWidth: .infinity, alignment: .leading)
                        .background(Theme.paperDeep, in: RoundedRectangle(cornerRadius: 10))
                        .transition(.move(edge: .top).combined(with: .opacity))
                }
            }
            if let iso = deadline.dueDate {
                HStack(spacing: 8) {
                    Button {
                        Task {
                            do {
                                let prefix = deadline.status == .verified ? ""
                                    : L10n.string("PLEASE CHECK THIS DATE.", L10n.language(of: locale)) + " "
                                try await ReminderService.addToCalendar(title: label, iso: iso,
                                                                        notes: prefix + (deadline.sourceText ?? ""))
                                notify(Toast(text: "Added to your calendar", icon: "calendar.badge.checkmark"))
                            } catch { notify(Toast(text: error.localizedDescription, icon: "xmark.octagon.fill", isError: true)) }
                        }
                    } label: { Label("Add to calendar", systemImage: "calendar.badge.plus") }
                    Button {
                        Task {
                            let when = try? await ReminderService.scheduleReminder(id: "\(letterId)-\(deadline.id)",
                                                                                 title: label, iso: iso)
                            let code = L10n.language(of: locale)
                            notify(when.map {
                                let date = $0.formatted(Date.FormatStyle(date: .abbreviated, time: .shortened).locale(locale))
                                return Toast(text: L10n.format("Reminder on %@", code, date), icon: "bell.badge.fill")
                            } ?? Toast(text: "Reminders are turned off for LetterLens", icon: "bell.slash.fill", isError: true))
                        }
                    } label: { Label("Remind me", systemImage: "bell") }
                }
                .buttonStyle(ChipButtonStyle())
                .padding(.top, 2)
            }
        }
        .padding(16).padding(.leading, 5)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Theme.card, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
        .overlay(alignment: .leading) { Rectangle().fill(accent).frame(width: 5) }
        .clipShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).stroke(Theme.line))
        .shadow(color: Theme.ink.opacity(0.10), radius: 14, y: 8)
    }
}

struct AmountsCard: View {
    let amounts: [VerifiedAmount]
    let labels: [String: String]

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            SectionTitle(text: "Amounts", icon: "eurosign.circle").padding(.bottom, 6)
            ForEach(Array(amounts.enumerated()), id: \.element.id) { index, amount in
                HStack(alignment: .top, spacing: 12) {
                    VStack(alignment: .leading, spacing: 3) {
                        Text(labels[amount.id] ?? amount.description).foregroundStyle(Theme.ink)
                        Group {
                            if amount.status == .verified {
                                Label("found in the letter", systemImage: "checkmark.circle.fill")
                            } else {
                                Label("please check", systemImage: "questionmark.circle.fill")
                            }
                        }
                        .font(.caption).foregroundStyle(amount.status == .verified ? Theme.ok : Theme.check)
                    }
                    Spacer()
                    Text(formatMoney(amount.value, amount.currency))
                        .font(.system(.title3, design: .serif).weight(.bold)).foregroundStyle(Theme.ink)
                        .padding(.horizontal, 6)
                        .background(alignment: .bottom) {
                            Capsule().fill(Theme.marker.opacity(0.7)).frame(height: 9).offset(y: -3)
                        }
                }
                .padding(.vertical, 12)
                if index < amounts.count - 1 {
                    Line().stroke(Theme.line, style: StrokeStyle(lineWidth: 1, dash: [4, 4])).frame(height: 1)
                }
            }
        }
        .card()
    }

    private struct Line: Shape {
        func path(in rect: CGRect) -> Path { Path { $0.move(to: .zero); $0.addLine(to: CGPoint(x: rect.width, y: 0)) } }
    }
}

struct NextStepsCard: View {
    let explanation: Explanation

    /// Citation number = position in the source list (not the internal passage id).
    private func number(_ id: String) -> Int? {
        explanation.citations.firstIndex { $0.id == id }.map { $0 + 1 }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            SectionTitle(text: "What people usually do next", icon: "signpost.right")
            ForEach(Array(explanation.nextSteps.enumerated()), id: \.offset) { index, step in
                HStack(alignment: .firstTextBaseline, spacing: 12) {
                    Text("\(index + 1)")
                        .font(.caption.weight(.bold)).foregroundStyle(Theme.card)
                        .frame(width: 22, height: 22).background(Theme.ink, in: Circle())
                        .alignmentGuide(.firstTextBaseline) { $0[VerticalAlignment.center] + 5 }
                    Text(step.text + " " + step.citationIds.compactMap { id in number(id).map { "[\($0)]" } }.joined())
                        .foregroundStyle(Theme.ink).fixedSize(horizontal: false, vertical: true)
                }
            }
            if !explanation.citations.isEmpty {
                VStack(alignment: .leading, spacing: 6) {
                    ForEach(explanation.citations) { citation in
                        if let url = URL(string: citation.sourceUrl) {
                            Link(destination: url) {
                                HStack(alignment: .firstTextBaseline, spacing: 6) {
                                    Text("[\(number(citation.id) ?? 0)]").monospacedDigit()
                                    Text("\(citation.title) (\(citation.sourceName))").multilineTextAlignment(.leading)
                                    Image(systemName: "arrow.up.right").font(.caption2)
                                }
                                .font(.caption).foregroundStyle(Theme.link)
                            }
                        }
                    }
                }
                .padding(.top, 2)
            }
            HStack(alignment: .top, spacing: 10) {
                Image(systemName: "person.2.fill").foregroundStyle(Theme.inkSoft)
                Text(explanation.counsellingHint).font(.callout).foregroundStyle(Theme.ink)
            }
            .padding(12)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Theme.paperDeep, in: RoundedRectangle(cornerRadius: 12))
        }
        .environment(\.layoutDirection, explanation.language == "ar" ? .rightToLeft : .leftToRight)
        .card()
    }
}

struct QuestionCard: View {
    let letterId: String
    let language: String
    @Environment(AppModel.self) private var model
    @State private var question = ""
    @State private var answer: QuestionResponse?
    @State private var asked = ""
    @State private var busy = false
    @FocusState private var focused: Bool

    private var canAsk: Bool { !busy && question.trimmingCharacters(in: .whitespaces).count >= 3 }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            SectionTitle(text: "Ask about this letter", icon: "bubble.left.and.text.bubble.right")
            HStack(spacing: 8) {
                TextField("What does “Bekanntgabe” mean?", text: $question)
                    .focused($focused)
                    .submitLabel(.send)
                    .onSubmit { if canAsk { ask() } }
                    .padding(.leading, 16).padding(.vertical, 12)
                Button(action: ask) {
                    Image(systemName: "arrow.up")
                        .font(.body.weight(.bold)).foregroundStyle(Theme.card)
                        .frame(width: 36, height: 36)
                        .background(Theme.ink, in: Circle())
                }
                .disabled(!canAsk)
                .opacity(canAsk ? 1 : 0.35)
                .scaleEffect(canAsk ? 1 : 0.85)
                .animation(Motion.bouncy, value: canAsk)
                .padding(.trailing, 5)
                .accessibilityLabel("Ask")
            }
            .background(Theme.paper.opacity(0.7), in: Capsule())
            .overlay(Capsule().stroke(focused ? Theme.ink : Theme.line, lineWidth: focused ? 1.5 : 1))
            .animation(Motion.snappy, value: focused)

            if busy {
                HStack(spacing: 10) {
                    TypingDots()
                    Text("Checking the letter…").font(.subheadline).foregroundStyle(Theme.inkSoft)
                }
                .padding(12)
                .background(Theme.paperDeep, in: RoundedRectangle(cornerRadius: 14))
                .transition(.scale(scale: 0.9, anchor: .topLeading).combined(with: .opacity))
            } else if let answer {
                VStack(alignment: .leading, spacing: 8) {
                    Text(asked).font(.caption.weight(.semibold)).foregroundStyle(Theme.inkSoft)
                    Group {
                        if let text = answer.answer {
                            Text(text)
                        } else {
                            Text("I could not check this answer against the letter. Please ask a counselling service.")
                        }
                    }
                    .foregroundStyle(answer.refused ? Theme.check : Theme.ink)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .padding(14).frame(maxWidth: .infinity, alignment: .leading)
                .background(answer.refused ? Theme.checkBg : Theme.paperDeep, in: RoundedRectangle(cornerRadius: 14))
                .transition(.scale(scale: 0.9, anchor: .topLeading).combined(with: .opacity))
            }
            Text("General information only. LetterLens does not tell you what to decide in your case.")
                .font(.caption).foregroundStyle(Theme.inkFaint)
        }
        .card()
        .animation(Motion.spring, value: busy)
        .sensoryFeedback(.success, trigger: answer?.answer) { _, new in new != nil }
    }

    private func ask() {
        focused = false
        busy = true
        asked = question
        Task {
            defer { busy = false }
            do {
                answer = try await model.api.ask(id: letterId, question: question, language: language)
                question = ""
            } catch {
                model.show(error)
            }
        }
    }
}

/// Three dots that bounce in turn while an answer is on its way.
struct TypingDots: View {
    var body: some View {
        HStack(spacing: 4) {
            ForEach(0..<3, id: \.self) { index in
                Circle().fill(Theme.inkSoft).frame(width: 7, height: 7)
                    .phaseAnimator([0.0, -5.0, 0.0]) { dot, y in dot.offset(y: y) } animation: { _ in
                        .easeInOut(duration: 0.3).delay(Double(index) * 0.12)
                    }
            }
        }
        .accessibilityHidden(true)
    }
}

// MARK: - Sheets

struct OriginalRequest: Identifiable {
    let id = UUID()
    let highlighted: Set<String>
}

struct OriginalSheet: View {
    let lines: [OcrLine]
    let highlighted: Set<String>
    /// The scanned pages kept on this iPhone; empty for pasted letters.
    var photos: [URL] = []
    @Environment(\.dismiss) private var dismiss
    @State private var showPhoto = true
    @State private var marked = false

    var body: some View {
        NavigationStack {
            Group {
                if showPhoto, !photos.isEmpty {
                    PhotoPages(urls: photos, lines: lines, highlighted: highlighted)
                        .transition(.opacity)
                } else {
                    text.transition(.opacity)
                }
            }
            .animation(Motion.snappy, value: showPhoto)
            .paperBackground()
            .navigationTitle("Original letter")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                if !photos.isEmpty {
                    ToolbarItem(placement: .principal) {
                        Picker("Show as", selection: $showPhoto) {
                            Text("Photo").tag(true)
                            Text("Text").tag(false)
                        }
                        .pickerStyle(.segmented)
                        .fixedSize()
                    }
                }
                ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } }
            }
        }
    }

    private var text: some View {
        ScrollViewReader { proxy in
            ScrollView {
                VStack(alignment: .leading, spacing: 2) {
                    ForEach(lines) { line in
                        let hit = highlighted.contains(line.id)
                        Text(line.text)
                            .font(.system(.body, design: .serif))
                            .foregroundStyle(Theme.ink)
                            .padding(.horizontal, 6).padding(.vertical, 2)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .background(alignment: .leading) {
                                if hit {
                                    RoundedRectangle(cornerRadius: 4).fill(Theme.marker)
                                        .scaleEffect(x: marked ? 1 : 0, anchor: .leading)
                                }
                            }
                            .id(line.id)
                    }
                }
                .environment(\.locale, Locale(identifier: "de"))
                .padding(20)
                .background(Theme.card, in: RoundedRectangle(cornerRadius: 6))
                .overlay(RoundedRectangle(cornerRadius: 6).stroke(Theme.line))
                .shadow(color: Theme.ink.opacity(0.12), radius: 16, y: 8)
                .padding()
            }
            .onAppear {
                if let first = lines.first(where: { highlighted.contains($0.id) }) { proxy.scrollTo(first.id, anchor: .center) }
                withAnimation(.easeOut(duration: 0.7).delay(0.35)) { marked = true }
            }
        }
    }
}

/// The scanned pages with a highlighter over the lines a summary sentence came from.
/// Pinch or double-tap to zoom; the content is laid out wider (not scaled), so it scrolls both ways.
struct PhotoPages: View {
    let urls: [URL]
    let lines: [OcrLine]
    let highlighted: Set<String>
    @State private var images: [UIImage]?
    @State private var zoom: CGFloat = 1
    @State private var zoomAtStart: CGFloat = 1
    @State private var marked = false

    private var firstHit: String? { lines.first { highlighted.contains($0.id) && $0.bbox != nil }?.id }

    var body: some View {
        GeometryReader { outer in
            ScrollViewReader { proxy in
                ScrollView([.vertical, .horizontal]) {
                    VStack(spacing: 16) {
                        if let images {
                            ForEach(Array(images.enumerated()), id: \.offset) { index, image in
                                page(image, number: index + 1)
                            }
                            Label("Pinch or double-tap to zoom", systemImage: "arrow.up.left.and.arrow.down.right")
                                .font(.caption).foregroundStyle(Theme.inkFaint)
                        } else {
                            ProgressView().padding(.top, 60)
                        }
                    }
                    .padding()
                    .frame(width: outer.size.width * zoom)
                }
                .simultaneousGesture(
                    MagnifyGesture()
                        .onChanged { zoom = min(max(zoomAtStart * $0.magnification, 1), 4) }
                        .onEnded { _ in zoomAtStart = zoom }
                )
                .onTapGesture(count: 2) {
                    withAnimation(Motion.spring) { zoom = zoom > 1 ? 1 : 2.5 }
                    zoomAtStart = zoom
                    if let firstHit { withAnimation(Motion.spring) { proxy.scrollTo(firstHit, anchor: .center) } }
                }
                .task {
                    let urls = urls
                    images = await Task.detached(priority: .userInitiated) {
                        urls.compactMap { UIImage(contentsOfFile: $0.path)?.preparingForDisplay() }
                    }.value
                    guard let firstHit else { return }
                    try? await Task.sleep(for: .milliseconds(80))
                    proxy.scrollTo(firstHit, anchor: .center)
                    withAnimation(.easeOut(duration: 0.7).delay(0.3)) { marked = true }
                }
            }
        }
    }

    private func page(_ image: UIImage, number: Int) -> some View {
        let hits = lines.filter { $0.page == number && $0.bbox != nil && highlighted.contains($0.id) }
        return Image(uiImage: image)
            .resizable()
            .aspectRatio(contentMode: .fit)
            .overlay {
                GeometryReader { geo in
                    ForEach(hits) { line in
                        let box = line.bbox!
                        let pad = 0.004 * geo.size.width
                        let width = box.w * geo.size.width + 2 * pad, height = box.h * geo.size.height + 2 * pad
                        RoundedRectangle(cornerRadius: 3)
                            .fill(Theme.marker)
                            .blendMode(.multiply)
                            .frame(width: width, height: height)
                            .scaleEffect(x: marked ? 1 : 0.001, anchor: .leading)
                            .position(x: box.x * geo.size.width - pad + width / 2, y: box.y * geo.size.height - pad + height / 2)
                            .id(line.id)
                    }
                }
            }
            .clipShape(RoundedRectangle(cornerRadius: 6))
            .overlay(RoundedRectangle(cornerRadius: 6).stroke(Theme.line))
            .shadow(color: Theme.ink.opacity(0.12), radius: 16, y: 8)
            .accessibilityLabel(Text("Page \(number)"))
    }
}
