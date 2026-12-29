import Decimal from "decimal.js";
import { Layers } from "lucide-react";
import type { ComputedLot, StrategyMode } from "../../types/api";
import {
  formatCurrency,
  formatPrice,
  formatShares,
} from "../../utils/format";
import { getHoldingCandidateKey } from "../../utils/twsExportMapper";

export interface HoldingsLotsTableProps {
  holdings: ComputedLot[];
  mode: StrategyMode;
  selectedKeys?: ReadonlySet<string>;
  onToggleKey?: (key: string) => void;
  onToggleKeys?: (keys: string[], checked: boolean) => void;
}

export function HoldingsLotsTable({
  holdings,
  mode,
  selectedKeys,
  onToggleKey,
  onToggleKeys,
}: HoldingsLotsTableProps) {
  const selectableKeys = holdings
    .map((lot) => getHoldingCandidateKey(lot, mode))
    .filter((key): key is string => key !== null);
  const selectionEnabled =
    selectedKeys !== undefined &&
    onToggleKey !== undefined &&
    selectableKeys.length > 0;
  const allChecked =
    selectionEnabled &&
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
                : "既有持股明細（Existing Position Lots）"}
            </span>
          </h3>
          <p className="mt-0.5 text-xs text-slate-500">
            {mode === "new"
              ? "新建倉模式可勾選初始底倉限價買單（LMT），與下方分批接刀買單一併匯出 TWS Basket .csv"
              : "已成交之底倉與網格部位用於追蹤已用層數與剩餘可用預算（純接刀買入規劃，不自動掛停利單）"}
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
          <table className="w-full min-w-[640px] border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50/80 text-[11px] font-semibold text-slate-500">
                {selectionEnabled && (
                  <th className="w-10 px-3 py-3 text-center">
                    <input
                      type="checkbox"
                      aria-label="全選初始底倉買單"
                      checked={allChecked}
                      onChange={(e) =>
                        onToggleKeys?.(selectableKeys, e.target.checked)
                      }
                      className="h-4 w-4 rounded border-slate-300 text-sky-600 focus:ring-sky-500"
                    />
                  </th>
                )}
                <th className="px-4 py-3">類型 / 備註</th>
                <th className="px-3 py-3 text-right">成交價</th>
                <th className="px-3 py-3 text-right">持股數</th>
                <th className="px-3 py-3 text-right">投入成本</th>
                <th className="px-4 py-3 text-right">買入手續費</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {holdings.map((lot, idx) => {
                const cost = new Decimal(lot.price).times(lot.shares).toFixed(2);
                const isBase = lot.type === "base";
                const candidateKey = getHoldingCandidateKey(lot, mode);
                const isSelected =
                  candidateKey !== null &&
                  (selectedKeys?.has(candidateKey) ?? false);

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
                      {formatCurrency(cost)}
                    </td>

                    <td className="tabular-nums px-4 py-3 text-right font-mono text-slate-500">
                      {formatCurrency(lot.buy_fee)}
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
