"""The desk dashboard. Read only: it never places, edits or closes an order.

    streamlit run dashboard/app.py                  the real book and OANDA practice
    streamlit run dashboard/app.py -- --dry-run     the dry run database, offline

Layout only. Every number shown here is calculated in `agent_desk/analysis/`.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import altair as alt
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent_desk.analysis import activity, performance as perf  # noqa: E402
from agent_desk.analysis import trades as trade_data  # noqa: E402
from agent_desk.analysis.chart_server import ChartServer  # noqa: E402
from agent_desk.analysis.chartdata import PRICES, SETUP_COLORS, TIMEFRAMES  # noqa: E402
from agent_desk.analysis.sources import DashboardData  # noqa: E402
from agent_desk.attribution import view_stats  # noqa: E402
from agent_desk.config import load_settings  # noqa: E402

PAGES = ["Charts", "Trades and reasoning", "Performance", "Activity and flags", "Costs"]
POLL_MS = 5000
DRY_RUN = "--dry-run" in sys.argv or os.environ.get("DESK_DASHBOARD_DRY_RUN") == "1"
SETTINGS_FILE = os.environ.get("DESK_DASHBOARD_SETTINGS", "")  # an alternative settings.toml, used by the tests

st.set_page_config(page_title="Agent trading desk", page_icon="📈", layout="wide")


@st.cache_resource(show_spinner=False)
def resources(dry_run: bool, settings_file: str) -> tuple[DashboardData, ChartServer]:
    """One data source and one chart endpoint for the life of the Streamlit process."""
    settings = load_settings(settings_file) if settings_file else load_settings()
    data = DashboardData.open(settings, dry_run)
    return data, ChartServer(data).start()


# ---------------------------------------------------------------- small display helpers


def pct(x: float | None, digits: int = 1) -> str:
    return "-" if x is None else f"{x * 100:+.{digits}f}%"


def num(x: float | None, fmt: str = ",.2f") -> str:
    return "-" if x is None else format(x, fmt)


UK = ZoneInfo("Europe/London")


def when(iso: str | None) -> str:
    """A stored UTC timestamp as UK time."""
    if not iso:
        return "-"
    try:
        moment = datetime.fromisoformat(str(iso))
    except ValueError:
        return str(iso)[:16].replace("T", " ")
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(UK).strftime("%Y-%m-%d %H:%M")


def table(rows: list[dict], empty: str, **kwargs):
    if not rows:
        st.info(empty)
        return None
    return st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", **kwargs)


def stats_table(stats) -> None:
    rows = [{
        "": s.setup, "Trades": s.trades, "Win %": num(None if s.win_rate is None else s.win_rate * 100, ".0f"),
        "Avg R": num(s.avg_r, "+.2f"), "Expectancy": num(s.expectancy, "+,.2f"), "Total P&L": num(s.total_pnl, "+,.2f"),
        "Avg hold (h)": num(s.avg_hold_hours, ".1f"),
    } for s in stats]
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")


# ---------------------------------------------------------------- page 1: charts


def page_charts(data: DashboardData, server: ChartServer) -> None:
    st.header("Charts")
    pairs = data.s.universe.instruments
    c1, c2, c3, _ = st.columns([1, 1, 1, 3])
    pair = c1.selectbox("Pair", pairs, key="chart_pair")
    tf = c2.selectbox("Timeframe", list(TIMEFRAMES), index=2, key="chart_tf")
    price = c3.selectbox("Price", list(PRICES), format_func=lambda p: PRICES[p].capitalize(), key="chart_price")

    template = (Path(__file__).parent / "chart.html").read_text(encoding="utf-8")
    html = (template.replace("__ENDPOINT__", server.url).replace("__PAIR__", pair).replace("__TF__", tf)
            .replace("__PRICE__", price).replace("__POLL_MS__", str(POLL_MS)))
    components.html(html, height=620)
    st.caption(
        f"Real OANDA candles only, never sample data. Bid prices by default, which is what TradingView's OANDA "
        f"charts plot. Times are UK time; daily candles are cut at 17:00 New York. Refreshes every {POLL_MS // 1000} "
        "seconds in place, so zoom and scroll are kept. Overlays are calculated from the candles shown, the same way "
        "the Technical agent's are (its own use mid prices). Trade lines: entry in the setup's colour, stop red, target green."
    )

    here = [t for t in data.open_trades() if t["instrument"] == pair]
    st.subheader(f"Open trades on {pair}")
    table([{
        "Side": t["side"], "Units": t["units"], "Entry": t["entry"], "Stop": t["stop"], "Target": t["target"],
        "Setup": t["setup"], "Opened": when(t["opened_at"]), "OANDA trade": t["oanda_trade_id"] or "-", "Source": t["source"],
    } for t in here], f"No open trade on {pair}.")


# ---------------------------------------------------------------- page 2: trades and reasoning


def _picked(event, rows: list[dict]) -> dict | None:
    chosen = getattr(getattr(event, "selection", None), "rows", None) if event is not None else None
    return rows[chosen[0]] if chosen else None


def page_trades(data: DashboardData) -> None:
    st.header("Trades and reasoning")
    open_rows, closed_rows = data.open_trades(), trade_data.closed_trades(data.log)
    st.caption("Click a row to see the full chain of reasoning behind that trade.")

    st.subheader(f"Open trades ({len(open_rows)})")
    open_event = table([{
        "Pair": t["instrument"], "Side": t["side"], "Units": t["units"], "Entry": t["entry"], "Stop": t["stop"],
        "Target": t["target"], "Setup": t["setup"], "Gate": t["gate_path"] or "-",
        "Conviction": num(t["conviction"], ".2f"), "Risk": num(t["initial_risk"]), "Opened": when(t["opened_at"]),
        "OANDA trade": t["oanda_trade_id"] or "-", "Source": t["source"],
    } for t in open_rows], "No open trades.", on_select="rerun", selection_mode="single-row", key="open_table")

    st.subheader(f"Closed trades ({len(closed_rows)})")
    closed_event = table([{
        "Pair": t["instrument"], "Side": t["side"], "Units": t["units"], "Entry": t["entry_price"],
        "Exit": t["exit_price"], "P&L": num(t["pnl"], "+,.2f"), "R": num(t["r_multiple"], "+.2f"),
        "Reason": t["reason"], "Setup": t["setup"], "Gate": t["gate_path"] or "-", "Closed": when(t["closed_at"]),
    } for t in closed_rows], "No closed trades yet.", on_select="rerun", selection_mode="single-row", key="closed_table")

    chosen = _picked(closed_event, closed_rows) or _picked(open_event, open_rows)
    if chosen is None:
        chosen = (open_rows or closed_rows or [None])[0]
        if chosen is None:
            return
        st.caption("Showing the first trade. Click any row above to switch.")
    render_chain(data, chosen)


def render_chain(data: DashboardData, trade: dict) -> None:
    chain = trade_data.trade_chain(data.log, trade.get("proposal_id"))
    st.divider()
    st.subheader(f"Reasoning chain: {trade['instrument']} {trade['side']}")
    if chain is None:
        st.warning("No reasoning trail in the log for this trade (it was not opened by a desk cycle).")
        return
    size, proposal = chain["size"], chain["proposal"]
    result = chain["closed"][0] if chain["closed"] else None

    m = st.columns([2.2, 1.3, 1.3, 1, 1.2, 1])
    m[0].metric("Setup", (chain["setup"] or "-").replace("_", " "))
    m[1].metric("Gate path", (chain["gate"] or {}).get("outcome", "-"))
    m[2].metric("Final conviction", num(chain["conviction"], ".2f"))
    m[3].metric("Units", f"{size['units_final'] or 0:,}")
    m[4].metric("Reward : risk", num(_rr(proposal), ".2f"))
    m[5].metric("R multiple", num(result["r_multiple"], "+.2f") if result else "open")
    st.caption(f"Cycle {chain['run_id']} at {when(chain['time'])} UK time. Outcome: {chain['status']}. {chain['detail']}")

    with st.expander("1. News and data brief", expanded=True):
        brief = chain["brief"]
        if brief:
            st.write(brief.get("summary", ""))
            table([{"Currency": i["currency"], "Impulse": i["impulse"], "Strength": i["strength"],
                    "Rates": i["rate_expectations"], "Summary": i["summary"]} for i in brief.get("impulses", [])],
                  "No currency impulses.")
            if brief.get("upcoming_risk_events"):
                st.write("**Risk events ahead:** " + "; ".join(brief["upcoming_risk_events"]))
        else:
            st.info("The brief for this cycle is not in the log.")

    with st.expander("2. Macro view", expanded=True):
        macro = chain["macro"] or {}
        st.write(f"**{macro.get('bias', '-')}**, conviction {num(macro.get('conviction'), '.2f')}")
        st.write(macro.get("thesis", ""))
        st.write("**Catalysts:** " + ("; ".join(macro.get("catalysts", [])) or "-"))
        st.write("**Invalidation:** " + macro.get("invalidation", "-"))

    with st.expander("3. Technical view and setup", expanded=True):
        tech = chain["technical"] or {}
        st.write(f"**{tech.get('bias', '-')}**, setup **{tech.get('setup', '-')}**, conviction "
                 f"{num(tech.get('conviction'), '.2f')}")
        st.write(tech.get("reasoning", ""))
        if tech.get("stop"):
            st.write(f"Entry zone {num(tech.get('entry_low'), '.5g')} to {num(tech.get('entry_high'), '.5g')}, stop "
                     f"{num(tech.get('stop'), '.5g')}, target {num(tech.get('target'), '.5g')}, valid until "
                     f"{tech.get('valid_until')}")

    with st.expander("4. Consensus gate", expanded=True):
        gate = chain["gate"] or {}
        st.write(f"**{gate.get('outcome', '-')}**: {gate.get('reason', '')} (size multiplier "
                 f"{num(gate.get('size_multiplier'), 'g')})")

    with st.expander("5. Devil's advocate", expanded=True):
        critique = chain["critique"] or {}
        st.write(f"Verdict **{critique.get('verdict', '-')}**, conviction penalty "
                 f"{num(critique.get('conviction_penalty'), '.2f')}")
        for arg in critique.get("counter_arguments", []):
            st.write(f"- {arg}")

    with st.expander("6. Risk engine checks (hard limits, plain code)", expanded=True):
        st.write("**Approved**" if chain["engine_approved"] else "**Rejected**" if chain["engine_approved"] is False else "-")
        table([{"Check": c["name"], "Result": "pass" if c["passed"] else "FAIL", "Detail": c["detail"]}
               for c in chain["engine_checks"]], "No risk engine verdict in the log.")

    with st.expander("7. Risk officer", expanded=True):
        review = chain["review"] or {}
        st.write(f"Decision **{review.get('decision', '-')}**, size multiplier {num(review.get('size_multiplier'), 'g')}")
        for reason in review.get("reasons", []):
            st.write(f"- {reason}")

    with st.expander("8. Size, levels and result", expanded=True):
        cuts = [name for name, cut in (("Devil's Advocate", size["advocate_reduced"]), ("Risk Officer", size["officer_reduced"])) if cut]
        st.write(f"Gate multiplier {num(size['gate_multiplier'], 'g')}. Size cut by: {', '.join(cuts) or 'nobody'}. "
                 f"Units {size['units_proposed'] or 0:,} proposed, {size['units_final'] or 0:,} final.")
        st.write(f"Entry {proposal.get('entry_price')}, stop {proposal.get('stop_loss')}, target "
                 f"{proposal.get('take_profit')} (levels from {chain['levels_source']}). {proposal.get('rationale', '')}")
        fill = chain["fill"]
        if fill:
            venue = f"OANDA practice trade {fill['oanda_trade_id']}" if fill.get("oanda_trade_id") else "paper"
            st.write(f"Filled {fill['side']} {fill['units']:,} at {fill['price']} ({venue}).")
        if result:
            st.write(f"Closed at {result['exit_price']} ({result['reason']}): {result['pnl']:+,.2f}, "
                     f"{num(result['r_multiple'], '+.2f')}R on an initial risk of {num(result['initial_risk'])}.")
        else:
            st.write("Still open.")


def _rr(proposal: dict) -> float | None:
    try:
        risk = abs(proposal["entry_price"] - proposal["stop_loss"])
        return abs(proposal["take_profit"] - proposal["entry_price"]) / risk if risk else None
    except (KeyError, TypeError):
        return None


# ---------------------------------------------------------------- page 3: performance


def page_performance(data: DashboardData) -> None:
    st.header("Performance")
    lookback = st.slider("Benchmark window (days)", 30, 250, 90, step=10)
    result = data.performance(lookback)
    ccy = data.s.account.currency

    st.subheader(f"Equity against benchmarks ({ccy})")
    long = pd.DataFrame(
        [{"Date": pd.Timestamp(d), "Line": name, "Value": v} for name, series in result["series"].items() for d, v in series]
    )
    if not long.empty:
        base = alt.Chart(long).encode(
            x=alt.X("Date:T", title=None),
            y=alt.Y("Value:Q", title=ccy, scale=alt.Scale(zero=False)),  # the differences are small against 100,000
            color=alt.Color("Line:N", title=None, sort=list(result["series"]), legend=alt.Legend(orient="bottom")),
            tooltip=["Date:T", "Line:N", alt.Tooltip("Value:Q", format=",.2f")],
        )
        # the desk also gets points, so a single day of history is still visible
        desk_points = base.transform_filter(alt.datum.Line == "Desk").mark_point(size=70, filled=True)
        st.altair_chart(base.mark_line() + desk_points, width="stretch")
    desk = result["series"]["Desk"]
    if len(desk) < 3:
        st.info(f"The desk has {len(desk)} day(s) of equity history. Its Sharpe ratio, drawdown, correlation and the "
                "volatility matched line appear once there are at least three trading days.")
    st.caption(
        f"Every line starts from {result['start_equity']:,.0f} {ccy} on {result['start']}. S&P 500 is OANDA's "
        "SPX500_USD daily close, in USD with no currency conversion. Cash compounds daily at SONIA (Bank of England "
        "IUDSOIA). The trend following baseline is always long or short each desk pair on its daily EMA 20 / 50, "
        "sized to the desk's risk per trade. The volatility matched line is the S&P 500 scaled to the desk's own volatility."
    )
    if result["missing"]:
        st.warning("No market data for: " + ", ".join(result["missing"]) + ". Those lines are left out rather than "
                   "invented. Dry run mode is offline; start the dashboard without --dry-run to load them.")

    st.subheader("Headline numbers")
    table([{
        "": r["name"], "Days": r["days"], "Return": pct(r["total_return"]), "Volatility (ann.)": pct(r["volatility"]),
        "Sharpe (over cash)": num(r["sharpe"], ".2f"), "Max drawdown": pct(r["max_drawdown"]),
        "Correlation to S&P 500": num(r["corr_to_market"], "+.2f"),
    } for r in result["summary"]], "No series to summarise yet.")

    closed = data.log.closed_trades()
    st.subheader(f"Closed trades: breakdowns ({len(closed)})")
    if not closed:
        st.info("No closed trades yet. Breakdowns by setup, gate path and pair, and the R distribution, appear here.")
        return
    tabs = st.tabs(["By setup", "By gate path", "By pair"])
    for tab, key in zip(tabs, ("setup", "gate_path", "instrument")):
        with tab:
            stats_table(perf.group_stats(closed, key))
    st.subheader("R multiple distribution")
    dist = perf.r_distribution(closed)
    if dist:
        st.bar_chart(pd.DataFrame(dist, columns=["R bucket", "Trades"]), x="R bucket", y="Trades")
    else:
        st.info("No closed trade has an R multiple yet.")


# ---------------------------------------------------------------- page 4: activity and flags


def page_activity(data: DashboardData) -> None:
    st.header("Activity and flags")
    st.subheader("Latest cycles")
    table([{
        "Started (UK)": when(c["started_at"]), "Mode": c["mode"], "Market open": c["market_open"], "Mirror": c["mirror"],
        "Traded": c["traded"], "Exits": c["exits"], "Errors": c["errors"], "Flags": c["flags"],
        "Equity": num(c["equity"]), "Tokens": c["tokens"], "Outcomes": c["outcomes"], "Notes": c["notes"],
    } for c in activity.cycles(data.log)], "No cycles in this database yet.")

    st.subheader("Reconciliation flags")
    table([{"Time (UK)": when(f["time"]), "Kind": f["kind"], "Pair": f["instrument"] or "-", "Detail": f["detail"]}
           for f in activity.flags(data.log)], "No flags. The book and OANDA have agreed on every cycle.")

    st.subheader("Errors")
    table([{"Time (UK)": when(e["time"]), "Kind": e["kind"], "Where": e["where"] or "-", "Detail": e["detail"]}
           for e in activity.errors(data.log)], "No errors logged.")

    st.subheader("Conflicts (macro against technical)")
    table([{"Time (UK)": when(c["time"]), "Pair": c["instrument"], "Reason": c["reason"]}
           for c in activity.conflicts(data.log)], "No conflicts logged.")

    st.subheader("Filtered setups")
    st.caption("Setups the Technical agent named that did not become a trade, and where each one stopped.")
    views = data.log.technical_views()
    table([{"Setup": v.setup, "Seen": v.seen, "Long / short": v.directional, "Traded": v.traded,
            "Filtered at": ", ".join(f"{k} {n}" for k, n in v.filtered_at.items()) or "-"}
           for v in view_stats(views) if v.setup != "none"], "No technical views logged yet.")
    table([{"Time (UK)": when(f["time"]), "Pair": f["instrument"], "Setup": f["setup"], "Bias": f["bias"],
            "Conviction": f["conviction"], "Gate": f["gate"] or "-", "Filtered at": f["filtered_at"],
            "Reasoning": f["reasoning"]} for f in activity.filtered_setups(data.log)], "No setup has been filtered out yet.")


# ---------------------------------------------------------------- page 5: costs


def page_costs(data: DashboardData) -> None:
    st.header("Costs")
    prices = data.s.budget.prices
    by_cycle = activity.cost_by_cycle(data.log, prices)
    by_agent = activity.cost_by_agent(data.log, prices)
    totals = activity.cost_totals(by_cycle)

    m = st.columns(4)
    m[0].metric("Cycles", totals["cycles"])
    m[1].metric("Tokens", f"{totals['tokens']:,}")
    m[2].metric("Estimated spend", f"${totals['cost_usd']:.4f}")
    m[3].metric("Average per cycle", f"${totals['avg_cost_usd']:.4f}")
    st.caption("Estimates from the price table in config/settings.toml ([budget.prices]), in USD. "
               "Dry runs use a scripted model and cost nothing.")

    st.subheader("Per agent")
    table([{"Agent": a["agent"], "Model": a["model"], "Calls": a["calls"], "Input tokens": a["input_tokens"],
            "Output tokens": a["output_tokens"], "Estimated spend ($)": round(a["cost_usd"], 4)} for a in by_agent],
          "No model calls logged yet.")
    if any(a["cost_usd"] for a in by_agent):
        st.bar_chart(pd.DataFrame(by_agent), x="agent", y="cost_usd")

    st.subheader("Per cycle")
    table([{"Started (UK)": when(c["started_at"]), "Mode": c["mode"], "Calls": c["calls"],
            "Input tokens": c["input_tokens"], "Output tokens": c["output_tokens"],
            "Budget used": f"{c['tokens']:,} of {c['budget']:,}", "Estimated spend ($)": round(c["cost_usd"], 4)}
           for c in by_cycle], "No cycles in this database yet.")
    if any(c["cost_usd"] for c in by_cycle):
        st.bar_chart(pd.DataFrame(by_cycle).iloc[::-1], x="started_at", y="cost_usd")


# ---------------------------------------------------------------- shell


def main() -> None:
    try:
        data, server = resources(DRY_RUN, SETTINGS_FILE)
    except Exception as exc:
        st.error(f"The dashboard could not start: {exc}")
        st.stop()

    wanted = st.query_params.get("page", "")
    start = next((i for i, p in enumerate(PAGES) if p.lower().startswith(wanted.lower())), 0) if wanted else 0
    with st.sidebar:
        st.title("Agent trading desk")
        page = st.radio("Page", PAGES, index=start)
        st.divider()
        if DRY_RUN:
            st.warning("DRY RUN: dry run database, offline. Nothing here is a market view.")
        else:
            st.success("Live book, OANDA practice account.")
        st.caption(f"Database: {data.log.path.name}")
        st.caption("Read only. This dashboard cannot place, edit or close orders.")
        if st.button("Refresh data"):
            st.rerun()
        for source, problem in data.problems.items():
            st.error(f"{source}: {problem}")
        st.divider()
        st.caption("Setup colours")
        st.markdown(" ".join(f"<span style='color:{c}'>●</span> {name}<br>" for name, c in SETUP_COLORS.items()),
                    unsafe_allow_html=True)

    if page == "Charts":
        page_charts(data, server)
    elif page == "Trades and reasoning":
        page_trades(data)
    elif page == "Performance":
        page_performance(data)
    elif page == "Activity and flags":
        page_activity(data)
    else:
        page_costs(data)


main()
