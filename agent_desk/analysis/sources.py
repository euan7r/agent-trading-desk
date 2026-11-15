"""Where the dashboard's data comes from: the event log, OANDA practice (read only) and benchmarks.

Every fetch goes through the SQLite cache with a short time to live, so a page that redraws
every few seconds does not hammer OANDA or the Bank of England. In dry run mode nothing touches
the network: cached copies of real data are replayed, and anything never cached is simply missing.
The dashboard never shows synthetic sample data: with no real candles it says "No market data".

Read only by construction: the only OANDA client used here is `OandaTradeReader`, which has no
method that sends an order.
"""

from __future__ import annotations

from bisect import bisect_right
from datetime import date, datetime, timedelta, timezone
from typing import Any

from agent_desk.analysis import performance as perf
from agent_desk.analysis import trades as trade_data
from agent_desk.analysis.chartdata import PRICES, TIMEFRAMES, chart_payload
from agent_desk.config import Settings
from agent_desk.data.cache import DataCache, OfflineMiss, http_get
from agent_desk.fx import conversion_pairs, quote_to_account_rate
from agent_desk.oanda_trading import OandaTrade, OandaTradeReader
from agent_desk.schemas import Candle, Quote
from agent_desk.storage import EventLog

SPX = "SPX500_USD"
SONIA_SERIES = "IUDSOIA"
SONIA_URL = (
    "https://www.bankofengland.co.uk/boeapps/database/_iadb-fromshowcolumns.asp?csv.x=yes"
    "&Datefrom={start}&Dateto=now&SeriesCodes=" + SONIA_SERIES + "&CSVF=TN&UsingCodes=Y&VPD=Y&VFD=N"
)
CHART_BARS = {"M15": 300, "H1": 300, "H4": 300, "D": 250}
ENGINE_BARS = (250, 150)  # the counts the trading cycle caches, replayed by the dashboard when offline
LIVE_TTL = timedelta(seconds=4)
DAILY_TTL = timedelta(minutes=30)
SONIA_TTL = timedelta(hours=12)


def parse_sonia(raw: bytes | str) -> list[tuple[date, float]]:
    """Rows of the Bank of England CSV (`DATE,IUDSOIA` then `03 Nov 2026,3.9852`) as (date, annual %)."""
    text = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else raw
    out = []
    for line in text.splitlines()[1:]:
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 2:
            continue
        try:
            out.append((datetime.strptime(parts[0], "%d %b %Y").date(), float(parts[1])))
        except ValueError:
            continue  # blank value or a footer line
    return out


class DashboardData:
    def __init__(
        self,
        settings: Settings,
        log: EventLog,
        cache: DataCache,
        feed: Any | None = None,
        reader: OandaTradeReader | None = None,
        dry_run: bool = False,
        fetch_url=http_get,
    ):
        self.s = settings
        self.log = log
        self.cache = cache
        self.feed = feed
        self.reader = reader
        self.dry_run = dry_run
        self._fetch_url = fetch_url
        self.missing: set[str] = set()      # real data that could not be had (offline and never cached)
        self.problems: dict[str, str] = {}  # source → last failure, shown on the page

    @classmethod
    def open(cls, settings: Settings, dry_run: bool) -> DashboardData:
        if dry_run:
            log = EventLog(settings.dry_run_db_file)
            source = EventLog(settings.db_file) if settings.db_file.exists() else log
            return cls(settings, log, DataCache(source, offline=True), dry_run=True)
        secrets = settings.secrets
        if not secrets.oanda_api_token or not secrets.oanda_account_id:
            raise RuntimeError(
                "OANDA_API_TOKEN or OANDA_ACCOUNT_ID is empty in .env. Fill them in, or start the dashboard "
                "on the dry run data: streamlit run dashboard/app.py -- --dry-run"
            )
        log = EventLog(settings.db_file)
        reader = OandaTradeReader(secrets.oanda_api_token, secrets.oanda_account_id, secrets.oanda_env)
        return cls(settings, log, DataCache(log), feed=reader, reader=reader)

    # ------------------------------------------------------------ market data

    def candles(
        self, instrument: str, granularity: str, count: int, ttl: timedelta = LIVE_TTL, price: str = "M"
    ) -> list[Candle]:
        """Real OANDA candles of one price side (M mid, B bid, A ask), or an empty list. Never sample data."""
        if price not in PRICES:
            raise ValueError("price must be B (bid), M (mid) or A (ask)")

        def key(n: int) -> str:  # mid keeps the key the trading cycle writes, so its cached candles can be replayed
            return f"candles:{instrument}:{granularity}:{n}" + ("" if price == "M" else f":{price}")

        def fetch() -> list[dict[str, Any]]:
            return [c.model_dump(mode="json") for c in self.feed.get_candles(instrument, granularity, count, price=price)]

        label = f"{instrument} {granularity} {PRICES[price]}"
        if self.cache.offline:
            for n in dict.fromkeys((count, *ENGINE_BARS)):
                try:
                    found = [Candle.model_validate(c) for c in self.cache.get(key(n), fetch)]
                    self.missing.discard(label)
                    return found
                except OfflineMiss:
                    continue
            self.missing.add(label)
            return []
        try:
            raw = self.cache.get(key(count), fetch, ttl=ttl, stale_ok=True)
            self.problems.pop("OANDA candles", None)
        except Exception as exc:
            self.problems["OANDA candles"] = f"{type(exc).__name__}: {str(exc)[:120]}"
            return []
        return [Candle.model_validate(c) for c in raw]

    def oanda_open_trades(self) -> list[OandaTrade] | None:
        """Open trades on the practice account, or None when there is no account to ask (dry run) or it failed."""
        if self.reader is None:
            return None
        try:
            raw = self.cache.get(
                "dashboard:open_trades", lambda: [t.model_dump(mode="json") for t in self.reader.open_trades()],
                ttl=LIVE_TTL, stale_ok=True,
            )
            self.problems.pop("OANDA trades", None)
        except Exception as exc:
            self.problems["OANDA trades"] = f"{type(exc).__name__}: {str(exc)[:120]}"
            return None
        return [OandaTrade.model_validate(t) for t in raw]

    def open_trades(self) -> list[dict[str, Any]]:
        return trade_data.open_trades(self.log, self.oanda_open_trades())

    def chart(self, instrument: str, timeframe: str, price: str = "B") -> dict[str, Any]:
        """Chart data from real candles only. Bid by default, which is what TradingView's OANDA charts plot."""
        if instrument not in self.s.universe.instruments:
            raise ValueError(f"{instrument} is not in the desk universe")
        if timeframe not in TIMEFRAMES:
            raise ValueError(f"timeframe must be one of {', '.join(TIMEFRAMES)}")
        if price not in PRICES:
            raise ValueError("price must be B (bid), M (mid) or A (ask)")
        candles = self.candles(instrument, timeframe, CHART_BARS[timeframe], price=price)
        daily = candles if timeframe == "D" else self.candles(instrument, "D", CHART_BARS["D"], DAILY_TTL, price=price)
        payload = chart_payload(
            instrument, timeframe, candles, daily, self.open_trades(), self.log.closed_trades(), price=price,
        )
        if not candles:
            why = self.problems.get("OANDA candles")
            if why is None and self.cache.offline:
                why = ("Dry run mode is offline and no real candles are cached for this chart. "
                       "Start the dashboard without --dry-run to load them from OANDA.")
            payload["no_data_reason"] = why or "OANDA returned no candles."
        return payload

    # ------------------------------------------------------------ benchmarks

    def sonia(self, start: date) -> list[tuple[date, float]]:
        month = start.replace(day=1)
        url = SONIA_URL.format(start=month.strftime("%d/%b/%Y"))
        try:
            raw = self.cache.get(
                f"boe:{SONIA_SERIES}:{month.isoformat()}",
                lambda: [(d.isoformat(), v) for d, v in parse_sonia(self._fetch_url(url))],
                ttl=SONIA_TTL, stale_ok=True,
            )
            self.problems.pop("SONIA", None)
        except OfflineMiss:
            self.missing.add("SONIA")
            return []
        except Exception as exc:
            self.problems["SONIA"] = f"{type(exc).__name__}: {str(exc)[:120]}"
            return []
        return [(date.fromisoformat(d), float(v)) for d, v in raw]

    def _to_account(self, closes: dict[str, perf.Series]):
        """A function giving the quote currency → account currency rate for a pair on a day, from daily closes."""
        ccy = self.s.account.currency
        index = {p: ([d for d, _ in s], [v for _, v in s]) for p, s in closes.items()}

        def rate(pair: str, day: date) -> float:
            quotes = {}
            for name, (days, values) in index.items():
                i = bisect_right(days, day)
                if i:
                    quotes[name] = Quote(instrument=name, bid=values[i - 1], ask=values[i - 1])
            try:
                return quote_to_account_rate(pair, quotes, ccy)
            except KeyError:
                return 0.0  # no conversion rate that day: the baseline takes no position

        return rate

    def performance(self, lookback_days: int = 90, today: date | None = None) -> dict[str, Any]:
        """The desk's equity next to its benchmarks over the lookback window, and the headline statistics."""
        today = today or datetime.now(timezone.utc).date()
        desk = perf.daily_equity(self.log.equity_curve())
        start = min([today - timedelta(days=lookback_days)] + ([desk[0][0]] if desk else []))
        start_equity = desk[0][1] if desk else self.s.account.starting_equity

        universe = self.s.universe.instruments
        daily = {p: self.candles(p, "D", CHART_BARS["D"], DAILY_TTL)
                 for p in universe + conversion_pairs(universe, self.s.account.currency)}
        spx_raw = perf.clip(perf.daily_closes(self.candles(SPX, "D", CHART_BARS["D"], DAILY_TTL)), start)
        spx = perf.rebase(spx_raw, start_equity)

        days = sorted({d for d, _ in spx} | {d for d, _ in desk} | {start, today})
        rates = self.sonia(start)
        cash = perf.cash_at_rate(rates, days, start_equity) if rates else []  # no rate, no line: never a made up one
        trend = perf.trend_baseline(
            {p: daily[p] for p in universe}, self._to_account({p: perf.daily_closes(c) for p, c in daily.items()}),
            start_equity, self.s.risk.max_risk_per_trade_pct, start,
            self.s.structure.atr_period, self.s.structure.atr_stop_multiple,
        )
        matched = perf.vol_matched(spx, perf.volatility(desk))

        series = {
            "Desk": desk,
            "S&P 500": spx,
            "Cash at SONIA": cash,
            "Trend following baseline": trend,
            "S&P 500 at the desk's volatility": matched,
        }
        return {
            "start": start,
            "start_equity": start_equity,
            "series": series,
            "summary": [perf.summary_row(name, s, cash, None if name == "S&P 500" else spx)
                        for name, s in series.items() if s],
            "missing": sorted(k for k in self.missing if " D " in k or k == "SONIA"),
        }
