import Foundation
import SwiftUI

/// The app speaks the reader's language. The UI language is the "Preferred language" from Settings
/// (before sign-in: the last one used on this iPhone, else the iPhone's own language). A letter's
/// screen speaks the language of its explanation. Texts live in Resources/Localizable.xcstrings.
///
/// SwiftUI looks up `LocalizedStringKey` texts with the locale from the environment, so RootView and
/// LetterDetailView only set `\.locale`. Code outside views uses `L10n.string` with a language code.
enum L10n {
    /// The languages the app has texts for; the same as the explanation languages.
    static let supported = ["en", "de", "tr", "ar", "uk", "ru"]
    private static let storedKey = "uiLanguage"

    /// The language for screens without a profile (sign-in), and for notifications.
    static var stored: String {
        get {
            if let saved = UserDefaults.standard.string(forKey: storedKey), supported.contains(saved) { return saved }
            return deviceLanguage
        }
        set { UserDefaults.standard.set(newValue, forKey: storedKey) }
    }

    /// The first of the iPhone's preferred languages that the app supports, or English.
    static var deviceLanguage: String {
        for identifier in Locale.preferredLanguages {
            if let code = Locale(identifier: identifier).language.languageCode?.identifier, supported.contains(code) {
                return code
            }
        }
        return "en"
    }

    static func code(_ code: String?) -> String {
        guard let code, supported.contains(code) else { return "en" }
        return code
    }

    static func locale(_ code: String) -> Locale { Locale(identifier: code) }

    static func direction(_ code: String) -> LayoutDirection { code == "ar" ? .rightToLeft : .leftToRight }

    static func language(of locale: Locale) -> String { code(locale.language.languageCode?.identifier) }

    /// A text from the catalog in the given language; the key itself when there is no translation.
    static func string(_ key: String, _ code: String) -> String {
        let bundle = Bundle.main.path(forResource: code, ofType: "lproj").flatMap(Bundle.init(path:)) ?? .main
        return bundle.localizedString(forKey: key, value: key, table: nil)
    }

    static func format(_ key: String, _ code: String, _ arguments: CVarArg...) -> String {
        String(format: string(key, code), locale: locale(code), arguments: arguments)
    }

    /// "today", "tomorrow", "in 3 days", "3 days ago", with the plural rules of the language.
    static func relativeDays(_ days: Int, locale: Locale) -> String {
        let formatter = RelativeDateTimeFormatter()
        formatter.locale = locale
        formatter.dateTimeStyle = .named
        formatter.unitsStyle = .full
        return formatter.localizedString(from: DateComponents(day: days))
    }

    /// The unit for a day count shown on its own ("days", "дня", "Tage"), with the plural rules of the language.
    static func dayUnit(_ days: Int, locale: Locale) -> String {
        var calendar = Calendar(identifier: .gregorian)
        calendar.locale = locale
        let formatter = DateComponentsFormatter()
        formatter.calendar = calendar
        formatter.unitsStyle = .full
        formatter.allowedUnits = [.day]
        let full = formatter.string(from: DateComponents(day: days)) ?? ""
        let number = days.formatted(.number.locale(locale).grouping(.never))
        return full.replacingOccurrences(of: number, with: "").trimmingCharacters(in: .whitespacesAndNewlines)
    }
}

extension Text {
    /// A text made at run time from an English catalog key (an error, a toast). Keys with "%" are shown
    /// as they are, because SwiftUI would read them as format strings.
    init(catalog key: String) {
        if key.contains("%") {
            self.init(verbatim: key)
        } else {
            self.init(LocalizedStringKey(key))
        }
    }
}

extension View {
    /// A navigation title in the language of the screen. UIKit draws the title, and a title given as
    /// a catalog key can keep its old text when only the locale changes (Settings > Preferred
    /// language); a title resolved to a string changes with the language every time.
    func localizedNavigationTitle(_ key: String) -> some View { modifier(LocalizedNavigationTitle(key: key)) }
}

private struct LocalizedNavigationTitle: ViewModifier {
    @Environment(\.locale) private var locale
    let key: String

    func body(content: Content) -> some View {
        content.navigationTitle(L10n.string(key, L10n.language(of: locale)))
    }
}
