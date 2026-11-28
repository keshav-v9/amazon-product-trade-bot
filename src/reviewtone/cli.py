"""`rt` command line. Each command is one pipeline step; `pilot` and `all` chain them."""

from __future__ import annotations

import json
import logging
import sys

import typer

app = typer.Typer(
    add_completion=False, help="Amazon review tone → company fundamentals (research only)."
)
log = logging.getLogger("reviewtone")


def _setup(verbose: bool = True) -> None:
    logging.basicConfig(
        level=logging.INFO if verbose else logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def _tickers(t: str | None) -> list[str] | None:
    return [x.strip().upper() for x in t.split(",")] if t else None


@app.callback()
def main(quiet: bool = typer.Option(False, "--quiet", "-q")) -> None:
    _setup(not quiet)


@app.command("universe-verify")
def universe_verify() -> None:
    """Phase 1: verify CIK / filer type / FYE / fiscal calendars against SEC filings."""
    from reviewtone.pipeline import step_universe_verify

    df = step_universe_verify()
    typer.echo(
        df[
            ["ticker", "cik_ok", "filer_type_sec", "fye_sec", "calendar_ok", "calendar_mismatches"]
        ].to_string()
    )
    if not (df["cik_ok"].all() and df["calendar_ok"].all()):
        raise typer.Exit(1)


@app.command()
def products(snapshot: str = typer.Option(None)) -> None:
    """Phase 2: map listings to products.csv and write catalog_gaps.md."""
    from reviewtone.pipeline import step_products

    p = step_products(snapshot)
    typer.echo(p.groupby("ticker")["parent_asin"].nunique().to_string())


@app.command()
def collect(
    tickers: str = typer.Option(None, help="comma-separated"), snapshot: str = typer.Option(None)
) -> None:
    """Phase 3A: stream-filter McAuley review files into reviews.csv/parquet."""
    from reviewtone.pipeline import step_collect_mcauley

    r = step_collect_mcauley(_tickers(tickers), snapshot)
    typer.echo(r.groupby("ticker").size().to_string())


@app.command()
def sample(tickers: str = typer.Option(None)) -> None:
    """Assign fiscal quarters, apply the coverage cutoff, draw the pre-registered scoring sample."""
    from reviewtone.pipeline import step_sample

    s = step_sample(_tickers(tickers))
    typer.echo(f"sampled {len(s):,} reviews")


@app.command()
def validate() -> None:
    """Phase 4: gold set, candidate scorers, metrics, bulk-scorer choice."""
    from reviewtone.pipeline import step_validate

    typer.echo(step_validate().to_string())


@app.command()
def score(
    tickers: str = typer.Option(None),
    limit: int = typer.Option(None, help="dry run: score only N reviews"),
) -> None:
    """Phase 4: bulk-score the sample with the chosen scorer (cached; never pays twice)."""
    from reviewtone.pipeline import step_score

    typer.echo(step_score(_tickers(tickers), limit))


@app.command()
def aggregate(tickers: str = typer.Option(None)) -> None:
    """Phase 5: quarterly_tone.csv at parent_asin / product_family / company level."""
    from reviewtone.pipeline import step_aggregate

    q = step_aggregate(_tickers(tickers))
    c = q[(q["measure"] == "llm") & (q["level"] == "company")]
    typer.echo(
        c.groupby("ticker")["signal_status"].value_counts().unstack(fill_value=0).to_string()
    )


@app.command()
def outcomes(tickers: str = typer.Option(None), refresh: bool = False) -> None:
    """Phase 6: revenue (XBRL), earnings dates (8-K 2.02), prices. Refuses before prereg-v1."""
    from reviewtone.pipeline import step_outcomes

    typer.echo(json.dumps(step_outcomes(_tickers(tickers), refresh)))


@app.command()
def evaluate() -> None:
    """Phase 7: pre-registered evaluation -> evaluation.csv, misses.csv, backtest_summary.md."""
    from reviewtone.pipeline import step_evaluate

    typer.echo(json.dumps(step_evaluate(), indent=2))


@app.command()
def dashboard() -> None:
    """Phase 8: charts + outputs/dashboard.html."""
    from reviewtone.pipeline import step_report_outputs

    typer.echo(json.dumps(step_report_outputs()))


@app.command()
def report() -> None:
    """Phase 8: outputs/REPORT.md from the current results."""
    from reviewtone.report import write_report

    typer.echo(write_report())


@app.command()
def pilot() -> None:
    """Logitech end to end (assumes the McAuley snapshot is downloaded)."""
    from reviewtone import pipeline as p

    p.step_validate()
    p.step_score(["LOGI"])
    p.step_aggregate()
    if p.outcomes_available():
        p.step_evaluate()
    p.step_report_outputs()


@app.command("all")
def run_all() -> None:
    """Every phase for the full basket, in order."""
    from reviewtone import pipeline as p

    p.step_products()
    p.step_collect_mcauley()
    p.step_sample()
    p.step_validate()
    p.step_score()
    p.step_aggregate()
    try:
        p.step_outcomes()
        p.step_evaluate()
    except RuntimeError as e:
        log.error("outcomes/evaluation skipped: %s", e)
    p.step_report_outputs()
    from reviewtone.report import write_report

    write_report()


@app.command()
def weekly(skip_outcomes: bool = False) -> None:
    """Phase 9: append-only weekly update; exits non-zero on any error."""
    from reviewtone.weekly import run

    rep = run(skip_outcomes=skip_outcomes)
    typer.echo(json.dumps(rep, default=str))
    if rep.get("errors"):
        sys.exit(1)


if __name__ == "__main__":
    app()
