# qa-restful-booker

![api-test](https://github.com/wangxuyao1216/qa-restful-booker/actions/workflows/api-test.yml/badge.svg)


基于 pytest + requests 的接口自动化测试框架，被测系统为开源靶场 [restful-booker](https://github.com/mwinteringham/restful-booker)。

## 技术栈

- Python 3.13 + pytest 9
- requests（HTTP 会话复用）
- PyYAML（测试数据外部化）
- jsonschema（响应结构契约校验）
- allure-pytest（测试报告）
- GitHub Actions（CI，提交即跑）

## 设计要点

- **三层分离**：`api/` 封装请求、`data/` 存测试数据、`tests/` 只写断言，`tests/` 内不出现任何 URL
- **数据驱动**：用例数据全部在 `data/booking.yaml`，新增一组数据无需改动 `.py`，用例数自动增加
- **用例可重复执行**：`created_ids` fixture 在用例结束时清理造出的数据，连续运行多次库内数据量不增长
- **fixture 分层**：`base_url` / `api` / `token` 为 session 级（一轮只初始化一次），业务数据相关 fixture 为 function 级（用例间互不污染）

## 目录结构

```
qa-restful-booker/
├── conftest.py              # 全局 fixture：base_url / api session / token / 数据清理 / schema 校验
├── api/
│   ├── base.py              # 请求基类：URL 拼接、超时、日志、状态码断言
│   ├── auth_api.py          # POST /auth
│   ├── booking_api.py       # booking 资源 CRUD
│   └── health_api.py        # GET /ping 探活（冒烟用）
├── data/                    # 测试数据（YAML）
├── schemas/                 # JSON Schema 契约
├── tests/
│   ├── test_auth.py         # 鉴权用例
│   ├── test_booking_crud.py # CRUD 正向用例（YAML 参数化）
│   └── test_booking_negative.py  # 异常/边界用例（30 条）
├── scripts/
│   └── probe_negative.py    # 异常行为探针，先探后写，输出实测状态码
├── docs/
│   └── actual-behavior.md   # 33 项实测行为记录（已知缺陷来源）
├── pytest.ini
├── requirements.txt
└── .github/workflows/       # CI
```

分层原则：**用例层只写业务断言，URL 与数据不许出现在 tests/ 里。**

## 快速开始

### 1. 启动被测服务

```bash
git clone https://github.com/mwinteringham/restful-booker.git
cd restful-booker
docker compose up -d
curl -i http://localhost:3001/ping     # 期望 HTTP/1.1 201 Created
```

### 2. 安装依赖

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
pip install -r requirements.txt
```

### 3. 运行测试

```bash
pytest                          # 全量
pytest -m smoke                 # 只跑冒烟
pytest -m negative              # 只跑异常用例
pytest -n 4                     # 4 进程并行（42 条规模下反而慢 0.4 秒，留作扩展）
BASE_URL=http://其他地址 pytest  # 换被测环境
```

### 4. 查看报告

```bash
pytest --alluredir=allure-results
allure serve allure-results
```

## 设计说明

**为什么分 api / tests 两层**
URL、请求头、超时、日志统一收在 `api/base.py`。换域名或加统一签名只改一处，几十条用例不用动。

**为什么 fixture 用 session 级**
`api` 复用 TCP 连接；`token` 整个会话只登录一次，避免每条用例都打 `/auth`。

这个选择有边界：`/auth` 签发的 token 有效期约 10 分钟，而 session 级 fixture 一轮只登录一次。当前 42 条跑 2 秒，无影响；一旦用例规模增长到单轮超过 token 有效期，所有需要鉴权的用例会连续 403。届时的正确改法是加一个「捕获 403 → 重新 `/auth` → 重试一次」的 fixture，而不是把 scope 降到 function 级——后者会让每条用例都多打一次 `/auth`，拿执行时间换稳定性，不划算。

**为什么断言要看真实响应，不按直觉写**
`/auth` 密码错误时返回的是 `200` + `{"reason": "Bad credentials"}`，而不是 `401`。用例按接口真实行为断言，否则测试会假绿。
同理，`DELETE /booking/{id}` 成功返回的是 `201` 而不是 `204`，`PUT` 不存在的 id 返回 `405` 而不是 `404`——这些都是实测结论，记录在 `docs/actual-behavior.md`，改靶场版本后重跑 `scripts/probe_negative.py` 校准。

**为什么先写探针脚本，再写异常用例**
异常用例最容易写错的地方是"按规范猜状态码"。`scripts/probe_negative.py` 把 33 种输入的实测结果一次性打出来，用例只负责断言已确认的行为。这样每条异常用例都对应一条真实证据，而不是对文档的想象。

**为什么契约校验要分两个 schema 文件**
`schemas/booking.json` 描述资源本身，`schemas/booking_create_response.json` 只描述 POST 的外层信封（`bookingid` + `booking`）。刻意不用跨文件 `$ref`——`jsonschema` 解析相对 `$ref` 需要配 resolver 和 base URI，为省这一行配置让每个调用方都背一层复杂度不值。校验入口统一收在 `assert_booking_schema` fixture 里。

## 已知缺陷（实测，非推测）

异常用例断言的就是这些行为的当前值。它们同时是"如何定位问题"的素材，来源见 `docs/actual-behavior.md`。

| # | 现象 | 实测 | 应有行为 | 影响 |
|---|---|---|---|---|
| 1 | `PUT` / `DELETE` 一个不存在的 id | 405，且响应**无 `Allow` 头** | 404 | 客户端无法区分"资源不存在"与"方法不支持"，重试逻辑走错分支；405 按 RFC 9110 必须带 `Allow`，它没给，说明是兜底 handler 而不是按 405 语义返回 |
| 2 | `POST /booking` 缺任一必填字段（含空 body） | 500 | 400 | 无入参校验层，NPE 直接冒到 5xx，污染错误率监控 |
| 3 | `totalprice="abc"` | 200，落库 `null` | 400 | 脏数据静默入库，账单/统计按 null 处理会算错钱 |
| 4 | `checkin="2026-13-45"` | 200，落库 `0NaN-aN-aN` | 400 | 非法日期入库，按日期查询与排序全部失真 |
| 5 | `checkout` 早于 `checkin`、入住日期为过去、`totalprice=-100` | 全部 200 | 400 | 业务规则校验缺失 |
| 6 | `POST /auth` 凭证错误 | 200 + `reason` | 401 | 网关/WAF 按状态码判定失败会漏掉爆破流量 |
| 7 | 同一接口对类型错误有三种反应（400 / 500 / 200 置空） | — | 统一 400 | 错误处理分散在各 handler，无统一中间件 |

> 另有一条属设计限制而非缺陷：靶场只有 `admin` 单账号，任何有效 token 都能改任意订单，没有资源归属校验。多租户场景下即水平越权，但靶场本就没做账号隔离，不作为高危漏洞上报。

## 用例清单

| 用例 | 覆盖点 | 类型 |
|---|---|---|
| test_auth.py::3 条 | 正确凭证取 token / 错误凭证 / token 格式 | 正向 + 异常 |
| test_create_booking（4 组参数化） | 标准数据、仅必填、中文长文本、零价格最短行程 | 正向 |
| test_get_booking_by_id | 单条查询字段与创建时一致 + schema 校验 | 正向 |
| test_get_booking_list | 列表仅返回 bookingid，无明细 | 正向 |
| test_filter_by_firstname | 按姓名筛选命中 | 正向 |
| test_update_booking | PUT 全量替换 + 复查落库 | 正向 |
| test_delete_booking | DELETE 返回 201，删后 GET 404 | 正向 |
| test_booking_negative.py::鉴权 4 条 | 无 token / 错 token 改删；403 后数据仍在 | 异常 |
| ::不存在 id 4 条 | GET 404；PUT/DELETE 返 405；重复删除 | 异常 |
| ::必填缺失 7 条 | 缺 5 个必填字段 / 空 body / 缺 checkin → 500 | 异常 |
| ::类型错误 3 条 | 金额字符串→null、布尔字符串→true、日期字符串→500 | 异常 |
| ::超长与注入 2 条 | 1000 字符照收、HTML 原样存储 | 异常 |
| ::日期规则 3 条 | 13 月→`0NaN-aN-aN`、离店早于入住、过去日期 | 异常 |
| ::字段边界 3 条 | 负金额、多余字段被丢弃、POST 非幂等 | 异常 |
| ::归属 1 条 | 任意 token 可改他人订单 | 异常 |
| ::协议与校验顺序 3 条 | 405 缺 `Allow` 头、body 校验先于记录查找、非数字 id 返 404 | 异常 |

**共 42 条：正向 12 条 + 异常 30 条，全部通过。** 运行：`pytest -v`
连跑两遍后库内数据量不增长（`created_ids` 清理链生效）。

## 报告示例

![Allure 报告概览](docs/images/allure-overview.png)

![异常用例详情](docs/images/allure-case-detail.png)

## 实测数据

均为本机与 CI 实测值，非估算。

| 指标 | 数值 | 环境 |
|---|---|---|
| 用例总数 | 42（正向 12 / 异常 30） | — |
| 本地全量耗时 | 2.2 秒 | Windows 11 + Python 3.13 + 本地 Docker |
| CI 全流程耗时 | 32 秒（job）/ 36 秒（含排队） | GitHub Actions ubuntu-latest，含拉镜像、起服务、装依赖、执行用例（run 47749643692 实测） |

## 常见卡点（Windows 本机复现）

| 现象 | 原因 | 处理 |
|---|---|---|
| `curl /ping` 一直返回 000 | 容器还在初始化，首次要拉镜像 | 等 10–30 秒重试；`docker compose logs -f` 看启动日志 |
| `docker compose up -d` 报 3001 端口被占用 | 上次容器没停，或本机已有服务占用 | `docker ps` 找到占用者，`docker compose down` 后重起 |
| PowerShell 里 `activate` 被执行策略拒绝 | 脚本执行策略限制 | `Set-ExecutionPolicy -Scope Process Bypass` 后重试 |
| `pytest` 全红且全是连接错误 | 没先起被测服务 | 先做「快速开始」第 1 步，`/ping` 返 201 再跑 |

## 进度

- [x] 骨架搭建：目录分层、请求基类、三个 fixture
- [x] 鉴权用例（ping / 登录成功 / 登录失败）
- [x] booking CRUD 正向用例 + YAML 参数化
- [x] 异常用例 30 条（缺字段 / 类型错误 / 非法日期 / 不存在 id / 无 token / 越权 / 协议细节）+ JSON Schema 契约校验
- [x] Allure 报告（3 个 feature 分组：鉴权 / 预订 CRUD / 预订异常）+ GitHub Actions 自动执行

当前用例总数 **42 条**（正向 12 / 异常 30），连跑两遍库内记录数不增长。
