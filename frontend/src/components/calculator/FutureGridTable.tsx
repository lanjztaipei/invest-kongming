import Decimal from "decimal.js";
import { AlertCircle, Grid3x3 } from "lucide-react";
import type { FutureGridLevel } from "../../types/api";
import {
  formatCurrency,
  formatPercent,
  formatPrice,
  formatShares,
} from "../../utils/format";
import { getFutureGridCandidateKey } from "../../utils/twsExportMapper";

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
            <span>未來分批接刀買單表（Future Buy Grid）</span>
          </h3>
          <p className="mt-0.5 text-xs text-slate-500">
            以固定錨點 <code className="font-mono text-slate-700">initial_price</code>{" "}
            依絕對層數展開，對應 TWS 可調整止損追蹤買單（<code className="font-mono text-slate-700">STP_LMT → TRAIL LIMIT</code>，正規交易時段 RTH）
          </p>
        </div>
        <span className="rounded-full bg-slate-100 px-2.5 py-0.5 font-mono text-xs font-semibold text-slate-700">
          {levels.length} 層
        </span>
      </div>

      {levels.length === 0 ? (
        <div className="px-5 py-8 text-center text-sm text-slate-500">
          目前沒有剩餘可排程的未來接刀買單層數
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[760px] border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50/80 text-[11px] font-semibold text-slate-500">
                {selectionEnabled && (
                  <th className="w-10 px-3 py-3 text-center">
                    <input
                      type="checkbox"
                      aria-label="全選未來接刀買單"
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
                <th className="px-3 py-3 text-right">觸發價 Trigger</th>
                <th className="px-3 py-3 text-right">追蹤反彈 %</th>
                <th className="px-3 py-3 text-right">最高買價 / 止損價</th>
                <th className="px-3 py-3 text-right">止損限價 Limit</th>
                <th className="px-3 py-3 text-right">買入股數</th>
                <th className="px-3 py-3 text-right">預估買入費</th>
                <th className="px-4 py-3 text-right">累積投入金額</th>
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

                    <td className="tabular-nums px-3 py-3 text-right font-mono text-slate-600">
                      {formatPercent(row.buy_trail_pct)}
                    </td>

                    <td className="tabular-nums px-3 py-3 text-right font-mono text-slate-800">
                      {formatPrice(row.buy_max_price)}
                    </td>

                    <td className="tabular-nums px-3 py-3 text-right font-mono text-slate-700">
                      {formatPrice(row.buy_stop_limit_price)}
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

                    <td className="tabular-nums px-3 py-3 text-right font-mono text-slate-500">
                      {new Decimal(row.estimated_buy_fee).gt(0)
                        ? formatCurrency(row.estimated_buy_fee)
                        : "—"}
                    </td>

                    <td className="tabular-nums px-4 py-3 text-right font-mono font-medium text-indigo-700">
                      {formatCurrency(row.cumulative_investment)}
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
