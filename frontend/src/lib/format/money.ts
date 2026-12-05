const USD = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
});

/** The one shared formatter: integer cents to en-US USD, e.g. `$1,499.99`. */
export function formatUsd(cents: number): string {
  if (!Number.isSafeInteger(cents)) {
    throw new RangeError("Money must be a safe integer number of cents.");
  }
  // Integer arithmetic only; Intl receives an exactly representable value.
  const sign = cents < 0 ? "-" : "";
  const abs = Math.abs(cents);
  const whole = Math.floor(abs / 100);
  const fraction = abs % 100;
  return USD.format(
    Number(`${sign}${whole}.${String(fraction).padStart(2, "0")}`),
  );
}

const DOLLARS = /^(\d{1,9})(?:\.(\d{1,2}))?$/;

/** Parses a dollar amount typed by a user (`12`, `12.5`, `12.50`) to cents. */
export function parseDollarsToCents(text: string): number | null {
  const match = DOLLARS.exec(text.trim());
  if (!match) return null;
  const [, whole = "0", fraction = ""] = match;
  return Number(whole) * 100 + Number(fraction.padEnd(2, "0"));
}

/** Cents as an editable dollar string (`1250` to `12.50`, `1200` to `12`). */
export function centsToDollarInput(cents: number): string {
  const whole = Math.floor(cents / 100);
  const fraction = cents % 100;
  return fraction === 0
    ? String(whole)
    : `${whole}.${String(fraction).padStart(2, "0")}`;
}
