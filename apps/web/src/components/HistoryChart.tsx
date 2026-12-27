import { scaleLog, scaleTime } from "d3-scale";
import { line } from "d3-shape";
import { botInk } from "@/lib/colors";
import { backtest, compactDollars, type BtBot } from "@/lib/results";

const W = 900, H = 380, PAD = { top: 16, right: 12, bottom: 26, left: 56 };
const SHOWN = ["index", "crossover", "rubber-band", "breakout"];

/** Growth of $100,000 over the whole test, on a log scale so a 10x run and a 2x run are both readable. */
export function HistoryChart() {
  const bots = SHOWN.map((s) => backtest.bots.find((b) => b.slug === s)).filter((b): b is BtBot => Boolean(b));
  const all = bots.flatMap((b) => b.curve);
  const t0 = new Date(backtest.period.start), t1 = new Date(backtest.period.end);
  const lo = Math.min(...all.map((p) => p[1])), hi = Math.max(...all.map((p) => p[1]));
  const x = scaleTime().domain([t0, t1]).range([PAD.left, W - PAD.right]);
  const y = scaleLog().domain([lo * 0.9, hi * 1.1]).range([H - PAD.bottom, PAD.top]);
  const path = line<[string, number]>().x((p) => x(new Date(p[0]))).y((p) => y(p[1]));
  const ticks = [5e4, 1e5, 3e5, 1e6, 3e6, 1e7].filter((t) => t >= lo * 0.9 && t <= hi * 1.1);
  const years = Array.from({ length: 5 }, (_, i) => new Date(Date.UTC(2006 + i * 5, 0, 1)));
  const summary = `Growth of $100,000 from ${backtest.period.start} to ${backtest.period.end}: ` +
    bots.map((b) => `${b.name} ended at ${compactDollars(b.metrics.final_equity)}`).join(", ") + ".";
  return (
    <figure style={{ margin: 0 }}>
      <svg className="chart history" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={summary} style={{ width: "100%", height: "auto" }}>
        {Object.entries(backtest.windows).map(([year, w]) => (
          <g key={w.label}>
            <rect x={x(new Date(w.start))} y={PAD.top} width={Math.max(2, x(new Date(w.end)) - x(new Date(w.start)))} height={H - PAD.top - PAD.bottom}
              fill="var(--spot)" opacity="0.13" />
            <text className="axis" x={x(new Date(w.start))} y={PAD.top + 11} textAnchor="start">{year}</text>
          </g>
        ))}
        {ticks.map((t) => (
          <g key={t}>
            <line x1={PAD.left} x2={W - PAD.right} y1={y(t)} y2={y(t)} stroke="var(--rule)" strokeDasharray="2 4" />
            <text className="axis" x={PAD.left - 6} y={y(t) + 4} textAnchor="end">{compactDollars(t)}</text>
          </g>
        ))}
        {years.map((d) => <text key={+d} className="axis" x={x(d)} y={H - 6} textAnchor="middle">{d.getUTCFullYear()}</text>)}
        {bots.map((b) => (
          <path key={b.slug} d={path(b.curve) ?? ""} fill="none" stroke={botInk(b.slug)} strokeWidth={b.slug === "index" ? 2.6 : 1.8}
            strokeDasharray={b.slug === "index" ? "6 3" : undefined} />
        ))}
      </svg>
      <figcaption className="legend">
        {bots.map((b) => (
          <span key={b.slug}><i style={{ background: botInk(b.slug) }} />{b.slug === "index" ? "SPY, buy and hold" : b.name} <b className="mono">{compactDollars(b.metrics.final_equity)}</b></span>
        ))}
      </figcaption>
    </figure>
  );
}
