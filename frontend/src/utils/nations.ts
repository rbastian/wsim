// How a side is named to the players: by its nation, or as P1 and P2 without one

import type { Game, Nationality, Side } from "../types/game";

const LABELS: Record<Nationality, string> = { british: "British", french: "French" };

export function sideNationality(game: Game, side: Side): Nationality | undefined {
  return game.nationalities?.[side];
}

// 'British' as a label, 'The British' in a sentence, 'P1' with no nation
export function sideLabel(game: Game, side: Side, sentence = false): string {
  const nationality = sideNationality(game, side);
  if (!nationality) return side;
  return sentence ? `The ${LABELS[nationality]}` : LABELS[nationality];
}

// The side and its verb to start a sentence: 'The British are', or 'P1 is' with no nation
export function sideSubject(game: Game, side: Side, plural: string, singular: string): string {
  const verb = sideNationality(game, side) ? plural : singular;
  return `${sideLabel(game, side, true)} ${verb}`;
}
