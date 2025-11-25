import argparse
from .basic_bot import BasicBot
from .logger import get_logger

logger = get_logger("cli")

def parse_args():
    p = argparse.ArgumentParser(description="Simple Binance Futures Testnet Trading CLI")
    sub = p.add_subparsers(dest="command", required=True)

    # Market order
    m = sub.add_parser("market", help="Place a MARKET order")
    m.add_argument("--symbol", required=True)
    m.add_argument("--side", required=True, choices=["BUY", "SELL"])
    m.add_argument("--qty", required=True, type=float)

    # Limit order
    l = sub.add_parser("limit", help="Place a LIMIT order")
    l.add_argument("--symbol", required=True)
    l.add_argument("--side", required=True, choices=["BUY", "SELL"])
    l.add_argument("--qty", required=True, type=float)
    l.add_argument("--price", required=True, type=float)
    l.add_argument("--timeInForce", default="GTC")

    # Add optional flags
    p.add_argument("--base-url", help="Override base URL of Binance testnet")

    return p.parse_args()

def main():
    args = parse_args()
    bot = BasicBot(base_url=args.base_url) if getattr(args, "base_url", None) else BasicBot()
    cmd = args.command

    # Basic validation
    if args.symbol:
        if not bot.validate_symbol(args.symbol):
            logger.error("Invalid symbol. Aborting.")
            return

    try:
        if cmd == "market":
            r = bot.place_market_order(args.symbol, args.side, args.qty)
            print("Market order response:\n", r)
        elif cmd == "limit":
            r = bot.place_limit_order(args.symbol, args.side, args.qty, args.price, args.timeInForce)
            print("Limit order response:\n", r)
    except Exception as e:
        logger.exception("Error placing order: %s", e)

if __name__ == "__main__":
    main()
