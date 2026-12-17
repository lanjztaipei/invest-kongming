import Decimal from "decimal.js";
import type {
  CalculatorComputeResponse,
  ComputedLot,
  FutureGridLevel,
  OrderDraftRequest,
  OrderSourceKind,
  OrderStatus,
} from "../types/api";
import { estimateOrderFee } from "./fees";

export interface OrderCandidateBundle {
  /** Stable selection key within a single CalculatorComputeResponse */
  key: string;
  label: string;
  sublabel: string;
  drafts: OrderDraftRequest[];
}

function isPositiveRatio(value: string | null | undefined): boolean {
  if (!value) {
    return false;
  }
  try {
    const parsed = new Decimal(value);
    return parsed.isFinite() && parsed.gt(0);
  } catch {
    return false;
  }
}

export function getHoldingCandidateKey(
  lot: ComputedLot,
  index: number,
  mode: CalculatorComputeResponse["mode"],
): string | null {
  if (lot.type === "base") {
    return mode === "new" && lot.shares >= 1 ? "initial-base" : null;
  }
  if (lot.sell_shares < 1 || !lot.take_profit_price) {
    return null;
  }
  return `holding-tp-${lot.id ?? index}`;
}

export function getFutureGridCandidateKey(level: FutureGridLevel): string | null {
  if (level.buy_shares < 1) {
    return null;
  }
  return `future-grid-L${level.level}`;
}

export function buildOrderCandidates(
  result: CalculatorComputeResponse,
  options: { outsideRth?: boolean } = {},
): OrderCandidateBundle[] {
  const outsideRth = options.outsideRth ?? true;
  const bundles: OrderCandidateBundle[] = [];

  // 1. Holdings: initial_base (new mode) OR holding_take_profit + reverse_buy (rebalance mode)
  result.holdings.forEach((lot, idx) => {
    const key = getHoldingCandidateKey(lot, idx, result.mode);
    if (!key) {
      return;
    }

    if (lot.type === "base" && result.mode === "new") {
      bundles.push({
        key,
        label: `${result.symbol} 初始底倉買單`,
        sublabel: `BUY LMT $${lot.price} × ${lot.shares} 股`,
        drafts: [
          {
            symbol: result.symbol,
            side: "BUY",
            order_type: "LMT",
            source_kind: "initial_base",
            shares: lot.shares,
            limit_price: lot.price,
            outside_rth: outsideRth,
            client_ref: "init-base",
            estimated_fee: lot.buy_fee,
          },
        ],
      });
      return;
    }

    if (lot.type === "grid" && lot.sell_shares >= 1 && lot.take_profit_price) {
      const parentRef = `tp-${lot.id ?? idx}`;
      const useTrail = isPositiveRatio(lot.take_profit_trail_pct);
      const parentDraft: OrderDraftRequest = useTrail
        ? {
            symbol: result.symbol,
            side: "SELL",
            order_type: "TRAIL",
            source_kind: "holding_take_profit",
            source_lot_id: lot.id,
            shares: lot.sell_shares,
            trigger_price: lot.take_profit_price,
            trail_pct: lot.take_profit_trail_pct,
            outside_rth: outsideRth,
            client_ref: parentRef,
            estimated_fee: lot.estimated_sell_fee ?? "0.00",
          }
        : {
            symbol: result.symbol,
            side: "SELL",
            order_type: "LMT",
            source_kind: "holding_take_profit",
            source_lot_id: lot.id,
            shares: lot.sell_shares,
            limit_price: lot.take_profit_price,
            outside_rth: outsideRth,
            client_ref: parentRef,
            estimated_fee: lot.estimated_sell_fee ?? "0.00",
          };

      const drafts: OrderDraftRequest[] = [parentDraft];
      if (lot.reverse_buy && lot.reverse_buy.shares >= 1) {
        drafts.push({
          symbol: result.symbol,
          side: "BUY",
          order_type: "STP_LMT",
          source_kind: "reverse_buy",
          source_lot_id: lot.id,
          shares: lot.reverse_buy.shares,
          trigger_price: lot.reverse_buy.buy_trigger_price,
          stop_price: lot.reverse_buy.buy_max_price,
          limit_price: lot.reverse_buy.buy_stop_limit_price,
          trail_pct: lot.reverse_buy.buy_trail_pct,
          outside_rth: outsideRth,
          parent_client_ref: parentRef,
          estimated_fee: estimateOrderFee(
            lot.reverse_buy.shares,
            lot.reverse_buy.buy_max_price,
            result.fee_schedule,
          ),
        });
      }

      bundles.push({
        key,
        label: `${result.symbol} 停利子母單（成本 $${lot.price}）`,
        sublabel:
          drafts.length === 2
            ? `母單 SELL ${lot.sell_shares} 股 @ $${lot.take_profit_price} ＋ 子單回補 BUY ${lot.reverse_buy?.shares ?? 0} 股`
            : `母單 SELL ${lot.sell_shares} 股 @ $${lot.take_profit_price}`,
        drafts,
      });
    }
  });

  // 2. Future Grid: future_grid_buy + reverse_sell bracket
  for (const level of result.future_grid) {
    const key = getFutureGridCandidateKey(level);
    if (!key) {
      continue;
    }

    const parentRef = `grid-L${level.level}`;
    const parentDraft: OrderDraftRequest = {
      symbol: result.symbol,
      side: "BUY",
      order_type: "STP_LMT",
      source_kind: "future_grid_buy",
      grid_level: level.level,
      shares: level.buy_shares,
      trigger_price: level.buy_trigger_price,
      stop_price: level.buy_max_price,
      limit_price: level.buy_stop_limit_price,
      trail_pct: level.buy_trail_pct,
      outside_rth: outsideRth,
      client_ref: parentRef,
      estimated_fee: level.estimated_buy_fee,
    };

    const drafts: OrderDraftRequest[] = [parentDraft];
    if (level.reverse_sell.sell_shares >= 1) {
      const useTrail = isPositiveRatio(level.reverse_sell.sell_trail_pct);
      drafts.push(
        useTrail
          ? {
              symbol: result.symbol,
              side: "SELL",
              order_type: "TRAIL",
              source_kind: "reverse_sell",
              grid_level: level.level,
              shares: level.reverse_sell.sell_shares,
              trigger_price: level.reverse_sell.sell_trigger_price,
              trail_pct: level.reverse_sell.sell_trail_pct,
              outside_rth: outsideRth,
              parent_client_ref: parentRef,
              estimated_fee: level.reverse_sell.estimated_sell_fee,
            }
          : {
              symbol: result.symbol,
              side: "SELL",
              order_type: "LMT",
              source_kind: "reverse_sell",
              grid_level: level.level,
              shares: level.reverse_sell.sell_shares,
              limit_price: level.reverse_sell.sell_trigger_price,
              outside_rth: outsideRth,
              parent_client_ref: parentRef,
              estimated_fee: level.reverse_sell.estimated_sell_fee,
            },
      );
    }

    bundles.push({
      key,
      label: `${result.symbol} 網格 L${level.level} 加碼子母單`,
      sublabel:
        drafts.length === 2
          ? `母單 BUY ${level.buy_shares} 股 @ $${level.buy_trigger_price} ＋ 子單停利 SELL ${level.reverse_sell.sell_shares} 股`
          : `母單 BUY ${level.buy_shares} 股 @ $${level.buy_trigger_price}`,
      drafts,
    });
  }

  return bundles;
}

export function collectSelectedDrafts(
  result: CalculatorComputeResponse,
  selectedKeys: ReadonlySet<string>,
  options: { outsideRth?: boolean } = {},
): OrderDraftRequest[] {
  const candidates = buildOrderCandidates(result, options);
  const drafts: OrderDraftRequest[] = [];
  for (const bundle of candidates) {
    if (selectedKeys.has(bundle.key)) {
      drafts.push(...bundle.drafts);
    }
  }
  return drafts;
}

export const SOURCE_KIND_LABELS: Record<OrderSourceKind, string> = {
  initial_base: "初始底倉",
  future_grid_buy: "網格加碼買單",
  holding_take_profit: "既有網格停利",
  reverse_buy: "反向回補子單",
  reverse_sell: "反向停利子單",
};

export const ORDER_STATUS_META: Record<
  OrderStatus,
  { label: string; en: string; badgeClass: string }
> = {
  draft: {
    label: "草稿",
    en: "draft",
    badgeClass: "border-slate-200 bg-slate-100 text-slate-700",
  },
  pending_review: {
    label: "待審查",
    en: "pending_review",
    badgeClass: "border-amber-200 bg-amber-50 text-amber-800",
  },
  submitted: {
    label: "已送出",
    en: "submitted",
    badgeClass: "border-sky-200 bg-sky-50 text-sky-800",
  },
  filled: {
    label: "已成交",
    en: "filled",
    badgeClass: "border-emerald-200 bg-emerald-50 text-emerald-800",
  },
  cancelled: {
    label: "已撤銷",
    en: "cancelled",
    badgeClass: "border-slate-200 bg-slate-50 text-slate-500",
  },
  rejected: {
    label: "已退回",
    en: "rejected",
    badgeClass: "border-rose-200 bg-rose-50 text-rose-800",
  },
};
