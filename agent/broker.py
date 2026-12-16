"""Thin Alpaca REST client. Paper endpoint only."""
import time

import requests

from .config import ALPACA_KEY, ALPACA_SECRET, ALPACA_TRADING_URL, ALPACA_DATA_URL

assert "paper-api" in ALPACA_TRADING_URL, "This build must only ever talk to the paper account"


class BrokerError(Exception):
    pass


class Alpaca:
    def __init__(self, key=ALPACA_KEY, secret=ALPACA_SECRET, session=None):
        self.s = session or requests.Session()
        self.s.headers.update({
            "APCA-API-KEY-ID": key,
            "APCA-API-SECRET-KEY": secret,
            "accept": "application/json",
        })

    # ---- plumbing -----------------------------------------------------------
    def _req(self, method, base, path, retries=3, **kw):
        url = base + path
        for attempt in range(retries):
            try:
                r = self.s.request(method, url, timeout=20, **kw)
            except requests.RequestException as e:
                if attempt == retries - 1:
                    raise BrokerError(f"{method} {path}: {e}")
                time.sleep(2 * (attempt + 1))
                continue
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(2 * (attempt + 1))
                continue
            if r.status_code >= 400:
                raise BrokerError(f"{method} {path} -> {r.status_code}: {r.text[:300]}")
            if r.status_code == 204 or not r.text:
                return {}
            return r.json()
        raise BrokerError(f"{method} {path}: retries exhausted")

    def t(self, method, path, **kw):
        return self._req(method, ALPACA_TRADING_URL, path, **kw)

    def d(self, method, path, **kw):
        return self._req(method, ALPACA_DATA_URL, path, **kw)

    # ---- account ------------------------------------------------------------
    def account(self):
        return self.t("GET", "/v2/account")

    def lock_down_account(self):
        """Broker-side guard rails: no margin (so we can never spend cash we don't
        have) and no shorting. Belt and braces on top of our own checks."""
        try:
            return self.t("PATCH", "/v2/account/configurations",
                          json={"max_margin_multiplier": "1", "no_shorting": True})
        except BrokerError as e:
            return {"error": str(e)}

    def clock(self):
        return self.t("GET", "/v2/clock")

    def calendar(self, start, end):
        return self.t("GET", "/v2/calendar", params={"start": start, "end": end})

    def positions(self):
        return self.t("GET", "/v2/positions")

    def open_orders(self):
        return self.t("GET", "/v2/orders", params={"status": "open", "limit": 500, "nested": "true"})

    def order(self, order_id):
        return self.t("GET", f"/v2/orders/{order_id}", params={"nested": "true"})

    def asset(self, symbol):
        try:
            return self.t("GET", f"/v2/assets/{symbol}")
        except BrokerError:
            return None

    # ---- orders -------------------------------------------------------------
    def bracket_buy(self, symbol, qty, take_profit, stop_loss, client_order_id):
        body = {
            "symbol": symbol, "qty": str(int(qty)), "side": "buy", "type": "market",
            # GTC so the stop-loss leg keeps protecting the position overnight.
            "time_in_force": "gtc",
            "order_class": "bracket",
            "take_profit": {"limit_price": f"{take_profit:.2f}"},
            "stop_loss": {"stop_price": f"{stop_loss:.2f}"},
            "client_order_id": client_order_id,
        }
        return self.t("POST", "/v2/orders", json=body, retries=1)

    def sell_qty(self, symbol, qty, client_order_id):
        return self.t("POST", "/v2/orders", retries=1, json={
            "symbol": symbol, "qty": str(int(qty)), "side": "sell", "type": "market",
            "time_in_force": "day", "client_order_id": client_order_id,
        })

    def cancel_orders_for(self, symbol):
        flat = self.t("GET", "/v2/orders", params={"status": "open", "limit": 500, "symbols": symbol})
        for o in flat:
            if o.get("symbol") == symbol:
                try:
                    self.t("DELETE", f"/v2/orders/{o['id']}")
                except BrokerError:
                    pass
        time.sleep(1.5)

    def close_position(self, symbol):
        self.cancel_orders_for(symbol)
        return self.t("DELETE", f"/v2/positions/{symbol}", retries=1)

    def wait_fill(self, order_id, seconds=12):
        o = {}
        for _ in range(seconds):
            o = self.order(order_id)
            if o.get("status") in ("filled", "canceled", "rejected", "expired"):
                return o
            time.sleep(1)
        return o

    # ---- market data --------------------------------------------------------
    def snapshots(self, symbols):
        out = {}
        symbols = sorted({s for s in symbols if s and s.replace(".", "").isalpha()})
        for i in range(0, len(symbols), 50):
            chunk = symbols[i:i + 50]
            try:
                data = self.d("GET", "/v2/stocks/snapshots",
                              params={"symbols": ",".join(chunk), "feed": "iex"})
                out.update(data or {})
            except BrokerError:
                continue
        return out

    def news(self, start_iso, limit=50, pages=3):
        items, token = [], None
        for _ in range(pages):
            params = {"start": start_iso, "limit": limit, "sort": "desc", "include_content": "false"}
            if token:
                params["page_token"] = token
            data = self.d("GET", "/v1beta1/news", params=params)
            items += data.get("news", [])
            token = data.get("next_page_token")
            if not token:
                break
        return items


def last_price(snap):
    """Best available price from an Alpaca snapshot."""
    if not snap:
        return None
    for k in ("latestTrade", "minuteBar", "dailyBar"):
        v = snap.get(k) or {}
        p = v.get("p") or v.get("c")
        if p:
            return float(p)
    return None


def avg_dollar_volume(snap):
    bar = (snap or {}).get("prevDailyBar") or (snap or {}).get("dailyBar") or {}
    try:
        return float(bar.get("v", 0)) * float(bar.get("c", 0))
    except (TypeError, ValueError):
        return 0.0
