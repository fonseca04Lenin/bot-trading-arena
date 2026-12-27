import backtestJson from "@/data/backtest.json";

/** Shape of apps/web/src/data/backtest.json, written by scripts/backtest_history.py. */
export type BtMetrics = {
  total_return: number; cagr: number; max_drawdown: number; sharpe: number | null; trades: number;
  win_rate: number | null; profit_factor: number | null; avg_hold_days: number | null; invested: number; final_equity: number;
};
export type BtWindow = { label: string; start: string; end: string; return: number; max_drawdown: number } | null;
export type BtTrade = {
  day: string; symbol: string; side: "BUY" | "SELL"; qty: number; price: number; pnl: number | null;
  ret: number | null; held_days: number | null; why: string;
};
export type BtBot = {
  slug: string; name: string; note: string; variant_of: string; metrics: BtMetrics; without_hindsight: BtMetrics;
  windows: Record<string, BtWindow>; curve: [string, number][]; log: { recent: BtTrade[]; best: BtTrade[]; worst: BtTrade[] };
};
export type Backtest = {
  generated: string; source: string; period: { start: string; end: string }; universe: string[];
  without_hindsight_universe: string[]; assumptions: string[];
  windows: Record<string, { label: string; start: string; end: string }>;
  not_backtested: { slug: string; name: string; reason: string }[]; bots: BtBot[];
  stop_sweep: Record<string, { stop: number; total_return: number; max_drawdown: number; sharpe: number | null; trades: number }[]>;
};

export const backtest = backtestJson as unknown as Backtest;

export type Verdict = "too_early" | "unproven" | "edge" | "losing";
export type LiveResult = {
  slug: string; name: string; days: number; first_day: string | null; t_stat: number | null; verdict: Verdict;
  trips: number; expectancy: number | null; ci_low: number | null; ci_high: number | null;
  avg_win: number | null; avg_loss: number | null; profit_factor: number | null;
};

export const VERDICT_LABEL: Record<Verdict, string> = {
  too_early: "Too early", unproven: "Unproven", edge: "Edge shown", losing: "Losing",
};

/** The live bot that each tested variant stands in for. The "no stop" variants are for comparison only. */
export const LIVE_TWIN: Record<string, string> = { index: "index", crossover: "crossover", "rubber-band": "rubber-band", breakout: "breakout" };

export function btBot(slug: string): BtBot | undefined {
  return backtest.bots.find((b) => b.slug === slug);
}

/** A plain signed percentage that keeps big numbers readable: +2,752% rather than +27.52. */
export function signedPct(n: number | null | undefined, digits = 0): string {
  if (n === null || n === undefined || Number.isNaN(n)) return "—";
  const v = Math.abs(n * 100).toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  return `${n < 0 ? "−" : "+"}${v}%`;
}

export function signedDollars(n: number | null | undefined): string {
  if (n === null || n === undefined) return "—";
  return `${n < 0 ? "−" : "+"}$${Math.abs(n).toLocaleString("en-US", { maximumFractionDigits: 0 })}`;
}

/** The one sentence that says where the evidence stands, written from the numbers so it cannot go stale. */
export function headlineFinding(rows: LiveResult[]): string {
  const judged = rows.filter((r) => r.verdict !== "too_early");
  const edge = rows.filter((r) => r.verdict === "edge").map((r) => r.name);
  const losing = rows.filter((r) => r.verdict === "losing").map((r) => r.name);
  const unproven = rows.filter((r) => r.verdict === "unproven").map((r) => r.name);
  if (!judged.length) return "No bot has run long enough to judge yet.";
  const parts: string[] = [];
  parts.push(edge.length ? `${edge.join(" and ")} ${edge.length > 1 ? "have" : "has"} a measurable edge.` : "No bot has a statistically clear edge yet.");
  if (unproven.length) parts.push(`${unproven.join(", ")}: results that could still be luck, because the range of plausible outcomes includes zero.`);
  if (losing.length) parts.push(`${losing.join(", ")} ${losing.length > 1 ? "are" : "is"} losing money beyond what luck explains.`);
  return parts.join(" ");
}

export function dayLabel(iso: string): string {
  return new Date(iso + "T12:00:00Z").toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });
}

export function compactDollars(n: number): string {
  if (n >= 1e6) return `$${+(n / 1e6).toFixed(1)}M`;
  if (n >= 1e3) return `$${Math.round(n / 1e3)}k`;
  return `$${Math.round(n)}`;
}
