//! Prometheus metrics kept in the process, rendered by `/metrics` next to the figures read from the database.
//!
//! Counters and histograms live behind one mutex each. They are touched a few times per order, never in a loop,
//! so a plain mutex is simpler than a metrics crate and adds no dependency. Label values are fixed, short
//! strings (route templates, broker names, bucketed reject reasons) so the number of series stays small.

use std::collections::BTreeMap;
use std::fmt::Write;
use std::sync::Mutex;
use std::time::Duration;

/// Upper bounds in seconds. An order takes tens of milliseconds, a slow broker call a few seconds.
const BUCKETS: [f64; 11] = [
    0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0,
];

#[derive(Clone, Default)]
struct Hist {
    buckets: [u64; 11],
    count: u64,
    sum: f64,
}

/// A metric name and its preformatted labels, for example `broker="sim"`.
type Key = (&'static str, String);

pub struct Metrics {
    counters: Mutex<BTreeMap<Key, u64>>,
    hists: Mutex<BTreeMap<Key, Hist>>,
}

impl Metrics {
    pub const fn new() -> Self {
        Self {
            counters: Mutex::new(BTreeMap::new()),
            hists: Mutex::new(BTreeMap::new()),
        }
    }

    pub fn inc(&self, name: &'static str, labels: &str) {
        self.add(name, labels, 1);
    }

    pub fn add(&self, name: &'static str, labels: &str, n: u64) {
        let mut g = self.counters.lock().unwrap_or_else(|e| e.into_inner());
        *g.entry((name, labels.to_string())).or_insert(0) += n;
    }

    pub fn observe(&self, name: &'static str, labels: &str, d: Duration) {
        let secs = d.as_secs_f64();
        let mut g = self.hists.lock().unwrap_or_else(|e| e.into_inner());
        let h = g.entry((name, labels.to_string())).or_default();
        for (i, bound) in BUCKETS.iter().enumerate() {
            if secs <= *bound {
                h.buckets[i] += 1;
            }
        }
        h.count += 1;
        h.sum += secs;
    }

    /// Prometheus text exposition format, counters first, then histograms.
    pub fn render(&self) -> String {
        let mut out = String::new();
        let counters = self.counters.lock().unwrap_or_else(|e| e.into_inner());
        let mut last = "";
        for ((name, labels), v) in counters.iter() {
            if *name != last {
                let _ = writeln!(out, "# HELP {name} {}", help(name));
                let _ = writeln!(out, "# TYPE {name} counter");
                last = name;
            }
            let _ = writeln!(out, "{name}{} {v}", braces(labels));
        }
        let hists = self.hists.lock().unwrap_or_else(|e| e.into_inner());
        let mut last = "";
        for ((name, labels), h) in hists.iter() {
            if *name != last {
                let _ = writeln!(out, "# HELP {name} {}", help(name));
                let _ = writeln!(out, "# TYPE {name} histogram");
                last = name;
            }
            let sep = if labels.is_empty() { "" } else { "," };
            for (i, bound) in BUCKETS.iter().enumerate() {
                let _ = writeln!(
                    out,
                    "{name}_bucket{{{labels}{sep}le=\"{bound}\"}} {}",
                    h.buckets[i]
                );
            }
            let _ = writeln!(out, "{name}_bucket{{{labels}{sep}le=\"+Inf\"}} {}", h.count);
            let _ = writeln!(out, "{name}_sum{} {}", braces(labels), h.sum);
            let _ = writeln!(out, "{name}_count{} {}", braces(labels), h.count);
        }
        out
    }
}

impl Default for Metrics {
    fn default() -> Self {
        Self::new()
    }
}

fn braces(labels: &str) -> String {
    if labels.is_empty() {
        String::new()
    } else {
        format!("{{{labels}}}")
    }
}

fn help(name: &str) -> &'static str {
    match name {
        "arena_http_requests_total" => "HTTP requests handled, by route template and status code.",
        "arena_http_request_duration_seconds" => {
            "HTTP request duration in seconds, by route template."
        }
        "arena_order_decisions_total" => {
            "Orders decided by the risk rules: submitted, or rejected with a bucketed reason."
        }
        "arena_order_idempotent_replays_total" => {
            "Order requests answered with an existing order instead of placing a new one."
        }
        "arena_place_order_duration_seconds" => {
            "Time to place an order, from request to stored result, including the broker call."
        }
        "arena_broker_call_duration_seconds" => {
            "Time the broker took to answer an order, by broker."
        }
        "arena_broker_calls_total" => {
            "Broker calls by broker and outcome: filled, pending or error."
        }
        "arena_fills_total" => "Fills applied to positions and cash, by side.",
        "arena_reconcile_runs_total" => "Runs of the stale-order sweeper, by result.",
        "arena_reconcile_settled_total" => "Stale submitted orders the sweeper settled.",
        _ => "Arena execution metric.",
    }
}

/// Collapses a free-text reject reason into a few stable labels.
pub fn reason_bucket(reason: &str) -> &'static str {
    let r = reason.to_ascii_lowercase();
    if r.contains("market closed") {
        "market_closed"
    } else if r.contains("cooldown") {
        "cooldown"
    } else if r.contains("no price") {
        "no_price"
    } else if r.contains("insufficient cash") {
        "insufficient_cash"
    } else if r.contains("too small") {
        "order_too_small"
    } else if r.contains("position limit") {
        "position_limit"
    } else if r.contains("target_pct") {
        "bad_target"
    } else if r.contains("already holding") {
        "already_holding"
    } else if r.contains("no position") || r.contains("no short position") {
        "nothing_to_sell"
    } else if r.contains("short") {
        "short_selling_rule"
    } else if r.contains("benchmark") {
        "benchmark_rule"
    } else if r.contains("loss") || r.contains("drawdown") {
        "loss_limit"
    } else {
        "other"
    }
}

/// The one registry for this process.
pub static METRICS: Metrics = Metrics::new();

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn counters_render_with_help_and_type_once_per_name() {
        let m = Metrics::new();
        m.inc("arena_fills_total", "side=\"BUY\"");
        m.inc("arena_fills_total", "side=\"BUY\"");
        m.inc("arena_fills_total", "side=\"SELL\"");
        let text = m.render();
        assert_eq!(text.matches("# TYPE arena_fills_total counter").count(), 1);
        assert!(text.contains("arena_fills_total{side=\"BUY\"} 2"));
        assert!(text.contains("arena_fills_total{side=\"SELL\"} 1"));
    }

    #[test]
    fn histogram_buckets_are_cumulative() {
        let m = Metrics::new();
        m.observe(
            "arena_place_order_duration_seconds",
            "",
            Duration::from_millis(30),
        );
        m.observe(
            "arena_place_order_duration_seconds",
            "",
            Duration::from_millis(300),
        );
        let text = m.render();
        assert!(text.contains("arena_place_order_duration_seconds_bucket{le=\"0.025\"} 0"));
        assert!(text.contains("arena_place_order_duration_seconds_bucket{le=\"0.05\"} 1"));
        assert!(text.contains("arena_place_order_duration_seconds_bucket{le=\"0.5\"} 2"));
        assert!(text.contains("arena_place_order_duration_seconds_bucket{le=\"+Inf\"} 2"));
        assert!(text.contains("arena_place_order_duration_seconds_count 2"));
    }

    #[test]
    fn labeled_histogram_keeps_labels_before_le() {
        let m = Metrics::new();
        m.observe(
            "arena_broker_call_duration_seconds",
            "broker=\"sim\"",
            Duration::from_millis(1),
        );
        assert!(m
            .render()
            .contains("arena_broker_call_duration_seconds_bucket{broker=\"sim\",le=\"0.005\"} 1"));
    }

    #[test]
    fn reject_reasons_collapse_to_stable_labels() {
        assert_eq!(reason_bucket("market closed"), "market_closed");
        assert_eq!(reason_bucket("insufficient cash"), "insufficient_cash");
        assert_eq!(
            reason_bucket("cooldown: one order per symbol per 15 minutes"),
            "cooldown"
        );
        assert_eq!(
            reason_bucket("position limit: 8 open positions"),
            "position_limit"
        );
        assert_eq!(reason_bucket("something new"), "other");
    }
}
