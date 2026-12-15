"""Alpaca paper-trading client. Every request is checked against the paper endpoint."""
import time

import requests

from . import config


class BrokerError(RuntimeError):
    pass


class Alpaca:
    def __init__(self) -> None:
        config.paper_guard()
        if not (config.ALPACA_KEY and config.ALPACA_SECRET):
            raise SystemExit("Missing ALPACA_API_KEY_ID / ALPACA_API_SECRET_KEY.")
        self.s = requests.Session()
        self.s.headers.update({
            "APCA-API-KEY-ID": config.ALPACA_KEY,
            "APCA-API-SECRET-KEY": config.ALPACA_SECRET,
        })

    # ---- plumbing ----
    def _req(self, method: str, base: str, path: str, **kw):
        if base not in (config.PAPER_URL, config.DATA_URL):
            raise BrokerError("blocked: non-paper endpoint")
        for attempt in range(3):
            r = self.s.request(method, base + path, timeout=30, **kw)
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(2 * (attempt + 1))
                continue
            if r.status_code >= 400:
                raise BrokerError(f"{method} {path} -> {r.status_code}: {r.text[:300]}")
            return r.json() if r.text else {}
        raise BrokerError(f"{method} {path} failed after retries")

    def trade(self, method, path, **kw):
        return self._req(method, config.PAPER_URL, path, **kw)

    def data(self, path, **kw):
        return self._req("GET", config.DATA_URL, path, **kw)

    # ---- account ----
    def account(self):
        return self.trade("GET", "/v2/account")

    def clock(self):
        return self.trade("GET", "/v2/clock")

    def calendar(self, start: str, end: str):
        return self.trade("GET", "/v2/calendar", params={"start": start, "end": end})

    def positions(self):
        return self.trade("GET", "/v2/positions")

    def asset(self, symbol: str):
        return self.trade("GET", f"/v2/assets/{symbol}")

    def orders(self, status="all", after=None, limit=500, nested=True):
        params = {"status": status, "limit": limit, "nested": str(nested).lower(), "direction": "desc"}
        if after:
            params["after"] = after
        return self.trade("GET", "/v2/orders", params=params)

    def order_by_client_id(self, client_order_id: str):
        return self.trade("GET", "/v2/orders:by_client_order_id",
                          params={"client_order_id": client_order_id})

    def cancel_order(self, order_id: str):
        return self.trade("DELETE", f"/v2/orders/{order_id}")

    def cancel_symbol_orders(self, symbol: str):
        for o in self.orders(status="open", nested=False):
            if o["symbol"] == symbol:
                try:
                    self.cancel_order(o["id"])
                except BrokerError:
                    pass

    def close_position(self, symbol: str, qty: int | None = None):
        self.cancel_symbol_orders(symbol)
        time.sleep(1)
        params = {"qty": str(qty)} if qty else None
        return self.trade("DELETE", f"/v2/positions/{symbol}", params=params)

    def buy_bracket(self, symbol: str, qty: int, limit_price: float, stop_price: float,
                    take_profit: float, client_order_id: str):
        body = {
            "symbol": symbol, "qty": str(qty), "side": "buy", "type": "limit",
            "limit_price": f"{limit_price:.2f}", "time_in_force": "day",
            "order_class": "bracket",
            "take_profit": {"limit_price": f"{take_profit:.2f}"},
            "stop_loss": {"stop_price": f"{stop_price:.2f}"},
            "client_order_id": client_order_id,
        }
        return self.trade("POST", "/v2/orders", json=body)

    # ---- market data ----
    def snapshots(self, symbols: list[str]) -> dict:
        if not symbols:
            return {}
        return self.data("/v2/stocks/snapshots",
                         params={"symbols": ",".join(sorted(set(symbols))), "feed": "iex"})

    def latest_trade_price(self, symbol: str) -> float | None:
        snap = self.snapshots([symbol]).get(symbol) or {}
        return (snap.get("latestTrade") or {}).get("p")

    def news(self, start_iso: str, limit: int = 50, max_pages: int = 6) -> list[dict]:
        out, token = [], None
        for _ in range(max_pages):
            params = {"start": start_iso, "limit": limit, "sort": "desc", "include_content": "false"}
            if token:
                params["page_token"] = token
            page = self.data("/v1beta1/news", params=params)
            out.extend(page.get("news", []))
            token = page.get("next_page_token")
            if not token:
                break
        return out
