// A stand-in for the api client with every method as a vi.fn, so a test can
// set only the ones it needs. Use it in vi.mock("../api/client", ...).

import { vi } from "vitest";

export function mockApi() {
  return {
    health: vi.fn(),
    listScenarios: vi.fn(),
    createGame: vi.fn(),
    getGame: vi.fn(),
    submitOrders: vi.fn(),
    markReady: vi.fn(),
    resolveMovement: vi.fn(),
    resolveCombat: vi.fn(),
    resolveReload: vi.fn(),
    advanceTurn: vi.fn(),
    fireBroadside: vi.fn(),
    getBroadsideArc: vi.fn(),
  };
}
