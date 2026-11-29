import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { vi } from "vitest";

const push = vi.fn();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
  usePathname: () => "/",
}));

const fake = {
  me: vi.fn(),
  languages: vi.fn(),
  createLetter: vi.fn(),
};
vi.mock("@/lib/api", async (original) => ({ ...(await original<typeof import("@/lib/api")>()), api: fake }));

const { ApiError } = await import("@/lib/api");
const { default: NewLetterPage } = await import("@/app/letters/new/page");

beforeEach(() => {
  sessionStorage.setItem("letterlens.devUser", "anna");
  push.mockReset();
  for (const fn of Object.values(fake)) fn.mockReset();
  fake.me.mockResolvedValue({ id: "u1", preferred_language: "uk", memberships: [] });
  fake.languages.mockResolvedValue([
    { code: "en", name: "English", native_name: "English", rtl: false, status: "enabled" },
    { code: "uk", name: "Ukrainian", native_name: "Українська", rtl: false, status: "enabled" },
  ]);
});

describe("new letter", () => {
  it("sends pasted text as numbered lines in the reader's language and opens the letter", async () => {
    fake.createLetter.mockResolvedValue({ id: "new-1", status: "received", expires_at: "x" });
    render(<NewLetterPage />);
    const paste = await screen.findByLabelText("Or paste the text of the letter");
    fireEvent.change(paste, { target: { value: "Finanzamt Bochum\n\nBitte zahlen Sie bis zum 12.02.2027." } });
    fireEvent.click(screen.getByRole("button", { name: "Explain this letter" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/letter/?id=new-1"));
    const [document, language, key] = fake.createLetter.mock.calls[0]!;
    expect(document.lines.map((l: { index: number; text: string }) => [l.index, l.text])).toEqual([
      [1, "Finanzamt Bochum"],
      [2, "Bitte zahlen Sie bis zum 12.02.2027."],
    ]);
    expect(language).toBe("uk");
    expect(key).toMatch(/^[0-9a-f-]{36}$/);
  });

  it("keeps the idempotency key on retry and explains the free-plan limit", async () => {
    fake.createLetter
      .mockRejectedValueOnce(new ApiError(402, "quota_exceeded", "the free plan includes 3 letters per month"))
      .mockRejectedValueOnce(new TypeError("Failed to fetch"));
    render(<NewLetterPage />);
    fireEvent.change(await screen.findByLabelText("Or paste the text of the letter"), { target: { value: "Text" } });
    const button = screen.getByRole("button", { name: "Explain this letter" });
    fireEvent.click(button);
    expect(await screen.findByRole("alert")).toHaveTextContent("the free plan includes 3 letters per month. Upgrade in Settings.");
    fireEvent.click(screen.getByRole("button", { name: "Explain this letter" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Failed to fetch");
    const keys = fake.createLetter.mock.calls.map((call) => call[2]);
    expect(keys[0]).toBe(keys[1]);
    expect(push).not.toHaveBeenCalled();
  });

  it("cannot be sent empty", async () => {
    render(<NewLetterPage />);
    fireEvent.change(await screen.findByLabelText("Or paste the text of the letter"), { target: { value: "   " } });
    expect(screen.getByRole("button", { name: "Explain this letter" })).toBeDisabled();
  });
});
