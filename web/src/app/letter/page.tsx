"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";

import { LetterWorkspace } from "@/components/LetterWorkspace";
import { AppPage } from "@/components/Shell";
import {
  api,
  ApiError,
  type Language,
  type LetterView,
  type Me,
  type QuestionResponse,
} from "@/lib/api";

function QuestionBox({ letterId, language }: { letterId: string; language: string }) {
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<QuestionResponse | null>(null);
  const [busy, setBusy] = useState(false);
  return (
    <section className="card stack">
      <h2>Ask about this letter</h2>
      <form
        className="row"
        onSubmit={(e) => {
          e.preventDefault();
          if (question.trim().length < 3) return;
          setBusy(true);
          api
            .ask(letterId, question, language)
            .then(setAnswer)
            .catch((err: Error) =>
              setAnswer({ answer: err.message, refused: true, reason: null, line_ids: [], citations: [] }),
            )
            .finally(() => setBusy(false));
        }}
      >
        <input
          aria-label="Your question"
          placeholder="For example: What does “Bekanntgabe” mean?"
          value={question}
          maxLength={600}
          onChange={(e) => setQuestion(e.target.value)}
          style={{ flex: 1, width: "auto" }}
        />
        <button className="btn" disabled={busy}>
          {busy ? "…" : "Ask"}
        </button>
      </form>
      {answer && (
        <div className={answer.refused ? "notice" : "notice info"} aria-live="polite">
          {answer.answer ?? "I could not check this answer against the letter. Please ask a counselling service."}
          {answer.citations.length > 0 && (
            <div className="faint" style={{ marginTop: 6 }}>
              Sources: {answer.citations.map((c) => c.title).join("; ")}
            </div>
          )}
        </div>
      )}
      <p className="faint">LetterLens gives general information. It does not tell you what to decide in your case.</p>
    </section>
  );
}

function Letter({ me }: { me: Me }) {
  const id = useSearchParams().get("id") ?? "";
  const router = useRouter();
  const [language, setLanguage] = useState(me.preferred_language);
  // Until the reader picks a language, show the language of the explanation that exists.
  const userPicked = useRef(false);
  // The language asked for last. A reply for an older pick can arrive after a newer one and is dropped.
  const wanted = useRef(language);
  const [letter, setLetter] = useState<LetterView | null>(null);
  const [languages, setLanguages] = useState<Language[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  const load = useCallback(() => {
    const asked = language;
    api
      .letter(id, asked)
      .then((loaded) => {
        if (wanted.current !== asked) return;
        setLetter(loaded);
        const shown = loaded.explanation?.language;
        if (!userPicked.current && shown && shown !== asked) {
          wanted.current = shown;
          setLanguage(shown);
        }
      })
      .catch((e: Error) => setError(e.message));
  }, [id, language]);

  useEffect(() => {
    load();
    api.languages().then(setLanguages).catch(() => undefined);
  }, [load]);

  useEffect(() => {
    if (!letter || letter.status === "ready" || letter.status === "failed") return;
    const timer = setTimeout(load, 1500);
    return () => clearTimeout(timer);
  }, [letter, load]);

  if (error) return <p className="notice" style={{ marginTop: 32 }}>{error}</p>;
  if (!letter) return <div className="skeleton" style={{ height: 240, marginTop: 32 }} />;

  const switchLanguage = (code: string) => {
    userPicked.current = true;
    wanted.current = code;
    setLanguage(code);
    setProblem(null);
    if (!letter.explanation_languages.includes(code)) {
      api
        .explain(letter.id, code)
        .then(() => setLetter({ ...letter, status: "processing" }))
        .catch((e: Error) => {
          // 409: another language is being written. Wait for it; then "Explain in …" asks again.
          if (e instanceof ApiError && e.code === "not_ready") setLetter({ ...letter, status: "processing" });
          else setProblem(e.message);
        });
    }
  };

  const explanation = letter.explanation;
  const processing = letter.status === "received" || letter.status === "processing";
  const missing = letter.status === "ready" && !letter.explanation_languages.includes(language);
  const languageName = languages.find((l) => l.code === language)?.native_name ?? language;

  return (
    <>
      <div className="row" style={{ paddingTop: 24 }}>
        <label htmlFor="lang" className="sr-only">
          Language
        </label>
        <select id="lang" value={language} onChange={(e) => switchLanguage(e.target.value)} style={{ width: "auto" }}>
          {languages.map((l) => (
            <option key={l.code} value={l.code}>
              {l.native_name}
              {l.status === "experimental" ? " · beta" : ""}
            </option>
          ))}
        </select>
        {processing && <span className="pill check" aria-live="polite">Reading the letter…</span>}
        {letter.status === "failed" && <span className="pill urgent">Processing failed</span>}
        {problem && (
          <span className="pill urgent" role="alert">
            {problem}
          </span>
        )}
        {missing && (
          <button className="btn small" onClick={() => switchLanguage(language)}>
            Explain in {languageName}
          </button>
        )}
        <span className="spacer" />
        <button
          className="btn danger small"
          onClick={() => {
            if (confirm("Delete this letter and its results? This cannot be undone.")) {
              api.deleteLetter(letter.id).then(() => router.push("/letters/"));
            }
          }}
        >
          Delete letter
        </button>
      </div>
      <LetterWorkspace
        letter={letter}
        explanation={explanation ?? null}
        side={
          letter.status === "ready" ? (
            <QuestionBox letterId={letter.id} language={language} />
          ) : null
        }
      />
    </>
  );
}

export default function LetterPage() {
  return (
    <AppPage>
      {(me) => (
        <Suspense>
          <Letter me={me} />
        </Suspense>
      )}
    </AppPage>
  );
}
