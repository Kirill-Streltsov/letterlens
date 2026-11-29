import { vi } from "vitest";

import { api, ApiError } from "@/lib/api";
import { authHeaders, signInAsDevUser, signOut, storeSession } from "@/lib/auth";
import { resetConfigForTests } from "@/lib/config";

type Seen = { url: string; method: string; headers: Record<string, string>; body: unknown };

const LOCAL = { apiBase: "http://api", stage: "local", region: "eu-central-1", userPoolId: "p", clientId: "c", authDomain: "" };
const PROD = { ...LOCAL, stage: "prod" };

/** Serves /config.json, answers Cognito with `cognito` and the API with `answer`; records the API calls. */
function network(config: object, answer: (seen: Seen) => Response, cognito: unknown[] = []) {
  const seen: Seen[] = [];
  const targets: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      if (url === "/config.json") return new Response(JSON.stringify(config));
      const headers = (init?.headers ?? {}) as Record<string, string>;
      if (url.startsWith("https://cognito-idp.")) {
        targets.push(headers["X-Amz-Target"]!.split(".")[1]!);
        const next = cognito.shift();
        if (next instanceof Error) throw next;
        return new Response(JSON.stringify(next ?? {}));
      }
      const call = { url, method: init?.method ?? "GET", headers, body: init?.body ? JSON.parse(String(init.body)) : undefined };
      seen.push(call);
      return answer(call);
    }),
  );
  return { seen, targets };
}

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

beforeEach(() => {
  sessionStorage.clear();
  resetConfigForTests();
});
afterEach(() => vi.unstubAllGlobals());

describe("API client", () => {
  it("sends the dev user locally, JSON bodies and the idempotency key", async () => {
    signInAsDevUser("anna", "platform_admin");
    const { seen } = network(LOCAL, () => json({ id: "l1", status: "received", expires_at: "x" }, 202));
    const doc = { lines: [{ page: 1, index: 1, text: "Hallo", bbox: null, confidence: null }], ocr_engine: "paste" };
    await api.createLetter(doc, "tr", "key-1");
    expect(seen[0]).toMatchObject({
      url: "http://api/v1/letters",
      method: "POST",
      headers: { "X-Dev-User": "anna", "X-Dev-Groups": "platform_admin", "Content-Type": "application/json", "Idempotency-Key": "key-1" },
      body: { document: doc, language: "tr" },
    });
  });

  it("encodes the language in the letter URL", async () => {
    const { seen } = network(LOCAL, () => json({}));
    await api.letter("l1", "de&x=1");
    expect(seen[0]!.url).toBe("http://api/v1/letters/l1?lang=de%26x%3D1");
  });

  it("turns error answers into ApiError with the server's code", async () => {
    network(LOCAL, () => json({ code: "quota_exceeded", message: "the free plan includes 3 letters per month" }, 402));
    const error = await api.letters().catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 402, code: "quota_exceeded", message: "the free plan includes 3 letters per month" });
  });

  it("copes with an error page that is not JSON", async () => {
    network(LOCAL, () => new Response("<html>Bad gateway</html>", { status: 502, statusText: "Bad Gateway" }));
    await expect(api.me()).rejects.toMatchObject({ status: 502, code: "error", message: "Bad Gateway" });
  });

  it("returns nothing for 204", async () => {
    network(LOCAL, () => new Response(null, { status: 204 }));
    await expect(api.deleteLetter("l1")).resolves.toBeUndefined();
  });
});

describe("session", () => {
  it("sends the access token and refreshes it a minute before it expires", async () => {
    storeSession({ accessToken: "old", refreshToken: "r1", expiresIn: 30 });
    const { seen, targets } = network(PROD, () => json({}), [
      { AuthenticationResult: { AccessToken: "new", ExpiresIn: 3600 } },
    ]);
    await api.me();
    expect(targets).toEqual(["InitiateAuth"]);
    expect(seen[0]!.headers.Authorization).toBe("Bearer new");
    // The refresh token is kept when Cognito does not send a new one, and the new token is stored.
    expect(JSON.parse(sessionStorage.getItem("letterlens.auth")!)).toMatchObject({ accessToken: "new", refreshToken: "r1" });
    await api.me();
    expect(targets).toEqual(["InitiateAuth"]);
  });

  it("does not refresh a fresh token, and sends nothing when signed out", async () => {
    const { targets } = network(PROD, () => json({}));
    expect(await authHeaders()).toEqual({});
    storeSession({ accessToken: "a", refreshToken: "r", expiresIn: 3600 });
    expect(await authHeaders()).toEqual({ Authorization: "Bearer a" });
    expect(targets).toEqual([]);
  });

  it("signs out on this device even when revoking the token fails", async () => {
    const assign = vi.fn();
    vi.stubGlobal("location", { ...window.location, assign });
    storeSession({ accessToken: "a", refreshToken: "r", expiresIn: 3600 });
    const { targets } = network(PROD, () => json({}), [new TypeError("offline")]);
    await signOut();
    expect(targets).toEqual(["RevokeToken"]);
    expect(sessionStorage.length).toBe(0);
    expect(assign).toHaveBeenCalledWith("/");
  });
});
