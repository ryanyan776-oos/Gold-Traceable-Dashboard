# Gold Traceable Dashboard · 黄金隐含波动率可追溯监控台

面向黄金期权与现货/期货研究的日频波动率可追溯监控台，完整对接**上期所（SHFE）**与**上金所（SGE）**官方公开数据接口，每日自动抓取、校验、计算指标并发布至 GitHub Pages。

- 线上看板：`https://ryanyan776-oos.github.io/Gold-Traceable-Dashboard/dashboard/`
- 自动化任务：[`.github/workflows/daily_update.yml`](.github/workflows/daily_update.yml)

---

## 核心功能

### 1. 数据可信度与质量校验
- 顶部固定**数据健康状态栏**：明确区分实盘自动更新、数据延迟、浏览器 CSV 导入与示例快照模式，展示最新观测日、刷新时间、来源与下次调度时间。
- **数据质量校验模块**：实时统计 SHFE / SGE 有效交易日数、两市场日期差、缺失 IV 数、重复记录数、异常跳变标记与超长日期缺口，并明确区分**原始采集字段**与**程序派生字段**。
- **零插值原则**：任一市场缺失时保留空值并显式标记 `缺失字段`，不静默沿用前值伪造平稳曲线。

### 2. 核心指标与多维交互图表
- **5 张高密度核心指标卡**：`SHFE 30D IV`、`IV Percentile / IV Rank`（含 `0-20 低波 / 20-80 中性 / 80-100 高波` 区间条）、`SGE 1M IV`（含跨市场价差）、`HV20`（含 `IV − HV20` 波动率风险溢价）、`黄金参考价`（含主力合约及均线状态），并展示 `1D / 5D / 20D` 变化。
- **波动率与信号主图**：支持 `1M / 3M / 6M / 1Y / 全部` 切换、单条曲线显隐、20%/80% 经验分位阈值参考线、信号事件打点（`Watch buy` / `Risk alert` / `Reduce`）、鼠标悬停十字线与悬浮详情，支持一键下载高清 **PNG** 与区间 **CSV**。
- **黄金价格与均线图**：叠加 `MA20`、`MA60` 与信号发生日标记，直观复盘历史信号有效性。
- **期限结构与偏度模块**：
  - **SGE 期限结构**：`1W / 1M / 3M / 6M / 1Y` ATMF 曲线，叠加 5 日前、20 日前历史对比，自动判定 `Contango` / `Backwardation` / `Flat`。
  - **SGE 偏度微笑**：`10D Put / 25D Put / ATMF / 25D Call / 10D Call` 波动率微笑曲线与 `25D Risk Reversal`、`25D Butterfly`。
  - **SHFE 合约曲线**：展示上期所黄金期权各挂牌到期合约官方 `sigma`、剩余天数（DTE）与持仓量。

### 3. 可解释交易信号与后续收益追踪
- **决策信号卡**：明确展示当前信号、强度（高/中/低）、建议观察周期、触发规则及具体数值依据。
- **历史波段回测验证**：按独立信号波段统计 `Watch buy`、`Risk alert`、`Reduce` 触发后的 **20 日 / 60 日平均收益与正收益胜率**，并列出最近 5 次同类信号表现。

### 4. 可筛选观测明细与运行中心
- 支持按日期区间、来源完整性、信号类型、异常跳变、缺失值筛选，点击任意行可展开完整原始字段与触发原因，并支持导出当前筛选结果 CSV。
- 内置 **Run History** 自动化运行中心，展示每次调度状态、拉取/新增行数、缺失与异常数、耗时及 GitHub Actions 日志链接。

---

## 数据来源与口径说明

| 数据源 | 官方接口 | 口径与处理方式 |
| --- | --- | --- |
| **SHFE 黄金期货** | `https://www.shfe.com.cn/data/tradedata/future/dailydata/kxYYYYMMDD.dat` | 筛选 `au` 交割月合约（剔除小计行），按成交量加权结算价计算 `spot`，同时记录主力合约 `spot_contract`。 |
| **SHFE 黄金期权 IV** | `https://www.shfe.com.cn/data/tradedata/option/dailydata/kxYYYYMMDD.dat` | 读取官方 `o_cursigma`，剔除到期日不足 7 天或零持仓临期合约，通过总方差（$\sigma^2 T$）线性插值计算 **30D 恒定期限 IV**，消除到期日异动与换月跳变。 |
| **SGE 询价期权曲线** | `POST https://www.sge.com.cn/sjzx/goldForwardData`（历史回补支持 `/graph/downloadExcelGoldForwards`） | 读取 `OAu99.99` 完整 `1W / 1M / 3M / 6M / 1Y` ATMF 与 `25D/10D Call & Put` 偏度表；其中 `1M ATMF` 作为 `sge_iv`。 |

### 信号规则（研究参考）
- `Risk alert`：SHFE 或 SGE 任一市场 5 日 IV 扩张 $\ge +3.0\text{pp}$
- `Watch buy`：未触发预警且 SHFE 30D IV 252 日分位 $\le 20\%$
- `Reduce`：SHFE 30D IV 252 日分位 $\ge 80\%$ 且 SGE 5 日 IV 变化 $\le -2.0\text{pp}$
- `Neutral`：其余情况

> 注：以上规则仅用于波动率结构研究，不构成投资建议或交易执行指令。

---

## 本地运行与手动回补

```bash
# 1. 安装依赖
pip install -r requirements.txt

# 2. 拉取最近缺失交易日至今日数据（支持 --start / --end 回补）
python3 src/fetch_market_data.py

# 3. 重算指标、信号与数据质量报告
python3 src/update.py --input data/incoming.json

# 4. 本地预览看板
python3 -m http.server 8000
# 浏览器打开 http://localhost:8000/dashboard/
```
