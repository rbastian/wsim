// Colours of the two sides and of a struck ship, from the UX redesign

// Get ship color based on side and state
export function getShipColor(side: string, struck: boolean): string {
  if (struck) {
    return '#6a6a6a'; // --struck-gray
  }

  // Player colors based on UX redesign
  return side === 'P1' ? '#3a5ba7' : '#a73a3a'; // --player-1 / --player-2
}
