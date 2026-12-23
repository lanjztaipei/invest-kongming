import {
  AlertTriangle,
  Database,
  Download,
  Search,
  Sparkles,
  Wand2,
} from "lucide-react";
import { useState, type FormEvent } from "react";
import type { MarketDataResponse } from "../../types/api";
import { formatPercent, formatPrice } from "../../utils/format";

export interface SymbolMarketBarProps {
  savedSymbols: string[];
  activeSymbol: string;
  marketData: MarketDataResponse | null;
  marketLoading: boolean;
  marketError: string | null;
  onSelectSavedSymbol: (symbol: string) => void;
  onLookupSymbol: (symbol: string) => void;
  onApplyAtrSuggestion: (atr14Pct: string, atr50Pct: string) => void;
}

export function SymbolMarketBar({
  savedSymbols,
  activeSymbol,
  marketData,
  marketLoading,
  marketError,
  onSelectSavedSymbol,
  onLookupSymbol,
  onApplyAtrSuggestion,
}: SymbolMarketBarProps) {
  const [inputSymbol, setInputSymbol] = useState(activeSymbol);
  const [lastSyncedSymbol, setLastSyncedSymbol] = useState(activeSymbol);

  if (activeSymbol !== lastSyncedSymbol) {
    setLastSyncedSymbol(activeSymbol);
    setInputSymbol(activeSymbol);
  }

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    const cleaned = inputSymbol.trim().toUpperCase();
    if (!cleaned) {
      return;
    }
    onLookupSymbol(cleaned);
  };

  const hasFallbackWarning =
    marketData?.warnings.some((w) => w.code === "DEMO_SNAPSHOT_FALLBACK") ??
    false;

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-4 shadow-2xs sm:p-5">
      <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
        {/* Saved Holdings Quick Switcher */}
        <div className="space-y-1.5">
          <div className="flex items-center gap-2 text-xs font-semibold tracking-wide text-slate-500 uppercase">
            <span>已存持股快選</span>
            <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-slate-600">
              {savedSymbols.length}
            </span>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {savedSymbols.length === 0 ? (
              <span className="text-xs text-slate-400">
                尚無已儲存標的，可直接輸入美股代號與百分比參數試算
              </span>
            ) : (
              savedSymbols.map((sym) => {
                const isSelected = sym === activeSymbol.toUpperCase();
                return (
                  <button
                    key={sym}
                    type="button"
                    onClick={() => onSelectSavedSymbol(sym)}
                    className={`rounded-lg border px-3 py-1.5 font-mono text-xs font-semibold transition-all ${
                      isSelected
                        ? "border-slate-900 bg-slate-900 text-white shadow-2xs"
                        : "border-slate-200 bg-slate-50 text-slate-700 hover:border-slate-300 hover:bg-white"
                    }`}
                  >
                    {sym}
                  </button>
                );
              })
            )}
          </div>
        </div>

        {/* Ticker Search & Optional Market Reference Fetch */}
        <form
          onSubmit={handleSubmit}
          className="flex flex-wrap items-center gap-2"
        >
          <div className="relative">
            <Search className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              value={inputSymbol}
              onChange={(e) => setInputSymbol(e.target.value.toUpperCase())}
              placeholder="輸入美股代號（如 AAPL）"
              aria-label="美股代號"
              maxLength={10}
              className="w-44 rounded-lg border border-slate-200 bg-slate-50 py-2 pr-3 pl-9 font-mono text-sm font-semibold text-slate-900 uppercase transition-colors placeholder:font-sans placeholder:font-normal placeholder:text-slate-400 placeholder:normal-case focus:border-sky-500 focus:bg-white focus:outline-none sm:w-48"
            />
          </div>
          <button
            type="submit"
            disabled={marketLoading || !inputSymbol.trim()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-3.5 py-2 text-sm font-medium text-white shadow-2xs transition-colors hover:bg-sky-700 disabled:opacity-50"
          >
            <Download
              className={`h-4 w-4 ${marketLoading ? "animate-bounce" : ""}`}
            />
            <span>{marketLoading ? "抓取中…" : "查詢參考行情 / ATR"}</span>
          </button>
        </form>
      </div>

      {/* Optional Read-only Market & ATR Reference Bar */}
      {marketData && (
        <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200/80 bg-slate-50/80 px-4 py-2.5 text-xs">
          <div className="flex flex-wrap items-center gap-x-5 gap-y-1.5">
            <span className="font-mono text-sm font-bold text-slate-900">
              {marketData.symbol}
            </span>
            <span className="text-slate-600">
              收盤交易日：
              <strong className="font-mono font-semibold text-slate-900">
                {marketData.trading_date}
              </strong>
            </span>
            <span className="text-slate-600">
              收盤價：
              <strong className="tabular-nums font-mono font-semibold text-slate-900">
                {formatPrice(marketData.close)}
              </strong>
            </span>
            <span className="text-slate-600">
              參考 ATR14%：
              <strong className="tabular-nums font-mono font-semibold text-sky-700">
                {formatPercent(marketData.atr_14_pct)}
              </strong>
            </span>
            <span className="text-slate-600">
              參考 ATR50%：
              <strong className="tabular-nums font-mono font-semibold text-indigo-700">
                {formatPercent(marketData.atr_50_pct)}
              </strong>
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() =>
                onApplyAtrSuggestion(
                  marketData.atr_14_pct,
                  marketData.atr_50_pct,
                )
              }
              title="依參考 ATR14% / ATR50% 一鍵帶入建議的接刀間隔、追蹤反彈、滑點緩衝與 10 層深度"
              className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-[11px] font-semibold text-indigo-800 transition-colors hover:bg-indigo-100"
            >
              <Wand2 className="h-3.5 w-3.5" />
              <span>依 ATR 一鍵帶入建議值</span>
            </button>

            {hasFallbackWarning ? (
              <span className="inline-flex items-center gap-1 rounded-full border border-amber-200 bg-amber-50 px-2.5 py-0.5 text-[11px] font-semibold text-amber-800">
                <Sparkles className="h-3 w-3" />
                <span>Demo Snapshot Fallback</span>
              </span>
            ) : (
              <span
                className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${
                  marketData.cache_hit
                    ? "border-slate-200 bg-white text-slate-600"
                    : "border-emerald-200 bg-emerald-50 text-emerald-700"
                }`}
              >
                <Database className="h-3 w-3" />
                <span>{marketData.cache_hit ? "ATR Cache Hit" : "Live Fetch"}</span>
              </span>
            )}
          </div>
        </div>
      )}

      {/* Market Warnings (e.g. DEMO_SNAPSHOT_FALLBACK, STALE_MARKET_DATA) */}
      {marketData && marketData.warnings.length > 0 && (
        <div className="mt-3 space-y-2">
          {marketData.warnings.map((warning) => (
            <div
              key={warning.code}
              role="status"
              className="flex items-start gap-2.5 rounded-xl border border-amber-200 bg-amber-50/90 px-3.5 py-2.5 text-xs text-amber-900"
            >
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
              <div>
                <span className="font-mono font-semibold">{warning.code}</span>
                <span className="mx-1.5 text-amber-400">·</span>
                <span>{warning.message}</span>
              </div>
            </div>
          ))}
        </div>
      )}

      {marketError && (
        <div
          role="alert"
          className="mt-3 flex items-start gap-2.5 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-900"
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
          <span>{marketError}</span>
        </div>
      )}
    </section>
  );
}
