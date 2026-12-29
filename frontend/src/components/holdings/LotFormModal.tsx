import Decimal from "decimal.js";
import { AlertTriangle, X } from "lucide-react";
import { useEffect, useMemo, useState, type FormEvent } from "react";
import { addHoldingLot, getErrorMessage, updateHoldingLot } from "../../api";
import type {
  FeeSchedule,
  HoldingResponse,
  LotType,
  StoredLot,
} from "../../types/api";
import { estimateOrderFee } from "../../utils/fees";
import { formatCurrency } from "../../utils/format";

export interface LotFormModalProps {
  open: boolean;
  symbol: string;
  mode: "create" | "edit";
  initialLot: StoredLot | null;
  hasOtherBaseLot: boolean;
  feeSchedule: FeeSchedule;
  onSaved: (holding: HoldingResponse, isCreate: boolean) => void;
  onClose: () => void;
}

export function LotFormModal({
  open,
  symbol,
  mode,
  initialLot,
  hasOtherBaseLot,
  feeSchedule,
  onSaved,
  onClose,
}: LotFormModalProps) {
  const [lotType, setLotType] = useState<LotType>("grid");
  const [price, setPrice] = useState("");
  const [shares, setShares] = useState("");
  const [buyFee, setBuyFee] = useState("0.00");
  const [buyFeeTouched, setBuyFeeTouched] = useState(false);
  const [filledAt, setFilledAt] = useState("");
  const [note, setNote] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setError(null);
    if (mode === "edit" && initialLot) {
      setLotType(initialLot.type);
      setPrice(initialLot.price);
      setShares(String(initialLot.shares));
      setBuyFee(initialLot.buy_fee);
      setBuyFeeTouched(true);
      setFilledAt(initialLot.filled_at ?? "");
      setNote(initialLot.note ?? "");
    } else {
      setLotType(hasOtherBaseLot ? "grid" : "base");
      setPrice("");
      setShares("");
      setBuyFee("0.00");
      setBuyFeeTouched(false);
      setFilledAt(new Date().toISOString().slice(0, 10));
      setNote("");
    }
  }, [open, mode, initialLot, hasOtherBaseLot]);

  const estimatedBuyFee = useMemo(() => {
    const parsedShares = Number(shares.trim());
    if (!Number.isInteger(parsedShares) || parsedShares < 1) {
      return "0.00";
    }
    return estimateOrderFee(parsedShares, price.trim(), feeSchedule);
  }, [price, shares, feeSchedule]);

  useEffect(() => {
    if (open && mode === "create" && !buyFeeTouched) {
      setBuyFee(estimatedBuyFee);
    }
  }, [open, mode, buyFeeTouched, estimatedBuyFee]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !submitting) {
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, submitting, onClose]);

  const totalCost = useMemo(() => {
    try {
      const p = new Decimal(price.trim());
      const s = Number(shares.trim());
      if (p.gt(0) && Number.isInteger(s) && s >= 1) {
        return p.times(s).toFixed(2);
      }
      return null;
    } catch {
      return null;
    }
  }, [price, shares]);

  if (!open) {
    return null;
  }

  const baseConflictWarning = lotType === "base" && hasOtherBaseLot;

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);

    const parsedShares = Number(shares.trim());
    if (!/^\d+$/.test(shares.trim()) || !Number.isSafeInteger(parsedShares) || parsedShares < 1) {
      setError("股數必須為 >= 1 的整數");
      return;
    }

    const trimmedFee = buyFee.trim() || "0";
    try {
      const feeDec = new Decimal(trimmedFee);
      if (!feeDec.isFinite() || feeDec.lt(0)) {
        setError("買入手續費必須為大於或等於 0 的數值");
        return;
      }
    } catch {
      setError("買入手續費須為合法數值");
      return;
    }

    setSubmitting(true);
    try {
      const payload = {
        type: lotType,
        price: price.trim(),
        shares: parsedShares,
        buy_fee: trimmedFee,
        filled_at: filledAt.trim() || null,
        note: note.trim() || null,
      };
      if (mode === "create") {
        const res = await addHoldingLot(symbol, payload);
        onSaved(res.holding, true);
      } else if (initialLot) {
        const updated = await updateHoldingLot(symbol, initialLot.id, payload);
        onSaved(updated, false);
      }
    } catch (err) {
      setError(getErrorMessage(err, "儲存持股失敗"));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="lot-form-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4 backdrop-blur-[2px]"
      onClick={() => {
        if (!submitting) onClose();
      }}
    >
      <div
        className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-6 shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3 border-b border-slate-100 pb-3.5">
          <div>
            <h2 id="lot-form-title" className="text-base font-bold text-slate-900">
              {mode === "create"
                ? `新增 ${symbol} 持股（Add Lot）`
                : `編輯 ${symbol} 持股明細`}
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              每一標的最多僅允許一筆 <code className="font-mono">base</code> 底倉
            </p>
          </div>
          <button
            type="button"
            disabled={submitting}
            onClick={onClose}
            aria-label="關閉對話框"
            className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={(e) => void handleSubmit(e)} className="mt-4 space-y-4">
          {/* Lot Type */}
          <div>
            <span className="block text-xs font-medium text-slate-700">
              部位類型 <span className="font-mono text-[10px] text-slate-400">type</span>
            </span>
            <div className="mt-1.5 grid grid-cols-2 gap-2">
              {(["grid", "base"] as const).map((option) => {
                const selected = lotType === option;
                return (
                  <button
                    key={option}
                    type="button"
                    onClick={() => setLotType(option)}
                    className={`rounded-xl border px-3 py-2 text-left text-xs transition-all ${
                      selected
                        ? "border-slate-900 bg-slate-900 text-white shadow-2xs"
                        : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-white"
                    }`}
                  >
                    <div className="font-mono font-bold uppercase">{option}</div>
                    <div
                      className={`mt-0.5 text-[11px] ${
                        selected ? "text-slate-300" : "text-slate-500"
                      }`}
                    >
                      {option === "grid"
                        ? "接刀網格部位（計入已用層數）"
                        : "核心底倉（每標的限 1 筆）"}
                    </div>
                  </button>
                );
              })}
            </div>
            {baseConflictWarning && (
              <p className="mt-2 flex items-center gap-1.5 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
                <AlertTriangle className="h-4 w-4 shrink-0 text-amber-600" />
                <span>
                  此標的已存在其他底倉（base lot），送出將觸發 409 BASE_LOT_EXISTS。
                </span>
              </p>
            )}
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label
                htmlFor="lot-price"
                className="block text-xs font-medium text-slate-700"
              >
                成交價 ($)
              </label>
              <input
                id="lot-price"
                type="number"
                step="0.01"
                required
                value={price}
                onChange={(e) => setPrice(e.target.value)}
                placeholder="225.00"
                className="tabular-nums mt-1 w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 font-mono text-sm text-slate-900 focus:border-sky-500 focus:bg-white focus:outline-none"
              />
            </div>

            <div>
              <label
                htmlFor="lot-shares"
                className="block text-xs font-medium text-slate-700"
              >
                成交股數
              </label>
              <input
                id="lot-shares"
                type="number"
                step="1"
                min="1"
                required
                value={shares}
                onChange={(e) => setShares(e.target.value)}
                placeholder="10"
                className="tabular-nums mt-1 w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 font-mono text-sm text-slate-900 focus:border-sky-500 focus:bg-white focus:outline-none"
              />
            </div>
          </div>

          <div>
            <div className="flex items-center justify-between gap-2">
              <label
                htmlFor="lot-buy-fee"
                className="block text-xs font-medium text-slate-700"
              >
                買入手續費 ($){" "}
                <span className="font-mono text-[10px] text-slate-400">
                  buy_fee
                </span>
              </label>
              <button
                type="button"
                onClick={() => {
                  setBuyFee(estimatedBuyFee);
                  setBuyFeeTouched(false);
                }}
                className="text-[11px] font-medium text-sky-700 hover:underline"
              >
                套用預估 ({formatCurrency(estimatedBuyFee)})
              </button>
            </div>
            <input
              id="lot-buy-fee"
              type="number"
              step="0.01"
              min="0"
              value={buyFee}
              onChange={(e) => {
                setBuyFee(e.target.value);
                setBuyFeeTouched(true);
              }}
              placeholder="0.00"
              className="tabular-nums mt-1 w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 font-mono text-sm text-slate-900 focus:border-sky-500 focus:bg-white focus:outline-none"
            />
            <p className="mt-1 text-[11px] text-slate-500">
              預設依標的費率自動預估，可直接改填券商對帳單實際金額（將自預算扣除以計算剩餘現金）
            </p>
          </div>

          {totalCost && (
            <div className="flex items-center justify-between rounded-xl bg-slate-50 px-3.5 py-2 text-xs">
              <span className="text-slate-500">本筆投入成本（含買入費）</span>
              <span className="tabular-nums font-mono font-semibold text-slate-900">
                {formatCurrency(totalCost)}
                {new Decimal(buyFee.trim() || "0").gt(0) && (
                  <span className="ml-1.5 text-[11px] font-normal text-slate-500">
                    + {formatCurrency(buyFee.trim() || "0")} 費
                  </span>
                )}
              </span>
            </div>
          )}

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label
                htmlFor="lot-filled-at"
                className="block text-xs font-medium text-slate-700"
              >
                成交日期（選填）
              </label>
              <input
                id="lot-filled-at"
                type="date"
                value={filledAt}
                onChange={(e) => setFilledAt(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 font-mono text-xs text-slate-900 focus:border-sky-500 focus:bg-white focus:outline-none"
              />
            </div>
            <div>
              <label
                htmlFor="lot-note"
                className="block text-xs font-medium text-slate-700"
              >
                備註（選填）
              </label>
              <input
                id="lot-note"
                type="text"
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder="例如 第 3 層加碼"
                className="mt-1 w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs text-slate-900 focus:border-sky-500 focus:bg-white focus:outline-none"
              />
            </div>
          </div>

          {error && (
            <div
              role="alert"
              className="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-900"
            >
              {error}
            </div>
          )}

          <div className="flex items-center justify-end gap-2.5 border-t border-slate-100 pt-4">
            <button
              type="button"
              disabled={submitting}
              onClick={onClose}
              className="rounded-lg border border-slate-200 bg-white px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              取消
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white shadow-2xs hover:bg-slate-800 disabled:opacity-50"
            >
              {submitting
                ? "儲存中…"
                : mode === "create"
                  ? "新增持股"
                  : "儲存變更"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
