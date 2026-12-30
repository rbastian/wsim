import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { Flag } from "./Flag";

describe("Flag", () => {
  it("draws the British ensign at twice its height", () => {
    render(<Flag nationality="british" height={20} />);
    const flag = screen.getByRole("img", { name: "British ensign" });
    expect(flag).toHaveAttribute("width", "40");
    expect(flag).toHaveAttribute("height", "20");
  });

  it("draws the French tricolour blue at the hoist, white, then red", () => {
    render(<Flag nationality="french" />);
    const flag = screen.getByRole("img", { name: "French tricolour" });
    const fills = Array.from(flag.querySelectorAll("rect[fill]:not([fill='none'])")).map((r) =>
      r.getAttribute("fill")
    );
    expect(fills).toEqual(["#002395", "#fff", "#ed2939"]);
  });

  it("gives each ensign its own canton clip", () => {
    render(
      <>
        <Flag nationality="british" />
        <Flag nationality="british" />
      </>
    );
    const ids = Array.from(document.querySelectorAll("clipPath")).map((c) => c.id);
    expect(new Set(ids).size).toBe(2);
  });
});
