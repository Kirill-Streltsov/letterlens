import type { Metadata } from "next";
import Link from "next/link";

import { Header } from "@/components/Shell";
import { OPERATOR } from "@/lib/legal";

export const metadata: Metadata = { title: "Support – LetterLens" };

const FAQ = [
  {
    q: "Is this legal advice?",
    a: "No. LetterLens gives general information about a letter. For your individual case, contact a counselling service or a lawyer. The app shows free counselling services where it can.",
  },
  {
    q: "Which letters work?",
    a: "Official German letters: tax office, Jobcenter, health insurers, pension insurance, immigration office, landlords and similar. Explanations are available in English, Turkish, Arabic, Ukrainian, Russian and plain German.",
  },
  {
    q: "What happens to my letters?",
    a: "The text is read on your iPhone and only the text is sent. Letters are deleted automatically after 30 days. You can delete a letter or your whole account at any time in the app.",
  },
  {
    q: "How do I cancel LetterLens Plus?",
    a: "Open the Settings app on your iPhone, tap your name, then Subscriptions, then LetterLens Plus, and tap Cancel Subscription. Cancel at least 24 hours before the end of the period.",
  },
  {
    q: "I bought Plus but still see the free plan.",
    a: "Open LetterLens > Settings and tap Restore purchases. If that does not help, write to us.",
  },
  {
    q: "How do I delete my account?",
    a: "In the app: Settings > Delete my account and all letters. This deletes your account and all letters and cannot be undone.",
  },
];

export default function SupportPage() {
  return (
    <>
      <Header />
      <main className="container legal" style={{ maxWidth: 760, paddingTop: 32, paddingBottom: 64 }}>
        <h1>LetterLens Support</h1>
        <p className="lead">
          Questions, problems or feedback? Write to <a href={`mailto:${OPERATOR.email}`}>{OPERATOR.email}</a>. We
          usually answer within two working days.
        </p>
        {FAQ.map((item) => (
          <section key={item.q} style={{ marginTop: 24 }}>
            <h2>{item.q}</h2>
            <p className="muted">{item.a}</p>
          </section>
        ))}
        <p className="faint" style={{ marginTop: 40 }}>
          <Link href="/privacy/">Privacy Policy</Link> · <Link href="/terms/">Terms of Use</Link>
        </p>
      </main>
    </>
  );
}
