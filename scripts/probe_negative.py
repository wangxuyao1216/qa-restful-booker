"""把 restful-booker 的异常行为一次性探清楚，输出实测状态码。

用途：异常用例的断言必须写"实测值"，不能写"按理应该的值"。
跑法：python scripts/probe_negative.py

结果请同步到 docs/actual-behavior.md，README 的"已知缺陷"表也从这里取。
"""

import json

import requests

BASE = "http://localhost:3001"
S = requests.Session()
S.headers.update({"Content-Type": "application/json", "Accept": "application/json"})

VALID = {
    "firstname": "Probe",
    "lastname": "Case",
    "totalprice": 123,
    "depositpaid": True,
    "bookingdates": {"checkin": "2026-12-01", "checkout": "2026-12-05"},
}


def token() -> str:
    r = S.post(f"{BASE}/auth", json={"username": "admin", "password": "password123"})
    return r.json().get("token", "")


def show(label: str, resp: requests.Response, note: str = "") -> None:
    body = resp.text[:120].replace("\n", " ")
    print(f"{label:<34} {resp.status_code:<4} {body}{('  << ' + note) if note else ''}")


def new_booking() -> int:
    return S.post(f"{BASE}/booking", json=VALID).json()["bookingid"]


def main() -> None:
    tk = token()
    ck = {"Cookie": f"token={tk}"}
    print(f"token = {tk}\n")
    print(f"{'场景':<30} {'码':<4} 响应体")
    print("-" * 100)

    # 1. 不存在 / 非法 id 的读
    show("GET /booking/999999", S.get(f"{BASE}/booking/999999"))
    show("GET /booking/abc", S.get(f"{BASE}/booking/abc"))

    # 2. 不存在 id 的写（已知靶场返 405，覆盖语义错误）
    show("PUT /booking/999999 (有 token)", S.put(f"{BASE}/booking/999999", json=VALID, headers=ck))
    show("DELETE /booking/999999 (有 token)", S.delete(f"{BASE}/booking/999999", headers=ck))

    # 3. 鉴权异常
    bid = new_booking()
    show("PUT 无 Cookie", S.put(f"{BASE}/booking/{bid}", json=VALID))
    show("PUT 错 token", S.put(f"{BASE}/booking/{bid}", json=VALID,
                              headers={"Cookie": "token=deadbeef"}))
    show("DELETE 无 Cookie", S.delete(f"{BASE}/booking/{bid}"))
    show("DELETE 错 token", S.delete(f"{BASE}/booking/{bid}",
                                     headers={"Cookie": "token=deadbeef"}))
    show("POST /auth 错密码", S.post(f"{BASE}/auth", json={"username": "admin", "password": "x"}))
    show("POST /auth 空 body", S.post(f"{BASE}/auth", json={}))

    # 4. 必填缺失
    for drop in ("firstname", "lastname", "totalprice", "depositpaid", "bookingdates"):
        payload = {k: v for k, v in VALID.items() if k != drop}
        show(f"POST 缺 {drop}", S.post(f"{BASE}/booking", json=payload))
    show("POST 空 body {}", S.post(f"{BASE}/booking", json={}))
    show("POST 缺 checkin", S.post(f"{BASE}/booking", json={
        **VALID, "bookingdates": {"checkout": "2026-12-05"}}))

    # 5. 类型错误
    show("POST totalprice='abc'", S.post(f"{BASE}/booking", json={**VALID, "totalprice": "abc"}))
    show("POST depositpaid='yes'", S.post(f"{BASE}/booking", json={**VALID, "depositpaid": "yes"}))
    show("POST bookingdates='2026-12-01'", S.post(f"{BASE}/booking", json={**VALID, "bookingdates": "2026-12-01"}))

    # 6. 超长 / 特殊字符
    show("POST firstname=1000 字符", S.post(f"{BASE}/booking", json={**VALID, "firstname": "a" * 1000}))
    show("POST firstname='<script>'", S.post(f"{BASE}/booking", json={**VALID, "firstname": "<script>alert(1)</script>"}))

    # 7. 非法日期
    show("POST checkin=2026-13-45", S.post(f"{BASE}/booking", json={
        **VALID, "bookingdates": {"checkin": "2026-13-45", "checkout": "2026-12-05"}}))
    show("POST checkout 早于 checkin", S.post(f"{BASE}/booking", json={
        **VALID, "bookingdates": {"checkin": "2026-12-10", "checkout": "2026-12-01"}}))
    show("POST checkin 过去日期", S.post(f"{BASE}/booking", json={
        **VALID, "bookingdates": {"checkin": "2020-01-01", "checkout": "2020-01-02"}}))

    # 8. 语义边界
    show("POST totalprice=-100", S.post(f"{BASE}/booking", json={**VALID, "totalprice": -100}))
    show("POST 多余字段 foo", S.post(f"{BASE}/booking", json={**VALID, "foo": "bar"}))

    # 9. 幂等 / 归属
    a = S.post(f"{BASE}/booking", json=VALID).json()["bookingid"]
    b = S.post(f"{BASE}/booking", json=VALID).json()["bookingid"]
    print(f"\n重复提交同一 payload：id={a} vs id={b} → {'不相同（非幂等）' if a != b else '相同'}")

    c = new_booking()
    r = S.put(f"{BASE}/booking/{c}", json={**VALID, "firstname": "Hijack"}, headers=ck)
    show("改他人创建的 booking", r, "无归属校验")

    # 10. 删除后重复删
    d = new_booking()
    S.delete(f"{BASE}/booking/{d}", headers=ck)
    show("重复 DELETE 已删 id", S.delete(f"{BASE}/booking/{d}", headers=ck))

    # 清理探针产生的垃圾数据
    ids = [i["bookingid"] for i in S.get(f"{BASE}/booking").json()]
    for i in ids:
        S.delete(f"{BASE}/booking/{i}", headers=ck)
    print(f"\n已清理 {len(ids)} 条探针数据")


if __name__ == "__main__":
    main()
