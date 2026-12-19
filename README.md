<p align="center"><img src="docs/icon.svg" width="64" alt=""></p>
<h1 align="center">物料清单和报价自动核算</h1>

[在线体验](https://print.citygenius.top/?tab=quote&v=4d08f4036a74) · [数命平台总站](https://hub.citygenius.top/) · [演示视频](https://c.wss.ink/f/ms8cq9yp1vh) · [架构图](docs/architecture.png) · [一页说明](docs/一页说明.md)

报价人员导入物料清单后，可按点位核算金额，定位漏项，并导出修正后的报价。

## 江岸区蜂鸟创意的使用需求

1. 逐项计价。按平方米、延米或件数计算。示例中 6 × 3 米的背景板面积为 18 平方米，单价 135 元时小计 2,430 元。税额和含税总计分列。

2. 金额核对。按分四舍五入，将人民币大写与含税总额对照。示例未税金额为 10,418.40 元，税率 6%，税额 625.10 元，合计 11,043.50 元。

3. 点位核对。按点位编号匹配物料和价格表，列出漏项及原因。10 组各 5 处错漏样本和 1 组 9 处错漏样本可重复演练。历史报价在本机处理，不上传至公开演示站。

## 多人同时访问

每位访问者的报价单在当前页面独立编辑，可同时核算、核对和导出。同一份样例的修改不会同步给其他人，刷新前请先导出。

## 交付内容

[示例报价单](fixtures/sample_quote.xlsx) · [价格表](fixtures/price_table.json) · [点位清单](fixtures/points_list.json) · [错漏示例](fixtures/errors_5x10.json)

## 使用示例

![标准报价](docs/screenshots/01.png)

![错漏定位](docs/screenshots/02.png)

![修正重算](docs/screenshots/03.png)

![粘贴清单](docs/screenshots/04.png)

![手机端](docs/screenshots/05.png)

## 架构

![物料清单和报价自动核算架构图](docs/architecture.png)

[下载交互图源](docs/architecture.html)（保存后用浏览器打开）

- 前端：`web/app.js` 处理 Excel、表格粘贴、逐行编辑和错误定位。
- 后端：FastAPI 将 `/api/quote/calculate` 和 `/api/quote/audit` 交给 Python 核算引擎。
- 数据：示例点位和价格来自 `fixtures/` 的 JSON，借助 openpyxl 和 ReportLab 导出 Excel 与 PDF。
- 计算：Decimal 按分四舍五入，金额和漏项由规则校验，不依赖文本模型。

## 快速开始

准备 Python 3.12。与印前服务并行时，使用 4197 端口。若有本地 .env，请同步设置 PORT。变量名及示例见 [.env.example](.env.example)。

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
PORT=4197 bash start.sh
```

打开 [本地页面](http://127.0.0.1:4197/?tab=quote)。加载 [报价样例](fixtures/sample_quote.xlsx)，把 6 × 3 米的物料面积填成 20 平方米，删除一个点位后重新核算，对照 [点位表](fixtures/points_list.json) 复核。

## 目录与测试

`server/` 提供接口，`engine/` 包含核算和印前处理，`web/` 是网页，`fixtures/` 存放样例，`tests/` 存放测试。

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt pytest ruff
ruff check .
python -m pytest -q
```

## 大幅印刷样稿

M08 展架和 M10 签到墙的成品 PDF 可直接下载。首次批量出图时，程序会用仓库里的底图、字体和尺寸表在本地排版，补齐两张 310 DPI 设计稿。生成需要一些时间和约 400 MB 磁盘空间，再次出图会复用已生成的文件。
