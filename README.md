--Simple Binance Futures Testnet Trading Bot

A lightweight Python trading bot that places MARKET and LIMIT orders on the Binance Futures Testnet (USDT-M).
Includes input validation, signed REST requests, and full request/response logging.


--Features

Place BUY / SELL Market & Limit Orders

Auto-validates quantity using:
-minNotional
-minQty
-stepSize

HMAC-SHA256 signing for Binance REST API

CLI interface using argparse

Logging to logs/bot.log (requests, responses, errors)

Helpers to check & cancel orders


--Setup

Create venv & install dependencies:

pip install -r requirements.txt


Create a .env file (use Testnet keys):

BINANCE_API_KEY=your_testnet_api_key
BINANCE_API_SECRET=your_testnet_api_secret
BASE_URL=https://testnet.binancefuture.com


--Usage

Market Order
python -m bot.cli market --symbol BTCUSDT --side BUY --qty 0.001

Limit Order
python -m bot.cli limit --symbol BTCUSDT --side SELL --qty 0.002 --price 88000