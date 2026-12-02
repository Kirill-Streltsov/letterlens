import type { Metadata } from "next";
import Link from "next/link";

import { Header } from "@/components/Shell";
import { LEGAL_UPDATED, OPERATOR } from "@/lib/legal";

export const metadata: Metadata = { title: "Privacy Policy – LetterLens" };

export default function PrivacyPage() {
  return (
    <>
      <Header />
      <main className="container legal" style={{ maxWidth: 760, paddingTop: 32, paddingBottom: 64 }}>
        <h1>Privacy Policy</h1>
        <p className="faint">Last updated: {LEGAL_UPDATED}</p>

        <h2>1. Who is responsible</h2>
        <p>
          The controller under the GDPR for the LetterLens app and website is {OPERATOR.name}, {OPERATOR.address}.
          Email: <a href={`mailto:${OPERATOR.email}`}>{OPERATOR.email}</a>.
        </p>

        <h2>2. What LetterLens does with your data</h2>
        <p>
          LetterLens explains official German letters. The text of a letter is read on your device (on iPhone with
          Apple&apos;s on-device text recognition, on the web in your browser). Only the recognized text is sent to
          our servers. Photos of letters taken in the iPhone app stay on your iPhone and are not uploaded.
        </p>

        <h2>3. Data we process</h2>
        <ul>
          <li>
            <strong>Account:</strong> your email address and a hash of your password (stored by Amazon Cognito), a
            user id, your plan, and optionally a display name and your preferred language.
          </li>
          <li>
            <strong>Letters:</strong> the recognized text of the letters you send, and the results (summary,
            deadlines, amounts, answers to your questions). Letters can contain sensitive data, for example about
            health or residence status. We process it only to give you the explanation you ask for (Art. 6(1)(b)
            and Art. 9(2)(a) GDPR: you send the letter yourself and can delete it at any time).
          </li>
          <li>
            <strong>Purchases:</strong> if you buy LetterLens Plus in the app, Apple processes the payment. We
            receive a signed transaction (product, period, expiry) to unlock Plus. We do not receive card details.
          </li>
          <li>
            <strong>Technical data:</strong> server logs without letter content, a cost record per request without
            content, and an audit log of account actions, for security and abuse prevention (Art. 6(1)(f) GDPR).
          </li>
        </ul>
        <p>We do not use advertising, tracking or analytics SDKs, and we do not sell your data.</p>

        <h2>4. Artificial intelligence</h2>
        <p>
          To write the explanation, the letter text is sent to our AI provider <strong>Mistral AI SAS</strong>{" "}
          (Paris, France), which processes it in the EU on our behalf. Before the text is sent, names, street
          addresses and identifiers such as tax or customer numbers are replaced by placeholders. Mistral AI does
          not use this data to train models. LetterLens itself does not train models on your letters.
        </p>

        <h2>5. Processors</h2>
        <ul>
          <li>Amazon Web Services EMEA SARL (hosting, sign-in, storage) – Frankfurt, Germany.</li>
          <li>
            Neon Inc. (database) – servers in Frankfurt, Germany. Letter content is encrypted with a key per user
            before it is stored. Transfers to the US company are covered by the EU-US Data Privacy Framework or
            standard contractual clauses.
          </li>
          <li>Mistral AI SAS (AI model) – EU.</li>
          <li>Apple (in-app purchases) – only payment data, never letter content.</li>
        </ul>

        <h2>6. How long we keep data</h2>
        <ul>
          <li>Letters and their results are deleted automatically after 30 days, or earlier when you delete them.</li>
          <li>Your account stays until you delete it in the app (Settings &gt; Delete my account and all letters).</li>
          <li>Cost records are kept for 13 months, audit records for 3 years; neither contains letter content.</li>
        </ul>

        <h2>7. Permissions on your iPhone</h2>
        <p>
          Camera: to scan a letter. Photos: only the pictures you pick. Calendar: write-only, to add a deadline when
          you tap &quot;Add to calendar&quot;. Notifications: only for deadline reminders you turn on. You can change
          these at any time in the iPhone settings.
        </p>

        <h2>8. Your rights</h2>
        <p>
          You have the right to access, rectification, erasure, restriction of processing, data portability and
          objection, and to withdraw consent at any time with effect for the future. You can delete letters and your
          whole account directly in the app. For anything else, write to{" "}
          <a href={`mailto:${OPERATOR.email}`}>{OPERATOR.email}</a>. You can also complain to a data protection
          supervisory authority, for example the one in your federal state.
        </p>

        <h2>9. Security</h2>
        <p>
          All connections use TLS. Letter content is encrypted at rest with a key per user; when you delete your
          account, this key is destroyed, so remaining backup copies can no longer be read.
        </p>

        <p className="faint" style={{ marginTop: 40 }}>
          <Link href="/terms/">Terms of Use</Link> · <Link href="/support/">Support</Link>
        </p>
      </main>
    </>
  );
}
