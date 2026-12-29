import Decimal from "decimal.js";
import type { DecimalString } from "../types/api";

const EMPTY_VALUE = "—";

function parseDecimal(value: DecimalString | number | null | undefined): Decimal | null {
  if (value === null || value === undefined || value === "") {
    return null;
  }
  try {
    const parsed = new Decimal(value);
    return parsed.isFinite() ? parsed : null;
  } catch {
    return null;
  }
}

export function formatCurrency(
  value: DecimalString | number | null | undefined,
  options: { currency?: string; decimals?: number } = {},
): string {
  const parsed = parseDecimal(value);
  if (parsed === null) {
    return EMPTY_VALUE;
  }
  const { currency = "$", decimals = 2 } = options;
  const fixed = parsed.abs().toFixed(decimals);
  const [intPart = "0", fracPart] = fixed.split(".");
  const withCommas = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  const formattedNumber = fracPart !== undefined ? `${withCommas}.${fracPart}` : withCommas;

  if (parsed.isNegative()) {
    return `-${currency}${formattedNumber}`;
  }
  return `${currency}${formattedNumber}`;
}

export function formatPrice(
  value: DecimalString | number | null | undefined,
  decimals = 2,
): string {
  return formatCurrency(value, { currency: "$", decimals });
}

export function formatPercent(
  ratio: DecimalString | number | null | undefined,
  decimals = 2,
): string {
  const parsed = parseDecimal(ratio);
  if (parsed === null) {
    return EMPTY_VALUE;
  }
  return `${parsed.times(100).toFixed(decimals)}%`;
}

export function formatShares(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return EMPTY_VALUE;
  }
  return value.toLocaleString("en-US");
}
