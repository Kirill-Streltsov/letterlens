# Releasing LetterLens on the App Store

Every step, in the order you do it, with the exact values to type. Text in `code` is
meant to be copied as is. Character counts are given where App Store Connect has a limit.

Contents: [A. Before you start](#a-before-you-start) ·
[B. Developer portal](#b-apple-developer-portal) ·
[C. Create the app](#c-create-the-app-in-app-store-connect) ·
[D. App Information](#d-app-information) ·
[E. Pricing](#e-pricing-and-availability) ·
[F. App Privacy](#f-app-privacy) ·
[G. Subscription](#g-the-subscription-letterlens-plus) ·
[H. Build and upload](#h-build-and-upload) ·
[I. TestFlight check](#i-testflight-check-do-not-skip) ·
[J. Version page](#j-the-version-page-10) ·
[K. Review information](#k-app-review-information) ·
[L. Submit and release](#l-submit-and-release) ·
[M. Keywords: why these](#m-keywords-why-these) ·
[N. Other languages](#n-turkish-arabic-ukrainian-russian-listings)

---

## A. Before you start

1. **Your details** are in [web/src/lib/legal.ts](../../web/src/lib/legal.ts) (Kirill Streltsov,
   Saarbrücker Straße 21, 44135 Dortmund, krlsrlsv@gmail.com). They appear on the Privacy Policy,
   Terms of Use and Support pages. If you move or change the contact address, change them there.
2. **Deploy backend, infra and web** (deployment.md steps for CDK and the web site). This ships:
   - `/privacy/`, `/terms/`, `/support/` on `https://d29qneyrss9rci.cloudfront.net`
   - the App Store fix: production now verifies with `Production` and also accepts `Sandbox`
     transactions. Without it, real buyers would pay and stay on the free plan, because the
     production server only accepted Sandbox transactions.
3. Check the three pages load (they return 404 today):
   ```bash
   for p in privacy terms support; do curl -s -o /dev/null -w "$p %{http_code}\n" https://d29qneyrss9rci.cloudfront.net/$p/; done
   ```
4. **Agreements, Tax and Banking** in App Store Connect: accept the **Paid Apps** agreement, add a
   bank account and the tax forms. Until this is "Active", the subscription does not load in the
   app, the "Get Plus" button stays hidden, and App Review rejects the app because it cannot find
   the purchase.
5. **EU trader status (DSA)**: App Store Connect > Business > your account > **Trader status**.
   You sell a subscription, so you are a trader: choose **"I am a trader"**. Apple then shows your
   address, phone and email on the EU product page. Without this declaration the app is not
   available in the EU at all.
   Enter: Kirill Streltsov, Saarbrücker Straße 21, 44135 Dortmund, Germany, krlsrlsv@gmail.com and
   your phone number. Apple verifies the address and phone with a code before the declaration counts.
6. Point the command line at Xcode (needed for `xcodebuild` and simulator tools):
   ```bash
   sudo xcode-select -s /Applications/Xcode.app/Contents/Developer
   ```
7. **Demo account for App Review**: in the production app (or on the web site) create an account
   with an email you control, for example `krlsrlsv+review@gmail.com` (Gmail delivers "+" addresses to your inbox). Confirm it, sign in, and
   explain one sample letter (the text in [K](#k-app-review-information)) so that the reviewer sees
   a finished result at once. The free plan allows 3 letters per month, so leave at least 2 unused.
8. Check the production budget and Mistral key are live: App Review tests on any day, sometimes
   at night European time.

## B. Apple Developer portal

developer.apple.com > Certificates, Identifiers & Profiles > Identifiers > **+**

| Field | Value |
|---|---|
| Type | App IDs > App |
| Description | `LetterLens` |
| Bundle ID | Explicit: `app.letterlens.ios` |
| Capabilities | Leave the defaults. In-App Purchase is on for every App ID. |

## C. Create the app in App Store Connect

appstoreconnect.apple.com > Apps > **+** > New App

| Field | Value |
|---|---|
| Platforms | iOS |
| Name | `LetterLens: German Letters` (the English name; see D) |
| Primary Language | **English (U.K.)** |
| Bundle ID | `app.letterlens.ios` |
| SKU | `letterlens-ios-1` |
| User Access | Full Access |

Why English (U.K.) as primary: most of your users do not read German well, and English (U.K.) is the
fallback for every phone language you do not list. German comes as a second localization, so the
German App Store indexes both (see [M](#m-keywords-why-these)).

## D. App Information

Left menu > General > **App Information**

**Localizable information** – fill in for English (U.K.), then use the language menu (top right)
> **Add German**, and fill in German.

| Field | English (U.K.) | German |
|---|---|---|
| Name (30) | `LetterLens: German Letters` | `LetterLens: Briefe verstehen` |
| Subtitle (30) | `Explain & translate Amt mail` | `Amtsdeutsch & Fristen erklärt` |
| Privacy Policy URL | `https://d29qneyrss9rci.cloudfront.net/privacy/` | same |

When `letterlens.eu.org` is approved, switch every URL to that domain (no new review is needed
for URLs in App Information; the version page URLs change with the next version).

**General information**

| Field | Value |
|---|---|
| Bundle ID | `app.letterlens.ios` |
| Primary Category | **Productivity** |
| Secondary Category | **Utilities** |
| Content Rights | "No, it does not contain, show, or access third-party content" |
| Age Rating | Edit > answer as below |
| License Agreement | Apple's Standard License Agreement (keep the default) |

**Age rating questionnaire** – answer **None / No** everywhere, except:

| Question | Answer |
|---|---|
| Medical or Treatment Information / Medical or wellness topics | **Infrequent** (health insurer letters are explained, no medical advice) |
| Unrestricted Web Access | No (links open Safari only for privacy, terms and counselling sources) |
| User-Generated Content / Messaging and Chat | No (the questions go to the app, not to other people) |
| Advertising | No |
| Parental Controls / Age Assurance | No |
| Gambling, Contests | No |
| Does the app include AI assistants or chatbots (if asked) | Yes; output is limited to explanations of the letter and filtered |

Expected result: **4+** or **9+**. Then under "Age Rating" choose to override to **13+**: accounts
and legal correspondence are not for children, and a 13+ rating avoids questions about children's
data.

## E. Pricing and Availability

| Field | Value |
|---|---|
| Price | **Free** (USD 0.00) |
| Availability | **Germany only** for 1.0. LetterLens checks deadlines with German rules, so Austrian or Swiss letters would get wrong "please check" dates. Add Austria and Switzerland once the rules support them. |
| Pre-orders | No |
| App distribution methods | Public |
| Apple Silicon Mac / Vision Pro | **Turn off** "Make this app available" on Mac and Vision Pro (the scanner and the portrait layout are made for iPhone, and Mac reviewers would test it there). |

## F. App Privacy

Left menu > **App Privacy** > Privacy Policy URL: `https://d29qneyrss9rci.cloudfront.net/privacy/`

> "Do you or your third-party partners collect data from this app?" → **Yes, we collect data**

Tick these data types (they match `ios/LetterLens/Resources/PrivacyInfo.xcprivacy`):

| Category > Type | Why |
|---|---|
| Contact Info > **Email Address** | Account sign-in |
| Contact Info > **Name** | The optional display name in Settings |
| Health & Fitness > **Health** | Health insurer letters can contain health data |
| User Content > **Other User Content** | The text of letters and your questions |
| Identifiers > **User ID** | The LetterLens account id |
| Purchases > **Purchase History** | LetterLens Plus |

For **every** type, answer the same three questions:

| Question | Answer |
|---|---|
| Purposes | **App Functionality** only |
| Linked to the user's identity? | **Yes** |
| Used for tracking? | **No** |

Do **not** tick Location, Contacts, Photos or Videos (photos stay on the phone), Diagnostics,
Usage Data, Browsing History or Advertising Data.

Click **Publish**. The label then reads "Data Linked to You", with no "Data Used to Track You".

## G. The subscription (LetterLens Plus)

Left menu > Monetization > **Subscriptions** > Subscription Groups > **+**

1. Reference Name: `LetterLens Plus`
2. Inside the group > **Create** subscription:

| Field | Value |
|---|---|
| Reference Name | `Plus monthly` |
| Product ID | `app.letterlens.plus.monthly` (must match exactly, it is in the code) |
| Subscription Duration | 1 Month |
| Availability | Germany (same as the app) |
| Subscription Prices | Germany **€4.99**; let Apple fill the others |
| Family Sharing | On |
| Tax category | Keep the default |

3. **App Store Localization** (Add for each):

| Language | Display Name (35) | Description (55) |
|---|---|---|
| English (U.K.) | `LetterLens Plus` | `Unlimited letters every month` |
| German | `LetterLens Plus` | `Unbegrenzt viele Briefe pro Monat` |

4. **Group localization** (Subscription Group > App Store Localization): English (U.K.)
   `LetterLens Plus`, German `LetterLens Plus`.
5. **Review Information**: screenshot of the app's **Settings** tab with the "Get Plus" row
   (take it in TestFlight, step I). Review notes:
   `Open the Settings tab. "Get Plus" is in the Plan section. The free plan allows 3 letters per month; Plus removes this limit.`
6. Status must become **Ready to Submit**. The first subscription can only be submitted together
   with the app version (step J, "In-App Purchases and Subscriptions").

**Server notifications**: App Information > App Store Server Notifications > Version 2:

- Production Server URL: `https://d29qneyrss9rci.cloudfront.net/v1/billing/appstore/notifications`
- Sandbox Server URL: the same URL

## H. Build and upload

```bash
cd ~/letterlens/ios && xcodegen generate && open LetterLens.xcodeproj
```

1. Scheme **LetterLens** (archive uses Release, which points at production). Destination
   **Any iOS Device (arm64)**.
2. Target LetterLens > Signing & Capabilities: Team = your team, "Automatically manage signing" on.
   Click **+ Capability > In-App Purchase** (makes the capability visible; nothing else changes).
3. Version `1.0.0`, Build `1` (from project.yml). For every new upload raise the build number in
   `ios/project.yml` (`CFBundleVersion`) and run `xcodegen generate` again.
4. **Product > Archive**. In the Organizer: **Distribute App > App Store Connect > Distribute**.
5. Encryption: the app declares `ITSAppUsesNonExemptEncryption = NO` (HTTPS only), so App Store
   Connect does not ask the export compliance question.
6. Wait for the email "has completed processing" (10–30 minutes).

## I. TestFlight check (do not skip)

TestFlight > Internal Testing > add yourself > install on your iPhone. Then check, in this order:

1. Welcome screen shows "Privacy Policy · Terms of Use"; both links open the pages.
2. Create account: the text about the Terms and Mistral AI is under the button; the code email
   arrives.
3. New letter > paste or scan > **Explain this letter**: the prompt "Send the letter text to our AI
   provider?" appears once. Tap Allow. The result appears.
4. Add a deadline to the calendar, turn on a reminder (permission prompts appear with the right
   texts).
5. Settings > **Get Plus** shows €4.99 per month and the renewal text with both links. Buy it with
   a Sandbox account (Settings app > App Store > Sandbox Account). The plan switches to Plus.
   *If it does not, the backend from step A2 is not deployed.*
6. **Restore purchases** works.
7. Take the subscription screenshot for G5 here.
8. Delete a test account: Settings > Delete my account and all letters.

## J. The version page (1.0)

Left menu > iOS App > **1.0 Prepare for Submission**. Fill in for English (U.K.) and German.

### Screenshots

Required: **6.9-inch iPhone** (1320 × 2868 or 1290 × 2796 px). Apple scales them for the smaller
sizes. iPad is not needed (the app is iPhone only). Use up to 10; 6 is enough. Use fictional letters
only (the golden-set letters), never a real person's letter.

Take them on the iPhone 17 Pro Max simulator (Cmd+S saves a 1320 × 2868 PNG) and add a caption
above each (Keynote, Figma or any screenshot tool). Order matters: the first 3 are shown in search.

| # | Screen | English caption | German caption |
|---|---|---|---|
| 1 | A tax decision explained (letter detail) | `Official letters in plain words` | `Behördenbriefe in einfachen Worten` |
| 2 | Letter list with the next deadline card | `Never miss a deadline` | `Keine Frist mehr verpassen` |
| 3 | A Jobcenter letter explained in Ukrainian or Arabic | `In your language` | `In Ihrer Sprache` |
| 4 | Deadline card with "Found in the letter" + Add to calendar | `Dates checked against the letter` | `Jede Frist mit dem Brief abgeglichen` |
| 5 | The scanner / New letter screen | `Scan – read on your iPhone` | `Scannen – erkannt auf dem iPhone` |
| 6 | A question about the letter answered | `Ask what it means` | `Fragen Sie nach` |

An App Preview video is optional; skip it for 1.0.

### Promotional Text (170, can be changed any time without review)

English:
```
Got a letter from the Finanzamt, Jobcenter or Ausländerbehörde? Scan it and read what it means in your language, with every deadline checked against the letter.
```
German:
```
Post vom Finanzamt, Jobcenter oder der Ausländerbehörde? Scannen, in Ihrer Sprache verstehen und keine Frist verpassen. Jede Frist wird mit dem Brief abgeglichen.
```

### Description (4000)

English:
```
Letters from German authorities are hard to read, even for Germans. LetterLens explains them in plain language – in English, Turkish, Arabic, Ukrainian, Russian or simple German – and shows you what to do and by when.

SCAN, UNDERSTAND, ACT
• Scan the letter with your iPhone camera, pick photos, or paste the text
• Get a short summary: who wrote, what they want, what you need to do
• See every deadline and amount at a glance
• Add deadlines to your calendar and get a reminder three days before
• Ask questions about the letter in your own language

FOR THE LETTERS THAT MATTER
Finanzamt (tax office), Jobcenter, Familienkasse, health insurers (Krankenkasse), pension insurance, the immigration office (Ausländerbehörde), landlords and more.

DATES YOU CAN TRUST
A wrong deadline can cost you money. LetterLens never shows a date or amount as a fact just because an AI said so: every value is checked against the line of the original letter it comes from. If a date cannot be confirmed, it is clearly marked "please check".

PRIVATE BY DESIGN
• Text recognition runs on your iPhone. The photo never leaves your phone.
• Only the text is sent, processed in the EU, and names, addresses and ID numbers are replaced before the AI sees it.
• Letters are deleted automatically after 30 days. Delete a letter or your whole account at any time.
• No ads, no tracking.

FREE AND PLUS
Explain 3 letters per month for free. LetterLens Plus removes the limit for €4.99 per month. Plus is an auto-renewable subscription: payment is charged to your Apple ID, and it renews automatically unless cancelled at least 24 hours before the end of the period. Manage it in your Apple ID settings.

IMPORTANT
LetterLens gives general information, not legal advice. For your individual case, it points you to free counselling services.

Privacy Policy: https://d29qneyrss9rci.cloudfront.net/privacy/
Terms of Use: https://d29qneyrss9rci.cloudfront.net/terms/
```

German:
```
Briefe von Behörden sind schwer zu verstehen – auch für Muttersprachler. LetterLens erklärt sie in einfachen Worten – auf Deutsch in einfacher Sprache, Englisch, Türkisch, Arabisch, Ukrainisch oder Russisch – und zeigt, was zu tun ist und bis wann.

SCANNEN, VERSTEHEN, HANDELN
• Brief mit der iPhone-Kamera scannen, Fotos wählen oder Text einfügen
• Kurze Zusammenfassung: Wer schreibt, was wird verlangt, was müssen Sie tun
• Alle Fristen und Beträge auf einen Blick
• Fristen in den Kalender übernehmen, Erinnerung drei Tage vorher
• Fragen zum Brief in Ihrer Sprache stellen

FÜR DIE WICHTIGEN BRIEFE
Finanzamt, Jobcenter, Familienkasse, Krankenkasse, Rentenversicherung, Ausländerbehörde, Vermieter und mehr.

FRISTEN, AUF DIE SIE SICH VERLASSEN KÖNNEN
Eine falsche Frist kann Geld kosten. LetterLens zeigt kein Datum und keinen Betrag als Tatsache, nur weil eine KI es sagt: Jeder Wert wird mit der Zeile im Originalbrief abgeglichen. Was sich nicht bestätigen lässt, ist deutlich mit „bitte prüfen“ markiert.

DATENSCHUTZ VON ANFANG AN
• Die Texterkennung läuft auf Ihrem iPhone. Das Foto verlässt Ihr Telefon nie.
• Nur der Text wird gesendet und in der EU verarbeitet. Namen, Adressen und Kennnummern werden ersetzt, bevor die KI den Text sieht.
• Briefe werden nach 30 Tagen automatisch gelöscht. Sie können jederzeit einen Brief oder Ihr ganzes Konto löschen.
• Keine Werbung, kein Tracking.

KOSTENLOS UND PLUS
3 Briefe pro Monat kostenlos. LetterLens Plus hebt die Grenze für 4,99 € pro Monat auf. Plus ist ein automatisch verlängerbares Abonnement: Die Zahlung erfolgt über Ihre Apple-ID, und es verlängert sich automatisch, wenn es nicht mindestens 24 Stunden vor Ende des Zeitraums gekündigt wird. Verwalten Sie es in Ihren Apple-ID-Einstellungen.

WICHTIG
LetterLens gibt allgemeine Informationen, keine Rechtsberatung. Für Ihren Einzelfall verweist die App auf kostenlose Beratungsstellen.

Datenschutzerklärung: https://d29qneyrss9rci.cloudfront.net/privacy/
Nutzungsbedingungen: https://d29qneyrss9rci.cloudfront.net/terms/
```

### Keywords (100, commas, no spaces)

English (U.K.) – 100 characters:
```
bureaucracy,expat,translator,jobcenter,finanzamt,tax,immigration,visa,deadline,scan,document,germany
```
German – 98 characters:
```
behördenbrief,übersetzer,jobcenter,finanzamt,steuerbescheid,bescheid,ausländerbehörde,krankenkasse
```

### URLs and other fields

| Field | Value |
|---|---|
| Support URL | `https://d29qneyrss9rci.cloudfront.net/support/` |
| Marketing URL | `https://d29qneyrss9rci.cloudfront.net/` |
| Version | `1.0.0` |
| Copyright | `2026 Kirill Streltsov` |
| Routing App Coverage File | leave empty |
| Build | **+** > select build 1 (1.0.0) |
| In-App Purchases and Subscriptions | **+** > tick **Plus monthly** (required for the first submission) |
| Game Center | off |

## K. App Review Information

| Field | Value |
|---|---|
| Sign-in required | **Yes** |
| User name | the demo account from A7 |
| Password | its password |
| Contact | First name `Kirill`, last name `Streltsov`, your phone with country code (+49 …), email `krlsrlsv@gmail.com` |
| Attachment | optional: a PDF/PNG of the sample letter below, so the reviewer can scan it from a screen |

**Notes** (copy, then fill in the brackets):

```
LetterLens explains official German letters (tax office, Jobcenter, health insurers) in plain language and lists their deadlines. It gives general information, not legal advice.

DEMO ACCOUNT
The account above already contains one explained sample letter. The free plan allows 3 letters per month.

HOW TO TEST WITHOUT A GERMAN LETTER
1. Letters tab > "+" (New letter).
2. Paste the sample text below into the text field (or scan the attached image).
3. Choose a language, e.g. English, and tap "Explain this letter".
4. The first time, the app asks for permission to send the letter text to our AI provider (Mistral AI, EU). Tap "Allow". The explanation appears after about 10–20 seconds.
5. In the result, tap a deadline to add it to the calendar or set a reminder.

AI AND PRIVACY
Text recognition runs on the device with Apple Vision. Only the recognized text is sent to our server (AWS Frankfurt) and to Mistral AI SAS (EU) to write the explanation, after names, addresses and ID numbers are replaced. Users see this when creating the account and give explicit permission before the first letter is sent. Photos never leave the device. Letters are deleted after 30 days. Account deletion: Settings > "Delete my account and all letters".

SUBSCRIPTION
LetterLens Plus (app.letterlens.plus.monthly, €4.99/month) removes the monthly limit. It is in the Settings tab, section "Plan", with "Restore purchases". Our server accepts both sandbox and production transactions.

SAMPLE LETTER (fictional)
Finanzamt Musterstadt
Musterstraße 1, 12345 Musterstadt
Datum: 01.12.2026
Steuernummer: 123/456/78901
Bescheid für 2025 über Einkommensteuer
Sehr geehrte Frau Beispiel,
die Einkommensteuer für 2025 wird auf 2.140,00 € festgesetzt. Bereits gezahlt: 1.828,00 €.
Bitte zahlen Sie den Restbetrag von 312,00 € bis zum 15.01.2027 auf das unten genannte Konto.
Rechtsbehelfsbelehrung: Gegen diesen Bescheid können Sie innerhalb eines Monats nach Bekanntgabe Einspruch einlegen.
Mit freundlichen Grüßen
Ihr Finanzamt Musterstadt
```

## L. Submit and release

1. Version Release: choose **Manually release this version**. Then you decide the day, and can
   check the live listing first.
2. Phased Release: not needed for 1.0 (there are no existing users to update).
3. Reset iPhone Summary Rating: not applicable.
4. **Add for Review** > **Submit to App Review**. Typical time: 24–48 hours.
5. If it is rejected: read the message in **App Review > Messages**, answer there (not by email),
   fix, raise the build number, upload, select the new build, submit again.
6. After "Pending Developer Release": check the listing preview in App Store Connect, then click
   **Release This Version**. It appears in search within a few hours to a day.

After release:

- **Apple Search Ads**: create an account (searchads.apple.com), a Search Results campaign for
  Germany with the keywords above as exact match, €5–10 per day for 2 weeks. It is the fastest way
  to get first downloads and it tells you each keyword's real popularity (1–100), so you can adjust
  the keyword field in version 1.0.1.
- Ask happy users for a rating: the first 20–50 ratings move the ranking more than any keyword.
  (An in-app rating prompt is a code change; not part of 1.0.)
- Post in expat and refugee communities (Facebook groups "Expats in Berlin", Telegram groups of
  Ukrainians in Germany, r/germany, r/berlin, r/AskAGerman), and offer the app to counselling
  centres (Migrationsberatung, Jugendmigrationsdienste).

## M. Keywords: why these

App Store search ranks by: **name** (strongest) > **subtitle** > **keyword field**. Words from all
three fields of one localization combine ("german" + "letters" + "translator"), so a word is never
repeated across them. Ranking also depends on downloads and ratings, which you cannot set.

The German App Store is commonly reported (ASO tool tests) to index the **German and the English
(U.K.)** localizations. Filling both gives you about twice the keyword room. Arabic, Turkish,
Ukrainian and Russian listings are *shown* to people whose iPhone uses that language, but in
Germany they are probably not searched – so search keywords are in German and English.

Who searches, and for what:

| Searcher | Typical searches | Covered by |
|---|---|---|
| Expats and refugees, phone in English | "german letter", "translate german letter", "bureaucracy germany", "expat germany", "jobcenter", "finanzamt" | EN name `German Letters`, subtitle `translate`, `Amt`, keywords `bureaucracy, expat, translator, jobcenter, finanzamt, germany` |
| People who search in German, also many non-native speakers | "brief übersetzen", "behördenbrief", "amtsdeutsch", "brief verstehen", "steuerbescheid", "jobcenter" | DE name `Briefe verstehen`, subtitle `Amtsdeutsch`, `Fristen`, keywords |
| A specific authority | "jobcenter", "finanzamt", "ausländerbehörde", "krankenkasse", "steuerbescheid" | DE and EN keywords |
| Visa and residence questions | "visa", "immigration", "aufenthaltstitel" | EN keywords `immigration, visa` |

Choices:

- **"German Letters" in the English name**: the shortest exact phrase of what people type, and
  less contested than "translator", where DeepL and Google Translate win.
- **"translator" / "übersetzer" in keywords only**: huge volume, but you cannot rank for the single
  word against DeepL. It still helps in combinations ("german letter translator").
- **Authorities by name** (`jobcenter`, `finanzamt`, `ausländerbehörde`): searches with clear intent
  and few competing apps (KlarBlick, BriefEasy, Ostrando, TiG Desk and Admina are the direct
  competitors, mostly on Android or the web).
- **No competitor names** in keywords: App Review rejects that (guideline 2.3.7).
- Neither field contains "app", "free" or "LetterLens" twice: those are ignored or wasted.

These choices are reasoned from search behaviour, not measured: no free tool gives App Store search
volume. After launch, check Apple Search Ads popularity and App Store Connect > Analytics >
Sources > App Store Search, and replace the weakest 2–3 keywords in each update.

## N. Turkish, Arabic, Ukrainian, Russian listings

Optional, but they raise conversion: a Ukrainian-speaking user in Germany sees the Ukrainian page.
For each: App Information > Add language, and on the version page fill in name, subtitle,
description, keywords and the same screenshots (ideally with captions in that language).

| Language | Name (30) | Subtitle (30) |
|---|---|---|
| Turkish | `LetterLens: Almanca Mektuplar` | `Resmi yazıları Türkçe anla` |
| Arabic | `LetterLens: رسائل ألمانية` | `افهم الرسائل الرسمية بلغتك` |
| Ukrainian | `LetterLens: німецькі листи` | `Офіційні листи українською` |
| Russian | `LetterLens: немецкие письма` | `Официальные письма по-русски` |

Keywords:

- Turkish: `almanya,mektup,çeviri,jobcenter,finanzamt,vergi,ausländerbehörde,belge,tarama,süre,resmi`
- Arabic: `ألمانيا,ترجمة,رسالة,جوب سنتر,ضرائب,اقامة,مستندات,موعد,بيروقراطية,لاجئ`
- Ukrainian: `німеччина,переклад,лист,джобцентр,податки,біженці,документи,термін,бюрократія`
- Russian: `германия,перевод,письмо,джобцентр,налоги,документы,срок,бюрократия,эмигрант`

For the descriptions, translate the English description (keep the subscription paragraph and the
"not legal advice" paragraph exactly in meaning). Have a native speaker read them before release.
