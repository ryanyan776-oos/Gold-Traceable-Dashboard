# Gold Traceable Dashboard

黄金隐含波动率监控与交易研究 Dashboard 的第一版本地实现。

## 当前功能

- SHFE 30D IV、SGE 1M IV、HV20、现货参考价和 IV percentile 指标卡
- 波动率、价格和期限结构趋势图
- 观察、买入观察和风险预警信号面板
- 最近观测数据表
- CSV 导入并保存到当前浏览器
- 导出当前数据快照
- 数据健康状态栏，显示数据状态、最新观测、刷新时间、来源和下一次运行时间
- 信号规则说明和随数据更新的指标变化
- 响应式布局，支持桌面和移动端

## 打开方式

直接打开 [dashboard/index.html](dashboard/index.html)。

也可以在仓库根目录运行一个静态文件服务器。

```bash
python3 -m http.server 8000
```

然后访问 `http://localhost:8000/dashboard/`。

## CSV 格式

CSV 需要包含以下列。

```text
date,spot,shfe_iv,sge_iv,hv20,signal
2026-11-24,1025.40,24.25,25.05,18.72,Watch buy
```

当前内置数据是用于验证交互和版式的示例快照。接入真实 SHFE 与 SGE 数据采集任务后，应替换为经过来源核验的日频数据。

## 每日自动更新

仓库已包含 GitHub Actions 工作流 [daily_update.yml](.github/workflows/daily_update.yml)。它会在每个工作日北京时间 16:30 运行，也可以从 Actions 页面手动触发。

工作流会安装 AKShare，从 SHFE 的日行情与黄金期权隐含波动率接口拉取数据，再从上金所官方询价期权曲线页面读取 1M ATMF IV。当前不需要额外填写 `GOLD_DATA_URL`。SGE 页面地址可通过 `SGE_IV_URL` 覆盖。规范化输入会写入 [incoming.csv](data/incoming.csv)。

SHFE 数据入口由 AKShare 的 `get_shfe_daily` 与 `option_vol_shfe` 适配。SGE 数据入口使用 [SGE IV curve query](https://www.sge.com.cn/h5_sjzx/goldoptionsqxcx)。工作流随后会计算 `HV20`、IV percentile、IV rank、5 日波动率变化和信号字段，并提交 `data/gold_iv_history.csv` 与 `data/latest.json`。

信号规则当前为：

- `Risk alert`：任一 5 日 IV 上升达到 3 个百分点
- `Watch buy`：SHFE IV percentile 不高于 20
- `Reduce`：SHFE IV percentile 不低于 80，且 SGE IV 5 日下降达到 2 个百分点
- `Neutral`：其余情况

这是研究规则，不能替代交易执行或风险管理。官方数据入口可从 [SHFE Daily Data](https://www.shfe.com.cn/eng/reports/StatisticalData/) 和 [SGE IV curve query](https://www.sge.com.cn/sjzx/goldoptionsqxcx) 核验。
