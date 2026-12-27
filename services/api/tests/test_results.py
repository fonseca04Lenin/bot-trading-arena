import random

from fastapi.testclient import TestClient

from arena_api import results


def test_t_stat_needs_enough_days_and_sees_a_steady_climb() -> None:
    assert results.t_stat([100.0 + i for i in range(10)]) is None
    rng = random.Random(1)
    steady = [100.0]
    for _ in range(60):
        steady.append(steady[-1] * (1 + 0.004 + rng.uniform(-0.002, 0.002)))
    t = results.t_stat(steady)
    assert t is not None and t > 10
    assert results.t_stat([100.0] * 40) is None  # no movement at all


def test_bootstrap_interval_straddles_zero_for_noise_and_not_for_an_edge() -> None:
    rng = random.Random(3)
    noise = [rng.uniform(-50, 50) for _ in range(60)]
    low, high = results.bootstrap_mean(noise) or (0.0, 0.0)
    assert low < 0 < high
    edge = [20.0 + rng.uniform(-5, 5) for _ in range(60)]
    low, high = results.bootstrap_mean(edge) or (0.0, 0.0)
    assert low > 0
    assert results.bootstrap_mean([1.0, 2.0]) is None
    assert results.bootstrap_mean(noise) == results.bootstrap_mean(noise)  # repeatable


def test_verdict_waits_for_enough_evidence() -> None:
    wins = [10.0] * 40
    assert results.verdict(10, wins, (5.0, 15.0)) == "too_early"
    assert results.verdict(40, wins[:5], (5.0, 15.0)) == "too_early"
    assert results.verdict(40, wins, (5.0, 15.0)) == "edge"
    assert results.verdict(40, wins, (-5.0, 15.0)) == "unproven"
    assert results.verdict(40, wins, (-15.0, -5.0)) == "losing"


def test_results_route(client: TestClient) -> None:
    r = client.get("/api/results")
    assert r.status_code == 200
    rows = r.json()
    assert len(rows) == 7 and {"slug", "days", "t_stat", "verdict", "expectancy", "ci_low", "ci_high"} <= set(rows[0])
    assert all(x["verdict"] == "too_early" for x in rows)  # a fresh seed has no trades
