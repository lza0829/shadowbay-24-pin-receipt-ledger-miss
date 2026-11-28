"""对照套 C：钉版回执账 —— 执行闸、回执缺失失败闭、邻令回执串用、换钉同票。

覆盖硬约束：
- 首次钉版成功须同事务落回执（令号/钉住版/载荷哈希/回执时），钉版成功不得回执空；
- 回执哈希算法与钉版快照字节一致（同一 sha256 摘要）；
- 无回执禁止用当前期望覆盖已钉执行（抹回执后补投 409，令留在途、执行载荷为空）；
- 邻令回执禁止串用；换钉工单号在廊详情与核证口两侧可见；
- 回执与影子期望、指令廊同票，禁止回执表与钉版字段双真相。
"""

import json

from conftest import 写期望, 核验


def _行(令号):
    from app.db import 连接

    c = 连接()
    try:
        return c.execute("SELECT * FROM 指令廊 WHERE 令号=?", (令号,)).fetchone()
    finally:
        c.close()


def _抹回执(令号):
    from app.db import 连接

    c = 连接()
    c.execute("UPDATE 钉版回执账表 SET 状态='作废' WHERE 令号=? AND 状态='有效'", (令号,))
    c.commit()
    c.close()


def test_首次钉版同事务落回执_哈希与快照字节一致(client, 设备):
    键 = 设备
    写期望(client, 键, "v1")
    client.post("/设备册/断线", json={"设备键": 键})
    d = client.post(
        "/指令廊/下发",
        json={"设备键": 键, "动作": "应用期望", "工单": "WO-1"},
    ).json()
    assert d["回执号"], "钉版成功必须落回执，禁止回执空"
    assert d["工单"] == "WO-1"
    from app.modules.期望版本钉 import 快照核

    row = _行(d["令号"])
    assert d["载荷哈希"] == row["快照核"] == 快照核(row["期望快照"])

    v = 核验(client, d["令号"])
    assert v["valid"] is True
    assert v["回执号"] == d["回执号"]
    assert v["回执版"] == 1
    assert v["工单"] == "WO-1"
    assert v["回执有效"] is True


def test_回执核证只读五字段(client, 设备):
    键 = 设备
    写期望(client, 键, "v1")
    号 = client.post("/指令廊/下发", json={"设备键": 键, "动作": "a"}).json()["令号"]
    r = client.get("/核证/钉版回执", params={"令号": 号})
    assert r.status_code == 200, r.text
    j = r.json()
    for k in ["令号", "钉住期望版", "工单有无", "valid"]:
        assert k in j, f"核证口缺字段 {k}"
    assert j["令号"] == 号
    assert j["钉住期望版"] == 1
    assert j["工单有无"] is False
    assert j["valid"] is True


def test_抹回执_抬v2_补投409_不得漂版(client, 设备):
    键 = 设备
    v1, _ = 写期望(client, 键, "v1")
    client.post("/设备册/断线", json={"设备键": 键})
    号 = client.post("/指令廊/下发", json={"设备键": 键, "动作": "应用期望"}).json()["令号"]
    _抹回执(号)

    v2, _ = 写期望(client, 键, "v2")
    r = client.post("/设备册/重连补投", json={"设备键": 键})
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "钉版校验失败闭"

    row = _行(号)
    assert row["状态"] == "在途"
    assert row["执行载荷"] == ""
    assert row["期望快照"] == json.dumps(v1, ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    v = 核验(client, 号)
    assert v["valid"] is False
    assert "回执" in v["核验说明"]
    assert v["执行载荷"] is None
    assert v["当前期望版"] == 2
    assert v["期望快照"] == v1
    assert v2 != v1


def test_抹回执再抬版场景端点全绿(client):
    sc = client.post("/期望版本钉/场景/抹回执再抬版", json={}).json()
    assert sc["全部通过"], [a for a in sc["断言"] if not a["通过"]]


def test_邻令回执禁止串用(client, 设备):
    键 = 设备
    写期望(client, 键, "v1")
    client.post("/设备册/断线", json={"设备键": 键})
    a = client.post("/指令廊/下发", json={"设备键": 键, "动作": "甲"}).json()
    b = client.post("/指令廊/下发", json={"设备键": 键, "动作": "乙"}).json()
    assert a["回执号"] != b["回执号"]

    r = client.post(
        "/设备册/重连补投", json={"设备键": 键, "回执号": b["回执号"]}
    )
    assert r.status_code == 409
    assert r.json()["detail"]["回执类别"] == "回执串用"
    assert _行(a["令号"])["状态"] == "在途"


def test_在线重发强制带回回执号(client, 设备):
    键 = 设备
    v1, _ = 写期望(client, 键, "v1")
    d = client.post(
        "/指令廊/下发", json={"设备键": 键, "动作": "直达", "工单": "WO-9"}
    ).json()
    写期望(client, 键, "v2")

    r = client.post("/期望版本钉/重发", json={"令号": d["令号"], "回执号": d["回执号"]})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["执行期望版"] == 1
    assert j["执行载荷"] == v1
    assert j["回执号"] == d["回执号"]

    bad = client.post("/期望版本钉/重发", json={"令号": d["令号"], "回执号": 999999})
    assert bad.status_code == 409


def test_换钉工单双侧可见(client):
    sc = client.post("/期望版本钉/场景/换钉", json={}).json()
    assert sc["全部通过"], [a for a in sc["断言"] if not a["通过"]]
    号 = sc["令号"]
    册 = [r for r in client.get("/期望版本钉/令册", params={"令号": 号}).json()][0]
    证 = client.get("/核证/钉版回执", params={"令号": 号}).json()
    assert 册["工单"] == 证["工单"] == "WO-NEW-7"
    assert 册["有回执"] is True
    assert 证["valid"] is True


def test_无回执禁止改钉(client, 设备):
    """回执表核验臂：缺行禁止改钉。"""
    键 = 设备
    写期望(client, 键, "v1")
    client.post("/设备册/断线", json={"设备键": 键})
    号 = client.post("/指令廊/下发", json={"设备键": 键, "动作": "a"}).json()["令号"]
    _抹回执(号)
    写期望(client, 键, "v2")

    r = client.post(
        "/期望版本钉/换钉", json={"令号": 号, "工单": "WO-FIX", "基准期望版": 2}
    )
    assert r.status_code == 409
    row = _行(号)
    assert row["钉住期望版"] == 1, "缺回执时禁止用当前期望覆盖已钉执行"


def test_廊钉版字段空禁止送达(client, 设备):
    """廊钉版列臂：钉住版/快照/快照核为空，执行闸失败闭。"""
    from app.db import 连接

    键 = 设备
    写期望(client, 键, "v1")
    client.post("/设备册/断线", json={"设备键": 键})
    号 = client.post("/指令廊/下发", json={"设备键": 键, "动作": "a"}).json()["令号"]
    c = 连接()
    c.execute("UPDATE 指令廊 SET 期望快照='' WHERE 令号=?", (号,))
    c.commit()
    c.close()
    r = client.post("/设备册/重连补投", json={"设备键": 键})
    assert r.status_code == 409
    assert r.json()["detail"]["回执类别"] == "钉版字段空"


def test_抬版补投抢锁场景全绿(client):
    sc = client.post("/期望版本钉/场景/抬版补投抢锁", json={}).json()
    assert sc["全部通过"], [a for a in sc["断言"] if not a["通过"]]
    assert sc["成功数"] == 1
    assert sc["意外"] == []


def test_在线重发场景全绿(client):
    sc = client.post("/期望版本钉/场景/在线重发", json={}).json()
    assert sc["全部通过"], [a for a in sc["断言"] if not a["通过"]]
