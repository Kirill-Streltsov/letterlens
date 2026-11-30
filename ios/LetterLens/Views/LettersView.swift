import LetterLensCore
import SwiftUI

struct LettersView: View {
    @Environment(AppModel.self) private var model
    @State private var letters: [LetterListItem]?
    @State private var showNew = false

    /// The soonest deadline that has not passed, across all letters.
    private var nextUp: (LetterListItem, DeadlineSummary, Int)? {
        (letters ?? []).compactMap { letter -> (LetterListItem, DeadlineSummary, Int)? in
            guard let next = letter.nextDeadline, let iso = next.dueDate, let days = Deadlines.daysUntil(iso), days >= 0 else { return nil }
            return (letter, next, days)
        }
        .min { $0.2 < $1.2 }
    }

    /// Letters still being read; while there are any, the list refreshes itself.
    private var pending: [String] { (letters ?? []).filter { $0.status == .received || $0.status == .processing }.map(\.id) }

    var body: some View {
        ScrollView {
            LazyVStack(spacing: 14) {
                if let letters {
                    if letters.isEmpty {
                        emptyState
                    } else {
                        if let up = nextUp {
                            NavigationLink(value: up.0.id) {
                                NextDeadlineCard(letter: up.0, deadline: up.1, days: up.2)
                            }
                            .buttonStyle(PressableStyle())
                            .rise(0)
                        }
                        if let me = model.me, let limit = me.lettersLimit { UsageCard(used: me.lettersThisMonth, limit: limit).rise(0.06) }
                        SectionTitle(text: "All letters", count: letters.count).rise(0.1)
                        ForEach(Array(letters.enumerated()), id: \.element.id) { index, letter in
                            NavigationLink(value: letter.id) { LetterRow(letter: letter) }
                                .buttonStyle(PressableStyle())
                                .rise(index: index, base: 0.12)
                                .transition(.asymmetric(insertion: .scale(scale: 0.92).combined(with: .opacity), removal: .opacity))
                        }
                    }
                } else {
                    ForEach(0..<4, id: \.self) { SkeletonRow().rise(index: $0) }
                }
            }
            .padding(.horizontal).padding(.top, 8).padding(.bottom, 90)
            .animation(Motion.spring, value: letters)
        }
        .paperBackground()
        .localizedNavigationTitle("My letters")
        .navigationDestination(for: String.self) { LetterDetailView(letterId: $0) }
        .safeAreaInset(edge: .bottom) {
            if letters?.isEmpty == false {
                Button { showNew = true } label: {
                    Label("Scan a letter", systemImage: "doc.viewfinder").padding(.horizontal, 6)
                }
                .buttonStyle(InkButtonStyle(fill: false))
                .padding(.bottom, 10)
                .transition(.move(edge: .bottom).combined(with: .opacity))
            }
        }
        .sheet(isPresented: $showNew, onDismiss: { Task { await load() } }) {
            NavigationStack { NewLetterView() }
        }
        .refreshable { await load() }
        .task { await load() }
        .task(id: pending) {
            guard !pending.isEmpty else { return }
            try? await Task.sleep(for: .seconds(2))
            await load()
        }
    }

    private var emptyState: some View {
        VStack(spacing: 14) {
            EnvelopeArt(width: 230)
            Text("No letters yet").font(Theme.title(26)).foregroundStyle(Theme.ink)
            Text("Scan your first letter. LetterLens explains it in your language and finds the deadlines. It is deleted automatically after 30 days.")
                .multilineTextAlignment(.center).foregroundStyle(Theme.inkSoft)
            Button { showNew = true } label: { Label("Scan a letter", systemImage: "doc.viewfinder") }
                .buttonStyle(InkButtonStyle())
                .padding(.top, 6)
        }
        .padding(.vertical, 8)
        .card(padding: 22)
        .padding(.top, 16)
        .rise(0)
    }

    private func load() async {
        do {
            let loaded = try await model.api.letters()
            letters = loaded
            // Photos of letters that are gone (expired, deleted elsewhere). The server lists at most
            // 100 letters, so a full list may not be all of them: then keep everything.
            if let user = model.me?.id, loaded.count < 100 { PhotoStore.standard.keepOnly(Set(loaded.map(\.id)), user: user) }
        } catch {
            model.show(error); letters = letters ?? []
        }
    }
}

/// The soonest open deadline, in ink so it stands out from the paper cards.
struct NextDeadlineCard: View {
    let letter: LetterListItem
    let deadline: DeadlineSummary
    let days: Int
    @Environment(\.locale) private var locale

    var body: some View {
        HStack(alignment: .center, spacing: 16) {
            VStack(alignment: .leading, spacing: 6) {
                Label("Next deadline", systemImage: "bell.badge")
                    .font(.caption.weight(.semibold)).textCase(.uppercase).tracking(0.6)
                    .foregroundStyle(Theme.card.opacity(0.7))
                Text(formatDate(deadline.dueDate, locale: locale)).font(Theme.title(24)).foregroundStyle(Theme.card)
                Group {
                    if !deadline.label.isEmpty {
                        Text(deadline.label)
                    } else if let headline = letter.headline {
                        Text(headline)
                    } else {
                        Text("Letter")
                    }
                }
                .font(.subheadline).foregroundStyle(Theme.card.opacity(0.85)).lineLimit(2)
                .multilineTextAlignment(.leading)
            }
            Spacer(minLength: 0)
            CountdownBadge(days: days)
        }
        .padding(18)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background {
            RoundedRectangle(cornerRadius: 20, style: .continuous).fill(Theme.ink)
                .overlay(alignment: .topTrailing) {
                    Circle().fill(Theme.highlighter.opacity(0.25)).frame(width: 160).blur(radius: 30).offset(x: 50, y: -60)
                }
                .clipShape(RoundedRectangle(cornerRadius: 20, style: .continuous))
        }
        .shadow(color: Theme.ink.opacity(0.3), radius: 18, y: 10)
        .accessibilityElement(children: .combine)
        .accessibilityHint("Opens the letter")
    }
}

/// Days left, in a highlighter circle that fills up as the date comes closer.
struct CountdownBadge: View {
    let days: Int
    @State private var shown = 0.0
    @Environment(\.locale) private var locale

    var body: some View {
        ZStack {
            Circle().stroke(Theme.card.opacity(0.15), lineWidth: 6)
            Circle().trim(from: 0, to: shown).stroke(Theme.highlighter, style: StrokeStyle(lineWidth: 6, lineCap: .round))
                .rotationEffect(.degrees(-90))
            VStack(spacing: -2) {
                Text(verbatim: days == 0 ? "!" : days.formatted(.number.locale(locale)))
                    .font(Theme.title(26).weight(.bold)).contentTransition(.numericText())
                Group {
                    if days == 0 { Text("today") } else { Text(verbatim: L10n.dayUnit(days, locale: locale)) }
                }
                .font(.caption2.weight(.semibold)).lineLimit(1).minimumScaleFactor(0.7)
            }
            .foregroundStyle(Theme.card)
        }
        .frame(width: 76, height: 76)
        .onAppear {
            // A 30-day window: a full ring means the deadline is today.
            withAnimation(.easeOut(duration: 1.1).delay(0.3)) { shown = max(0.06, 1 - Double(min(days, 30)) / 30) }
        }
    }
}

struct UsageCard: View {
    let used: Int
    let limit: Int

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text("Free plan").font(.subheadline.weight(.semibold)).foregroundStyle(Theme.ink)
                Spacer()
                Text("\(max(limit - used, 0)) of \(limit) letters left this month")
                    .font(.footnote).foregroundStyle(Theme.inkSoft)
            }
            ProgressBar(value: Double(used) / Double(max(limit, 1)), tint: used >= limit ? Theme.check : Theme.ink)
        }
        .card(padding: 14)
        .accessibilityElement(children: .combine)
    }
}

struct LetterRow: View {
    let letter: LetterListItem
    @Environment(\.locale) private var locale

    private var deadlinePill: Pill? {
        letter.nextDeadline.flatMap { Pill.deadline(iso: $0.dueDate, status: $0.status) }
    }

    var body: some View {
        HStack(alignment: .center, spacing: 14) {
            TypeBadge(letterType: letter.letterType)
                .frame(maxHeight: .infinity, alignment: .top)
            VStack(alignment: .leading, spacing: 5) {
                Group {
                    if let title = letter.headline ?? letter.sender { Text(title) } else { Text("Reading the letter…") }
                }
                .font(.system(.headline, design: .serif)).foregroundStyle(Theme.ink).lineLimit(2)
                .multilineTextAlignment(.leading)
                HStack(spacing: 4) {
                    Text(catalog: LetterTypes.names[letter.letterType ?? "other"] ?? "Letter")
                    Text("·")
                    Text(letter.createdAt, format: .relative(presentation: .named))
                }
                .font(.caption).foregroundStyle(Theme.inkSoft).lineLimit(1)
                if letter.status != .ready || deadlinePill != nil {
                    ViewThatFits(in: .horizontal) {
                        HStack(spacing: 6) { pills(withDate: true) }
                        HStack(spacing: 6) { pills(withDate: false) }
                        VStack(alignment: .leading, spacing: 6) { pills(withDate: false) }
                    }
                    .padding(.top, 3)
                }
            }
            Spacer(minLength: 0)
            Image(systemName: "chevron.right").font(.footnote.weight(.semibold)).foregroundStyle(Theme.inkFaint)
        }
        .card()
        .accessibilityElement(children: .combine)
    }

    @ViewBuilder
    private func pills(withDate: Bool) -> some View {
        switch letter.status {
        case .received, .processing:
            HStack(spacing: 5) {
                ProgressView().controlSize(.mini).tint(Theme.check)
                Text("Reading…")
            }
            .font(.caption.weight(.semibold)).foregroundStyle(Theme.check)
            .padding(.horizontal, 10).padding(.vertical, 4)
            .background(Theme.checkBg, in: Capsule())
        case .failed: Pill(text: "failed", kind: .check, icon: "exclamationmark.triangle")
        case .ready: EmptyView()
        }
        if let deadlinePill {
            deadlinePill
            if withDate, let iso = letter.nextDeadline?.dueDate, let date = Deadlines.date(fromISO: iso) {
                Text(date.formatted(.dateTime.day().month(.abbreviated).year().locale(locale))).font(.caption2).foregroundStyle(Theme.inkSoft)
                    .fixedSize()
            }
        }
    }
}
