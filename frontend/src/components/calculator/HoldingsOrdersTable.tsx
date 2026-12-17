import Decimal from "decimal.js";
import { ArrowDownLeft, CheckCircle2, Layers } from "lucide-react";
import type { ComputedLot, StrategyMode } from "../../types/api";
import { getFeeDragInfo } from "../../utils/fees";
import {
  formatCurrency,
  formatPercent,
  formatPrice,
  formatShares,
} from "../../utils/format";
import { getHoldingCandidateKey } from "../../utils/orderMapper";

export interface HoldingsOrdersTableProps {
  holdings: ComputedLot[];
  mode: StrategyMode;
  selectedKeys?: ReadonlySet<string>;
  onToggleKey?: (key: string) => void;
  onToggleKeys?: (keys: string[], checked: boolean) => void;
}

export function HoldingsOrdersTable({
  holdings,
  mode,
  selectedKeys,
  onToggleKey,
  onToggleKeys,
}: HoldingsOrdersTableProps) {
  const selectableKeys = holdings
    .map((lot, idx) => getHoldingCandidateKey(lot, idx, mode))
    .filter((key): key is string => key !== null);
  const selectionEnabled =
    selectedKeys !== undefined && onToggleKey !== undefined;
  const allChecked =
    selectionEnabled &&
    selectableKeys.length > 0 &&
    selectableKeys.every((key) => selectedKeys.has(key));
  return (
    <section className="rounded-2xl border border-slate-200 bg-white shadow-2xs">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-5 py-4">
        <div>
          <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
            <Layers className="h-4 w-4 text-indigo-600" />
            <span>
              {mode === "new"
                ? "建議初始底倉（New Position Base）"
                : "既有持股與停利子母單（Holdings & Take-Profit Bracket）"}
            </span>
          </h3>
          <p className="mt-0.5 text-xs text-slate-500">
            網格部位依停利價由低至高遞進累計底倉獲利池，並自動計算「少賣留股」與反向回補子單（Reverse Buy）
          </p>
        </div>
        <span className="rounded-full bg-slate-100 px-2.5 py-0.5 font-mono text-xs font-semibold text-slate-700">
          {holdings.length} 筆
        </span>
      </div>

      {holdings.length === 0 ? (
        <div className="px-5 py-8 text-center text-sm text-slate-500">
          目前尚無持股或建議底倉股數為 0（請檢查預算與基準價設定）
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[920px] border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50/80 text-[11px] font-semibold text-slate-500">
                {selectionEnabled && (
                  <th className="w-10 px-3 py-3 text-center">
                    <input
                      type="checkbox"
                      aria-label="全選既有持股掛單"
                      disabled={selectableKeys.length === 0}
                      checked={allChecked}
                      onChange={(e) =>
                        onToggleKeys?.(selectableKeys, e.target.checked)
                      }
                      className="h-4 w-4 rounded border-slate-300 text-sky-600 focus:ring-sky-500 disabled:opacity-30"
                    />
                  </th>
                )}
                <th className="px-4 py-3">類型 / 備註</th>
                <th className="px-3 py-3 text-right">成交價</th>
                <th className="px-3 py-3 text-right">持股數</th>
                <th className="px-3 py-3 text-right">投入成本</th>
                <th className="px-3 py-3 text-right">停利觸發 / 追蹤</th>
                <th className="px-3 py-3 text-right">賣出 / 留股</th>
                <th className="px-3 py-3 text-right">預估淨利 / 費損 / 池餘</th>
                <th className="px-4 py-3 text-right">
                  反向回補子單 (STP_LMT)
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {holdings.map((lot, idx) => {
                const cost = new Decimal(lot.price).times(lot.shares).toFixed(2);
                const isBase = lot.type === "base";
                const candidateKey = getHoldingCandidateKey(lot, idx, mode);
                const isSelected =
                  candidateKey !== null && (selectedKeys?.has(candidateKey) ?? false);

                return (
                  <tr
                    key={lot.id ?? `${lot.type}-${idx}`}
                    className={`transition-colors ${
                      isSelected ? "bg-sky-50/60" : "hover:bg-slate-50/70"
                    }`}
                  >
                    {selectionEnabled && (
                      <td className="px-3 py-3 text-center">
                        {candidateKey ? (
                          <input
                            type="checkbox"
                            aria-label={`勾選 ${lot.note || lot.type}`}
                            checked={isSelected}
                            onChange={() => onToggleKey(candidateKey)}
                            className="h-4 w-4 rounded border-slate-300 text-sky-600 focus:ring-sky-500"
                          />
                        ) : (
                          <span className="text-slate-300">—</span>
                        )}
                      </td>
                    )}
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-2">
                        <span
                          className={`rounded px-1.5 py-0.5 font-mono text-[10px] font-bold uppercase ${
                            isBase
                              ? "bg-slate-900 text-white"
                              : "bg-sky-100 text-sky-800"
                          }`}
                        >
                          {lot.type}
                        </span>
                        <span className="font-medium text-slate-800">
                          {lot.note || (isBase ? "核心底倉" : `網格部位 #${idx}`)}
                        </span>
                      </div>
                      {lot.filled_at && (
                        <div className="mt-0.5 font-mono text-[11px] text-slate-400">
                          {lot.filled_at}
                        </div>
                      )}
                    </td>

                    <td className="tabular-nums px-3 py-3 text-right font-mono font-semibold text-slate-900">
                      {formatPrice(lot.price)}
                    </td>

                    <td className="tabular-nums px-3 py-3 text-right font-mono font-semibold text-slate-900">
                      {formatShares(lot.shares)}
                    </td>

                    <td className="tabular-nums px-3 py-3 text-right font-mono text-slate-700">
                      <div>{formatCurrency(cost)}</div>
                      {new Decimal(lot.buy_fee).gt(0) && (
                        <div className="mt-0.5 text-[10px] text-slate-400">
                          買費 {formatCurrency(lot.buy_fee)}
                        </div>
                      )}
                    </td>

                    <td className="px-3 py-3 text-right">
                      {isBase ? (
                        <span className="text-slate-400">底倉不掛停利</span>
                      ) : (
                        <div>
                          <div className="flex items-center justify-end gap-1.5">
                            {lot.take_profit_reached && (
                              <span
                                title="目前市價已達停利觸發價"
                                className="inline-flex items-center gap-0.5 rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-800"
                              >
                                <CheckCircle2 className="h-3 w-3" />
                                已達標
                              </span>
                            )}
                            <span className="tabular-nums font-mono font-semibold text-emerald-700">
                              {formatPrice(lot.take_profit_price)}
                            </span>
                          </div>
                          <div className="tabular-nums mt-0.5 font-mono text-[11px] text-slate-400">
                            TRAIL {formatPercent(lot.take_profit_trail_pct)}
                          </div>
                        </div>
                      )}
                    </td>

                    <td className="px-3 py-3 text-right">
                      {isBase ? (
                        <span className="text-slate-400">—</span>
                      ) : (
                        <div className="tabular-nums font-mono">
                          <span className="font-semibold text-rose-700">
                            賣 {formatShares(lot.sell_shares)}
                          </span>
                          <span className="mx-1 text-slate-300">/</span>
                          <span
                            className={
                              lot.retain_shares > 0
                                ? "font-semibold text-indigo-700"
                                : "text-slate-500"
                            }
                          >
                            留 {formatShares(lot.retain_shares)}
                          </span>
                        </div>
                      )}
                    </td>

                    <td className="px-3 py-3 text-right">
                      {isBase ? (
                        <span className="text-slate-400">—</span>
                      ) : (() => {
                        const roundTripFee = new Decimal(lot.buy_fee).plus(
                          lot.estimated_sell_fee ?? "0",
                        );
                        const hasFee = roundTripFee.gt(0);
                        const netVal = new Decimal(
                          lot.expected_net_profit ?? lot.expected_profit ?? "0",
                        );
                        const dragInfo = getFeeDragInfo(
                          lot.fee_drag_pct,
                          lot.expected_net_profit,
                          roundTripFee.toFixed(2),
                        );
                        return (
                          <div className="tabular-nums font-mono">
                            <div className="flex items-center justify-end gap-1.5">
                              <span
                                className={`font-semibold ${
                                  netVal.lte(0)
                                    ? "text-rose-700"
                                    : "text-emerald-700"
                                }`}
                              >
                                {formatCurrency(
                                  lot.expected_net_profit ?? lot.expected_profit,
                                  { signed: true },
                                )}
                              </span>
                              {hasFee && (
                                <span
                                  title={`毛利 ${formatCurrency(lot.expected_profit)} · 來回手續費 ${formatCurrency(roundTripFee.toFixed(2))}`}
                                  className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${dragInfo.badgeClass}`}
                                >
                                  費 {dragInfo.pctText}
                                </span>
                              )}
                            </div>
                            <div className="mt-0.5 text-[11px] text-slate-500">
                              {hasFee
                                ? `費 -${formatCurrency(roundTripFee.toFixed(2))} · `
                                : ""}
                              池餘 {formatCurrency(lot.projected_base_pool)}
                            </div>
                          </div>
                        );
                      })()}
                    </td>

                    <td className="px-4 py-3 text-right">
                      {lot.reverse_buy === null ? (
                        <span className="text-slate-400">—</span>
                      ) : (
                        <div className="inline-flex flex-col items-end">
                          <div className="flex items-center gap-1 font-mono font-semibold text-sky-700">
                            <ArrowDownLeft className="h-3.5 w-3.5" />
                            <span className="tabular-nums">
                              觸發 {formatPrice(lot.reverse_buy.buy_trigger_price)}
                            </span>
                            <span className="rounded bg-sky-50 px-1.5 py-0.5 text-[10px] text-sky-800">
                              {formatShares(lot.reverse_buy.shares)} 股
                            </span>
                          </div>
                          <div className="tabular-nums mt-0.5 font-mono text-[11px] text-slate-500">
                            止損 {formatPrice(lot.reverse_buy.buy_max_price)} / 限價{" "}
                            {formatPrice(lot.reverse_buy.buy_stop_limit_price)}
                          </div>
                        </div>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
