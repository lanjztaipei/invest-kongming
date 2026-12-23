import Decimal from "decimal.js";
import { BarChart3, PieChart as PieChartIcon } from "lucide-react";
import { useMemo } from "react";
import {
  Area,
  CartesianGrid,
  Cell,
  ComposedChart,
  Legend,
  Line,
  Pie,
  PieChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type {
  CalculatorComputeResponse,
  FutureGridLevel,
} from "../../types/api";
import {
  formatCurrency,
  formatPercent,
  formatPrice,
  formatShares,
} from "../../utils/format";

export interface GridLadderChartProps {
  result: CalculatorComputeResponse;
  currentPrice: string | null;
}

interface LadderPoint {
  name: string;
  level: number;
  buyTrigger: number;
  buyMax: number;
  cumulativeInvestment: number;
  raw: FutureGridLevel;
}

interface AllocationSlice {
  name: string;
  value: number;
  amountStr: string;
  pctStr: string;
  color: string;
}

interface TooltipPayloadItem {
  payload?: LadderPoint;
}

function LadderTooltip({
  active,
  payload,
}: {
  active?: boolean;
  payload?: TooltipPayloadItem[];
}) {
  if (!active || !payload || payload.length === 0) {
    return null;
  }
  const point = payload[0]?.payload;
  if (!point) {
    return null;
  }
  const { raw } = point;

  return (
    <div className="rounded-xl border border-slate-200 bg-white/95 p-3 text-xs shadow-lg backdrop-blur-xs">
      <div className="flex items-center justify-between gap-4 border-b border-slate-100 pb-1.5">
        <span className="font-mono font-bold text-slate-900">
          Grid Level L{raw.level}
        </span>
        {raw.breached && (
          <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800">
            已觸及
          </span>
        )}
      </div>
      <dl className="mt-2 space-y-1">
        <div className="flex justify-between gap-4">
          <dt className="text-slate-500">買入觸發價</dt>
          <dd className="tabular-nums font-mono font-semibold text-sky-700">
            {formatPrice(raw.buy_trigger_price)}
          </dd>
        </div>
        <div className="flex justify-between gap-4">
          <dt className="text-slate-500">最高買價 / 止損限價</dt>
          <dd className="tabular-nums font-mono text-slate-800">
            {formatPrice(raw.buy_max_price)} /{" "}
            {formatPrice(raw.buy_stop_limit_price)}
          </dd>
        </div>
        <div className="flex justify-between gap-4">
          <dt className="text-slate-500">本層買入股數</dt>
          <dd className="tabular-nums font-mono font-semibold text-slate-900">
            {formatShares(raw.buy_shares)} 股
          </dd>
        </div>
        <div className="flex justify-between gap-4 border-t border-slate-100 pt-1">
          <dt className="text-slate-500">累積投入金額</dt>
          <dd className="tabular-nums font-mono font-semibold text-indigo-700">
            {formatCurrency(raw.cumulative_investment)}
          </dd>
        </div>
      </dl>
    </div>
  );
}

export function GridLadderChart({
  result,
  currentPrice,
}: GridLadderChartProps) {
  const { dashboard, future_grid: futureGrid, holdings } = result;

  const anchorNum = useMemo(() => {
    if (!dashboard.anchor_price) {
      return null;
    }
    const parsed = Number(dashboard.anchor_price);
    return Number.isFinite(parsed) ? parsed : null;
  }, [dashboard.anchor_price]);

  const currentNum = useMemo(() => {
    if (!currentPrice) {
      return null;
    }
    const parsed = Number(currentPrice);
    return Number.isFinite(parsed) && parsed > 0 ? parsed : null;
  }, [currentPrice]);

  const ladderData = useMemo<LadderPoint[]>(
    () =>
      futureGrid.map((item) => ({
        name: `L${item.level}`,
        level: item.level,
        buyTrigger: Number(item.buy_trigger_price),
        buyMax: Number(item.buy_max_price),
        cumulativeInvestment: Number(item.cumulative_investment),
        raw: item,
      })),
    [futureGrid],
  );

  const priceDomain = useMemo<[number, number]>(() => {
    const prices: number[] = [];
    for (const point of ladderData) {
      prices.push(point.buyTrigger, point.buyMax);
    }
    if (anchorNum !== null) {
      prices.push(anchorNum);
    }
    if (currentNum !== null) {
      prices.push(currentNum);
    }
    if (prices.length === 0) {
      return [0, 100];
    }
    const min = Math.min(...prices);
    const max = Math.max(...prices);
    const pad = Math.max((max - min) * 0.08, max * 0.015, 1);
    return [Math.max(0, Math.floor(min - pad)), Math.ceil(max + pad)];
  }, [ladderData, anchorNum, currentNum]);

  const allocationSlices = useMemo<AllocationSlice[]>(() => {
    let baseCap = new Decimal(0);
    let gridCap = new Decimal(0);
    for (const lot of holdings) {
      const cost = new Decimal(lot.price).times(lot.shares);
      if (lot.type === "base") {
        baseCap = baseCap.plus(cost);
      } else {
        gridCap = gridCap.plus(cost);
      }
    }
    const remCash = Decimal.max(0, new Decimal(dashboard.remaining_cash));
    const total = baseCap.plus(gridCap).plus(remCash);
    const denom = total.gt(0) ? total : new Decimal(1);

    const items: AllocationSlice[] = [
      {
        name: "底倉部位 (Base)",
        value: baseCap.toNumber(),
        amountStr: baseCap.toFixed(2),
        pctStr: baseCap.div(denom).toFixed(6),
        color: "#0f172a",
      },
      {
        name: "已成交網格 (Grid)",
        value: gridCap.toNumber(),
        amountStr: gridCap.toFixed(2),
        pctStr: gridCap.div(denom).toFixed(6),
        color: "#0284c7",
      },
      {
        name: "剩餘保留現金",
        value: remCash.toNumber(),
        amountStr: remCash.toFixed(2),
        pctStr: remCash.div(denom).toFixed(6),
        color: "#cbd5e1",
      },
    ];
    return items.filter((item) => item.value > 0);
  }, [holdings, dashboard.remaining_cash]);

  return (
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
      {/* Left 8 cols: Grid Ladder & Cumulative Capital */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-2xs xl:col-span-8">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
              <BarChart3 className="h-4 w-4 text-sky-600" />
              <span>未來接刀買入階梯與累積投入</span>
            </h3>
            <p className="mt-0.5 text-xs text-slate-500">
              左軸為買入觸發價與止損價（$），右軸為累積投入資金（$），參考線標示{" "}
              <code className="font-mono text-slate-700">anchor_price</code>
              {currentNum !== null && (
                <>
                  {" "}
                  與{" "}
                  <code className="font-mono text-amber-700">
                    current_price
                  </code>
                </>
              )}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-3 text-[11px] font-medium">
            {anchorNum !== null && (
              <span className="inline-flex items-center gap-1.5 text-slate-600">
                <span className="h-0.5 w-3.5 border-t-2 border-dashed border-slate-500" />
                <span className="tabular-nums font-mono">
                  anchor {formatPrice(dashboard.anchor_price)}
                </span>
              </span>
            )}
            {currentNum !== null && (
              <span className="inline-flex items-center gap-1.5 text-amber-700">
                <span className="h-0.5 w-3.5 bg-amber-500" />
                <span className="tabular-nums font-mono">
                  current {formatPrice(currentPrice)}
                </span>
              </span>
            )}
          </div>
        </div>

        {ladderData.length === 0 ? (
          <div className="mt-4 flex h-[300px] flex-col items-center justify-center rounded-xl border border-dashed border-slate-200 bg-slate-50/70 p-6 text-center">
            <p className="text-sm font-semibold text-slate-700">
              目前無可排程的未來接刀買單
            </p>
            <p className="mt-1 max-w-md text-xs text-slate-500">
              可能已達預算上限（BUDGET_EXHAUSTED）、網格層數已滿（GRID_FULL）或尚未建倉（NO_POSITION）。請參考上方警示調整預算或深度參數。
            </p>
          </div>
        ) : (
          <div className="mt-4 h-[310px] w-full">
            <ResponsiveContainer width="100%" height="100%">
              <ComposedChart
                data={ladderData}
                margin={{ top: 12, right: 16, left: 4, bottom: 4 }}
              >
                <defs>
                  <linearGradient id="cumInvestFill" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#6366f1" stopOpacity={0.22} />
                    <stop offset="95%" stopColor="#6366f1" stopOpacity={0.02} />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis
                  dataKey="name"
                  tick={{ fill: "#475569", fontSize: 11 }}
                  axisLine={{ stroke: "#cbd5e1" }}
                  tickLine={false}
                />
                <YAxis
                  yAxisId="price"
                  domain={priceDomain}
                  tick={{ fill: "#475569", fontSize: 11 }}
                  axisLine={false}
                  tickLine={false}
                  tickFormatter={(v: number) => `$${v}`}
                  width={56}
                />
                <YAxis
                  yAxisId="capital"
                  orientation="right"
                  tick={{ fill: "#6366f1", fontSize: 11 }}
                  axisLine={false}
                  tickLine={false}
                  tickFormatter={(v: number) =>
                    v >= 1000 ? `$${(v / 1000).toFixed(0)}k` : `$${v}`
                  }
                  width={54}
                />
                <Tooltip content={<LadderTooltip />} />
                <Legend
                  wrapperStyle={{ fontSize: "12px", paddingTop: "8px" }}
                />

                <Area
                  yAxisId="capital"
                  type="monotone"
                  dataKey="cumulativeInvestment"
                  name="累積投入金額 ($)"
                  stroke="#6366f1"
                  strokeWidth={2}
                  fill="url(#cumInvestFill)"
                />
                <Line
                  yAxisId="price"
                  type="stepAfter"
                  dataKey="buyTrigger"
                  name="買入觸發價 ($)"
                  stroke="#0284c7"
                  strokeWidth={2.5}
                  dot={{ r: 3.5, fill: "#0284c7", strokeWidth: 0 }}
                  activeDot={{ r: 5 }}
                />
                <Line
                  yAxisId="price"
                  type="monotone"
                  dataKey="buyMax"
                  name="最高買入價 / 止損價 ($)"
                  stroke="#0ea5e9"
                  strokeWidth={1.5}
                  strokeDasharray="4 4"
                  dot={false}
                />

                {anchorNum !== null && (
                  <ReferenceLine
                    yAxisId="price"
                    y={anchorNum}
                    stroke="#475569"
                    strokeDasharray="4 4"
                    strokeWidth={1.5}
                    label={{
                      value: `anchor ${formatPrice(dashboard.anchor_price)}`,
                      position: "insideTopRight",
                      fill: "#334155",
                      fontSize: 11,
                    }}
                  />
                )}
                {currentNum !== null && (
                  <ReferenceLine
                    yAxisId="price"
                    y={currentNum}
                    stroke="#d97706"
                    strokeWidth={1.75}
                    label={{
                      value: `current ${formatPrice(currentPrice)}`,
                      position: "insideBottomRight",
                      fill: "#b45309",
                      fontSize: 11,
                    }}
                  />
                )}
              </ComposedChart>
            </ResponsiveContainer>
          </div>
        )}
      </section>

      {/* Right 4 cols: Capital Allocation Donut */}
      <section className="flex flex-col rounded-2xl border border-slate-200 bg-white p-5 shadow-2xs xl:col-span-4">
        <div>
          <h3 className="flex items-center gap-2 text-sm font-bold text-slate-900">
            <PieChartIcon className="h-4 w-4 text-indigo-600" />
            <span>資金配置結構</span>
          </h3>
          <p className="mt-0.5 text-xs text-slate-500">
            有效預算 {formatCurrency(dashboard.effective_budget)} 之部位與現金占比
          </p>
        </div>

        <div className="mt-3 h-[190px] w-full">
          {allocationSlices.length === 0 ? (
            <div className="flex h-full items-center justify-center text-xs text-slate-400">
              尚無資金配置資料
            </div>
          ) : (
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie
                  data={allocationSlices}
                  dataKey="value"
                  nameKey="name"
                  cx="50%"
                  cy="50%"
                  innerRadius={52}
                  outerRadius={78}
                  paddingAngle={2}
                  strokeWidth={0}
                >
                  {allocationSlices.map((slice) => (
                    <Cell key={slice.name} fill={slice.color} />
                  ))}
                </Pie>
                <Tooltip
                  formatter={(val: unknown) => {
                    const num = typeof val === "number" ? val : Number(val);
                    return Number.isFinite(num)
                      ? formatCurrency(num)
                      : String(val);
                  }}
                />
              </PieChart>
            </ResponsiveContainer>
          )}
        </div>

        <ul className="mt-auto space-y-2 border-t border-slate-100 pt-3 text-xs">
          {allocationSlices.map((slice) => (
            <li
              key={slice.name}
              className="flex items-center justify-between gap-2"
            >
              <span className="flex items-center gap-2 text-slate-600">
                <span
                  className="h-2.5 w-2.5 shrink-0 rounded-xs"
                  style={{ backgroundColor: slice.color }}
                />
                <span>{slice.name}</span>
              </span>
              <span className="tabular-nums font-mono text-slate-900">
                {formatCurrency(slice.amountStr)}{" "}
                <span className="text-slate-400">
                  ({formatPercent(slice.pctStr, 1)})
                </span>
              </span>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
