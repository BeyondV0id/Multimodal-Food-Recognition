const amount = new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 });
const whole = new Intl.NumberFormat(undefined, { maximumFractionDigits: 0 });
const fraction = new Intl.NumberFormat(undefined, { style: "percent", maximumFractionDigits: 0 });
const coverage = new Intl.NumberFormat(undefined, { style: "percent", maximumFractionDigits: 2 });

export const formatAmount = (value: number | null | undefined) => value == null ? "Not reported" : amount.format(value);
export const formatWhole = (value: number) => whole.format(value);
export const formatConfidence = (value: number) => fraction.format(value);
export const formatCoverage = (value: number) => coverage.format(value);
export const formatTerm = (value: string) => value.replaceAll("_", " ");

export function formatSource(source: string) {
  if (source === "IFCT2017") return "IFCT 2017";
  if (source === "USDA_FDC") return "USDA FoodData Central";
  if (source === "CUSTOM") return "Curated record";
  return source;
}

export function sourceUrl(source: string, reference: string) {
  if (source === "USDA_FDC" && /^\d+$/.test(reference)) return `https://fdc.nal.usda.gov/food-details/${reference}/nutrients`;
  if (source === "IFCT2017") return "https://www.nin.res.in/ebooks/IFCT2017_16122024.pdf";
  return undefined;
}
