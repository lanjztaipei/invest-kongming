import { CheckSquare, Download, Square } from "lucide-react";
import { useMemo, useState } from "react";
import type { CalculatorComputeResponse, DecimalString } from "../../types/api";
import {
  buildExportCandidates,
  collectSelectedExportOrders,
} from "../../utils/twsExportMapper";
import { TwsExportModal } from "./TwsExportModal";

export interface ExportSelectionBarProps {
  result: CalculatorComputeResponse;
  currentPrice?: DecimalString | null;
  selectedKeys: ReadonlySet<string>;
  onSelectAll: (keys: string[]) => void;
  onClearSelection: () => void;
  onExportedCsv?: (filename: string, rowCount: number) => void;
}

export function ExportSelectionBar({
  result,
  currentPrice,
  selectedKeys,
  onSelectAll,
  onClearSelection,
  onExportedCsv,
}: ExportSelectionBarProps) {
  const [exportModalOpen, setExportModalOpen] = useState(false);

  const allCandidates = useMemo(() => buildExportCandidates(result), [result]);
  const allKeys = useMemo(
    () => allCandidates.map((item) => item.key),
    [allCandidates],
  );

  const selectedOrders = useMemo(
    () => collectSelectedExportOrders(result, selectedKeys),
    [result, selectedKeys],
  );

  const allSelected =
    allKeys.length > 0 && allKeys.every((key) => selectedKeys.has(key));

  if (allCandidates.length === 0) {
    return null;
  }

  return (
    <>
      <section className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-emerald-200/80 bg-emerald-50/60 px-4 py-3 shadow-2xs sm:px-5">
        <div className="flex flex-wrap items-center gap-3 text-xs">
          <span className="font-bold text-slate-900">
            IBKR TWS BasketTrader 匯出勾選（正規時段 Rth=TRUE）
          </span>
          <span className="text-slate-600">
            已勾選{" "}
            <strong className="tabular-nums font-mono text-emerald-800">
              {selectedOrders.length}
            </strong>{" "}
            筆獨立買單
          </span>
          <button
            type="button"
            onClick={() =>
              allSelected ? onClearSelection() : onSelectAll(allKeys)
            }
            className="inline-flex items-center gap-1 rounded-md border border-emerald-200 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 transition-colors hover:bg-emerald-50"
          >
            {allSelected ? (
              <>
                <Square className="h-3.5 w-3.5 text-slate-400" />
                <span>取消全選</span>
              </>
            ) : (
              <>
                <CheckSquare className="h-3.5 w-3.5 text-emerald-600" />
                <span>全選可掛買單 ({allKeys.length} 筆)</span>
              </>
            )}
          </button>
        </div>

        <button
          type="button"
          disabled={selectedOrders.length === 0}
          onClick={() => setExportModalOpen(true)}
          className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-2 text-xs font-semibold text-white shadow-2xs transition-colors hover:bg-emerald-700 disabled:cursor-not-allowed disabled:opacity-40"
        >
          <Download className="h-4 w-4" />
          <span>匯出 TWS .csv ({selectedOrders.length})</span>
        </button>
      </section>

      <TwsExportModal
        open={exportModalOpen}
        orders={selectedOrders}
        referencePrice={currentPrice || result.dashboard.anchor_price}
        onExported={(filename, rowCount) => {
          onExportedCsv?.(filename, rowCount);
        }}
        onClose={() => setExportModalOpen(false)}
      />
    </>
  );
}
