import Foundation

/// The rules of a letter screen's language: which language it asks the server for, and what to do
/// with each answer. Kept apart from the view so every case is tested.
///
/// - Until the reader picks a language, the screen follows the language chosen when the letter was
///   added (the pipeline writes English first, so the explanation that exists can be another one).
/// - An answer for a language the reader already left is dropped: a newer answer shows the new one.
/// - A picked language the letter does not have is requested once; if the run then ends without it,
///   the screen goes back to the language on screen and says so.
public struct LanguageFlow: Equatable, Sendable {
    public enum Step: Equatable, Sendable {
        /// The answer is for an older pick: do not show it.
        case ignore
        /// Show the answer.
        case show
        /// Show the answer, then load again in `language` (the letter's own).
        case follow(String)
        /// Show the answer, then ask the server to write this language.
        case request(String)
        /// Show the answer: the run for `missing` ended without it; the screen is back on `shown`.
        case unavailable(missing: String, shown: String)
    }

    /// The language the screen asks the server for.
    public private(set) var language: String
    public private(set) var userPicked = false
    /// Languages the server was asked to write from this screen.
    public private(set) var requested: Set<String> = []

    public init(start: String) { language = start }

    /// The reader picked a language. Returns false when it is the one already asked for.
    public mutating func pick(_ code: String) -> Bool {
        guard code != language else { return false }
        userPicked = true
        language = code
        return true
    }

    /// The server accepted a request to write `code`.
    public mutating func requestSent(_ code: String) { requested.insert(code) }

    /// An answer to a load made while the screen asked for `asked`.
    public mutating func received(_ letter: LetterView, asked: String) -> Step {
        guard asked == language else { return .ignore }
        if !userPicked, letter.language != asked {
            language = letter.language
            return .follow(letter.language)
        }
        guard userPicked, letter.status == .ready, !letter.explanationLanguages.contains(asked) else { return .show }
        if requested.contains(asked) {
            requested.remove(asked)
            let shown = letter.explanation?.language ?? letter.language
            language = shown
            return .unavailable(missing: asked, shown: shown)
        }
        return .request(asked)
    }
}
