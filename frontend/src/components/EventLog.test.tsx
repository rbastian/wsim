import { describe, it, expect } from "vitest";
import { render, screen, within } from "@testing-library/react";
import { EventLog } from "./EventLog";
import type { EventLogEntry } from "../types/game";

function broadsideFire(metadata: Record<string, unknown>): EventLogEntry {
  return {
    turn_number: 1,
    phase: "combat",
    event_type: "broadside_fire",
    summary: "Vengeur fired R broadside at HMS Swift",
    metadata: {
      pending: true,
      aim: "hull",
      rake: false,
      initial: false,
      final_table: 2,
      hull_hits: 1,
      rigging_hits: 0,
      crew_hits: 0,
      gun_hits: 0,
      ...metadata,
    },
  };
}

function renderCard(event: EventLogEntry) {
  render(<EventLog events={[event]} currentTurn={1} />);
  return within(screen.getByRole("listitem"));
}

describe("EventLog broadside cards", () => {
  it("tags a rake and names the raking table", () => {
    const card = renderCard(broadsideFire({ rake: true }));

    expect(card.getByText("Rake")).toBeInTheDocument();
    expect(card.getByText("Table 2 (raking)")).toBeInTheDocument();
  });

  it("tags an initial broadside, not a rake, even when it rakes", () => {
    const card = renderCard(broadsideFire({ rake: true, initial: true, final_table: 4 }));

    expect(card.getByText("Initial broadside")).toBeInTheDocument();
    expect(card.queryByText("Rake")).not.toBeInTheDocument();
    expect(card.getByText("Table 4")).toBeInTheDocument();
  });

  it("shows an automatic miss", () => {
    const card = renderCard(broadsideFire({ final_table: null, hull_hits: 0 }));

    expect(card.getByText("Automatic miss")).toBeInTheDocument();
  });

  it("shows the table of a plain shot with no tag", () => {
    const card = renderCard(broadsideFire({}));

    expect(card.getByText("Table 2")).toBeInTheDocument();
    expect(card.queryByText("Rake")).not.toBeInTheDocument();
    expect(card.queryByText("Initial broadside")).not.toBeInTheDocument();
  });

  it("gives damage_applied cards no tag", () => {
    const card = renderCard({
      turn_number: 1,
      phase: "combat",
      event_type: "damage_applied",
      summary: "HMS Swift takes damage",
      metadata: {
        rake: true,
        initial: true,
        hull_lost: 1,
        rigging_lost: 0,
        crew_lost: 0,
        guns_lost: 0,
      },
    });

    expect(card.queryByText("Rake")).not.toBeInTheDocument();
    expect(card.queryByText("Initial broadside")).not.toBeInTheDocument();
  });
});
