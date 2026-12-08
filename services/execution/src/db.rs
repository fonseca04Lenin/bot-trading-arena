//! Waiting for the database at startup instead of dying without it.
//!
//! On Nov 22 the database was unreachable for days. The service panicked on its first connection, Railway stopped
//! restarting it, and no order was placed for two weeks even after the database came back.

use std::future::Future;
use std::time::Duration;

use sqlx::{postgres::PgPoolOptions, PgPool};

pub const RETRY_BASE: Duration = Duration::from_secs(5);
pub const RETRY_CAP: Duration = Duration::from_secs(60);

/// Runs `attempt` until it succeeds, doubling the pause between tries from `base` up to `cap`.
/// An error for which `fatal` is true is returned at once: waiting cannot fix it.
pub async fn retry<T, E, F, Fut>(
    mut attempt: F,
    fatal: impl Fn(&E) -> bool,
    base: Duration,
    cap: Duration,
) -> Result<T, E>
where
    F: FnMut() -> Fut,
    Fut: Future<Output = Result<T, E>>,
    E: std::fmt::Display,
{
    let mut delay = base;
    loop {
        match attempt().await {
            Ok(value) => return Ok(value),
            Err(e) if fatal(&e) => return Err(e),
            Err(e) => {
                tracing::error!("database unavailable ({e}); retrying in {delay:?}");
                tokio::time::sleep(delay).await;
                delay = (delay * 2).min(cap);
            }
        }
    }
}

/// A connection pool, however long the database takes to answer. Only a malformed address gives up.
pub async fn connect(url: &str) -> Result<PgPool, sqlx::Error> {
    retry(
        || PgPoolOptions::new().max_connections(10).connect(url),
        |e| matches!(e, sqlx::Error::Configuration(_)),
        RETRY_BASE,
        RETRY_CAP,
    )
    .await
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::Cell;

    const MS: Duration = Duration::from_millis(1);

    #[tokio::test]
    async fn keeps_trying_until_the_database_answers() {
        let tries = Cell::new(0);
        let out: Result<u32, String> = retry(
            || {
                tries.set(tries.get() + 1);
                let n = tries.get();
                async move {
                    if n < 4 {
                        Err("unreachable".to_string())
                    } else {
                        Ok(n)
                    }
                }
            },
            |_| false,
            MS,
            MS * 2,
        )
        .await;
        assert_eq!(out, Ok(4));
        assert_eq!(tries.get(), 4);
    }

    #[tokio::test]
    async fn a_fatal_error_is_not_retried() {
        let tries = Cell::new(0);
        let out: Result<(), String> = retry(
            || {
                tries.set(tries.get() + 1);
                async { Err("bad address".to_string()) }
            },
            |_| true,
            MS,
            MS,
        )
        .await;
        assert!(out.is_err());
        assert_eq!(tries.get(), 1);
    }

    #[tokio::test]
    async fn a_malformed_database_url_fails_instead_of_looping() {
        let out = tokio::time::timeout(Duration::from_secs(5), connect("not a url")).await;
        assert!(matches!(out, Ok(Err(sqlx::Error::Configuration(_)))));
    }
}
