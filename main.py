# server/main.py
# FastAPI service exposing 881xxx industry board K-line via Akshare
# Run: uvicorn main:app --host 0.0.0.0 --port 8000
import os
import json
from fastapi import FastAPI, HTTPException, Query, Header
from fastapi.responses import FileResponse
from datetime import datetime, timedelta
from typing import List, Optional, Dict, Any
from pydantic import BaseModel
import pandas as pd

try:
    import akshare as ak
except Exception as e:
    ak = None

API_KEY = os.environ.get("API_KEY", "")
AUTH_ENABLED = os.environ.get("AUTH_ENABLED", "true").lower() in {"1", "true", "yes"}

app = FastAPI(title="Industry Boards Kline Service", version="1.0.0")


@app.get("/")
def read_root():
    return FileResponse(os.path.join(os.path.dirname(__file__), "index.html"))


def _mask_key(value: str) -> str:
    try:
        v = str(value or "")
    except Exception:
        v = ""
    if len(v) <= 8:
        return "***" if v else ""
    return f"{v[:4]}...{v[-4:]}"


@app.on_event("startup")
def _log_api_key_startup():
    # Control whether to print full API key via env flag to avoid accidental leakage
    log_full = os.environ.get("API_KEY_LOG_FULL", "0").lower() in {"1", "true", "yes"}
    shown = API_KEY if log_full else _mask_key(API_KEY)
    src = "ENV:API_KEY" if "API_KEY" in os.environ else "default"
    print(f"[startup] Using API key ({src}): {shown}")
    if not log_full:
        print("[startup] Set API_KEY_LOG_FULL=1 to print full key (use with care)")

class Candle(BaseModel):
    date: str
    open: float
    high: float
    low: float
    close: float
    volume: Optional[float] = None
    amount: Optional[float] = None

class BoardSeries(BaseModel):
    code: str
    name: str
    period: str  # 日/周/⽉
    candles: List[Candle]

def _auth(x_api_key: Optional[str]):
    if not AUTH_ENABLED:
        return
    if not API_KEY:
        return
    if x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key")

def _boards_df() -> pd.DataFrame:
    """Return dataframe of boards [name, code]. Try akshare first, then local JSON fallback."""
    # 1) Try akshare
    if ak is not None:
        try:
            df = ak.stock_board_industry_name_ths()
            rename_map = {"板块名称":"name","板块代码":"code","行业名称":"name","行业代码":"code"}
            df = df.rename(columns={k: v for k, v in rename_map.items() if k in df.columns})
            df = df[["name", "code"]]
            # sanitize code to digits only (akshare sometimes returns quoted strings)
            try:
                df["code"] = df["code"].astype(str).str.replace(r"[^0-9]", "", regex=True)
            except Exception:
                pass
            # 只保留 881xxx
            try:
                c = df["code"].astype(str)
                df = df[c.str.startswith("881") & (c.str.len() == 6)]
            except Exception:
                pass
            return df
        except Exception:
            pass
    # 2) Local fallback JSON with potential mojibake names
    try:
        here = os.path.dirname(__file__)
        root = os.path.abspath(here)
        json_path = os.path.join(root, "boards_raw.json")
        import json
        with open(json_path, "r", encoding="utf-8", errors="ignore") as f:
            data = json.load(f)
        boards = data.get("boards", [])
        # fix mojibake: original UTF-8 bytes decoded as latin-1
        fixed = []
        for b in boards:
            name = b.get("name", "")
            try:
                name_fixed = name.encode("latin-1").decode("utf-8")
            except Exception:
                name_fixed = name
            fixed.append({"name": name_fixed, "code": b.get("code")})
        df = pd.DataFrame(fixed)[["name", "code"]]
        try:
            df["code"] = df["code"].astype(str).str.replace(r"[^0-9]", "", regex=True)
        except Exception:
            pass
        try:
            c = df["code"].astype(str)
            df = df[c.str.startswith("881") & (c.str.len() == 6)]
        except Exception:
            pass
        return df
    except Exception:
        raise HTTPException(status_code=500, detail="Failed to load boards list from akshare or local fallback")

def _parse_date(s: str) -> datetime:
    for fmt in ("%Y-%m-%d", "%Y%m%d"):
        try:
            return datetime.strptime(s, fmt)
        except Exception:
            continue
    raise HTTPException(status_code=400, detail=f"Invalid date format: {s}. Use YYYY-MM-DD or YYYYMMDD")

def _fetch_one(name: str, code: str, period: str, start_date: str, end_date: str) -> Optional[pd.DataFrame]:
    # THS index API by board name, fallback to EM industry
    # Support both YYYY-MM-DD and YYYYMMDD inputs, and adapt to API requirements
    start_dt = _parse_date(start_date)
    end_dt = _parse_date(end_date)
    start_ths = start_dt.strftime("%Y%m%d")
    end_ths = end_dt.strftime("%Y%m%d")
    start_em = start_dt.strftime("%Y-%m-%d")
    end_em = end_dt.strftime("%Y-%m-%d")

    # Try THS index first with a few period variants
    df = None
    ths_period_variants = [
        period,
        {"日": "daily", "周": "weekly", "月": "monthly"}.get(period, period),
        None,
    ]
    for pv in ths_period_variants:
        try:
            if pv is None:
                df = ak.stock_board_industry_index_ths(symbol=name, start_date=start_ths, end_date=end_ths)
            else:
                df = ak.stock_board_industry_index_ths(symbol=name, start_date=start_ths, end_date=end_ths, period=pv)
        except Exception:
            df = None
        if df is not None and not df.empty:
            break
    if df is None or df.empty:
        # Eastmoney fallback with a few period variants
        em_period_variants = [period, {"日": "daily", "周": "weekly", "月": "monthly"}.get(period, period)]
        for pv in em_period_variants:
            try:
                df = ak.stock_board_industry_hist_em(symbol=name, start_date=start_em, end_date=end_em, period=pv, adjust="")
            except Exception:
                df = None
            if df is not None and not df.empty:
                break
    if df is None or df.empty:
        return None
    # normalize columns
    # date
    for c in ["日期", "时间", "date", "Date", "时间戳"]:
        if c in df.columns:
            df = df.rename(columns={c: "日期"})
            break
    # OHLC synonyms
    rename_map = {}
    colset_lower = {c.lower(): c for c in df.columns}
    # English variants
    for eng in ["open", "high", "low", "close"]:
        if eng in colset_lower:
            rename_map[colset_lower[eng]] = eng
        if eng.capitalize() in df.columns:
            rename_map[eng.capitalize()] = eng
    zh_variants = {
        "open": ["开盘", "开盘价", "今开", "开"],
        "high": ["最高", "最高价", "高"],
        "low": ["最低", "最低价", "低"],
        "close": ["收盘", "收盘价", "昨收", "收"],
    }
    for std, cands in zh_variants.items():
        for cand in cands:
            if cand in df.columns:
                rename_map[cand] = std
                break
    # volume/amount variants
    for cand in ["成交量", "成交量(手)", "成交量(万手)", "volume", "Vol"]:
        if cand in df.columns:
            rename_map[cand] = "volume"
            break
    for cand in ["成交额", "成交额(亿元)", "amount", "成交额(万元)", "Value"]:
        if cand in df.columns:
            rename_map[cand] = "amount"
            break
    if rename_map:
        df = df.rename(columns=rename_map)
    # ensure required columns exist
    required = ["日期", "open", "high", "low", "close"]
    missing = [c for c in required if c not in df.columns]
    if missing:
        # If still missing, abort this source
        return None
    out = df[[c for c in required if c in df.columns] + [c for c in ["volume", "amount"] if c in df.columns]].copy()
    out["日期"] = pd.to_datetime(out["日期"]).dt.strftime("%Y-%m-%d")
    out = out.sort_values("日期").reset_index(drop=True)
    return out

def _board_name_by_code(code: str) -> Optional[str]:
    df = _boards_df()
    m = df[df["code"].astype(str) == str(code)]
    if not m.empty:
        return str(m.iloc[0]["name"])
    return None

def _ensure_cache_dir(path: str):
    d = os.path.dirname(path)
    if not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)

def _cache_path(code: str, period: str) -> str:
    root = os.path.abspath(os.path.dirname(__file__))
    safe_period = {"日":"D","周":"W","月":"M"}.get(period, period)
    return os.path.join(root, "cache", "boards", str(code), f"{safe_period}.json")

def _load_cache(code: str, period: str) -> Optional[List[Dict[str, Any]]]:
    path = _cache_path(code, period)
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and "candles" in data:
            return data.get("candles", [])
        if isinstance(data, list):
            return data
    except Exception:
        return None
    return None

def _save_cache(code: str, period: str, candles: List[Dict[str, Any]]):
    path = _cache_path(code, period)
    _ensure_cache_dir(path)
    payload = {"code": str(code), "period": period, "candles": candles}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)

def _merge_candles(old: List[Dict[str, Any]], new: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    by_date: Dict[str, Dict[str, Any]] = {}
    for it in (old or []):
        by_date[it.get("date")] = it
    for it in (new or []):
        by_date[it.get("date")] = it
    out = list(by_date.values())
    out.sort(key=lambda x: x.get("date"))
    return out

@app.get("/healthz")
def healthz():
    return {"status":"ok","time": datetime.utcnow().isoformat()}

@app.get("/v1/boards")
def list_boards(x_api_key: Optional[str] = Header(None)):
    _auth(x_api_key)
    df = _boards_df()
    return {"boards":[{"code": r["code"], "name": r["name"]} for _, r in df.iterrows()]}

@app.get("/v1/kline/boards", response_model=List[BoardSeries])
def kline_boards(
    period: str = Query("日", description="日/周/月"),
    start_date: str = Query("2012-01-01"),
    end_date: str = Query(datetime.now().strftime("%Y-%m-%d")),
    include: Optional[str] = Query(None, description="Regex on board name, optional"),
    code: Optional[str] = Query(None, description="Exact board code like 881103, optional"),
    limit: Optional[int] = Query(None, description="Limit number of boards for testing"),
    x_api_key: Optional[str] = Header(None)
):
    _auth(x_api_key)
    df = _boards_df()
    if code:
        df = df[df["code"].astype(str) == str(code)]
    if include:
        df = df[df["name"].str.contains(include, regex=True)]
    if limit:
        df = df.head(limit)
    results: List[BoardSeries] = []
    for _, r in df.iterrows():
        name, code = r["name"], r["code"]
        hist = _fetch_one(name, code, period, start_date, end_date)
        if hist is None or hist.empty:
            continue
        candles = [
            Candle(date=row["日期"], open=float(row["open"]), high=float(row["high"]), low=float(row["low"]), close=float(row["close"]),
                   volume=(None if "volume" not in hist.columns or pd.isna(row.get("volume", None)) else float(row["volume"])),
                   amount=(None if "amount" not in hist.columns or pd.isna(row.get("amount", None)) else float(row["amount"]))
            ).dict()
            for _, row in hist.iterrows()
        ]
        results.append(BoardSeries(code=code, name=name, period=period, candles=candles))
    if not results:
        raise HTTPException(status_code=404, detail="No data fetched for requested boards/period")
    return results

@app.get("/v1/kline/board/{code}")
def kline_board_multi(
    code: str,
    periods: str = Query("日,周,月", description="Comma separated list among 日,周,月"),
    n: int = Query(90, ge=1, le=500, description="Number of periods to return per timeframe"),
    incremental: bool = Query(True, description="If true, use on-disk cache to fetch incrementally"),
    end_date: str = Query(datetime.now().strftime("%Y-%m-%d"), description="End date inclusive"),
    x_api_key: Optional[str] = Header(None)
):
    """Return last N candles for the given board code across requested periods.
    Optionally use simple on-disk cache for incremental updates.
    """
    _auth(x_api_key)
    name = _board_name_by_code(code)
    if not name:
        raise HTTPException(status_code=404, detail=f"Board code {code} not found")
    per_list = [p.strip() for p in periods.split(",") if p.strip()]
    out: Dict[str, Any] = {"code": code, "name": name, "periods": {}}
    # Choose a wide start window if not using incremental
    # For daily: ~200 trading days back; weekly/monthly: broader
    end_dt = _parse_date(end_date)
    default_back_days = {"日": 200, "周": 800, "月": 3650}
    for per in per_list:
        candles_existing: List[Dict[str, Any]] = []
        if incremental:
            candles_existing = _load_cache(code, per) or []
        # Compute start date
        if candles_existing:
            last_date = candles_existing[-1]["date"]
            try:
                start_dt = _parse_date(last_date)
            except Exception:
                start_dt = end_dt
        else:
            back = default_back_days.get(per, 365)
            start_dt = end_dt - timedelta(days=back)
        start_iso = start_dt.strftime("%Y-%m-%d")
        end_iso = end_dt.strftime("%Y-%m-%d")
        # Fetch new data via name
        df = _fetch_one(name, code, per, start_iso, end_iso)
        new_candles: List[Dict[str, Any]] = []
        if df is not None and not df.empty:
            for _, row in df.iterrows():
                new_candles.append(
                    Candle(
                        date=row["日期"], open=float(row["open"]), high=float(row["high"]), low=float(row["low"]), close=float(row["close"]),
                        volume=(None if "volume" not in df.columns or pd.isna(row.get("volume", None)) else float(row.get("volume", None) or 0)),
                        amount=(None if "amount" not in df.columns or pd.isna(row.get("amount", None)) else float(row.get("amount", None) or 0)),
                    ).dict()
                )
        merged = _merge_candles(candles_existing, new_candles)
        # Keep only last n
        if len(merged) > n:
            merged = merged[-n:]
        out["periods"][per] = {
            "period": per,
            "candles": merged,
        }
        if incremental:
            try:
                _save_cache(code, per, merged)
            except Exception:
                pass
    return out
