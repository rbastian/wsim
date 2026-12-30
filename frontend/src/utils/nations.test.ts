import { describe, it, expect } from "vitest";
import { makeGame } from "../test/gamePageHarness";
import { sideLabel, sideNationality, sideSubject } from "./nations";

describe("side names", () => {
  const game = makeGame({ nationalities: { P1: "british", P2: "french" } });
  const plain = makeGame();

  it("names a side by its nation", () => {
    expect(sideLabel(game, "P1")).toBe("British");
    expect(sideLabel(game, "P2")).toBe("French");
    expect(sideLabel(game, "P1", true)).toBe("The British");
    expect(sideSubject(game, "P2", "are", "is")).toBe("The French are");
    expect(sideNationality(game, "P2")).toBe("french");
  });

  it("falls back to P1 and P2 without a nation", () => {
    expect(sideLabel(plain, "P1")).toBe("P1");
    expect(sideLabel(plain, "P2", true)).toBe("P2");
    expect(sideSubject(plain, "P1", "are", "is")).toBe("P1 is");
    expect(sideNationality(plain, "P1")).toBeUndefined();
  });
});
