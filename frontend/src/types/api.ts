/**
 * TypeScript API contracts strictly aligned with `docs/backend-spec.md`
 * and FastAPI Pydantic schemas (`backend/app/schemas/*.py`).
 *
 * All monetary, price, and ratio values returned by the backend are exact
 * decimal strings to preserve Decimal precision across JSON boundaries.
 */

export type DecimalString = string;

export type AppMode = "demo" | "self_hosted";

export type LotType = "base" | "grid";
export type StrategyMode = "new" | "rebalance";
export type FeePreset =
  | "zero"
  | "ibkr_tiered"
  | "ibkr_fixed"
  | "percentage"
  | "custom";

export type OrderType = "LMT" | "STP_LMT";
export type TimeInForce = "GTC" | "DAY";

export interface WarningItem {
  code: string;
  message: string;
}

export interface ApiErrorBody {
  code: string;
  message: string;
}

export interface HealthResponse {
  status: string;
}

export interface AppMetaResponse {
  app_mode: AppMode;
  demo_reset_enabled: boolean;
}

export interface DemoResetResponse {
  reset: boolean;
  symbols: string[];
}

export interface MarketDataResponse {
  symbol: string;
  trading_date: string;
  close: DecimalString;
  atr_14_pct: DecimalString;
  atr_50_pct: DecimalString;
  cache_hit: boolean;
  warnings: WarningItem[];
}

export interface LotInput {
  id?: string | null;
  type: LotType;
  price: DecimalString;
  shares: number;
  buy_fee?: DecimalString;
  filled_at?: string | null;
  note?: string | null;
}

export interface FeeSchedule {
  preset: FeePreset;
  per_share: DecimalString;
  rate_pct: DecimalString;
  min_fee: DecimalString;
  max_pct: DecimalString | null;
}

export interface CalculatorComputeRequest {
  symbol: string;
  budget: DecimalString;
  initial_price: DecimalString;
  base_ratio?: DecimalString;
  grid_step_pct?: DecimalString;
  trail_buffer_pct?: DecimalString;
  stop_limit_slippage_pct?: DecimalString;
  max_depth_pct?: DecimalString;
  fee_preset?: FeePreset;
  fee_per_share?: DecimalString | null;
  fee_rate_pct?: DecimalString | null;
  fee_min?: DecimalString | null;
  fee_max_pct?: DecimalString | null;
  holdings?: LotInput[];
  current_price?: DecimalString | null;
}

export interface ComputedLot {
  id: string | null;
  type: LotType;
  price: DecimalString;
  shares: number;
  filled_at: string | null;
  note: string | null;
  buy_fee: DecimalString;
}

export interface FutureGridLevel {
  level: number;
  buy_trigger_price: DecimalString;
  buy_trail_pct: DecimalString;
  buy_max_price: DecimalString;
  buy_stop_limit_price: DecimalString;
  buy_shares: number;
  estimated_buy_fee: DecimalString;
  cumulative_investment: DecimalString;
  breached: boolean | null;
}

export interface StrategyParamsSummary {
  grid_step_pct: DecimalString;
  trail_buffer_pct: DecimalString;
  stop_limit_slippage_pct: DecimalString;
  max_depth_pct: DecimalString;
  total_grid_levels: number;
  remaining_grid_levels: number;
  max_safe_drop_pct: DecimalString;
}

export interface StrategyDashboard {
  total_shares: number;
  base_shares: number;
  grid_shares: number;
  average_cost: DecimalString | null;
  budget: DecimalString;
  open_buy_fees: DecimalString;
  effective_budget: DecimalString;
  invested_capital: DecimalString;
  remaining_cash: DecimalString;
  utilization_pct: DecimalString;
  remaining_coverage_pct: DecimalString;
  anchor_price: DecimalString | null;
  warnings: WarningItem[];
}

export interface CalculatorComputeResponse {
  symbol: string;
  mode: StrategyMode;
  fee_schedule: FeeSchedule;
  params_summary: StrategyParamsSummary;
  dashboard: StrategyDashboard;
  holdings: ComputedLot[];
  future_grid: FutureGridLevel[];
}

export interface StoredLot {
  id: string;
  type: LotType;
  price: DecimalString;
  shares: number;
  buy_fee: DecimalString;
  filled_at: string | null;
  note: string | null;
}

export interface HoldingResponse {
  symbol: string;
  budget: DecimalString;
  initial_price: DecimalString;
  base_ratio: DecimalString;
  grid_step_pct: DecimalString;
  trail_buffer_pct: DecimalString;
  stop_limit_slippage_pct: DecimalString;
  max_depth_pct: DecimalString;
  open_buy_fees: DecimalString;
  fee_preset: FeePreset;
  fee_per_share: DecimalString;
  fee_rate_pct: DecimalString;
  fee_min: DecimalString;
  fee_max_pct: DecimalString | null;
  lots: StoredLot[];
}

export interface HoldingsListResponse {
  symbols: string[];
}

export interface UpsertHoldingRequest {
  budget: DecimalString;
  initial_price: DecimalString;
  base_ratio?: DecimalString;
  grid_step_pct?: DecimalString;
  trail_buffer_pct?: DecimalString;
  stop_limit_slippage_pct?: DecimalString;
  max_depth_pct?: DecimalString;
  fee_preset?: FeePreset;
  fee_per_share?: DecimalString | null;
  fee_rate_pct?: DecimalString | null;
  fee_min?: DecimalString | null;
  fee_max_pct?: DecimalString | null;
}

export interface LotMutationRequest {
  type: LotType;
  price: DecimalString;
  shares: number;
  buy_fee?: DecimalString;
  filled_at?: string | null;
  note?: string | null;
}

export interface AddLotResponse {
  id: string;
  holding: HoldingResponse;
}

export interface DeleteHoldingResponse {
  deleted: boolean;
  symbol: string;
}

export interface TwsExportOrder {
  symbol: string;
  order_type: OrderType;
  shares: number;
  trigger_price?: DecimalString | null;
  stop_price?: DecimalString | null;
  limit_price?: DecimalString | null;
  trail_pct?: DecimalString | null;
}

export interface ExportTwsCsvRequest {
  orders: TwsExportOrder[];
  reference_price?: DecimalString | null;
  time_in_force?: TimeInForce;
  account?: string | null;
}

export interface ExportTwsCsvResult {
  filename: string;
  csvText: string;
  rowCount: number;
}
