import { describe, expect, it, vi } from "vitest";
import { errorDetail } from "./api";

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
