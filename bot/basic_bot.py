# bot/basic_bot.py
import os
import time
import requests
from decimal import Decimal, ROUND_UP
from dotenv import load_dotenv
from .utils import sign_params
from .logger import get_logger

load_dotenv()  # loads .env from project root

logger = get_logger("BasicBot")


def _round_step_size(qty: float, step_size_str: str) -> float:
    """
    Round qty up to nearest stepSize using Decimal to avoid float issues.
    Returns float with normalized Decimal representation.
    """
    step = Decimal(step_size_str)
    q = Decimal(str(qty))
    # divide, ceil, multiply back
    rounded = ((q / step).quantize(0, rounding=ROUND_UP)) * step
    # normalize to remove exponential form
    return float(rounded.normalize())


class BasicBot:
    def __init__(self, api_key=None, api_secret=None, base_url=None):
        self.api_key = api_key or os.getenv("BINANCE_API_KEY")
        self.api_secret = api_secret or os.getenv("BINANCE_API_SECRET")
        self.base_url = base_url or os.getenv("BASE_URL") or "https://testnet.binancefuture.com"
        if not all([self.api_key, self.api_secret]):
            raise ValueError("API key/secret not provided. Put them in .env or pass directly.")
        self._session = requests.Session()
        self._session.headers.update({"X-MBX-APIKEY": self.api_key})
        # compute server time offset (ms)
        self._time_offset_ms = 0
        try:
            self._sync_time_with_server()
        except Exception as e:
            logger.warning("Could not sync time with server on init: %s. Will attempt per-request if needed.", e)

        logger.info(f"Initialized BasicBot with base_url={self.base_url} time_offset_ms={self._time_offset_ms}")

    def _current_millis(self):
        return int(time.time() * 1000)

    def _sync_time_with_server(self):
        """
        Get server time from Binance and compute offset = server - local (milliseconds).
        Cache offset in self._time_offset_ms.
        """
        try:
            url = f"{self.base_url}/fapi/v1/time"
            logger.info("Requesting server time from %s", url)
            resp = self._session.get(url, timeout=10)
            resp.raise_for_status()
            j = resp.json()
            server_time = int(j.get("serverTime"))
            local_time = self._current_millis()
            self._time_offset_ms = server_time - local_time
            logger.info("Synced time. server_time=%s local_time=%s offset_ms=%s",
                        server_time, local_time, self._time_offset_ms)
            return self._time_offset_ms
        except Exception as e:
            logger.exception("Failed to fetch server time: %s", e)
            raise

    def _get_timestamp(self):
        """
        Returns adjusted timestamp (ms) using server offset.
        """
        return self._current_millis() + int(self._time_offset_ms)

    def _signed_request(self, method: str, path: str, params: dict):
        """
        Performs a signed request. If Binance returns timestamp error (-1021),
        resync with server time and retry once.
        """
        params = params.copy() if params else {}
        # Use adjusted timestamp
        params["timestamp"] = self._get_timestamp()
        signature = sign_params(params, self.api_secret)
        params["signature"] = signature
        url = f"{self.base_url}{path}"
        logger.info(f"REQ -> {method} {url} params={params}")
        resp = self._session.request(method, url, params=params, timeout=15)
        logger.info(f"RESP <- {resp.status_code} {resp.text}")

        # If timestamp error, resync time and retry once
        if resp.status_code == 400:
            try:
                j = resp.json()
                code = j.get("code")
            except Exception:
                j = None
                code = None
            if code == -1021 or (isinstance(j, dict) and "timestamp" in str(j).lower()):
                logger.warning("Timestamp error detected from server (code=%s). Resyncing time and retrying once.", code)
                try:
                    self._sync_time_with_server()
                    # rebuild timestamp + signature
                    params = params.copy()
                    params.pop("signature", None)
                    params["timestamp"] = self._get_timestamp()
                    params["signature"] = sign_params(params, self.api_secret)
                    logger.info("Retry REQ -> %s %s params=%s", method, url, params)
                    resp = self._session.request(method, url, params=params, timeout=15)
                    logger.info("Retry RESP <- %s %s", resp.status_code, resp.text)
                except Exception as e:
                    logger.exception("Retry after time sync failed: %s", e)
                    resp.raise_for_status()

        resp.raise_for_status()
        return resp.json()

    def _public_request(self, method: str, path: str, params: dict = None):
        url = f"{self.base_url}{path}"
        logger.info(f"PUB REQ -> {method} {url} params={params}")
        resp = self._session.request(method, url, params=params, timeout=15)
        logger.info(f"PUB RESP <- {resp.status_code} {resp.text}")
        resp.raise_for_status()
        return resp.json()

    def validate_symbol(self, symbol: str) -> bool:
        path = "/fapi/v1/exchangeInfo"
        data = self._public_request("GET", path, params={})
        symbols = {s["symbol"] for s in data.get("symbols", [])}
        valid = symbol.upper() in symbols
        if not valid:
            logger.warning(f"Symbol {symbol} not found in exchangeInfo.")
        return valid

    # -------------------------
    # Helpers for validation
    # -------------------------
    def get_symbol_exchange_info(self, symbol: str):
        """Return the symbol dict from exchangeInfo (caches could be added)."""
        info = self._public_request("GET", "/fapi/v1/exchangeInfo", params={})
        for s in info.get("symbols", []):
            if s["symbol"].upper() == symbol.upper():
                return s
        return None

    def get_current_price(self, symbol: str) -> float:
        """Get latest price for symbol using ticker/price."""
        path = "/fapi/v1/ticker/price"
        resp = self._public_request("GET", path, params={"symbol": symbol.upper()})
        return float(resp["price"])

    # -------------------------
    # Orders
    # -------------------------
    def place_market_order(self, symbol: str, side: str, quantity: float, reduceOnly: bool=False):
        """
        Place a MARKET order. This method validates symbol, min notional and step size,
        then rounds up the quantity to a valid step and places the order.
        """
        if side.upper() not in ("BUY", "SELL"):
            raise ValueError("side must be BUY or SELL")
        if quantity <= 0:
            raise ValueError("quantity must be > 0")

        # fetch symbol info and current price
        sym_info = self.get_symbol_exchange_info(symbol)
        if not sym_info:
            raise ValueError("Symbol not found in exchangeInfo")

        # find filters
        lot_filter = next((f for f in sym_info["filters"] if f["filterType"] == "LOT_SIZE"), None)
        min_notional_filter = next((f for f in sym_info["filters"] if f["filterType"] in ("MIN_NOTIONAL", "NOTIONAL")), None)
        if not lot_filter:
            raise RuntimeError("LOT_SIZE filter missing for symbol")

        step_size = lot_filter["stepSize"]
        min_qty = float(lot_filter.get("minQty", "0"))
        # min_notional might be under different keys depending on response
        min_notional = 0.0
        if min_notional_filter:
            min_notional = float(min_notional_filter.get("minNotional", min_notional_filter.get("notional", "0")))

        # get current market price
        price = self.get_current_price(symbol)

        # compute required minimum qty based on min_notional
        if min_notional > 0 and price > 0:
            # required_qty = ceil(min_notional / price) but we'll compute and quantize later
            required_qty = float((Decimal(str(min_notional)) / Decimal(str(price))).quantize(Decimal('1e-18'), rounding=ROUND_UP))
        else:
            required_qty = min_qty

        # ensure quantity meets both min_qty and min_notional
        qty_to_use = max(quantity, required_qty, min_qty)

        # round up to step size
        qty_to_use = _round_step_size(qty_to_use, step_size)

        logger.info(f"Validated order quantity. requested={quantity}, final={qty_to_use}, price={price}, min_notional={min_notional}, min_qty={min_qty}, step_size={step_size}")

        path = "/fapi/v1/order"
        params = {
            "symbol": symbol.upper(),
            "side": side.upper(),
            "type": "MARKET",
            "quantity": str(qty_to_use),
            "reduceOnly": "true" if reduceOnly else "false"
        }
        return self._signed_request("POST", path, params)

    def place_limit_order(self, symbol: str, side: str, quantity: float, price: float, timeInForce: str="GTC", reduceOnly: bool=False):
        """
        Place a LIMIT order with validation similar to market orders.
        """
        if side.upper() not in ("BUY", "SELL"):
            raise ValueError("side must be BUY or SELL")
        if quantity <= 0 or price <= 0:
            raise ValueError("quantity and price must be > 0")

        sym_info = self.get_symbol_exchange_info(symbol)
        if not sym_info:
            raise ValueError("Symbol not found in exchangeInfo")

        lot_filter = next((f for f in sym_info["filters"] if f["filterType"] == "LOT_SIZE"), None)
        min_notional_filter = next((f for f in sym_info["filters"] if f["filterType"] in ("MIN_NOTIONAL", "NOTIONAL")), None)
        if not lot_filter:
            raise RuntimeError("LOT_SIZE filter missing for symbol")

        step_size = lot_filter["stepSize"]
        min_qty = float(lot_filter.get("minQty", "0"))
        min_notional = 0.0
        if min_notional_filter:
            min_notional = float(min_notional_filter.get("minNotional", min_notional_filter.get("notional", "0")))

        # For limit order, use provided price (not market price) to compute notional
        if min_notional > 0:
            required_qty = float((Decimal(str(min_notional)) / Decimal(str(price))).quantize(Decimal('1e-18'), rounding=ROUND_UP))
        else:
            required_qty = min_qty

        qty_to_use = max(quantity, required_qty, min_qty)
        qty_to_use = _round_step_size(qty_to_use, step_size)

        logger.info(f"Validated LIMIT order. requested={quantity}, final={qty_to_use}, price={price}, min_notional={min_notional}, min_qty={min_qty}, step_size={step_size}")

        path = "/fapi/v1/order"
        params = {
            "symbol": symbol.upper(),
            "side": side.upper(),
            "type": "LIMIT",
            "quantity": str(qty_to_use),
            "price": str(price),
            "timeInForce": timeInForce,
            "reduceOnly": "true" if reduceOnly else "false"
        }
        return self._signed_request("POST", path, params)
