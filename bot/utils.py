import hashlib, hmac, time
from urllib.parse import urlencode

def _get_timestamp():
    return int(time.time() * 1000)

def sign_params(params: dict, secret: str):
    """
    Sign the params dict using HMAC SHA256 (Binance style).
    Returns signature string.
    """
    query_string = urlencode(params)
    signature = hmac.new(secret.encode('utf-8'), query_string.encode('utf-8'), hashlib.sha256).hexdigest()
    return signature
