import type {
  CalculatorComputeResponse,
  ComputedLot,
  FutureGridLevel,
  TwsExportOrder,
} from "../types/api";

export interface ExportCandidate {
  /** Stable selection key within a single CalculatorComputeResponse */
  key: string;
  label: string;
  sublabel: string;
  order: TwsExportOrder;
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

export function getFutureGridCandidateKey(
  level: FutureGridLevel,
): string | null {
  if (level.buy_shares < 1) {
    return null;
  }
  return `future-grid-L${level.level}`;
}

export function buildExportCandidates(
  result: CalculatorComputeResponse,
): ExportCandidate[] {
  const candidates: ExportCandidate[] = [];

  // 1. New mode suggested initial base buy order (BUY LMT)
  if (result.mode === "new") {
    for (const lot of result.holdings) {
      const key = getHoldingCandidateKey(lot, result.mode);
      if (!key) {
        continue;
      }
      candidates.push({
        key,
        label: `${result.symbol} 初始底倉買單`,
        sublabel: `BUY LMT $${lot.price} × ${lot.shares} 股`,
        order: {
          symbol: result.symbol,
          order_type: "LMT",
          shares: lot.shares,
          limit_price: lot.price,
        },
      });
    }
  }

  // 2. Independent future grid buy orders (BUY STP_LMT — Adjustable Stop -> Trail Limit)
  for (const level of result.future_grid) {
    const key = getFutureGridCandidateKey(level);
    if (!key) {
      continue;
    }

    candidates.push({
      key,
      label: `${result.symbol} 網格 L${level.level} 接刀買單`,
      sublabel: `BUY STP_LMT ${level.buy_shares} 股 · 觸發 $${level.buy_trigger_price} / 止損 $${level.buy_max_price}`,
      order: {
        symbol: result.symbol,
        order_type: "STP_LMT",
        shares: level.buy_shares,
        trigger_price: level.buy_trigger_price,
        stop_price: level.buy_max_price,
        limit_price: level.buy_stop_limit_price,
        trail_pct: level.buy_trail_pct,
      },
    });
  }

  return candidates;
}

export function collectSelectedExportOrders(
  result: CalculatorComputeResponse,
  selectedKeys: ReadonlySet<string>,
): TwsExportOrder[] {
  const candidates = buildExportCandidates(result);
  const orders: TwsExportOrder[] = [];
  for (const item of candidates) {
    if (selectedKeys.has(item.key)) {
      orders.push(item.order);
    }
  }
  return orders;
}
