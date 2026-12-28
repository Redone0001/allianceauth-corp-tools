export const utcTime = (date: string) =>
  new Date(date).toISOString().slice(0, 16).replace("T", " ");

const separator = new Intl.NumberFormat()
  .formatToParts(1.1)
  .find((p) => p.type === "decimal")?.value;

// Keep the decimal strings exact even when the subtotal exceeds Number.MAX_SAFE_INTEGER.
export function isk(amount?: string | null) {
  if (amount == null) return "—";
  const [whole, fraction] = amount.split(".");
  const cents = fraction && fraction !== "00" ? (separator ?? ".") + fraction : "";
  return BigInt(whole).toLocaleString() + cents + " ISK";
}
