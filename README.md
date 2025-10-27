# Daily Board Summary Service (Akshare + FastAPI)

## 你将获得什么
- **服务端（server）**：FastAPI + Akshare，提供 881xxx 行业板块 K 线 JSON API（带 API-Key 认证）  
- **客户端（client）**：调用你的服务端，生成“板块分析”Markdown 表格（可作为你每日总结的输入）

---

## 一、部署服务端（可 Docker）
### 方式A：Docker
```bash
cd server
docker build -t boards-kline:latest .
docker run -d --name boards-kline -p 8000:8000 -e API_KEY="your_key_here" boards-kline:latest
```

### 方式B：裸机
```bash
pip install -r server/requirements.txt
export API_KEY="your_key_here"
uvicorn server.main:app --host 0.0.0.0 --port 8000
```

### 核心接口
- `GET /healthz` → 健康检查  
- `GET /v1/boards` → 板块清单（需要 `X-API-Key`）  
- `GET /v1/kline/boards?period=日&start_date=2012-01-01&end_date=2025-12-31&include=新能源&limit=10`  
  - 返回：
    ```json
    [
      {
        "code":"881001",
        "name":"有色金属",
        "period":"日",
        "candles":[{"date":"2024-01-02","open":1,"high":2,"low":0.9,"close":1.8,"volume":null,"amount":null}, ...]
      },
      ...
    ]
    ```
- 认证：在请求头携带 `X-API-Key: your_key_here`

> 备注：接口内部优先调用 THS 行业指数历史，失败时回退到东财接口，字段已做兼容。

---

## 二、客户端（每日总结入口）
```bash
cd client
pip install -r requirements.txt
export SERVICE_URL="https://your-host:8000"
export API_KEY="your_key_here"
python summarize_from_service.py --period 日 --limit 90 > boards_summary.md
```
- 输出为 Markdown 表格（包含：趋势判断、区间位置等简要结论）
- 你可以三次调用分别生成 日/周/月 的结果，合并到你的日更报告中。

---

## 三、你与我的协作方式（建议）
1. 你部署好服务并把 `SERVICE_URL` 与 `API_KEY` 发给我；
2. 我可以**每天调用你的服务**，基于返回的 K 线生成“板块分析”总结（按你给的模板组织）；
3. 若需要，我还能把“同花顺全A / 上证指数”的接口也放进服务（新增 `/v1/kline/indices`），以便一并生成全套结论。

---

## 四、安全与稳定性
- 使用 `X-API-Key` 简易鉴权（可加上 IP 允许列表 / HTTPS 证书等）
- `limit` 与 `include` 便于调试与限流；生产可去掉 `limit`  
- 若 Akshare 接口有变动，优先升级 Akshare；或在服务内替换等价函数

---

祝部署顺利！
