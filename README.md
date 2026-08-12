# FunPay MCP Server

MCP server exposing the FunPay account API to AI agents. Lets an agent read
chats, manage lots, refund orders, view balances and full order history
through the Model Context Protocol. Talks directly to FunPay; no Telegram or
external dependencies.

## Tools

### Read-only
- `get_me()` - returns the authenticated profile (id, username, active counts)
- `get_user(user_id)` - public profile of any FunPay user
- `get_balance(lot_id=0)` - RUB / USD / EUR balances, total and available
- `get_chats()` - all chat shortcuts
- `get_chat_history(chat_id, last_message_id=None)` - up to 100 latest messages in a chat
- `get_sales(include_paid, include_closed, include_refunded, start_from, limit)` - order list
- `get_order(order_id)` - full order detail
- `get_my_lots(subcategory_id)` - seller's lots in a subcategory
- `get_lot_fields(lot_id)` - editable form fields of a lot
- `get_categories()` - top-level categories
- `get_subcategories(category_id)` - subcategories of a category
- `raise_lots(lot_ids)` - re-list given lots in the catalog (rate-limited)

### Mutating
- `send_message(chat_id, text, interlocutor_id=None)`
- `refund(order_id)`
- `save_lot(lot_id, fields)` - create or update a lot
- `delete_lot(lot_id)`

## Install

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .
```

## Run

The server reads the golden_key from environment. The key is **never**
accepted as a CLI argument or hard-coded in the repo.

```bash
export FUNPAY_GOLDEN_KEY="<your golden_key cookie value>"
export FUNPAY_USER_AGENT="<user-agent of the browser where you are logged in>"
python -m funpay_mcp
```

Or with `uv`:

```bash
uv run --with funpay-mcp-server python -m funpay_mcp
```

### Getting the golden_key

1. Log in to https://funpay.com in a Chromium browser.
2. Open DevTools (F12) -> Application -> Cookies -> https://funpay.com
3. Copy the value of the `golden_key` cookie.
4. Copy the browser's `User-Agent` from DevTools -> Network -> any request.

Both values are required. Without the matching user-agent, FunPay may
reject requests.

### Configuration

| Variable | Required | Default | Description |
|---|---|---|---|
| `FUNPAY_GOLDEN_KEY` | yes | - | Value of the `golden_key` cookie |
| `FUNPAY_USER_AGENT` | no | Chrome 124 Linux | Browser User-Agent |
| `FUNPAY_TIMEOUT` | no | 15 | HTTP timeout, seconds |
| `FUNPAY_LOCALE` | no | `ru` | `ru`, `en` or `uk` |
| `FUNPAY_PROXY` | no | - | Single URL, e.g. `socks5://localhost:1080` |

## MCP client config

Claude Desktop, Cursor or any MCP client:

```json
{
  "mcpServers": {
    "funpay": {
      "command": "python",
      "args": ["-m", "funpay_mcp"],
      "env": {
        "FUNPAY_GOLDEN_KEY": "<your key>",
        "FUNPAY_USER_AGENT": "<your user-agent>"
      }
    }
  }
}
```

## Security notes

- The golden_key is the equivalent of your password. Do not commit it, do
  not paste it into chat logs, do not log it. This repo's `.env.example`
  is a template, not a real value.
- Rotate the key (`funpay.com` -> account settings -> sign out everywhere)
  if it leaks.
- The server is single-account; the golden_key is set per process.

## Development

```bash
pip install -e .[dev]
pytest
ruff check src/
```

## How it works

This server reproduces the request flow that the FunPay web app uses. The
endpoints, cookies, headers and CSRF handling here were derived from
observing live traffic and are intentionally independent of any existing
FunPay library.

The HTTP client:

- attaches `golden_key` as a cookie to every request
- parses `csrf_token` from the `data-app-data` attribute on the home page
  and refreshes it from every HTML response
- throttles requests to one every 400 ms to avoid FunPay anti-flood rules
- tracks `PHPSESSID` from the session cookie and replays it on subsequent
  requests

The HTML parsers use `BeautifulSoup` with `lxml` and only rely on the
public FunPay DOM structure.
