# restful-booker 实测行为记录

被测镜像：`mwinteringham/restful-booker` 本地 `docker compose` 起于 `http://localhost:3001`
记录时间：2026-11-18
探针脚本：`python scripts/probe_negative.py`（换镜像版本后重跑，再回来对用例）

## 全部实测结果

| # | 场景 | 实测状态码 | 响应/落库 | 判定 |
|---|---|---|---|---|
| 1 | `GET /booking/999999` | 404 | `Not Found` | 合理 |
| 2 | `GET /booking/abc` | 404 | `Not Found` | 合理 |
| 3 | `PUT /booking/999999`（有 token） | **405** | `Method Not Allowed` | 缺陷：应为 404 |
| 4 | `DELETE /booking/999999`（有 token） | **405** | `Method Not Allowed` | 缺陷：应为 404/204 |
| 5 | `PUT` 无 Cookie | 403 | `Forbidden` | 合理（非 401） |
| 6 | `PUT` 错 token | 403 | `Forbidden` | 合理 |
| 7 | `DELETE` 无 Cookie | 403 | `Forbidden` | 合理 |
| 8 | `DELETE` 错 token | 403 | `Forbidden` | 合理 |
| 9 | `POST /auth` 错密码 | **200** | `{"reason":"Bad credentials"}` | 缺陷：应为 401 |
| 10 | `POST /auth` 空 body | **200** | `{"reason":"Bad credentials"}` | 缺陷：应为 400 |
| 11 | `POST /booking` 缺 firstname | **500** | `Internal Server Error` | 缺陷：应为 400 |
| 12 | 缺 lastname | **500** | 同上 | 缺陷 |
| 13 | 缺 totalprice | **500** | 同上 | 缺陷 |
| 14 | 缺 depositpaid | **500** | 同上 | 缺陷 |
| 15 | 缺 bookingdates | **500** | 同上 | 缺陷 |
| 16 | 空 body `{}` | **500** | 同上 | 缺陷 |
| 17 | 缺 checkin（嵌套） | **500** | 同上 | 缺陷 |
| 18 | `totalprice="abc"` | 200 | 落库 `totalprice: null` | 缺陷：类型未校验且静默置空 |
| 19 | `depositpaid="yes"` | 200 | 落库 `true` | 缺陷：非法布尔被强转 |
| 20 | `bookingdates="2026-12-01"`（字符串） | **500** | — | 缺陷：同接口对类型错误反应不一致 |
| 21 | `firstname` 1000 字符 | 200 | 原样存 1000 字符 | 缺陷：无长度上限 |
| 22 | `firstname="<script>alert(1)</script>"` | 200 | 原样存储 | 风险：接口层无转义，前端若 innerHTML 即 XSS |
| 23 | `checkin="2026-13-45"` | 200 | 落库 `0NaN-aN-aN` | 缺陷：解析失败仍入库 |
| 24 | `checkout` 早于 `checkin` | 200 | 原样存储 | 缺陷：缺业务规则校验 |
| 25 | 入住日期在过去（2020） | 200 | 正常建单 | 缺陷：缺业务规则校验 |
| 26 | `totalprice=-100` | 200 | 落库 `-100` | 缺陷：金额无下界 |
| 27 | 多余字段 `foo` | 200 | 静默丢弃，不回显 | 宽松处理（严格契约应 400） |
| 28 | 同一 payload 连提两次 | 200 | 得到两个不同 id | 正常，POST 非幂等 |
| 29 | 任意有效 token 改他人 booking | 200 | 修改成功 | 设计限制：无归属校验 |
| 30 | 重复 `DELETE` 已删 id | **405** | `Method Not Allowed` | 缺陷：同 #4 |
| 31 | `PUT` 带非 JSON body | 400 | `Bad Request` | 合理 |
| 32 | `GET /booking?firstname=不存在值` | 200 | `[]` | 合理 |
| 33 | 500 响应体内容 | — | 仅 `Internal Server Error` | 合理：未泄露堆栈 |
| 34 | 405 响应的头部 | — | **无 `Allow` 头** | 缺陷：违反 RFC 9110，405 必须带 `Allow` |
| 35 | `PUT /booking/999999` + 空 body `{}` | **400** | `Bad Request` | 说明 body 校验发生在记录查找之前 |
| 36 | `additionalneeds` 拼成 `Additionalneeds`（可选字段） | 200 | 该字段静默消失，无任何提示 | 缺陷：可选字段拼错不报错 |

## 三组对照实验（结论是怎么来的）

下面三条不是"看到一个奇怪状态码"就下的判断，每条都由一组**只变一个变量**的对照实验得出。

| 结论 | 对照实验 | 唯一变量 | 排除掉的解释 |
|---|---|---|---|
| 不存在的 id 返 405 是错的 | 存在的 id → 200；不存在的 id → 405 | id 是否存在 | 排除"PUT 方法不支持"——方法本身可用 |
| 请求体校验先于记录查找 | 不存在 id + 空 body → 400；同一 id + 合法 body → 405 | body 是否合法 | 排除"先查记录再校验"——那样该返 405 |
| 拼错字段的后果分两种 | `Firstname`（必填）→ 500；`Additionalneeds`（可选）→ 200 且字段消失 | 字段是必填还是可选 | 排除"拼错一律静默丢弃" |

**方法论**：想确认一个接口行为，先固定其他所有条件，只改一个输入，看输出是否随之改变；再从"输出为什么变"反推内部执行顺序。只记住状态码的值没有意义，能讲清"为什么是这个值"才有用。

## 结论
1. **入参校验层缺失是主线问题。** 缺字段一律 500、类型错误三种反应（500 / 200+静默置空 / 400），说明服务端没有统一校验中间件，错误处理分散在各 handler 里。
2. **脏数据可静默入库。** 非法日期变 `0NaN-aN-aN`、金额变 `null`、价格为负，全部 200 通过。这类比直接报错更危险——监控上看不出错，业务侧算错钱。
3. **状态码语义错误集中在一处。** 不存在资源的 PUT/DELETE 返 405，客户端无法区分"没有这条"和"不支持这个方法"。
4. **没有资源归属校验。** 靶场只有 admin 单账号，任何 token 可改任意订单；这是靶场的设计取舍，不包装成高危漏洞。

## 待 W4 处理的

- 把这 4 条结论写成 README「已知缺陷」表（已完成）
- Allure 报告里给这 27 条异常用例打 feature/story，出按模块统计的通过率
- GitHub Actions 起容器跑全量
