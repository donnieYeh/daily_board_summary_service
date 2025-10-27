# 881xxx 行业板块 K 线服务（FastAPI + Akshare）

轻量 API 服务，提供 881xxx 行业板块的日/周/月 K 线数据，并支持按板块编码批量获取最近 N 根（默认 90）K 线。内置数据回退与增量缓存，适合日更任务。

--

## 一、部署与启动

环境变量
- `API_KEY`：简单鉴权密钥，所有接口都需在请求头携带 `X-API-Key: <API_KEY>`

方式 A：Docker（推荐）
```bash
docker build -t boards-kline:latest .
docker run -d --name boards-kline -p 8000:8000 -e API_KEY="your_key_here" boards-kline:latest
```

方式 B：裸机
```bash
pip install -r requirements.txt
export API_KEY="your_key_here"
uvicorn main:app --host 0.0.0.0 --port 8000
```

后台运行（示例）
```bash
API_KEY=$(cat APIKEY)
nohup uvicorn main:app --host 0.0.0.0 --port 8000 \
  > uvicorn.out.log 2> uvicorn.err.log & echo $! > uvicorn.pid
```

--

## 二、接口说明

鉴权：请求头必须包含 `X-API-Key: <API_KEY>`

- 健康检查
  - `GET /healthz`

- 行业板块清单（仅 881xxx）
  - `GET /v1/boards`
  - 返回：`{"boards": [{"code":"881103","name":"农产品加工"}, ...]}`
  - 说明：优先从 Akshare 拉取；失败时可放置本地 `boards_raw.json` 作为回退（见“数据回退与兼容”）

- 单板块多周期最近 N 根 K 线
  - `GET /v1/kline/board/{code}`
  - Query 参数：
    - `periods`: 周期列表，默认 `日,周,月`（可传子集）
    - `n`: 最近 N 根，默认 `90`（1–500）
    - `incremental`: 是否启用增量缓存，默认 `true`
    - `end_date`: 结束日期，默认 `今天`（支持 `YYYY-MM-DD` / `YYYYMMDD`）
  - 返回：
    ```json
    {
      "code":"881103",
      "name":"农产品加工",
      "periods":{
        "日": {"period":"日", "candles":[{"date":"2025-10-24","open":...,"high":...,"low":...,"close":...}, ...]},
        "周": {"period":"周", "candles":[...]},
        "月": {"period":"月", "candles":[...]}
      }
    }
    ```

--

## 三、外部调用建议流程（批量）
1) 获取所有 881xxx 板块代码
```bash
curl -sS -H "X-API-Key: $API_KEY" \
  "http://host:8000/v1/boards" | jq -r '.boards[].code'
```

2) 遍历板块代码，拉取日/周/月各 90 根 K 线
```bash
for code in $(jq -r '.boards[].code' boards.json); do
  curl -sS -H "X-API-Key: $API_KEY" \
    "http://host:8000/v1/kline/board/${code}?periods=日,周,月&n=90&incremental=true" \
    > "/tmp/${code}.json"
done
```

说明：首次构建缓存建议 `incremental=false`，之后每日定时任务使用 `incremental=true` 拉取增量即可。

--

## 四、增量缓存策略
- 开关：`incremental`（默认 true）
- 路径：`cache/boards/{code}/{D|W|M}.json`
- 行为：
  - incremental=true：从缓存最后日期起拉增量并合并，仅保留最近 N 根
  - incremental=false：按较大时间窗口全量拉取，裁剪最近 N 根并覆盖缓存
- 建议：
  - 首次/扩充历史 → incremental=false
  - 日更 → incremental=true（减少网络调用）

--

## 五、数据回退与兼容
- 周期与数据源：
  - 日线：优先同花顺行业指数接口 `stock_board_industry_index_ths`（不带 period 参数）
  - 周/月：回退至东财 `stock_board_industry_hist_em`，自动尝试 period 变体
- 列名兼容：自动兼容常见中英文列名（如：开盘/今开/open 等），并统一输出字段
- 板块清单回退：
  - 若 Akshare 获取板块清单失败，可在服务根目录放置 `boards_raw.json`，结构示例：
    ```json
    {"boards": [{"code":"881103","name":"农产品加工"}, ...]}
    ```
  - 若 `name` 出现编码异常（mojibake），服务会自动尝试修复

--

## 六、安全与其它
- 鉴权：统一使用请求头 `X-API-Key`
- 速率控制：可通过外层反向代理或加限流中间件实现
- 生产建议：为 Akshare/外网设置稳定网络出口；必要时增加本地持久化数据源作为二级回退

祝使用顺利！
