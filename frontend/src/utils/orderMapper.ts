import type {
  CalculatorComputeResponse,
  ComputedLot,
  FutureGridLevel,
  OrderDraftRequest,
  OrderSourceKind,
  OrderStatus,
} from "../types/api";

export interface OrderCandidateBundle {
  /** Stable selection key within a single CalculatorComputeResponse */
  key: string;
  label: string;
  sublabel: string;
  drafts: OrderDraftRequest[];
}

export function getHoldingCandidateKey(
  lot: ComputedLot,
  mode: CalculatorComputeResponse["mode"],
): string | null {
  if (lot.type === "base" && mode === "new" && lot.shares >= 1) {
    return "initial-base";
  }
  return null;
}

export function getFutureGridCandidateKey(level: FutureGridLevel): string | null {
  if (level.buy_shares < 1) {
    return null;
  }
  return `future-grid-L${level.level}`;
}

export function buildOrderCandidates(
  result: CalculatorComputeResponse,
): OrderCandidateBundle[] {
  const bundles: OrderCandidateBundle[] = [];

  // 1. New mode suggested initial base buy order (BUY LMT)
  if (result.mode === "new") {
    for (const lot of result.holdings) {
      const key = getHoldingCandidateKey(lot, result.mode);
      if (!key) {
        continue;
      }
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
            estimated_fee: lot.buy_fee,
          },
        ],
      });
    }
  }

  // 2. Independent future grid buy orders (BUY STP_LMT — Adjustable Stop -> Trail Limit)
  for (const level of result.future_grid) {
    const key = getFutureGridCandidateKey(level);
    if (!key) {
      continue;
    }

    bundles.push({
      key,
      label: `${result.symbol} 網格 L${level.level} 接刀買單`,
      sublabel: `BUY STP_LMT ${level.buy_shares} 股 · 觸發 $${level.buy_trigger_price} / 止損 $${level.buy_max_price}`,
      drafts: [
        {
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
          estimated_fee: level.estimated_buy_fee,
        },
      ],
    });
  }

  return bundles;
}

export function collectSelectedDrafts(
  result: CalculatorComputeResponse,
  selectedKeys: ReadonlySet<string>,
): OrderDraftRequest[] {
  const candidates = buildOrderCandidates(result);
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
  future_grid_buy: "網格接刀買單",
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
