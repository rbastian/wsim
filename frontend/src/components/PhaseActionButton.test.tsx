import { describe, it, expect, vi, beforeEach } from "vitest";
import { useState } from "react";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { api } from "../api/client";
import { makeGame } from "../test/gamePageHarness";
import type { Game } from "../types/game";
import { PhaseActionButton } from "./PhaseActionButton";

vi.mock("../api/client");

const mockedApi = vi.mocked(api);

// Holds the game in state, as GamePage does, so onGameUpdate re-renders the button
function Harness({ initial }: { initial: Game }) {
  const [game, setGame] = useState(initial);
  return <PhaseActionButton game={game} onGameUpdate={setGame} />;
}

describe("PhaseActionButton in the combat phase", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("offers Done firing for each side and ends combat when both are done", async () => {
    const user = userEvent.setup();
    const combat = makeGame({ phase: "combat", turn_number: 3 });
    const p1Done = { ...combat, combat_done: { P1: true, P2: false } };
    mockedApi.finishCombat
      .mockResolvedValueOnce({ state: p1Done, events: [] })
      .mockResolvedValueOnce({
        state: { ...combat, phase: "reload", combat_done: { P1: true, P2: true } },
        events: [],
      });
    render(<Harness initial={combat} />);
    expect(screen.queryByRole("button", { name: /end combat/i })).toBeNull();

    await user.click(screen.getByRole("button", { name: "P1: Done firing" }));

    expect(mockedApi.finishCombat).toHaveBeenCalledWith(combat.id, 3, "P1");
    expect(await screen.findByRole("button", { name: "P1 done" })).toBeDisabled();

    await user.click(screen.getByRole("button", { name: "P2: Done firing" }));

    expect(mockedApi.finishCombat).toHaveBeenCalledWith(combat.id, 3, "P2");
    expect(
      await screen.findByRole("button", { name: /advance to turn 4/i })
    ).toBeEnabled();
  });

  it("disables the Done firing buttons while a request runs", async () => {
    const user = userEvent.setup();
    mockedApi.finishCombat.mockReturnValue(new Promise(() => {}));
    render(<Harness initial={makeGame({ phase: "combat" })} />);

    await user.click(screen.getByRole("button", { name: "P1: Done firing" }));

    expect(screen.getByRole("button", { name: "P1: Done firing" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "P2: Done firing" })).toBeDisabled();
  });

  it("shows the error when Done firing fails", async () => {
    const user = userEvent.setup();
    mockedApi.finishCombat.mockRejectedValue(new Error("Cannot finish firing in phase reload"));
    render(<Harness initial={makeGame({ phase: "combat" })} />);

    await user.click(screen.getByRole("button", { name: "P2: Done firing" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Cannot finish firing in phase reload"
    );
  });
});

describe("PhaseActionButton with nations", () => {
  it("names each side by its nation, with a flag for narrow screens", () => {
    const combat = makeGame({
      phase: "combat",
      nationalities: { P1: "british", P2: "french" },
      combat_done: { P1: true, P2: false },
    });
    render(<PhaseActionButton game={combat} onGameUpdate={() => {}} />);

    const british = screen.getByRole("button", { name: "British done" });
    expect(british).toBeDisabled();
    expect(british.querySelector(".side-text-wide")).toHaveTextContent("British done");
    const french = screen.getByRole("button", { name: "French: Done firing" });
    const compact = french.querySelector(".side-text-compact") as HTMLElement;
    expect(compact).toHaveTextContent("Done firing");
    expect(compact.querySelector("svg[aria-label='French tricolour']")).not.toBeNull();
  });
});
