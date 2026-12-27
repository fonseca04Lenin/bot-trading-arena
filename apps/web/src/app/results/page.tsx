import type { Metadata } from "next";
import { HistoryChart } from "@/components/HistoryChart";
import { TradeLog } from "@/components/TradeLog";
import { ApiError, get, type Bot, type Trade } from "@/lib/api";
import { plainPct, ratio } from "@/lib/format";
import {
  backtest, btBot, dayLabel, headlineFinding, signedDollars, signedPct, VERDICT_LABEL, type BtBot, type LiveResult,
} from "@/lib/results";

export const metadata: Metadata = { title: "The Results" };
export const dynamic = "force-dynamic";

const NOT_TESTED = new Map(backtest.not_backtested.map((n) => [n.slug, n.reason]));
const WINDOW_KEYS = Object.keys(backtest.windows);

function neg(n: number | null | undefined) { return n !== null && n !== undefined && n < 0 ? " down" : ""; }

export default async function ResultsPage() {
  let bots: Bot[], results: LiveResult[];
  try {
    [bots, results] = await Promise.all([get<Bot[]>("/api/bots", 30), get<LiveResult[]>("/api/results", 300)]);
  } catch (e) {
    return <section className="col"><h1 className="headline">Results unavailable</h1><p className="deck">{e instanceof ApiError ? e.message : "The wire is down."}</p></section>;
  }
  const live: Record<string, Trade[]> = {};
  await Promise.all(bots.map(async (b) => {
    live[b.slug] = (await get<{ items: Trade[] }>(`/api/trades?bot=${b.slug}&limit=15`, 60).catch(() => ({ items: [] }))).items;
  }));
  const byslug = new Map(results.map((r) => [r.slug, r]));
  const tested = ["index", "crossover", "rubber-band", "breakout"].map((s) => btBot(s)).filter((b): b is BtBot => Boolean(b));
  const test: Record<string, BtBot["log"]> = Object.fromEntries(tested.map((b) => [b.slug, b.log]));
  const spy = btBot("index");
  const maxDays = Math.max(...results.map((r) => r.days));
  const cross = btBot("crossover"), rubber = btBot("rubber-band"), crossNo = btBot("crossover-nostop"), rubberNo = btBot("rubber-band-nostop");
  const ordered = [...bots].sort((a, b) => a.rank - b.rank);

  return (
    <div className="front">
      <section className="col c-12">
        <p className="kicker">Live trading against {backtest.period.start.slice(0, 4)}&ndash;{backtest.period.end.slice(0, 4)} history</p>
        <h1 className="headline">The Results</h1>
        <p className="deck prose">Does any of this actually work? Seven bots have traded live for about {maxDays} days. Four can also be replayed over twenty years of real prices, including the 2008 and 2020 crashes. Here is both, side by side, with the doubts left in.</p>
      </section>

      <section className="col c-12" style={{ borderTop: "1px solid var(--rule)" }}>
        <div className="wash" role="note">
          <h2>The honest summary</h2>
          <p className="prose" style={{ margin: "4px 0" }}><strong>{headlineFinding(results)}</strong></p>
          <p className="prose" style={{ margin: "4px 0" }}>
            A few weeks of paper trading is a coin flip with extra steps. The backtests flatter the bots too: they trade today&rsquo;s winners, which nobody knew in 2006.
            Read the tables below for what survives both problems.
          </p>
        </div>
      </section>

      <section className="col c-12" style={{ borderTop: "1px solid var(--rule)" }}>
        <div className="section-head"><h2>Live vs. Backtest</h2><span className="kicker">Same rules, two tests</span></div>
        <div className="table-wrap">
          <table className="results-table">
            <caption className="sr-only">Live results next to the 20-year backtest, for each bot</caption>
            <thead>
              <tr><th scope="col" rowSpan={2}>Bot</th><th scope="colgroup" colSpan={5} className="grp">Live ({maxDays} days)</th><th scope="colgroup" colSpan={5} className="grp">Backtest, {backtest.period.start.slice(0, 4)}&ndash;{backtest.period.end.slice(0, 4)}</th></tr>
              <tr><th scope="col" className="num">Return</th><th scope="col" className="num">Sharpe</th><th scope="col" className="num">Max drop</th><th scope="col" className="num">Win rate</th><th scope="col" className="num">Trades</th>
                <th scope="col" className="num">Per year</th><th scope="col" className="num">Sharpe</th><th scope="col" className="num">Max drop</th><th scope="col" className="num">Win rate</th><th scope="col" className="num">Trades</th></tr>
            </thead>
            <tbody>
              {ordered.map((b) => {
                const t = btBot(b.slug)?.metrics;
                return (
                  <tr key={b.slug}>
                    <th scope="row"><a href={`/bots/${b.slug}`}>{b.name}</a></th>
                    <td className={`num mono${neg(b.return)}`}>{signedPct(b.return, 1)}</td><td className="num mono">{ratio(b.sharpe)}</td>
                    <td className="num mono">{plainPct(b.max_drawdown)}</td><td className="num mono">{plainPct(b.win_rate, 0)}</td><td className="num mono">{b.trades}</td>
                    {t ? (<>
                      <td className={`num mono${neg(t.cagr)}`}>{signedPct(t.cagr, 1)}</td><td className="num mono">{ratio(t.sharpe)}</td>
                      <td className="num mono">{plainPct(t.max_drawdown)}</td><td className="num mono">{plainPct(t.win_rate, 0)}</td><td className="num mono">{t.trades ? t.trades.toLocaleString("en-US") : "—"}</td>
                    </>) : <td colSpan={5} className="note-cell">Not backtested: {NOT_TESTED.get(b.slug)}</td>}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <p className="fine">Sharpe measures return per unit of ups and downs; above 1 is good, below 0.5 is weak. &ldquo;Max drop&rdquo; is the worst peak-to-trough fall. The live Breakout trades five-minute candles, so its backtest is its daily 20/10-day cousin.</p>
      </section>

      <section className="col c-12" style={{ borderTop: "1px solid var(--rule)" }}>
        <div className="section-head"><h2>Twenty Years, $100,000 Each</h2><span className="kicker">Log scale &middot; shaded: the three big falls</span></div>
        <HistoryChart />
      </section>

      <section className="col c-7" style={{ borderTop: "1px solid var(--rule)" }}>
        <div className="section-head"><h2>When the Market Broke</h2><span className="kicker">Return and worst drop inside each fall</span></div>
        <div className="table-wrap">
          <table>
            <caption className="sr-only">Performance in the 2008, 2020 and 2022 declines</caption>
            <thead><tr><th scope="col">Bot</th>{WINDOW_KEYS.map((k) => <th key={k} scope="col" className="num">{backtest.windows[k].label.replace("The ", "")}</th>)}</tr></thead>
            <tbody>
              {tested.map((b) => (
                <tr key={b.slug}><th scope="row">{b.slug === "index" ? "SPY, buy and hold" : b.name}</th>
                  {WINDOW_KEYS.map((k) => { const w = b.windows[k]; return (
                    <td key={k} className={`num mono${neg(w?.return)}`}>{w ? <>{signedPct(w.return, 1)}<br /><span className="fine">low {plainPct(w.max_drawdown)}</span></> : "—"}</td>); })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="fine">This is where the rules earn their keep: SPY fell {plainPct(spy?.windows["2008"]?.max_drawdown, 0)} in 2008, and the Crossover and Breakout fell about a third to a half as far. The Rubber Band barely moved because it sits in cash most of the time.</p>
      </section>

      <section className="col c-5" style={{ borderTop: "1px solid var(--rule)" }}>
        <div className="section-head"><h2>The Hindsight Problem</h2></div>
        <p className="prose">The test symbols are today&rsquo;s big names, picked with knowledge nobody had in 2006. Drop NVDA, bitcoin and Ether and see what is left:</p>
        <div className="table-wrap">
          <table>
            <caption className="sr-only">Backtest with and without hindsight symbols</caption>
            <thead><tr><th scope="col">Bot</th><th scope="col" className="num">All symbols</th><th scope="col" className="num">Without</th></tr></thead>
            <tbody>
              {tested.map((b) => (
                <tr key={b.slug}><th scope="row">{b.slug === "index" ? "SPY" : b.name.replace("The ", "")}</th>
                  <td className="num mono">{signedPct(b.metrics.total_return)}</td><td className="num mono">{signedPct(b.without_hindsight.total_return)}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="fine">Without the hindsight names the Crossover and the Breakout both trail buy-and-hold on raw return and win only on smaller drops. The Crossover&rsquo;s headline gain was mostly NVDA.</p>
      </section>

      <section className="col c-12" style={{ borderTop: "1px solid var(--rule)" }}>
        <div className="section-head"><h2>Do the Stop-Losses Help?</h2><span className="kicker">Added December 2026: 8% Crossover, 10% Rubber Band</span></div>
        <div className="table-wrap">
          <table>
            <caption className="sr-only">Backtest with and without the stop-loss</caption>
            <thead><tr><th scope="col">Bot</th><th scope="col" className="num">Return</th><th scope="col" className="num">Max drop</th><th scope="col" className="num">Sharpe</th><th scope="col" className="num">Return without hindsight names</th></tr></thead>
            <tbody>
              {[crossNo, cross, rubberNo, rubber].filter((b): b is BtBot => Boolean(b)).map((b) => (
                <tr key={b.slug}><th scope="row">{b.name}</th><td className="num mono">{signedPct(b.metrics.total_return)}</td><td className="num mono">{plainPct(b.metrics.max_drawdown)}</td>
                  <td className="num mono">{ratio(b.metrics.sharpe)}</td><td className="num mono">{signedPct(b.without_hindsight.total_return)}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="fine">Over twenty years the stops did not shrink the worst drop, and the tighter ones cost a lot of return. They only matter in rare blow-ups, like the three Rubber Band trades that lost 22% to 36% in 2026.</p>
        <div className="table-wrap" style={{ marginTop: 12 }}>
          <table>
            <caption className="sr-only">Backtest at different stop-loss levels</caption>
            <thead><tr><th scope="col">Stop at</th>{[0, 0.08, 0.1, 0.15, 0.2, 0.25].map((x) => <th key={x} scope="col" className="num">{x ? `${x * 100}% drop` : "No stop"}</th>)}</tr></thead>
            <tbody>
              {Object.entries(backtest.stop_sweep).map(([kind, rows]) => (
                <tr key={kind}><th scope="row">{kind === "crossover" ? "Crossover return" : "Rubber Band return"}</th>{rows.map((r) => <td key={r.stop} className="num mono">{signedPct(r.total_return)}</td>)}</tr>
              ))}
              {Object.entries(backtest.stop_sweep).map(([kind, rows]) => (
                <tr key={`${kind}-dd`}><th scope="row">{kind === "crossover" ? "Crossover max drop" : "Rubber Band max drop"}</th>{rows.map((r) => <td key={r.stop} className="num mono">{plainPct(r.max_drawdown)}</td>)}</tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="fine">A stop near 20&ndash;25% costs almost nothing in this test and would still catch the blow-ups. That is a judgment, not a promise: stops tuned on past data tend to look better than they will be.</p>
      </section>

      <section className="col c-12" style={{ borderTop: "1px solid var(--rule)" }}>
        <div className="section-head"><h2>Skill or Luck?</h2><span className="kicker">Live trades only, 95% range from resampling</span></div>
        <div className="table-wrap">
          <table>
            <caption className="sr-only">Statistical confidence in each bot&rsquo;s live results</caption>
            <thead><tr><th scope="col">Bot</th><th scope="col" className="num">Days</th><th scope="col" className="num">Closed trades</th><th scope="col" className="num">Avg profit per trade</th><th scope="col" className="num">95% range</th><th scope="col" className="num">t-stat</th><th scope="col">Verdict</th></tr></thead>
            <tbody>
              {ordered.map((b) => { const r = byslug.get(b.slug); if (!r) return null; return (
                <tr key={b.slug}><th scope="row">{b.name}</th><td className="num mono">{r.days}</td><td className="num mono">{r.trips}</td>
                  <td className={`num mono${neg(r.expectancy)}`}>{signedDollars(r.expectancy)}</td>
                  <td className="num mono">{r.ci_low === null ? "—" : `${signedDollars(r.ci_low)} to ${signedDollars(r.ci_high)}`}</td>
                  <td className="num mono">{r.t_stat === null ? "—" : r.t_stat.toFixed(1)}</td>
                  <td><span className={`verdict v-${r.verdict}`}>{VERDICT_LABEL[r.verdict]}</span></td></tr>); })}
            </tbody>
          </table>
        </div>
        <p className="fine">
          &ldquo;95% range&rdquo; is where the true average profit per trade probably sits. If it spans zero the bot could just be lucky. A t-stat beyond &plusmn;2 on daily returns is the usual bar for &ldquo;probably not luck.&rdquo;
          Verdicts need at least 20 days and 30 closed trades. They are a fixed rule, so they can change as data arrives.
        </p>
      </section>

      <section className="col c-12" style={{ borderTop: "1px solid var(--rule)" }}>
        <div className="section-head"><h2>Trade Log</h2><span className="kicker">Every trade names its reason</span></div>
        <TradeLog bots={ordered.map((b) => ({ slug: b.slug, name: b.name }))} live={live} test={test} />
      </section>

      <section className="col c-12" style={{ borderTop: "1px solid var(--rule)" }}>
        <div className="section-head"><h2>How the Backtest Works</h2><span className="kicker">Generated {dayLabel(backtest.generated)} &middot; {backtest.source}</span></div>
        <ul className="prose" style={{ paddingLeft: 20 }}>{backtest.assumptions.map((a) => <li key={a}>{a}</li>)}</ul>
        <p className="fine">Re-run it any time with <code>python scripts/backtest_history.py</code>. It replays the same strategy code the live bots run, and the output file is checked into the repository.</p>
      </section>
    </div>
  );
}
