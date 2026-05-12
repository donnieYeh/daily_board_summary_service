# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

FastAPI service exposing 881xxx industry board K-line (candlestick) data for Chinese stock market. Data sourced from Tonghuashun (THS) and Eastmoney (EM) via the Akshare library. Designed for daily batch updates with on-disk caching.

## Running the Service

```bash
# Install dependencies
pip install -r requirements.txt

# Start server (from project root, NOT from server/ subdir)
uvicorn main:app --host 0.0.0.0 --port 8000

# With API key
API_KEY=$(cat APIKEY) uvicorn main:app --host 0.0.0.0 --port 8000

# Docker
docker build -t boards-kline:latest .
docker run -d -p 8000:8000 -e API_KEY="your_key_here" boards-kline:latest
```

## Key Endpoints

- `GET /` - Serves `index.html` (simple web UI)
- `GET /healthz` - Health check
- `GET /v1/boards` - List all 881xxx boards (code + name)
- `GET /v1/kline/board/{code}?periods=日,周,月&n=90` - Get N K-lines for a board across periods (main endpoint)
- `GET /v1/kline/boards` - Batch K-line endpoint (name filter, code filter, limit)

All endpoints require `X-API-Key` header (set via `API_KEY` env var; disable with `AUTH_ENABLED=false`).

## Architecture

Single-file application (`main.py`):

- **Auth**: `_auth()` checks `X-API-Key` header against `API_KEY` env var. Controlled by `AUTH_ENABLED` env var (default true).
- **Board list**: `_boards_df()` tries Akshare first, falls back to local `boards_raw.json` with mojibake fix.
- **Data fetch**: `_fetch_one()` tries THS index API first, then Eastmoney fallback. Handles column normalization (Chinese/English OHLC variants).
- **Caching**: `_load_cache`/`_save_cache` store JSON in `cache/boards/{code}/{D|W|M}.json`. Incremental mode merges new data with existing cache.
- **Pydantic models**: `Candle` (date, open, high, low, close, volume, amount), `BoardSeries` (code, name, period, candles list).

## Environment Variables

| Variable | Default | Description |
|---|---|---|
| `API_KEY` | (empty) | API key for authentication |
| `AUTH_ENABLED` | `true` | Set to `false` to disable auth |
| `API_KEY_LOG_FULL` | `0` | Set to `1` to log full API key at startup (use with care) |

## Data Flow

```
Request → _auth() → _board_name_by_code() → _fetch_one() → [_load_cache/_save_cache] → Response
```

`_fetch_one()` prioritizes THS (`stock_board_industry_index_ths`) for daily, falls back to Eastmoney (`stock_board_industry_hist_em`) for weekly/monthly. Column names normalized to open/high/low/close/date/volume/amount.

## Cache Structure

```
cache/boards/{code}/D.json  # 日 (daily)
cache/boards/{code}/W.json  # 周 (weekly)
cache/boards/{code}/M.json  # 月 (monthly)
```

Each file: `{"code": "...", "period": "...", "candles": [...]}`

## Local Board List Fallback

If Akshare fails, place `boards_raw.json` in project root:
```json
{"boards": [{"code":"881103","name":"农产品加工"}, ...]}
```

Mojibake in names is auto-detected and fixed (UTF-8 bytes decoded as Latin-1).