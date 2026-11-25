"""异常与边界用例。

原则：断言写"实测行为"，不写"应该的行为"。每条用例注释里标了 [缺陷] 或 [设计如此]，
对应的实测证据在 docs/actual-behavior.md，README「已知缺陷」表由此收敛。

探针脚本：scripts/probe_negative.py（改了靶场版本就重跑它，再回来改用例）
"""

import allure
import pytest

from conftest import BASE_PAYLOAD

pytestmark = [pytest.mark.negative, allure.feature("预订异常")]

NONEXISTENT_ID = 999999


def _post_booking(api, base_url, created_ids, **overrides):
    """造一条数据并登记清理，返回 (id, payload)。"""
    payload = {**BASE_PAYLOAD, "bookingdates": dict(BASE_PAYLOAD["bookingdates"]), **overrides}
    r = api.post(f"{base_url}/booking", json=payload)
    assert r.status_code == 200, r.text
    bid = r.json()["bookingid"]
    created_ids.append(bid)
    return bid, payload


# ---------------- 一、鉴权 ----------------

def test_update_without_token_returns_403(api, base_url, booking_id):
    """[设计如此] 改数据必须带 Cookie: token=xxx，缺失时返回 403 而不是 401。"""
    r = api.put(f"{base_url}/booking/{booking_id}", json=BASE_PAYLOAD)
    assert r.status_code == 403, r.text


def test_delete_without_token_returns_403(api, base_url, booking_id):
    r = api.delete(f"{base_url}/booking/{booking_id}")
    assert r.status_code == 403, r.text


def test_update_with_wrong_token_returns_403(api, base_url, booking_id):
    r = api.put(
        f"{base_url}/booking/{booking_id}",
        json={**BASE_PAYLOAD, "firstname": "Hacked"},
        headers={"Cookie": "token=deadbeef"},
    )
    assert r.status_code == 403, r.text


def test_delete_with_wrong_token_returns_403_and_keeps_data(api, base_url, booking_id):
    """401/403 之后必须确认数据还在——只看状态码会漏掉"拒绝失败"的情况。"""
    r = api.delete(f"{base_url}/booking/{booking_id}", headers={"Cookie": "token=deadbeef"})
    assert r.status_code == 403, r.text
    assert api.get(f"{base_url}/booking/{booking_id}").status_code == 200


# ---------------- 二、不存在 / 非法 id ----------------

def test_get_nonexistent_booking_returns_404(api, base_url):
    assert api.get(f"{base_url}/booking/{NONEXISTENT_ID}").status_code == 404


def test_update_nonexistent_booking_returns_405(api, base_url, token):
    """[缺陷] 应为 404。资源不存在属"找不到"，返回 405 是路由匹配把 id 当成了路径参数缺失。

    影响：客户端无法区分"id 不存在"和"接口不支持该方法"，重试逻辑会走错分支。
    """
    r = api.put(
        f"{base_url}/booking/{NONEXISTENT_ID}",
        json=BASE_PAYLOAD,
        headers={"Cookie": f"token={token}"},
    )
    assert r.status_code == 405, r.text


def test_delete_nonexistent_booking_returns_405(api, base_url, token):
    """[缺陷] 同上，应为 404 或幂等的 204。"""
    r = api.delete(f"{base_url}/booking/{NONEXISTENT_ID}", headers={"Cookie": f"token={token}"})
    assert r.status_code == 405, r.text


def test_delete_twice_returns_405(api, base_url, token):
    """[缺陷] 删第二次也返 405 而不是 404，与上一条同源。"""
    ck = {"Cookie": f"token={token}"}
    bid = api.post(f"{base_url}/booking", json={**BASE_PAYLOAD, "firstname": "Twice"}).json()["bookingid"]
    assert api.delete(f"{base_url}/booking/{bid}", headers=ck).status_code == 201
    assert api.delete(f"{base_url}/booking/{bid}", headers=ck).status_code == 405


# ---------------- 三、必填字段缺失 ----------------

@pytest.mark.parametrize(
    "missing", ["firstname", "lastname", "totalprice", "depositpaid", "bookingdates"]
)
def test_create_missing_required_field_returns_500(api, base_url, missing):
    """[缺陷] 应为 400 Bad Request。

    缺任意必填字段都直接 500，说明服务端没有入参校验层（NPE 兜不住）。
    副作用：监控上 500 会污染错误率，真实故障被淹掉。
    """
    payload = {k: v for k, v in BASE_PAYLOAD.items() if k != missing}
    r = api.post(f"{base_url}/booking", json=payload)
    assert r.status_code == 500, r.text
    assert r.text.strip() == "Internal Server Error"  # 未泄露堆栈，算唯一的好消息


def test_create_empty_body_returns_500(api, base_url):
    """[缺陷] 空 body 也 500，应为 400。"""
    assert api.post(f"{base_url}/booking", json={}).status_code == 500


def test_create_missing_checkin_returns_500(api, base_url):
    """[缺陷] 嵌套字段缺 checkin 同样 500。"""
    payload = {**BASE_PAYLOAD, "bookingdates": {"checkout": "2026-12-05"}}
    assert api.post(f"{base_url}/booking", json=payload).status_code == 500


# ---------------- 四、类型错误 ----------------

def test_create_with_string_totalprice_stores_null(api, base_url, created_ids):
    """[缺陷] 金额传 "abc" 仍返 200，且落库被强转成 null。

    比报错更危险：脏数据静默入库，后续账单/统计按 null 处理会算错钱。
    """
    bid, _ = _post_booking(api, base_url, created_ids, totalprice="abc")
    body = api.get(f"{base_url}/booking/{bid}").json()
    assert body["totalprice"] is None


def test_create_with_string_depositpaid_coerced_to_true(api, base_url, created_ids):
    """[缺陷] "yes" 被强转成 true，非法值没有报错。"""
    bid, _ = _post_booking(api, base_url, created_ids, depositpaid="yes")
    body = api.get(f"{base_url}/booking/{bid}").json()
    assert body["depositpaid"] is True


def test_create_with_bookingdates_as_string_returns_500(api, base_url):
    """[缺陷] 日期传字符串直接 500，同一接口对类型错误有两套反应（400/500/200），行为不一致。"""
    payload = {**BASE_PAYLOAD, "bookingdates": "2026-12-01"}
    assert api.post(f"{base_url}/booking", json=payload).status_code == 500


# ---------------- 五、超长与注入 ----------------

def test_create_with_overlong_firstname_accepted(api, base_url, created_ids):
    """[缺陷] 1000 字符照收，没有长度上限。前端有 maxlength 不代表接口安全。"""
    bid, _ = _post_booking(api, base_url, created_ids, firstname="a" * 1000)
    body = api.get(f"{base_url}/booking/{bid}").json()
    assert len(body["firstname"]) == 1000


def test_create_with_html_in_firstname_stored_raw(api, base_url, created_ids):
    """[风险] HTML/脚本原样存储。接口层没做转义，若前端直接 innerHTML 渲染即存储型 XSS。

    注：接口测试只能证明"原样存了"，是否真能触发要结合前端验证，结论别写过头。
    """
    payload_text = "<script>alert(1)</script>"
    bid, _ = _post_booking(api, base_url, created_ids, firstname=payload_text)
    body = api.get(f"{base_url}/booking/{bid}").json()
    assert body["firstname"] == payload_text


# ---------------- 六、日期非法与业务规则 ----------------

def test_create_with_invalid_month_is_silently_rewritten(api, base_url, created_ids):
    """[缺陷] 2026-13-45 不报错，落库被改写成 "0NaN-aN-aN"。

    日期解析失败后没有中断流程，把无效值写进了库——后续按日期查询/排序全部受影响。
    """
    bid, _ = _post_booking(
        api, base_url, created_ids,
        bookingdates={"checkin": "2026-13-45", "checkout": "2026-12-05"},
    )
    stored = api.get(f"{base_url}/booking/{bid}").json()["bookingdates"]["checkin"]
    assert stored != "2026-13-45"
    assert "NaN" in stored  # 实测值：0NaN-aN-aN


def test_create_with_checkout_before_checkin_accepted(api, base_url, created_ids):
    """[缺陷] 离店早于入住照收，缺业务规则校验（应为 400）。"""
    bid, _ = _post_booking(
        api, base_url, created_ids,
        bookingdates={"checkin": "2026-12-10", "checkout": "2026-12-01"},
    )
    dates = api.get(f"{base_url}/booking/{bid}").json()["bookingdates"]
    assert dates["checkout"] < dates["checkin"]


def test_create_with_past_dates_accepted(api, base_url, created_ids):
    """[缺陷] 入住日期在过去也能建单。"""
    bid, _ = _post_booking(
        api, base_url, created_ids,
        bookingdates={"checkin": "2020-01-01", "checkout": "2020-01-02"},
    )
    assert api.get(f"{base_url}/booking/{bid}").status_code == 200


# ---------------- 七、数值与字段边界 ----------------

def test_create_with_negative_totalprice_accepted(api, base_url, created_ids):
    """[缺陷] 价格为负照收，金额没有下界校验。"""
    bid, _ = _post_booking(api, base_url, created_ids, totalprice=-100)
    assert api.get(f"{base_url}/booking/{bid}").json()["totalprice"] == -100


def test_create_with_unknown_field_is_silently_dropped(api, base_url, created_ids):
    """[设计如此/可接受] 多余字段被丢弃，不报错。严格契约应返 400，这里记录为宽松处理。"""
    bid, _ = _post_booking(api, base_url, created_ids, foo="bar")
    assert "foo" not in api.get(f"{base_url}/booking/{bid}").json()


def test_create_same_payload_twice_gives_different_ids(api, base_url, created_ids):
    """[设计如此] POST 非幂等，同一份数据提交两次产生两条记录。

    这是 REST 的正常语义，写进来的目的是防止有人把 POST 当"有则更新"用。
    """
    first, payload = _post_booking(api, base_url, created_ids)
    r = api.post(f"{base_url}/booking", json=payload)
    second = r.json()["bookingid"]
    created_ids.append(second)
    assert first != second


# ---------------- 八、越权 / 归属 ----------------

def test_any_token_can_update_others_booking(api, base_url, token, created_ids):
    """[设计限制] 靶场只有 admin 一个账号，任何有效 token 都能改任意 booking。

    没有资源归属校验，多租户场景下就是水平越权。写这条是为了在面试里讲清
    "能测出来"和"靶场本来就没做隔离"的区别，不把它包装成高危漏洞。
    """
    bid, _ = _post_booking(api, base_url, created_ids, firstname="Owner")
    r = api.put(
        f"{base_url}/booking/{bid}",
        json={**BASE_PAYLOAD, "firstname": "Hijack"},
        headers={"Cookie": f"token={token}"},
    )
    assert r.status_code == 200, r.text
    assert api.get(f"{base_url}/booking/{bid}").json()["firstname"] == "Hijack"


# ---------------- 八、协议细节与校验顺序 ----------------

def test_405_response_lacks_allow_header(api, base_url, token):
    """[缺陷] 405 按 RFC 9110 必须带 Allow 头，实测没有。

    这条比"断言状态码是 405"多走一步：405 的语义是"资源存在但方法不支持"，
    所以协议要求用 Allow 告知支持哪些方法。缺 Allow 说明它是路由兜底返回，
    而不是真的按 405 语义返回——客户端据此无法区分"不支持"与"找不到"。
    """
    r = api.put(
        f"{base_url}/booking/{NONEXISTENT_ID}",
        json=BASE_PAYLOAD,
        headers={"Cookie": f"token={token}"},
    )
    assert r.status_code == 405, r.text
    assert "Allow" not in r.headers, f"意外带了 Allow 头: {r.headers.get('Allow')}"


def test_put_nonexistent_with_empty_body_returns_400(api, base_url, token):
    """[对照实验] 同一个不存在的 id：合法 body 返 405，空 body 返 400。

    能推出"请求体校验发生在记录查找之前"——若先查记录，两种情况都该是 405。
    这类用例的价值不在断言本身，而在于它能排除掉一种解释；
    面试被问"你怎么定位"时，这就是可复述的推理过程。
    """
    ck = {"Cookie": f"token={token}"}
    legal = api.put(f"{base_url}/booking/{NONEXISTENT_ID}", json=BASE_PAYLOAD, headers=ck)
    empty = api.put(f"{base_url}/booking/{NONEXISTENT_ID}", json={}, headers=ck)
    assert legal.status_code == 405, legal.text
    assert empty.status_code == 400, empty.text


def test_get_booking_with_nonnumeric_id_returns_404(api, base_url):
    """路径参数传非数字：404 而非 500，说明路由层做了类型约束，异常没冒到业务层。"""
    r = api.get(f"{base_url}/booking/abc")
    assert r.status_code == 404, r.text
