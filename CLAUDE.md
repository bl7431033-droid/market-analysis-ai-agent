# Market Analysis Agent

股票市场分析 AI agent：
- **周报**（`python main.py weekly`）：列出下周重要事件——大公司/自选股财报、FOMC、CPI/非农/PCE 等宏观数据、OpEx、休市日。
- **每日盘前**（`python main.py daily`）：交易日开盘前给出大盘 看涨 / 看跌 / 中性 判断及依据。

报告为中文 Markdown，输出到 `reports/weekly/` 和 `reports/daily/`。

## 运行
```bash
pip install -r requirements.txt
cp .env.example .env        # 填 OPENAI_API_KEY、FINNHUB_API_KEY
python main.py weekly                    # 下周事件
python main.py daily                     # 今天盘前（非交易日自动跳过）
python main.py daily --date 2026-11-16   # 指定日期
python main.py weekly --no-llm           # 只拉数据，不调大模型（调试数据层）
```
定时任务：`powershell -File scripts/register_tasks.ps1`（周日 18:00 周报；交易日 ET 08:00 盘前）。

## 结构
- `config.yaml` — watchlist、重点大盘股名单、`llm.provider`（openai | anthropic）、模型、effort
- `market_agent/data/` — 数据层（只拉硬数据，不做判断）
  - `earnings.py` Finnhub 财报日历；`macro.py` FOMC（解析 federalreserve.gov）、OpEx、休市日；
    `snapshot.py` yfinance 期指/VIX/收益率/汇率/商品/海外指数/自选股；`news.py` Finnhub 新闻（统一结构 + 时间窗过滤）
- `market_agent/llm.py` — `make_llm(cfg)` 按 provider 选后端；Claude 后端也在这里
- `market_agent/llm_openai.py` — OpenAI 后端（Responses API：`web_search` 工具 + `json_schema` strict 结构化输出）
  两个后端接口一致：第 1 步 `research()` 联网搜索写带引用的笔记，第 2 步 `structure()` 输出固定 JSON
- `market_agent/weekly.py` / `daily.py` — 组装数据与 prompt
- `market_agent/render.py` — JSON → Markdown，校验来源字段
- `market_agent/prompts/rules.md` — 给大模型的准确性规则（两个后端共用）（**与本文件下方规则保持一致，改一处要同步改另一处**）

## 新闻来源规则
- 每条新闻/事件必须有 **来源名称 + 原文链接 + 发布时间（ET，`YYYY-MM-DD HH:MM ET`）**。
- 来源优先级：官方一手（federalreserve.gov、bls.gov、bea.gov、census.gov、treasury.gov、公司 IR、SEC 8-K）
  > 一线财经媒体（Reuters、Bloomberg、WSJ、CNBC、FT、MarketWatch、Barron's、AP）> 其他。
- 不用论坛/社交媒体/无署名网站作为唯一来源。
- 报告里出现的链接必须来自数据层（Finnhub 新闻）或大模型 web_search 实际返回/引用的结果；`render.py` 会丢弃不在白名单里的链接并在日志里警告。

## 时间规则
- 所有时间统一 ET（`zoneinfo("America/New_York")`，自动处理夏令时）；财报标 BMO/AMC。
- 数据发布写具体时间（CPI 08:30 ET，FOMC 声明 14:00 ET，记者会 14:30 ET）。
- 盘前报告只采用 **前一交易日 16:00 ET 之后** 发布的新闻（`news.py` 里过滤）。
- 报告顶部写生成时间和行情快照的数据时间戳。

## 准确性规则
- 价格、涨跌幅、EPS 预期等数字只能来自数据层（yfinance/Finnhub）或带链接的可靠来源；大模型不得编造或估计。
- 查不到可靠来源写“未确认”；来源冲突时列出分歧，以官方为准。
- FOMC 日期从美联储官网实时解析，解析失败才回退到 `macro.py` 中的静态表（静态表需每年按官网更新）。
- 多空判断必须列依据；报告末尾附“仅供参考，非投资建议”。

## 开发约定
- 默认 provider 是 OpenAI（`gpt-5.5`，reasoning effort medium）；改成 `anthropic` 则用 `claude-opus-5-5`。
- 新增后端时实现同样的 `research()` / `structure()` 接口，并在 `make_llm()` 注册。
- 数据层函数应能单独运行调试：`python -m market_agent.data.earnings` 等。
- 不要把 API key 写进代码或提交到仓库。
