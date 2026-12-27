"use client";

import { useState } from "react";
import type { Trade } from "@/lib/api";
import { dateTimeET, price } from "@/lib/format";
import { dayLabel, signedDollars, signedPct, type BtTrade } from "@/lib/results";

type Log = { recent: BtTrade[]; best: BtTrade[]; worst: BtTrade[] };
type Props = { bots: { slug: string; name: string }[]; live: Record<string, Trade[]>; test: Record<string, Log> };

export function TradeLog({ bots, live, test }: Props) {
  const [slug, setSlug] = useState(bots[0]?.slug ?? "");
  const [mode, setMode] = useState<"live" | "test">("live");
  const [part, setPart] = useState<keyof Log>("recent");
  const log = test[slug];
  const kind = mode === "test" && log ? "test" : "live";
  const rows = kind === "test" ? log[part] : (live[slug] ?? []);
  return (
    <div>
      <div className="tabs" role="group" aria-label="Bot" style={{ marginBottom: 8, flexWrap: "wrap" }}>
        {bots.map((b) => (
          <button key={b.slug} type="button" aria-pressed={slug === b.slug} onClick={() => setSlug(b.slug)}>{b.name}</button>
        ))}
      </div>
      <div className="tabs" role="group" aria-label="Which trades" style={{ marginBottom: 12 }}>
        <button type="button" aria-pressed={kind === "live"} onClick={() => setMode("live")}>Live</button>
        <button type="button" aria-pressed={kind === "test"} disabled={!log} onClick={() => setMode("test")}>20-year backtest</button>
        {kind === "test" && (["recent", "best", "worst"] as const).map((p) => (
          <button key={p} type="button" aria-pressed={part === p} onClick={() => setPart(p)}>{p === "recent" ? "Latest" : p === "best" ? "Best five" : "Worst five"}</button>
        ))}
      </div>
      {!log && <p className="deck" style={{ fontSize: "1.05rem" }}>This bot has no backtest, so only live trades are shown.</p>}
      <div className="table-wrap">
        {kind === "live" ? (
          <table>
            <caption className="sr-only">Live trades</caption>
            <thead><tr><th scope="col">When</th><th scope="col">Action</th><th scope="col">Symbol</th><th scope="col" className="num">Price</th><th scope="col">Status</th><th scope="col">Why</th></tr></thead>
            <tbody>{(rows as Trade[]).map((t) => (
              <tr key={t.id}><td className="mono">{dateTimeET(t.ts)}</td><td className="mono">{t.side}</td><th scope="row" className="mono">{t.symbol}</th>
                <td className="num mono">{t.price === null ? "—" : price(t.price)}</td><td>{t.status}</td><td>{t.status === "rejected" ? t.reject_reason : t.rationale}</td></tr>
            ))}</tbody>
          </table>
        ) : (
          <table>
            <caption className="sr-only">Backtest trades</caption>
            <thead><tr><th scope="col">Day</th><th scope="col">Action</th><th scope="col">Symbol</th><th scope="col" className="num">Price</th><th scope="col" className="num">Held</th><th scope="col" className="num">Result</th><th scope="col">Why</th></tr></thead>
            <tbody>{(rows as BtTrade[]).map((t, i) => (
              <tr key={`${t.day}${t.symbol}${t.side}${i}`}><td className="mono">{dayLabel(t.day)}</td><td className="mono">{t.side}</td><th scope="row" className="mono">{t.symbol}</th>
                <td className="num mono">{price(t.price)}</td><td className="num mono">{t.held_days === null ? "—" : `${t.held_days}d`}</td>
                <td className={`num mono${(t.pnl ?? 0) < 0 ? " down" : ""}`}>{t.pnl === null ? "—" : `${signedDollars(t.pnl)} (${signedPct(t.ret, 1)})`}</td><td>{t.why}</td></tr>
            ))}</tbody>
          </table>
        )}
      </div>
    </div>
  );
}
