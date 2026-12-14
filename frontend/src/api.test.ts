import { afterEach, describe, expect, it, vi } from "vitest";
import { errorDetail, getBootstrap } from "./api";

describe("API error details", () => {
  it("reads validation and scientific diagnostic messages", () => {
    expect(errorDetail([{ msg: "Invalid value." }], "Fallback")).toBe(
      "Invalid value.",
    );
    expect(
      errorDetail(
        [{ message: "Coulomb cutoff exceeds half the box length." }],
        "Fallback",
      ),
    ).toBe("Coulomb cutoff exceeds half the box length.");
    expect(
      errorDetail(
        [
          {
            message: "nstep must be at least 1",
            file: "run-01.in",
            line: 17,
          },
        ],
        "Fallback",
      ),
    ).toBe("nstep must be at least 1 · run-01.in:17");
  });
});

describe("plan rendering", () => {
  it("uploads a structure once and then sends only its key", async () => {
    const { renderPlan } = await import("./api");
    const bodies: Record<string, unknown>[] = [];
    let known = false;
    vi.stubGlobal("fetch", vi.fn((_input: string, init: RequestInit) => {
      const body = JSON.parse(String(init.body)) as Record<string, unknown>;
      bodies.push(body);
      if ("structure_key" in body && !known) {
        return Promise.resolve(new Response("{}", { status: 409 }));
      }
      known = true;
      return Promise.resolve(new Response(JSON.stringify({
        files: [], diagnostics: [], valid: true, structure_key: "abc",
      })));
    }));
    const structure = { atoms: [] } as unknown as Parameters<typeof renderPlan>[4];
    const setup = {} as Parameters<typeof renderPlan>[0];

    await renderPlan(setup, null, 1, [], structure);
    await renderPlan(setup, null, 1, [], structure);
    known = false;
    await renderPlan(setup, null, 1, [], structure);

    expect(bodies.map((body) => ("structure" in body ? "full" : body.structure_key)))
      .toEqual(["full", "abc", "abc", "full"]);
    vi.unstubAllGlobals();
  });
});

describe("bootstrap startup data", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("consumes the early bootstrap promise once and then fetches normally", async () => {
    const fetchMock = vi.fn((_input: string | URL | Request) =>
      Promise.resolve(new Response(JSON.stringify({ version: "2" }))),
    );
    vi.stubGlobal("fetch", fetchMock);
    vi.stubGlobal("window", {
      __pqsetupStartup: {
        bootstrap: Promise.resolve(
          new Response(JSON.stringify({ version: "1" })),
        ),
      },
    });

    const first = await getBootstrap();
    expect(first.version).toBe("1");
    expect(fetchMock).not.toHaveBeenCalled();

    const second = await getBootstrap();
    expect(second.version).toBe("2");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledWith("/api/bootstrap");
  });

  it("falls back to a normal fetch when the early bootstrap rejects", async () => {
    const fetchMock = vi.fn((_input: string | URL | Request) =>
      Promise.resolve(new Response(JSON.stringify({ version: "fallback" }))),
    );
    vi.stubGlobal("fetch", fetchMock);
    vi.stubGlobal("window", {
      __pqsetupStartup: {
        bootstrap: Promise.reject(new Error("offline")),
      },
    });

    const result = await getBootstrap();
    expect(result.version).toBe("fallback");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledWith("/api/bootstrap");
  });

  it("falls back to a normal fetch when the early bootstrap returns an error status", async () => {
    const fetchMock = vi.fn((_input: string | URL | Request) =>
      Promise.resolve(new Response(JSON.stringify({ version: "recovered" }))),
    );
    vi.stubGlobal("fetch", fetchMock);
    vi.stubGlobal("window", {
      __pqsetupStartup: {
        bootstrap: Promise.resolve(new Response("{}", { status: 503 })),
      },
    });

    const result = await getBootstrap();
    expect(result.version).toBe("recovered");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledWith("/api/bootstrap");
  });
});
