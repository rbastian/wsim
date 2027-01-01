// TypeScript types for WSIM game models
// These mirror the Pydantic models in backend/wsim_core/models

export type Side = "P1" | "P2";

// The nation whose colours a side flies
export type Nationality = "british" | "french";

// How well a ship's crew fights, from best to worst
export type CrewQuality = "elite" | "crack" | "average" | "green" | "poor";

// The six directions of a flat-top hex
export type Facing = "N" | "NE" | "SE" | "S" | "SW" | "NW";

export type WindDirection = "N" | "NE" | "SE" | "S" | "SW" | "NW";

export type LoadState = "E" | "R"; // E = Empty, R = Roundshot

export type GamePhase = "unfouling" | "planning" | "movement" | "combat" | "reload";

export type Broadside = "L" | "R"; // L = Left, R = Right

export type AimPoint = "hull" | "rigging";

export interface HexCoord {
  col: number;
  row: number;
}

export interface Ship {
  id: string;
  name: string;
  side: Side;
  bow_hex: HexCoord;
  stern_hex: HexCoord;
  facing: Facing;
  battle_sail_speed: number;
  guns_L: number;
  guns_R: number;
  carronades_L: number;
  carronades_R: number;
  hull: number;
  rigging: number;
  crew: number;
  marines: number;
  hull_max: number;
  rigging_max: number;
  crew_max: number;
  marines_max: number;
  crew_quality: CrewQuality;
  fired_L: boolean;
  fired_R: boolean;
  load_L: LoadState;
  load_R: LoadState;
  fouled: boolean;
  fouled_with: Record<string, number>;
  struck: boolean;
  // Sailed or drifted off the map: out of the battle, not drawn on the map
  escaped: boolean;
  turns_without_bow_advance: number;
}

// A ship takes part in the battle until it strikes or escapes off the map
export function inBattle(ship: Pick<Ship, "struck" | "escaped">): boolean {
  return !ship.struck && !ship.escaped;
}

export interface ShipOrders {
  ship_id: string;
  movement_string: string;
}

export interface TurnOrders {
  turn_number: number;
  side: Side;
  orders: ShipOrders[];
  ready: boolean;
}

export interface DiceRoll {
  num_dice: number;
  die_type: number;
  rolls: number[];
  total: number;
}

export interface EventLogEntry {
  turn_number: number;
  phase: GamePhase;
  event_type: string;
  summary: string;
  dice_roll?: DiceRoll;
  modifiers?: Record<string, number>;
  state_diff?: Record<string, unknown>;
  metadata?: Record<string, unknown>;
}

export interface UnfoulingAttempt {
  ship_id: string;
  partner_ship_id: string;
  cut_rigging: boolean;
}

// A broadside fired this combat phase; its rolled damage lands when combat ends
export interface HitTableShift {
  label: string;
  value: number;
}

// The Hit Table a broadside rolls on, worked out before any die is rolled
export interface BroadsideTable {
  guns_firing: number;
  range: number;
  rake: boolean;
  initial: boolean;
  base_table: number;
  shifts: HitTableShift[];
  final_table: number | null; // null: an automatic miss
}

export interface PendingBroadside extends BroadsideTable {
  firing_ship_id: string;
  broadside: Broadside;
  target_ship_id: string;
  aim: AimPoint;
  die_roll: number | null;
  hull_hits: number;
  rigging_hits: number;
  crew_hits: number;
  gun_hits: number;
  gun_broadside: Broadside;
}

export interface Game {
  id: string;
  scenario_id: string;
  revision: number;
  seed: number | null;
  rolls_used: number;
  turn_number: number;
  phase: GamePhase;
  map_width: number;
  map_height: number;
  wind_direction: WindDirection;
  // Each side's nation; a side without one is shown as P1 or P2
  nationalities?: Partial<Record<Side, Nationality>>;
  ships: Record<string, Ship>;
  p1_orders: TurnOrders | null;
  p2_orders: TurnOrders | null;
  unfouling_done: Record<"P1" | "P2", boolean>;
  unfouling_attempts: UnfoulingAttempt[];
  pending_broadsides: PendingBroadside[];
  combat_done: Record<"P1" | "P2", boolean>;
  event_log: EventLogEntry[];
  turn_limit: number | null;
  victory_condition: string;
  game_ended: boolean;
  winner: Side | null;
}

// Scenario types
export interface MapConfig {
  width: number;
  height: number;
}

export interface WindConfig {
  direction: WindDirection;
}

export interface VictoryConfig {
  type: string;
  metric?: string;
}

export interface ShipStartPosition {
  bow: [number, number];
  facing: Facing;
}

export interface ShipGuns {
  L: number;
  R: number;
}

export interface ShipCarronades {
  L: number;
  R: number;
}

export interface ShipInitialLoad {
  L: LoadState;
  R: LoadState;
}

export interface ScenarioShip {
  id: string;
  side: Side;
  name: string;
  battle_sail_speed: number;
  start: ShipStartPosition;
  guns: ShipGuns;
  carronades: ShipCarronades;
  hull: number;
  rigging: number;
  crew: number;
  marines: number;
  initial_load: ShipInitialLoad;
}

export interface Scenario {
  id: string;
  name: string;
  description: string;
  map: MapConfig;
  wind: WindConfig;
  turn_limit: number | null;
  victory: VictoryConfig;
  ships: ScenarioShip[];
}

export interface ScenarioInfo {
  id: string;
  name: string;
  description: string;
}

// API request/response types
export interface CreateGameRequest {
  scenario_id: string;
  seed?: number | null;
}

export interface CreateGameResponse {
  game_id: string;
  state: Game;
}

export interface SubmitOrdersRequest {
  side: Side;
  orders: ShipOrders[];
}

export interface SubmitOrdersResponse {
  state: Game;
  orders_submitted: boolean;
}

export interface MarkReadyRequest {
  side: Side;
}

export interface MarkReadyResponse {
  state: Game;
  ready: boolean;
  both_ready: boolean;
}

export interface AdvanceTurnResponse {
  state: Game;
}

export interface ResolvePhaseResponse {
  state: Game;
  events: EventLogEntry[];
}

export interface FireBroadsideRequest {
  ship_id: string;
  broadside: Broadside;
  target_ship_id: string;
  aim: AimPoint;
}

export interface FireBroadsideResponse {
  state: Game;
  events: EventLogEntry[];
}

export interface CombatDoneRequest {
  side: Side;
}

export interface CombatDoneResponse {
  state: Game;
  events: EventLogEntry[];
}

export interface UnfoulingAttemptRequest {
  ship_id: string;
  partner_ship_id: string;
  cut_rigging: boolean;
}

export interface UnfoulingAttemptResponse {
  state: Game;
  events: EventLogEntry[];
}

export interface UnfoulingDoneRequest {
  side: Side;
}

export interface UnfoulingDoneResponse {
  state: Game;
}

export interface BroadsideArcResponse {
  arc_hexes: [number, number][];
  ships_in_arc: string[];
  valid_targets: string[];
  // The valid targets that this broadside would rake
  raking_targets: string[];
  closest_distance: number | null;
}

// The Hit Table a broadside would roll on, from the combat preview endpoint
export type CombatPreviewResponse = BroadsideTable;
