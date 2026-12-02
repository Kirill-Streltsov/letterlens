import type { Metadata } from "next";
import Link from "next/link";

import { Header } from "@/components/Shell";
import { LEGAL_UPDATED, OPERATOR } from "@/lib/legal";

export const metadata: Metadata = { title: "Terms of Use – LetterLens" };

export default function TermsPage() {
  return (
    <>
      <Header />
      <main className="container legal" style={{ maxWidth: 760, paddingTop: 32, paddingBottom: 64 }}>
        <h1>Terms of Use</h1>
        <p className="faint">Last updated: {LEGAL_UPDATED}</p>

        <h2>1. Provider</h2>
        <p>
          LetterLens is provided by {OPERATOR.name}, {OPERATOR.address} (
          <a href={`mailto:${OPERATOR.email}`}>{OPERATOR.email}</a>).
        </p>

        <h2>2. What LetterLens is – and is not</h2>
        <p>
          LetterLens explains official letters in plain language, finds deadlines and amounts, and answers general
          questions about a letter. <strong>LetterLens gives general information, not legal advice.</strong> It does
          not assess your individual case and does not replace a lawyer or a counselling service. Explanations are
          written with the help of artificial intelligence and can contain mistakes. Always check deadlines and amounts
          against the original letter; values that LetterLens could not confirm in the letter are marked
          &quot;please check&quot;.
        </p>

        <h2>3. Account</h2>
        <p>
          You need an account with an email address. Keep your password secret. You can delete your account at any
          time in the app (Settings &gt; Delete my account and all letters).
        </p>

        <h2>4. Free plan and LetterLens Plus</h2>
        <p>
          The free plan includes a limited number of letters per month, as shown in the app. LetterLens Plus is an
          auto-renewable monthly subscription that removes this limit. In the iPhone app, Plus is bought through
          Apple. Payment is charged to your Apple ID at confirmation of purchase. The subscription renews
          automatically at the same price unless it is cancelled at least 24 hours before the end of the current
          period. You can manage and cancel it in your Apple ID settings under Subscriptions. Refunds are handled by
          Apple. For purchases in the iPhone app, Apple&apos;s{" "}
          <a href="https://www.apple.com/legal/internet-services/itunes/dev/stdeula/">
            Licensed Application End User License Agreement
          </a>{" "}
          also applies.
        </p>

        <h2>5. Acceptable use</h2>
        <p>
          Only upload letters that you are allowed to share, such as letters addressed to you or to people who asked
          you for help. Do not misuse the service, attack it or try to get around its limits.
        </p>

        <h2>6. Liability</h2>
        <p>
          We are liable without limitation for intent and gross negligence and for injury to life, body or health.
          For slight negligence, we are liable only for the breach of essential contractual obligations and limited
          to the typical, foreseeable damage. We are not liable for decisions you make based on an explanation
          without checking the original letter.
        </p>

        <h2>7. Changes and law</h2>
        <p>
          We may update these terms; we will tell you about important changes in the app. German law applies;
          mandatory consumer protection rules of your country of residence remain unaffected.
        </p>

        <p className="faint" style={{ marginTop: 40 }}>
          <Link href="/privacy/">Privacy Policy</Link> · <Link href="/support/">Support</Link>
        </p>
      </main>
    </>
  );
}
