import Decimal from "decimal.js";
import { AlertCircle, ArrowUpRight, Grid3x3 } from "lucide-react";
import type { FutureGridLevel } from "../../types/api";
import { getFeeDragInfo } from "../../utils/fees";
import {
  formatCurrency,
  formatPercent,
  formatPrice,
  formatShares,
} from "../../utils/format";
import { getFutureGridCandidateKey } from "../../utils/orderMapper";

export interface FutureGridTableProps {
  levels: FutureGridLevel[];
  selectedKeys?: ReadonlySet<string>;
  onToggleKey?: (key: string) => void;
  onToggleKeys?: (keys: string[], checked: boolean) => void;
}

export function FutureGridTable({
  levels,
  selectedKeys,
  onToggleKey,
  onToggleKeys,
}: FutureGridTableProps) {
  const selectableKeys = levels
    .map((level) => getFutureGridCandidateKey(level))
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
            <Grid3x3 className="h-4 w-4 text-sky-600" />
            <span>未來加碼網格表（Future Grid &amp; Reverse Sell Bracket）</span>
          </h3>
          <p className="mt-0.5 text-xs text-slate-500">
            以固定錨點 <code className="font-mono text-slate-700">initial_price</code>{" "}
            依絕對層數展開；買入採 <code className="font-mono text-slate-700">STP_LMT</code>，反向停利採{" "}
            <code className="font-mono text-slate-700">TRAIL</code>
          </p>
        </div>
        <span className="rounded-full bg-slate-100 px-2.5 py-0.5 font-mono text-xs font-semibold text-slate-700">
          {levels.length} 層
        </span>
      </div>

      {levels.length === 0 ? (
        <div className="px-5 py-8 text-center text-sm text-slate-500">
          目前沒有剩餘可排程的未來加碼網格層數
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[980px] border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50/80 text-[11px] font-semibold text-slate-500">
                {selectionEnabled && (
                  <th className="w-10 px-3 py-3 text-center">
                    <input
                      type="checkbox"
                      aria-label="全選未來網格掛單"
                      disabled={selectableKeys.length === 0}
                      checked={allChecked}
                      onChange={(e) =>
                        onToggleKeys?.(selectableKeys, e.target.checked)
                      }
                      className="h-4 w-4 rounded border-slate-300 text-sky-600 focus:ring-sky-500 disabled:opacity-30"
                    />
                  </th>
                )}
                <th className="px-4 py-3">層數</th>
                <th className="px-3 py-3 text-right">買入觸發價</th>
                <th className="px-3 py-3 text-right">追蹤 / 止損 / 限價</th>
                <th className="px-3 py-3 text-right">買入股數</th>
                <th className="px-3 py-3 text-right">累積投入金額</th>
                <th className="px-3 py-3 text-right">反向停利觸發</th>
                <th className="px-3 py-3 text-right">賣出 / 留股</th>
                <th className="px-4 py-3 text-right">單層預估淨利 / 費損 / 池餘</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {levels.map((row) => {
                const isZeroShares = row.buy_shares === 0;
                const candidateKey = getFutureGridCandidateKey(row);
                const isSelected =
                  candidateKey !== null && (selectedKeys?.has(candidateKey) ?? false);
                return (
                  <tr
                    key={row.level}
                    className={`transition-colors ${
                      isSelected
                        ? "bg-sky-50/70"
                        : row.breached
                          ? "bg-amber-50/50 hover:bg-amber-50/80"
                          : isZeroShares
                            ? "bg-slate-50/40 text-slate-400"
                            : "hover:bg-slate-50/70"
                    }`}
                  >
                    {selectionEnabled && (
                      <td className="px-3 py-3 text-center">
                        {candidateKey ? (
                          <input
                            type="checkbox"
                            aria-label={`勾選網格 L${row.level}`}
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
                      <div className="flex items-center gap-1.5">
                        <span className="rounded bg-slate-900 px-2 py-0.5 font-mono text-[11px] font-bold text-white">
                          L{row.level}
                        </span>
                        {row.breached && (
                          <span
                            title="目前市價已低於或等於此層買入觸發價"
                            className="inline-flex items-center gap-0.5 rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800"
                          >
                            <AlertCircle className="h-3 w-3" />
                            已觸及
                          </span>
                        )}
                      </div>
                    </td>

                    <td className="tabular-nums px-3 py-3 text-right font-mono font-semibold text-sky-700">
                      {formatPrice(row.buy_trigger_price)}
                    </td>

                    <td className="px-3 py-3 text-right">
                      <div className="tabular-nums font-mono text-slate-800">
                        {formatPrice(row.buy_max_price)} /{" "}
                        {formatPrice(row.buy_stop_limit_price)}
                      </div>
                      <div className="tabular-nums mt-0.5 font-mono text-[11px] text-slate-400">
                        緩衝 {formatPercent(row.buy_trail_pct)}
                      </div>
                    </td>

                    <td className="tabular-nums px-3 py-3 text-right font-mono">
                      {isZeroShares ? (
                        <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-500">
                          0 股
                        </span>
                      ) : (
                        <span className="font-semibold text-slate-900">
                          {formatShares(row.buy_shares)}
                        </span>
                      )}
                    </td>

                    <td className="tabular-nums px-3 py-3 text-right font-mono font-medium text-indigo-700">
                      <div>{formatCurrency(row.cumulative_investment)}</div>
                      {new Decimal(row.estimated_buy_fee).gt(0) && (
                        <div className="mt-0.5 text-[10px] font-normal text-slate-400">
                          含買費 {formatCurrency(row.estimated_buy_fee)}
                        </div>
                      )}
                    </td>

                    <td className="px-3 py-3 text-right">
                      <div className="inline-flex items-center justify-end gap-1 font-mono font-semibold text-emerald-700">
                        <ArrowUpRight className="h-3.5 w-3.5" />
                        <span className="tabular-nums">
                          {formatPrice(row.reverse_sell.sell_trigger_price)}
                        </span>
                      </div>
                      <div className="tabular-nums mt-0.5 font-mono text-[11px] text-slate-400">
                        TRAIL {formatPercent(row.reverse_sell.sell_trail_pct)}
                      </div>
                    </td>

                    <td className="tabular-nums px-3 py-3 text-right font-mono">
                      <span className="font-semibold text-rose-700">
                        賣 {formatShares(row.reverse_sell.sell_shares)}
                      </span>
                      <span className="mx-1 text-slate-300">/</span>
                      <span
                        className={
                          row.reverse_sell.retain_shares > 0
                            ? "font-semibold text-indigo-700"
                            : "text-slate-500"
                        }
                      >
                        留 {formatShares(row.reverse_sell.retain_shares)}
                      </span>
                    </td>

                    <td className="tabular-nums px-4 py-3 text-right font-mono">
                      {(() => {
                        const roundTripFee = new Decimal(
                          row.estimated_buy_fee,
                        ).plus(row.reverse_sell.estimated_sell_fee);
                        const hasFee = !isZeroShares && roundTripFee.gt(0);
                        const netVal = new Decimal(
                          row.reverse_sell.expected_net_profit,
                        );
                        const dragInfo = getFeeDragInfo(
                          row.reverse_sell.fee_drag_pct,
                          row.reverse_sell.expected_net_profit,
                          roundTripFee.toFixed(2),
                        );
                        return (
                          <>
                            <div className="flex items-center justify-end gap-1.5">
                              <span
                                className={`font-semibold ${
                                  !isZeroShares && netVal.lte(0)
                                    ? "text-rose-700"
                                    : "text-emerald-700"
                                }`}
                              >
                                {formatCurrency(
                                  row.reverse_sell.expected_net_profit,
                                  { signed: true },
                                )}
                              </span>
                              {hasFee && (
                                <span
                                  title={`毛利 ${formatCurrency(row.reverse_sell.expected_profit)} · 買費 ${formatCurrency(row.estimated_buy_fee)} + 賣費 ${formatCurrency(row.reverse_sell.estimated_sell_fee)}`}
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
                              池餘{" "}
                              {formatCurrency(
                                row.reverse_sell.projected_base_pool,
                              )}
                            </div>
                          </>
                        );
                      })()}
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
