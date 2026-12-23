import { AlertCircle, Loader2 } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  computeStrategy,
  fetchCachedMarketData,
  fetchHolding,
  fetchMarketData,
  getErrorMessage,
  upsertHolding,
} from "../api";
import { FutureGridTable } from "../components/calculator/FutureGridTable";
import { GridLadderChart } from "../components/calculator/GridLadderChart";
import { HoldingsOrdersTable } from "../components/calculator/HoldingsOrdersTable";
import { KpiSummaryCards } from "../components/calculator/KpiSummaryCards";
import { QueueSelectionBar } from "../components/calculator/QueueSelectionBar";
import { StrategyParamsForm } from "../components/calculator/StrategyParamsForm";
import { SymbolMarketBar } from "../components/calculator/SymbolMarketBar";
import { useApp } from "../context/useApp";
import type {
  CalculatorComputeResponse,
  HoldingResponse,
  LotInput,
  MarketDataResponse,
} from "../types/api";
import {
  applyMarketDataToHoldingForm,
  buildComputeRequest,
  DEFAULT_CALCULATOR_FORM,
  pctInputToRatio,
  suggestParamsFromAtr,
  type CalculatorFormState,
} from "../utils/calculatorForm";

export function CalculatorPage() {
  const {
    symbols,
    activeSymbol,
    setActiveSymbol,
    setActiveTab,
    sessionVersion,
    bootstrapLoading,
    refreshSymbols,
    refreshOrderBadge,
    notify,
  } = useApp();

  const [form, setForm] = useState<CalculatorFormState>(
    DEFAULT_CALCULATOR_FORM,
  );
  const [loadedHolding, setLoadedHolding] = useState<HoldingResponse | null>(
    null,
  );
  const [simulateNewMode, setSimulateNewMode] = useState(false);

  const [marketData, setMarketData] = useState<MarketDataResponse | null>(null);
  const [marketLoading, setMarketLoading] = useState(false);
  const [marketError, setMarketError] = useState<string | null>(null);

  const [result, setResult] = useState<CalculatorComputeResponse | null>(null);
  const [selectedOrderKeys, setSelectedOrderKeys] = useState<Set<string>>(
    () => new Set(),
  );
  const [computing, setComputing] = useState(false);
  const [computeError, setComputeError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const computeAbortRef = useRef<AbortController | null>(null);
  const marketAbortRef = useRef<AbortController | null>(null);

  const savedLots = useMemo<LotInput[]>(
    () =>
      (loadedHolding?.lots ?? []).map((lot) => ({
        id: lot.id,
        type: lot.type,
        price: lot.price,
        shares: lot.shares,
        buy_fee: lot.buy_fee,
        filled_at: lot.filled_at,
        note: lot.note,
      })),
    [loadedHolding],
  );

  // Load saved holding (and optional cached market reference) when activeSymbol changes
  useEffect(() => {
    if (bootstrapLoading) {
      return;
    }
    if (!activeSymbol || !symbols.includes(activeSymbol)) {
      return;
    }

    let cancelled = false;
    const controller = new AbortController();

    async function loadSavedHolding(sym: string) {
      try {
        const [holding, cachedMarket] = await Promise.all([
          fetchHolding(sym, controller.signal),
          fetchCachedMarketData(sym, { signal: controller.signal }).catch(
            (err) => {
              if (err instanceof DOMException && err.name === "AbortError") {
                throw err;
              }
              return null;
            },
          ),
        ]);
        if (cancelled) {
          return;
        }
        setLoadedHolding(holding);
        setSimulateNewMode(false);
        setMarketData((prev) => {
          if (cachedMarket) {
            return cachedMarket;
          }
          return prev?.symbol === holding.symbol ? prev : null;
        });
        setMarketError(null);
        setForm(applyMarketDataToHoldingForm(holding, cachedMarket));
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") {
          return;
        }
        if (!cancelled) {
          notify("error", `無法載入 ${sym} 持股設定`, getErrorMessage(err));
        }
      }
    }

    void loadSavedHolding(activeSymbol);
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [activeSymbol, symbols, sessionVersion, bootstrapLoading, notify]);

  const executeCompute = useCallback(
    async (
      currentForm: CalculatorFormState,
      currentLots: LotInput[],
      newMode: boolean,
    ) => {
      const { request, error } = buildComputeRequest(
        currentForm,
        currentLots,
        newMode,
      );
      if (error || !request) {
        setComputeError(error);
        return;
      }

      computeAbortRef.current?.abort();
      const controller = new AbortController();
      computeAbortRef.current = controller;

      setComputing(true);
      setComputeError(null);
      try {
        const res = await computeStrategy(request, controller.signal);
        if (!controller.signal.aborted) {
          setResult(res);
          setSelectedOrderKeys((prev) => {
            if (prev.size === 0) return prev;
            const nextValid = new Set<string>();
            if (
              res.mode === "new" &&
              res.holdings.some((lot) => lot.type === "base" && lot.shares >= 1)
            ) {
              nextValid.add("initial-base");
            }
            res.future_grid.forEach((lvl) => {
              if (lvl.buy_shares >= 1) {
                nextValid.add(`future-grid-L${lvl.level}`);
              }
            });
            const pruned = new Set<string>();
            prev.forEach((key) => {
              if (nextValid.has(key)) pruned.add(key);
            });
            return pruned;
          });
        }
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") {
          return;
        }
        if (!controller.signal.aborted) {
          setComputeError(getErrorMessage(err, "策略試算失敗"));
        }
      } finally {
        if (!controller.signal.aborted) {
          setComputing(false);
        }
      }
    },
    [],
  );

  // Debounced auto-compute on parameter changes
  useEffect(() => {
    if (bootstrapLoading) {
      return;
    }
    const timer = window.setTimeout(() => {
      void executeCompute(form, savedLots, simulateNewMode);
    }, 260);
    return () => window.clearTimeout(timer);
  }, [form, savedLots, simulateNewMode, bootstrapLoading, executeCompute]);

  useEffect(() => {
    return () => {
      computeAbortRef.current?.abort();
      marketAbortRef.current?.abort();
    };
  }, []);

  const handleFormChange = useCallback((patch: Partial<CalculatorFormState>) => {
    setForm((prev) => ({ ...prev, ...patch }));
  }, []);

  const handleApplyAtrSuggestion = useCallback(
    (atr14Pct: string, atr50Pct: string) => {
      const suggestion = suggestParamsFromAtr(atr14Pct, atr50Pct);
      if (!suggestion) {
        notify("error", "無法套用 ATR 建議值", "參考波動率數值無效");
        return;
      }
      setForm((prev) => ({ ...prev, ...suggestion }));
      notify(
        "success",
        "已依參考 ATR 帶入建議百分比",
        `間隔 ${suggestion.grid_step_pct_input}% · 追蹤 ${suggestion.trail_buffer_pct_input}% · 滑點 ${suggestion.stop_limit_slippage_pct_input}% · 最大深度 ${suggestion.max_depth_pct_input}%`,
      );
    },
    [notify],
  );

  const handleSelectSavedSymbol = useCallback(
    (sym: string) => {
      if (sym === activeSymbol && loadedHolding?.symbol === sym) {
        const matchingMarket = marketData?.symbol === sym ? marketData : null;
        setForm(applyMarketDataToHoldingForm(loadedHolding, matchingMarket));
        setSimulateNewMode(false);
        return;
      }
      setActiveSymbol(sym);
    },
    [activeSymbol, loadedHolding, marketData, setActiveSymbol],
  );

  const handleLookupSymbol = useCallback(
    async (rawSymbol: string) => {
      const sym = rawSymbol.trim().toUpperCase();
      if (!sym) {
        return;
      }

      marketAbortRef.current?.abort();
      const controller = new AbortController();
      marketAbortRef.current = controller;

      setMarketLoading(true);
      setMarketError(null);

      try {
        const isSaved = symbols.includes(sym);
        let targetHolding: HoldingResponse | null =
          loadedHolding?.symbol === sym ? loadedHolding : null;

        if (isSaved && !targetHolding) {
          targetHolding = await fetchHolding(sym, controller.signal);
          setLoadedHolding(targetHolding);
          setActiveSymbol(sym);
          setSimulateNewMode(false);
        } else if (!isSaved) {
          setLoadedHolding(null);
          setActiveSymbol(sym);
          setSimulateNewMode(false);
        }

        const market = await fetchMarketData(sym, {
          signal: controller.signal,
        });
        if (controller.signal.aborted) {
          return;
        }

        setMarketData(market);

        if (targetHolding) {
          setForm(applyMarketDataToHoldingForm(targetHolding, market));
        } else {
          setForm((prev) => ({
            ...prev,
            symbol: market.symbol,
            initial_price: market.close,
            current_price: market.close,
          }));
        }

        const fallbackHit = market.warnings.some(
          (w) => w.code === "DEMO_SNAPSHOT_FALLBACK",
        );
        notify(
          fallbackHit ? "warning" : "success",
          fallbackHit
            ? `${market.symbol} 已啟用 Demo 歷史快照降級`
            : `已載入 ${market.symbol} 參考行情與 ATR`,
          `交易日 ${market.trading_date} · 收盤 $${market.close}（可點擊「依 ATR 一鍵帶入建議值」）`,
        );
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") {
          return;
        }
        const message = getErrorMessage(err, `無法抓取 ${sym} 行情資料`);
        setMarketError(message);
        notify("error", `抓取 ${sym} 行情失敗`, message);
      } finally {
        if (!controller.signal.aborted) {
          setMarketLoading(false);
        }
      }
    },
    [symbols, loadedHolding, setActiveSymbol, notify],
  );

  const handleSaveParams = useCallback(async () => {
    const sym = form.symbol.trim().toUpperCase();
    const baseRatio = pctInputToRatio(form.base_ratio_pct);
    const gridStepPct = pctInputToRatio(form.grid_step_pct_input);
    const trailBufferPct = pctInputToRatio(form.trail_buffer_pct_input);
    const stopLimitSlippagePct = pctInputToRatio(
      form.stop_limit_slippage_pct_input,
    );
    const maxDepthPct = pctInputToRatio(form.max_depth_pct_input);

    if (
      !sym ||
      !baseRatio ||
      !gridStepPct ||
      !trailBufferPct ||
      !stopLimitSlippagePct ||
      !maxDepthPct
    ) {
      notify("error", "參數不完整", "請確認代號、底倉比例與各項百分比為有效數值");
      return;
    }

    const feeRatePct =
      form.fee_preset === "zero"
        ? "0.000000"
        : (pctInputToRatio(form.fee_rate_pct_input || "0") ?? "0.000000");
    const trimmedMaxPct = form.fee_max_pct_input.trim();
    const feeMaxPct =
      form.fee_preset === "zero" || trimmedMaxPct === ""
        ? null
        : pctInputToRatio(trimmedMaxPct);

    setSaving(true);
    try {
      const updated = await upsertHolding(sym, {
        budget: form.budget.trim(),
        initial_price: form.initial_price.trim(),
        base_ratio: baseRatio,
        grid_step_pct: gridStepPct,
        trail_buffer_pct: trailBufferPct,
        stop_limit_slippage_pct: stopLimitSlippagePct,
        max_depth_pct: maxDepthPct,
        fee_preset: form.fee_preset,
        ...(form.fee_preset !== "zero"
          ? {
              fee_per_share: form.fee_per_share.trim() || "0",
              fee_rate_pct: feeRatePct,
              fee_min: form.fee_min.trim() || "0",
              fee_max_pct: feeMaxPct,
            }
          : {}),
      });

      setLoadedHolding(updated);
      setSimulateNewMode(false);
      await refreshSymbols(updated.symbol);
      notify(
        "success",
        `已儲存 ${updated.symbol} 策略參數`,
        `目前共 ${updated.lots.length} 筆持股明細`,
      );
    } catch (err) {
      notify("error", `儲存 ${sym} 失敗`, getErrorMessage(err));
    } finally {
      setSaving(false);
    }
  }, [form, refreshSymbols, notify]);

  const handleToggleOrderKey = useCallback((key: string) => {
    setSelectedOrderKeys((prev) => {
      const next = new Set(prev);
      if (next.has(key)) {
        next.delete(key);
      } else {
        next.add(key);
      }
      return next;
    });
  }, []);

  const handleToggleOrderKeys = useCallback((keys: string[], checked: boolean) => {
    setSelectedOrderKeys((prev) => {
      const next = new Set(prev);
      for (const key of keys) {
        if (checked) {
          next.add(key);
        } else {
          next.delete(key);
        }
      }
      return next;
    });
  }, []);

  const handleOrdersQueued = useCallback(
    async (count: number) => {
      await refreshOrderBadge();
      notify(
        "success",
        `已加入 ${count} 筆買單至審查佇列`,
        "已為您切換至「下單審查佇列」進行覆核與管理。",
      );
      setActiveTab("orders");
    },
    [refreshOrderBadge, notify, setActiveTab],
  );

  const isSavedSymbol = symbols.includes(form.symbol.trim().toUpperCase());

  return (
    <div className="space-y-5">
      {/* Top Bar: Ticker Selector & Optional Market Reference */}
      <SymbolMarketBar
        savedSymbols={symbols}
        activeSymbol={form.symbol}
        marketData={marketData}
        marketLoading={marketLoading}
        marketError={marketError}
        onSelectSavedSymbol={handleSelectSavedSymbol}
        onLookupSymbol={(sym) => {
          void handleLookupSymbol(sym);
        }}
        onApplyAtrSuggestion={handleApplyAtrSuggestion}
      />

      {/* Main Split Workspace */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {/* Left: Parameters Form */}
        <div className="lg:col-span-4 xl:col-span-3">
          <StrategyParamsForm
            form={form}
            savedLotsCount={savedLots.length}
            isSavedSymbol={isSavedSymbol}
            simulateNewMode={simulateNewMode}
            computing={computing}
            saving={saving}
            onChange={handleFormChange}
            onToggleSimulateNewMode={setSimulateNewMode}
            onComputeNow={() => {
              void executeCompute(form, savedLots, simulateNewMode);
            }}
            onSaveParams={() => {
              void handleSaveParams();
            }}
          />
        </div>

        {/* Right: KPIs, Recharts, and Buy Grid Tables */}
        <div className="space-y-5 lg:col-span-8 xl:col-span-9">
          {computeError && (
            <div
              role="alert"
              className="flex items-start gap-2.5 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-900"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
              <span>{computeError}</span>
            </div>
          )}

          {result ? (
            <>
              <KpiSummaryCards result={result} />
              <GridLadderChart
                result={result}
                currentPrice={form.current_price.trim() || null}
              />
              <QueueSelectionBar
                result={result}
                currentPrice={form.current_price.trim() || null}
                selectedKeys={selectedOrderKeys}
                onSelectAll={(keys) => setSelectedOrderKeys(new Set(keys))}
                onClearSelection={() => setSelectedOrderKeys(new Set())}
                onQueued={(count) => {
                  void handleOrdersQueued(count);
                }}
                onExportedCsv={(filename, rowCount) => {
                  notify(
                    "success",
                    `已下載 ${filename}`,
                    `共匯出 ${rowCount} 筆買單，請於 IBKR TWS BasketTrader 匯入並逐筆核對後再手動傳遞。`,
                  );
                }}
              />
              <HoldingsOrdersTable
                holdings={result.holdings}
                mode={result.mode}
                selectedKeys={selectedOrderKeys}
                onToggleKey={handleToggleOrderKey}
                onToggleKeys={handleToggleOrderKeys}
              />
              <FutureGridTable
                levels={result.future_grid}
                selectedKeys={selectedOrderKeys}
                onToggleKey={handleToggleOrderKey}
                onToggleKeys={handleToggleOrderKeys}
              />
            </>
          ) : (
            <div className="flex min-h-[320px] flex-col items-center justify-center rounded-2xl border border-slate-200 bg-white p-8 text-center shadow-2xs">
              {computing || bootstrapLoading ? (
                <>
                  <Loader2 className="h-7 w-7 animate-spin text-sky-600" />
                  <p className="mt-3 text-sm font-medium text-slate-600">
                    正在載入持股與試算分批接刀策略…
                  </p>
                </>
              ) : (
                <p className="text-sm text-slate-500">
                  請於左側調整參數或點擊「立即試算」檢視策略儀表板
                </p>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
