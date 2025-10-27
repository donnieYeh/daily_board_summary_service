# server/main.py
# FastAPI service exposing 881xxx industry board K-line via Akshare
# Run: uvicorn main:app --host 0.0.0.0 --port 8000
import os
from datetime import datetime
from typing import List, Optional, Dict, Any
from fastapi import FastAPI, HTTPException, Query, Header
from pydantic import BaseModel
import pandas as pd

try:
    import akshare as ak
except Exception as e:
    ak = None

API_KEY = os.environ.get("API_KEY", "changeme")

app = FastAPI(title="Industry Boards Kline Service", version="1.0.0")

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
    if API_KEY and x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key")

def _boards_df() -> pd.DataFrame:
    """Return dataframe of boards [name, code]. Try akshare first, then local JSON fallback."""
    # 1) Try akshare
    if ak is not None:
        try:
            df = ak.stock_board_industry_name_ths()
            rename_map = {"板块名称":"name","板块代码":"code","行业名称":"name","行业代码":"code"}
            df = df.rename(columns={k: v for k, v in rename_map.items() if k in df.columns})
            return df[["name", "code"]]
        except Exception:
            pass
    # 2) Local fallback JSON with potential mojibake names
    try:
        here = os.path.dirname(__file__)
        root = os.path.abspath(os.path.join(here, os.pardir))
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
        return pd.DataFrame(fixed)[["name", "code"]]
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

    try:
        df = ak.stock_board_industry_index_ths(symbol=name, start_date=start_ths, end_date=end_ths, period=period)
    except Exception:
        df = None
    if df is None or df.empty:
        try:
            df = ak.stock_board_industry_hist_em(symbol=name, start_date=start_em, end_date=end_em, period=period, adjust="")
        except Exception:
            df = None
    if df is None or df.empty:
        return None
    # normalize columns
    for c in ["日期","时间","date"]:
        if c in df.columns:
            df = df.rename(columns={c:"日期"})
            break
    cols = {
        "开盘":"open", "最高":"high", "最低":"low", "收盘":"close",
        "成交量":"volume","成交额":"amount",
        "开":"open", "高":"high", "低":"low", "收":"close"
    }
    for k,v in cols.items():
        if k in df.columns:
            df = df.rename(columns={k:v})
    out = df[["日期","open","high","low","close"] + [c for c in ["volume","amount"] if c in df.columns]].copy()
    out["日期"] = pd.to_datetime(out["日期"]).dt.strftime("%Y-%m-%d")
    out = out.sort_values("日期").reset_index(drop=True)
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
