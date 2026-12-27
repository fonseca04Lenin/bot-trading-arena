import { describe, expect, it } from "vitest";
import { backtest, compactDollars, headlineFinding, signedPct, type LiveResult } from "./results";

const row = (name: string, verdict: LiveResult["verdict"]): LiveResult => ({
  slug: name, name, days: 40, first_day: null, t_stat: 1, verdict, trips: 50, expectancy: 1, ci_low: -1, ci_high: 3,
  avg_win: 2, avg_loss: -1, profit_factor: 1.2,
});

describe("results helpers", () => {
  it("formats big and negative returns", () => {
    expect(signedPct(27.517)).toBe("+2,752%");
    expect(signedPct(-0.552, 1)).toBe("−55.2%");
    expect(signedPct(null)).toBe("—");
    expect(compactDollars(2_851_700)).toBe("$2.9M");
    expect(compactDollars(100_000)).toBe("$100k");
  });

  it("says no edge when every verdict is unproven or too early", () => {
    expect(headlineFinding([row("A", "too_early"), row("B", "too_early")])).toMatch(/yet to judge|judge yet/);
    const s = headlineFinding([row("A", "unproven"), row("B", "too_early")]);
    expect(s).toMatch(/No bot has a statistically clear edge/);
    expect(s).toMatch(/A: results that could still be luck/);
    expect(headlineFinding([row("A", "edge")])).toBe("A has a measurable edge.");
  });

  it("ships a backtest file with the live bots' variants and the stress windows", () => {
    const slugs = backtest.bots.map((b) => b.slug);
    expect(slugs).toEqual(expect.arrayContaining(["index", "crossover", "rubber-band", "breakout", "crossover-nostop"]));
    expect(Object.keys(backtest.windows)).toEqual(["2008", "2020", "2022"]);
    expect(backtest.bots.every((b) => b.curve.length > 500 && Number.isFinite(b.metrics.total_return))).toBe(true);
    expect(backtest.not_backtested.map((n) => n.slug).sort()).toEqual(["analyst", "orb", "quant"]);
  });
});
