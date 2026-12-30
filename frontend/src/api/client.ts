// API client for WSIM FastAPI backend

import type {
  AdvanceTurnResponse,
  BroadsideArcResponse,
  CombatDoneRequest,
  CombatDoneResponse,
  CombatPreviewResponse,
  CreateGameRequest,
  CreateGameResponse,
  FireBroadsideRequest,
  FireBroadsideResponse,
  Game,
  MarkReadyRequest,
  MarkReadyResponse,
  ResolvePhaseResponse,
  ScenarioInfo,
  SubmitOrdersRequest,
  SubmitOrdersResponse,
  Side,
  UnfoulingAttemptRequest,
  UnfoulingAttemptResponse,
  UnfoulingDoneRequest,
  UnfoulingDoneResponse,
} from "../types/game";

// API base URL - default to localhost:8000 for dev
const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";

class ApiError extends Error {
  status?: number;
  data?: unknown;

  constructor(message: string, status?: number, data?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.data = data;
  }
}

// FastAPI sends a string detail for HTTPException and a list of
// { loc, msg, type } objects for a 422 validation error
function formatErrorDetail(detail: unknown, statusText: string): string {
  if (typeof detail === "string") {
    return detail;
  }
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => (item as { msg?: unknown } | null)?.msg)
      .filter((msg): msg is string => typeof msg === "string");
    if (messages.length > 0) {
      return messages.join("; ");
    }
  }
  return statusText;
}

async function fetchJson<T>(
  endpoint: string,
  options?: RequestInit
): Promise<T> {
  const url = `${API_BASE_URL}${endpoint}`;

  try {
    const response = await fetch(url, {
      ...options,
      headers: {
        "Content-Type": "application/json",
        ...options?.headers,
      },
    });

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({}));
      // Extract the detailed error message from FastAPI's error response
      const errorMessage = formatErrorDetail(
        (errorData as { detail?: unknown }).detail,
        response.statusText
      );
      throw new ApiError(
        errorMessage,
        response.status,
        errorData
      );
    }

    return await response.json();
  } catch (error) {
    if (error instanceof ApiError) {
      throw error;
    }
    throw new ApiError(`Network error: ${(error as Error).message}`);
  }
}

// API endpoints
export const api = {
  // Health check
  health: () => fetchJson<{ status: string }>("/health"),

  // Scenarios
  listScenarios: () => fetchJson<ScenarioInfo[]>("/games/scenarios"),

  // Game management
  createGame: (request: CreateGameRequest) =>
    fetchJson<CreateGameResponse>("/games", {
      method: "POST",
      body: JSON.stringify(request),
    }),

  getGame: (gameId: string) => fetchJson<Game>(`/games/${gameId}`),

  // Orders and ready gate
  submitOrders: (gameId: string, turn: number, request: SubmitOrdersRequest) =>
    fetchJson<SubmitOrdersResponse>(`/games/${gameId}/turns/${turn}/orders`, {
      method: "POST",
      body: JSON.stringify(request),
    }),

  markReady: (gameId: string, turn: number, request: MarkReadyRequest) =>
    fetchJson<MarkReadyResponse>(`/games/${gameId}/turns/${turn}/ready`, {
      method: "POST",
      body: JSON.stringify(request),
    }),

  // Phase resolution
  resolveMovement: (gameId: string, turn: number) =>
    fetchJson<ResolvePhaseResponse>(
      `/games/${gameId}/turns/${turn}/resolve/movement`,
      { method: "POST" }
    ),

  resolveCombat: (gameId: string, turn: number) =>
    fetchJson<ResolvePhaseResponse>(
      `/games/${gameId}/turns/${turn}/resolve/combat`,
      { method: "POST" }
    ),

  resolveReload: (gameId: string, turn: number) =>
    fetchJson<ResolvePhaseResponse>(
      `/games/${gameId}/turns/${turn}/resolve/reload`,
      { method: "POST" }
    ),

  advanceTurn: (gameId: string, turn: number) =>
    fetchJson<AdvanceTurnResponse>(`/games/${gameId}/turns/${turn}/advance`, {
      method: "POST",
    }),

  // Unfouling phase
  attemptUnfouling: (gameId: string, turn: number, request: UnfoulingAttemptRequest) =>
    fetchJson<UnfoulingAttemptResponse>(
      `/games/${gameId}/turns/${turn}/unfouling/attempt`,
      {
        method: "POST",
        body: JSON.stringify(request),
      }
    ),

  finishUnfouling: (gameId: string, turn: number, side: Side) =>
    fetchJson<UnfoulingDoneResponse>(`/games/${gameId}/turns/${turn}/unfouling/done`, {
      method: "POST",
      body: JSON.stringify({ side } satisfies UnfoulingDoneRequest),
    }),

  // Combat firing
  fireBroadside: (gameId: string, turn: number, request: FireBroadsideRequest) =>
    fetchJson<FireBroadsideResponse>(
      `/games/${gameId}/turns/${turn}/combat/fire`,
      {
        method: "POST",
        body: JSON.stringify(request),
      }
    ),

  // The Hit Table a broadside would roll on, without firing it
  getCombatPreview: (
    gameId: string,
    turn: number,
    shipId: string,
    broadside: "L" | "R",
    targetShipId: string
  ) =>
    fetchJson<CombatPreviewResponse>(
      `/games/${gameId}/turns/${turn}/combat/preview?${new URLSearchParams({
        ship_id: shipId,
        broadside,
        target_ship_id: targetShipId,
      })}`
    ),

  finishCombat: (gameId: string, turn: number, side: Side) =>
    fetchJson<CombatDoneResponse>(`/games/${gameId}/turns/${turn}/combat/done`, {
      method: "POST",
      body: JSON.stringify({ side } satisfies CombatDoneRequest),
    }),

  // Broadside arc and targeting info
  getBroadsideArc: (gameId: string, shipId: string, broadside: "L" | "R") =>
    fetchJson<BroadsideArcResponse>(
      `/games/${gameId}/ships/${shipId}/broadside/${broadside}/arc`
    ),
};

export { ApiError, formatErrorDetail };
