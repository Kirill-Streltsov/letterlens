import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { vi } from "vitest";

import type { LetterView } from "@/lib/api";

const push = vi.fn();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams("id=l1"),
  usePathname: () => "/letter/",
}));

const fake = {
  me: vi.fn(),
  languages: vi.fn(),
  letter: vi.fn(),
  explain: vi.fn(),
  messages: vi.fn(),
};
vi.mock("@/lib/api", async (original) => ({ ...(await original<typeof import("@/lib/api")>()), api: fake }));

const { ApiError } = await import("@/lib/api");
const { default: LetterPage } = await import("@/app/letter/page");

const LANGUAGES = [
  { code: "en", name: "English", native_name: "English", rtl: false, status: "enabled" },
  { code: "de", name: "Plain German", native_name: "Einfaches Deutsch", rtl: false, status: "enabled" },
  { code: "tr", name: "Turkish", native_name: "Türkçe", rtl: false, status: "enabled" },
];

function explanation(language: string) {
  return {
    language,
    headline: `Headline in ${language}`,
    letter_kind: "tax",
    summary: [{ text: `Summary in ${language}`, line_ids: ["p1-l1"] }],
    next_steps: [],
    deadline_labels: {},
    amount_labels: {},
    citations: [],
    counselling_hint: "hint",
    disclaimer: "General information.",
    faithfulness: null,
    model: "m",
  };
}

function letter(shown: string, languages: string[], status = "ready"): LetterView {
  return {
    id: "l1",
    status,
    error: null,
    language: "en",
    created_at: "2026-11-01T10:00:00Z",
    expires_at: "2026-12-01T10:00:00Z",
    lines: [{ page: 1, index: 1, text: "Finanzamt Bochum", bbox: null, confidence: null }],
    classification: null,
    facts: null,
    explanation: explanation(shown),
    explanation_languages: languages,
    degraded: false,
    degraded_reasons: [],
    image_urls: [],
  } as unknown as LetterView;
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((r) => (resolve = r));
  return { promise, resolve };
}

const pick = (code: string) => fireEvent.change(screen.getByLabelText("Language"), { target: { value: code } });

beforeEach(() => {
  sessionStorage.setItem("letterlens.devUser", "anna");
  for (const fn of Object.values(fake)) fn.mockReset();
  fake.me.mockResolvedValue({ id: "u1", preferred_language: "en", memberships: [] });
  fake.languages.mockResolvedValue(LANGUAGES);
  fake.messages.mockResolvedValue([]);
});

describe("letter page languages", () => {
  it("asks for a missing language and keeps checking until it is written", async () => {
    let written = false;
    let polls = 0;
    fake.letter.mockImplementation(async (_id: string, lang: string) => {
      if (lang !== "tr") return letter("en", written ? ["en", "tr"] : ["en"]);
      polls += 1;
      if (polls >= 3) written = true; // the run takes longer than one check
      return written ? letter("tr", ["en", "tr"]) : letter("en", ["en"], "processing");
    });
    fake.explain.mockResolvedValue({ started: true });
    render(<LetterPage />);
    expect(await screen.findByText("Headline in en")).toBeInTheDocument();
    pick("tr");
    await waitFor(() => expect(fake.explain).toHaveBeenCalledWith("l1", "tr"));
    expect(await screen.findByText("Headline in tr", {}, { timeout: 6000 })).toBeInTheDocument();
    expect(polls).toBeGreaterThanOrEqual(3);
  }, 10000);

  it("shows the language picked last even when an older answer arrives later", async () => {
    const slowDe = deferred<LetterView>();
    const fastTr = deferred<LetterView>();
    fake.letter.mockImplementation((_id: string, lang: string) => {
      if (lang === "de") return slowDe.promise;
      if (lang === "tr") return fastTr.promise;
      return Promise.resolve(letter("en", ["en", "de", "tr"]));
    });
    render(<LetterPage />);
    expect(await screen.findByText("Headline in en")).toBeInTheDocument();
    pick("de");
    pick("tr");
    await act(async () => fastTr.resolve(letter("tr", ["en", "de", "tr"])));
    await act(async () => slowDe.resolve(letter("de", ["en", "de", "tr"])));
    expect(screen.getByText("Headline in tr")).toBeInTheDocument();
    expect(screen.queryByText("Headline in de")).not.toBeInTheDocument();
    expect(fake.explain).not.toHaveBeenCalled();
  });

  it("waits when another language is being written, then offers to ask again", async () => {
    let busy = true;
    fake.letter.mockImplementation(async () => letter("en", ["en"], busy ? "processing" : "ready"));
    fake.explain.mockRejectedValue(new ApiError(409, "not_ready", "the letter is still being processed"));
    render(<LetterPage />);
    await screen.findByText("Headline in en");
    busy = false; // the first answer said processing; from now on the other run is done
    fake.letter.mockImplementation(async () => letter("en", ["en"], "ready"));
    pick("de");
    expect(await screen.findByRole("button", { name: "Explain in Einfaches Deutsch" }, { timeout: 4000 })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("says so when the language cannot be requested", async () => {
    fake.letter.mockResolvedValue(letter("en", ["en"]));
    fake.explain.mockRejectedValue(new ApiError(503, "llm_unavailable", "the assistant is not available right now"));
    render(<LetterPage />);
    await screen.findByText("Headline in en");
    pick("tr");
    expect(await screen.findByRole("alert")).toHaveTextContent("the assistant is not available right now");
  });

  it("follows the letter's own language until the reader picks one", async () => {
    fake.letter.mockImplementation(async (_id: string, lang: string) =>
      lang === "de" ? letter("de", ["en", "de"]) : letter("de", ["en", "de"]),
    );
    fake.me.mockResolvedValue({ id: "u1", preferred_language: "tr", memberships: [] });
    render(<LetterPage />);
    expect(await screen.findByText("Headline in de")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByLabelText("Language")).toHaveValue("de"));
    expect(fake.explain).not.toHaveBeenCalled();
  });
});
