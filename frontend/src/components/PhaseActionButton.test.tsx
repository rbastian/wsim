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

  it("reads End combat, ends combat with one click, then offers the next turn", async () => {
    const user = userEvent.setup();
    const combat = makeGame({ phase: "combat", turn_number: 3 });
    mockedApi.resolveReload.mockResolvedValue({
      state: { ...combat, phase: "reload" },
      events: [],
    });
    render(<Harness initial={combat} />);

    await user.click(screen.getByRole("button", { name: /end combat/i }));

    expect(mockedApi.resolveReload).toHaveBeenCalledWith(combat.id, 3);
    expect(
      await screen.findByRole("button", { name: /advance to turn 4/i })
    ).toBeEnabled();
  });

  it("shows Ending combat while the request runs", async () => {
    const user = userEvent.setup();
    mockedApi.resolveReload.mockReturnValue(new Promise(() => {}));
    render(<Harness initial={makeGame({ phase: "combat" })} />);

    await user.click(screen.getByRole("button", { name: /end combat/i }));

    expect(screen.getByRole("button", { name: /ending combat/i })).toBeDisabled();
  });
});
