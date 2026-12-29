// Fake timers and a controllable document.visibilityState for polling tests

import { act } from "@testing-library/react";
import { vi } from "vitest";

let visibility: DocumentVisibilityState = "visible";

// Call in beforeEach: starts fake timers and makes the document visible
export function setUpPolling() {
  vi.useFakeTimers();
  visibility = "visible";
  Object.defineProperty(document, "visibilityState", {
    configurable: true,
    get: () => visibility,
  });
}

export function setVisibility(state: DocumentVisibilityState) {
  visibility = state;
  document.dispatchEvent(new Event("visibilitychange"));
}

// Runs due timers and lets the resulting promises settle
export async function advance(ms: number) {
  await act(() => vi.advanceTimersByTimeAsync(ms));
}
