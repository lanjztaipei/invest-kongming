import { Calculator, Save } from "lucide-react";
import type { FeePreset } from "../../types/api";
import {
  feePresetPatch,
  type CalculatorFormState,
} from "../../utils/calculatorForm";
import { FEE_PRESET_MAP, FEE_PRESET_OPTIONS } from "../../utils/fees";

export interface StrategyParamsFormProps {
  form: CalculatorFormState;
  savedLotsCount: number;
  isSavedSymbol: boolean;
  simulateNewMode: boolean;
  computing: boolean;
  saving: boolean;
  onChange: (patch: Partial<CalculatorFormState>) => void;
  onToggleSimulateNewMode: (next: boolean) => void;
  onComputeNow: () => void;
  onSaveParams: () => void;
}

interface NumberInputProps {
  id: string;
  label: string;
  specKey: string;
  value: string;
  onChange: (val: string) => void;
  prefix?: string;
  suffix?: string;
  step?: string;
  placeholder?: string;
  helper?: string;
}

function NumberInput({
  id,
  label,
  specKey,
  value,
  onChange,
  prefix,
  suffix,
  step = "any",
  placeholder,
  helper,
}: NumberInputProps) {
  return (
    <div>
      <label
        htmlFor={id}
        className="flex items-baseline justify-between gap-1 text-xs font-medium text-slate-700"
      >
        <span>{label}</span>
        <span className="font-mono text-[10px] text-slate-400">{specKey}</span>
      </label>
      <div className="relative mt-1">
        {prefix && (
          <span className="pointer-events-none absolute top-1/2 left-2.5 -translate-y-1/2 font-mono text-xs text-slate-400">
            {prefix}
          </span>
        )}
        <input
          id={id}
          type="number"
          inputMode="decimal"
          step={step}
          value={value}
          placeholder={placeholder}
          onChange={(e) => onChange(e.target.value)}
          className={`tabular-nums w-full rounded-lg border border-slate-200 bg-slate-50/70 py-1.5 font-mono text-sm text-slate-900 transition-colors focus:border-sky-500 focus:bg-white focus:outline-none ${
            prefix ? "pl-6" : "pl-2.5"
          } ${suffix ? "pr-7" : "pr-2.5"}`}
        />
        {suffix && (
          <span className="pointer-events-none absolute top-1/2 right-2.5 -translate-y-1/2 font-mono text-xs text-slate-400">
            {suffix}
          </span>
        )}
      </div>
      {helper && <p className="mt-1 text-[11px] text-slate-500">{helper}</p>}
    </div>
  );
}

export function StrategyParamsForm({
  form,
  savedLotsCount,
  isSavedSymbol,
  simulateNewMode,
  computing,
  saving,
  onChange,
  onToggleSimulateNewMode,
  onComputeNow,
  onSaveParams,
}: StrategyParamsFormProps) {
  return (
    <aside className="rounded-2xl border border-slate-200 bg-white p-5 shadow-2xs">
      <div className="flex items-center justify-between gap-2 border-b border-slate-100 pb-3.5">
        <div>
          <h2 className="text-sm font-bold text-slate-900">接刀買入參數設定</h2>
          <p className="mt-0.5 text-xs text-slate-500">
            直接輸入百分比即自動試算，無須依賴行情抓取
          </p>
        </div>
        <span
          className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
            savedLotsCount > 0 && !simulateNewMode
              ? "bg-indigo-50 text-indigo-700"
              : "bg-emerald-50 text-emerald-700"
          }`}
        >
          {savedLotsCount > 0 && !simulateNewMode
            ? `加碼 · ${savedLotsCount} 筆持股`
            : "新建倉試算"}
        </span>
      </div>

      {/* Mode Switcher when saved lots exist */}
      {savedLotsCount > 0 && (
        <label className="mt-3.5 flex cursor-pointer items-center justify-between gap-2 rounded-xl border border-slate-200/80 bg-slate-50 px-3 py-2 text-xs">
          <span className="font-medium text-slate-700">
            模擬新建倉模式（忽略現有 {savedLotsCount} 筆持股）
          </span>
          <input
            type="checkbox"
            checked={simulateNewMode}
            onChange={(e) => onToggleSimulateNewMode(e.target.checked)}
            className="h-4 w-4 rounded border-slate-300 text-sky-600 focus:ring-sky-500"
          />
        </label>
      )}

      {/* Primary Inputs */}
      <div className="mt-4 grid grid-cols-1 gap-3.5 sm:grid-cols-2 lg:grid-cols-1">
        <NumberInput
          id="param-budget"
          label="投入總預算"
          specKey="budget"
          prefix="$"
          step="100"
          value={form.budget}
          onChange={(v) => onChange({ budget: v })}
        />
        <NumberInput
          id="param-initial-price"
          label="固定錨點基準價"
          specKey="initial_price"
          prefix="$"
          step="0.01"
          value={form.initial_price}
          onChange={(v) => onChange({ initial_price: v })}
        />
        <NumberInput
          id="param-base-ratio"
          label="初始底倉比例"
          specKey="base_ratio"
          suffix="%"
          step="1"
          value={form.base_ratio_pct}
          onChange={(v) => onChange({ base_ratio_pct: v })}
        />
        <NumberInput
          id="param-current-price"
          label="目前市價（選填）"
          specKey="current_price"
          prefix="$"
          step="0.01"
          placeholder="用於判斷觸價"
          value={form.current_price}
          onChange={(v) => onChange({ current_price: v })}
        />
      </div>

      {/* Direct Percentage Grid Parameters */}
      <div className="mt-4 border-t border-slate-100 pt-3.5">
        <div className="mb-3 flex items-baseline justify-between gap-1">
          <span className="text-xs font-semibold text-slate-700">
            分批接刀百分比參數
          </span>
          <span className="text-[10px] text-slate-400">正規時段 RTH</span>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <NumberInput
            id="param-grid-step"
            label="接刀間隔"
            specKey="grid_step_pct"
            suffix="%"
            step="0.1"
            value={form.grid_step_pct_input}
            onChange={(v) => onChange({ grid_step_pct_input: v })}
          />
          <NumberInput
            id="param-max-depth"
            label="最大接刀深度"
            specKey="max_depth_pct"
            suffix="%"
            step="1"
            value={form.max_depth_pct_input}
            onChange={(v) => onChange({ max_depth_pct_input: v })}
          />
          <NumberInput
            id="param-trail-buffer"
            label="追蹤反彈緩衝"
            specKey="trail_buffer_pct"
            suffix="%"
            step="0.05"
            value={form.trail_buffer_pct_input}
            onChange={(v) => onChange({ trail_buffer_pct_input: v })}
          />
          <NumberInput
            id="param-stop-limit-slippage"
            label="止損限價滑點"
            specKey="stop_limit_slippage_pct"
            suffix="%"
            step="0.05"
            value={form.stop_limit_slippage_pct_input}
            onChange={(v) => onChange({ stop_limit_slippage_pct_input: v })}
          />
        </div>
      </div>

      {/* Broker Buy Fee Schedule */}
      <div className="mt-4 border-t border-slate-100 pt-3.5">
        <div className="flex items-baseline justify-between gap-1">
          <label
            htmlFor="param-fee-preset"
            className="text-xs font-semibold text-slate-700"
          >
            買入手續費方案
          </label>
          <span className="font-mono text-[10px] text-slate-400">
            fee_preset
          </span>
        </div>
        <select
          id="param-fee-preset"
          value={form.fee_preset}
          onChange={(e) =>
            onChange(feePresetPatch(e.target.value as FeePreset))
          }
          className="mt-1.5 w-full rounded-lg border border-slate-200 bg-slate-50/70 px-2.5 py-1.5 text-xs font-medium text-slate-900 transition-colors focus:border-sky-500 focus:bg-white focus:outline-none"
        >
          {FEE_PRESET_OPTIONS.map((opt) => (
            <option key={opt.preset} value={opt.preset}>
              {opt.label}
            </option>
          ))}
        </select>
        <p className="mt-1 text-[11px] text-slate-500">
          {FEE_PRESET_MAP[form.fee_preset].description}
        </p>

        {form.fee_preset !== "zero" && (
          <div className="mt-2.5 grid grid-cols-2 gap-2.5">
            <NumberInput
              id="param-fee-per-share"
              label="每股費用"
              specKey="per_share"
              prefix="$"
              step="0.0005"
              value={form.fee_per_share}
              onChange={(v) => onChange({ fee_per_share: v })}
            />
            <NumberInput
              id="param-fee-rate-pct"
              label="比例費率"
              specKey="rate_pct"
              suffix="%"
              step="0.01"
              value={form.fee_rate_pct_input}
              onChange={(v) => onChange({ fee_rate_pct_input: v })}
            />
            <NumberInput
              id="param-fee-min"
              label="最低低消"
              specKey="fee_min"
              prefix="$"
              step="0.05"
              value={form.fee_min}
              onChange={(v) => onChange({ fee_min: v })}
            />
            <NumberInput
              id="param-fee-max-pct"
              label="費率上限"
              specKey="max_pct"
              suffix="%"
              step="0.1"
              placeholder="無上限"
              value={form.fee_max_pct_input}
              onChange={(v) => onChange({ fee_max_pct_input: v })}
            />
          </div>
        )}
      </div>

      {/* Action Buttons */}
      <div className="mt-5 flex flex-col gap-2 border-t border-slate-100 pt-4 sm:flex-row">
        <button
          type="button"
          disabled={computing}
          onClick={onComputeNow}
          className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-slate-900 px-3.5 py-2 text-sm font-medium text-white shadow-2xs transition-colors hover:bg-slate-800 disabled:opacity-50"
        >
          <Calculator className="h-4 w-4" />
          <span>{computing ? "試算中…" : "立即試算"}</span>
        </button>
        <button
          type="button"
          disabled={saving || !form.symbol.trim()}
          onClick={onSaveParams}
          className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 transition-colors hover:border-slate-300 hover:bg-slate-50 disabled:opacity-50"
        >
          <Save className="h-4 w-4 text-sky-600" />
          <span>
            {saving
              ? "儲存中…"
              : isSavedSymbol
                ? "更新持股參數"
                : "建立並儲存標的"}
          </span>
        </button>
      </div>
    </aside>
  );
}
