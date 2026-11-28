"""钉版回执账 —— 钉版成功的执行证据与执行闸。

设计要点（与「期望版本钉」同票，不另开第二正确性）：

- 首次钉版成功时，在同一事务内写入回执行：令号 / 钉住期望版 / 载荷哈希 /
  工单 / 回执时 / 载荷快照。回执为空即视为钉版不成立（禁止回执空）。
- 回执只做「有/无 + 同票」核证；真正执行的载荷永远取自指令廊的不可变钉版
  字段（钉住期望版 / 期望快照 / 快照核），执行只咬该字段。两条证据互斥而
  不双真相：回执表与廊钉版字段任一缺失、哈希不同票，一律失败闭。
- 缺回执行闸 → 禁止补投/重发，也禁止改钉；无回执时绝不用「当前期望」覆盖
  已钉载荷。邻令回执（回执号不属于本令）禁止串用。
- 载荷哈希与钉版快照核使用同一算法、同一字节（规范化 JSON 的 sha256 前 16）。
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any

启用 = True

状态_有效 = "有效"
状态_作废 = "作废"


def 表名() -> str:
    return "钉版回执账表"


class 回执闸失败(Exception):
    """回执缺失/串用/不同票 —— 调用方映射为 409 失败闭。"""

    def __init__(self, 消息: str, 类别: str = "回执缺失", **明细: Any):
        super().__init__(消息)
        self.消息 = 消息
        self.类别 = 类别
        self.明细 = 明细


def _模块():
    from app.modules import 期望版本钉

    return 期望版本钉


def 全摘要(文: str) -> str:
    return "sha256:" + hashlib.sha256(文.encode("utf-8")).hexdigest()


def 初始化(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS 钉版回执账表 ("
        "编号 INTEGER PRIMARY KEY AUTOINCREMENT, "
        "令号 TEXT, 钉住期望版 TEXT, 载荷哈希 TEXT, 工单 TEXT, 状态 TEXT, "
        "时刻 TEXT NOT NULL DEFAULT '', "
        "载荷 TEXT NOT NULL DEFAULT '{}')"
    )
    已有 = {r[1] for r in conn.execute("PRAGMA table_info(钉版回执账表)").fetchall()}
    补列 = [
        ("令号", "TEXT"),
        ("钉住期望版", "TEXT"),
        ("载荷哈希", "TEXT"),
        ("工单", "TEXT NOT NULL DEFAULT ''"),
        ("状态", "TEXT NOT NULL DEFAULT ''"),
        ("时刻", "TEXT NOT NULL DEFAULT ''"),
        ("载荷", "TEXT NOT NULL DEFAULT '{}'"),
    ]
    for 列, 声明 in 补列:
        if 列 not in 已有:
            conn.execute(f"ALTER TABLE 钉版回执账表 ADD COLUMN {列} {声明}")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_钉版回执_令号 ON 钉版回执账表(令号)")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_钉版回执_状态 ON 钉版回执账表(状态)")


def _行(r: sqlite3.Row | dict[str, Any] | None) -> dict[str, Any] | None:
    return dict(r) if r is not None else None


def 取有效回执(c: sqlite3.Connection, 令号: str) -> dict[str, Any] | None:
    return _行(
        c.execute(
            "SELECT * FROM 钉版回执账表 WHERE 令号=? AND 状态=? ORDER BY 编号 DESC LIMIT 1",
            (令号, 状态_有效),
        ).fetchone()
    )


def 取回执(c: sqlite3.Connection, 回执号: Any) -> dict[str, Any] | None:
    try:
        号 = int(回执号)
    except (TypeError, ValueError):
        return None
    return _行(c.execute("SELECT * FROM 钉版回执账表 WHERE 编号=?", (号,)).fetchone())


def 登记回执(
    c: sqlite3.Connection,
    令号: str,
    钉住期望版: int,
    快照文: str,
    工单: str = "",
    时刻: str = "",
) -> dict[str, Any]:
    """首次钉版成功（或换钉）时在事务内落回执。

    回执空 = 钉版不成立，直接拒绝；换钉时旧回执原地作废，同事务只保留一条有效回执。
    """
    核函数 = _模块()
    if not 快照文:
        raise 回执闸失败(
            "钉版成功不得回执空：缺少载荷快照", 类别="回执空", 令号=令号
        )
    快照核 = 核函数.快照核(快照文)
    if not 快照核:
        raise 回执闸失败("载荷快照摘要为空，钉版不成立", 类别="回执空", 令号=令号)
    c.execute(
        "UPDATE 钉版回执账表 SET 状态=? WHERE 令号=? AND 状态=?",
        (状态_作废, 令号, 状态_有效),
    )
    cur = c.execute(
        "INSERT INTO 钉版回执账表(令号,钉住期望版,载荷哈希,工单,状态,时刻,载荷) "
        "VALUES(?,?,?,?,?,?,?)",
        (令号, str(int(钉住期望版 or 0)), 快照核, 工单 or "", 状态_有效, 时刻, 快照文),
    )
    return {
        "回执号": int(cur.lastrowid),
        "令号": 令号,
        "钉住期望版": int(钉住期望版 or 0),
        "载荷哈希": 快照核,
        "工单": 工单 or "",
        "有工单": bool((工单 or "").strip()),
        "时刻": 时刻,
    }


def 执行闸(
    c: sqlite3.Connection,
    令: sqlite3.Row | dict[str, Any],
    回执号: Any = None,
) -> dict[str, Any]:
    """执行闸：查钉版回执表，并与廊钉版字段逐字节对拍。

    返回有效回执行；任何缺行/串用/不同票都抛 回执闸失败（调用方失败闭）。
    执行载荷本身不从回执表读取 —— 只从指令廊钉版字段读取，禁止双真相。
    """
    d = dict(令)
    模块 = _模块()
    if 模块.归一策略(d.get("取版策略")) != 模块.钉版策略:
        raise 回执闸失败(
            "非钉版令没有回执闸，禁止按钉版执行", 类别="非钉版", 令号=d.get("令号")
        )

    令号 = d.get("令号") or ""
    快照文 = d.get("期望快照") or ""
    廊核 = d.get("快照核") or ""
    钉版 = int(d.get("钉住期望版") or 0)

    if not 快照文 or not 廊核:
        raise 回执闸失败(
            "廊钉版字段为空（钉住版/快照/快照核），空字段禁止送达",
            类别="钉版字段空",
            令号=令号,
        )

    行 = 取有效回执(c, 令号)
    if 行 is None:
        raise 回执闸失败(
            "缺钉版回执：回执表核验臂无行，禁止改钉/补投/重发",
            类别="回执缺失",
            令号=令号,
        )

    if 回执号 not in (None, ""):
        if str(回执号) != str(行["编号"]):
            邻 = 取回执(c, 回执号)
            raise 回执闸失败(
                f"回执号不属本令：入口带回 {回执号}，本令有效回执 {行['编号']}"
                + (f"（该回执属于 {邻['令号']}）" if 邻 else ""),
                类别="回执串用",
                令号=令号,
                回执号=str(回执号),
                本令回执号=str(行["编号"]),
                邻令=邻["令号"] if 邻 else None,
            )

    if str(行.get("令号") or "") != 令号:
        raise 回执闸失败(
            "回执行令号与廊令号不一致", 类别="回执串用", 令号=令号
        )
    if int(行.get("钉住期望版") or 0) != 钉版:
        raise 回执闸失败(
            f"回执钉住版 v{行.get('钉住期望版')} ≠ 廊钉住版 v{钉版}",
            类别="回执不同票",
            令号=令号,
        )
    if str(行.get("载荷哈希") or "") != 廊核:
        raise 回执闸失败(
            "回执载荷哈希 ≠ 廊快照核，禁止回执表与钉版字段双真相",
            类别="回执不同票",
            令号=令号,
            回执哈希=行.get("载荷哈希"),
            快照核=廊核,
        )
    if str(行.get("载荷") or "") != 快照文:
        raise 回执闸失败(
            "回执载荷快照与廊钉住快照字节不一致，失败闭",
            类别="回执不同票",
            令号=令号,
        )
    重算 = 模块.快照核(快照文)
    if 廊核 != 重算:
        raise 回执闸失败(
            "廊快照核与快照字节不符（快照或被篡改），失败闭",
            类别="回执不同票",
            令号=令号,
        )
    return 行


def 校验回执(c: sqlite3.Connection, 令: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    """只读核证：令号 / 钉住版 / 工单有无 / valid。不写任何行。"""
    d = dict(令)
    模块 = _模块()
    策略 = 模块.归一策略(d.get("取版策略"))
    状态 = d.get("状态")
    令号 = d.get("令号") or ""

    out: dict[str, Any] = {
        "令号": 令号,
        "适用": 策略 == 模块.钉版策略 and 状态 != "拒令",
        "有回执": False,
        "回执号": None,
        "回执版": None,
        "钉住期望版": int(d.get("钉住期望版") or 0),
        "钉住版": int(d.get("钉住期望版") or 0),
        "工单": "",
        "有工单": False,
        "载荷哈希": "",
        "快照核": d.get("快照核") or "",
        "时刻": "",
        "哈希同票": False,
        "版同票": False,
        "载荷同票": False,
        "版本史同票": False,
        "valid": False,
        "问题": [],
    }
    if not out["适用"]:
        out["valid"] = True
        out["说明"] = "非钉版执行令（拒令/读最新），不立回执"
        return out

    行 = 取有效回执(c, 令号)
    if 行 is None:
        out["问题"].append("钉版回执缺失：执行闸缺行，禁止改钉/补投/重发")
        out["说明"] = "缺回执，失败闭"
        return out

    out.update(
        {
            "有回执": True,
            "回执号": int(行["编号"]),
            "回执版": int(行["钉住期望版"] or 0),
            "工单": 行.get("工单") or "",
            "有工单": bool((行.get("工单") or "").strip()),
            "载荷哈希": 行.get("载荷哈希") or "",
            "时刻": 行.get("时刻") or "",
        }
    )
    快照文 = d.get("期望快照") or ""
    廊核 = d.get("快照核") or ""
    out["版同票"] = int(行.get("钉住期望版") or 0) == int(d.get("钉住期望版") or 0)
    out["哈希同票"] = bool(廊核) and str(行.get("载荷哈希") or "") == 廊核
    out["载荷同票"] = bool(快照文) and str(行.get("载荷") or "") == 快照文
    if 快照文 and not 廊核:
        out["哈希同票"] = str(行.get("载荷哈希") or "") == 模块.快照核(快照文)
    if not out["版同票"]:
        out["问题"].append(
            f"回执钉住版 v{行.get('钉住期望版')} ≠ 廊钉住版 v{d.get('钉住期望版')}"
        )
    if not out["哈希同票"]:
        out["问题"].append("回执载荷哈希与廊快照核不同票")
    if not out["载荷同票"]:
        out["问题"].append("回执载荷快照与廊钉住快照字节不一致")
    if 快照文 and 廊核 and 模块.快照核(快照文) != 廊核:
        out["问题"].append("廊快照核与快照字节不符（快照或被篡改）")

    # 回执与期望版本史同票：版本史里 vN 的载荷必须与回执快照一致。
    史 = 模块.取版本史(c, d.get("设备键"), int(行.get("钉住期望版") or 0))
    if 史 is None:
        out["问题"].append("期望版本史缺该钉住版，无法同票")
    else:
        try:
            史载荷 = json.loads(史["期望载荷"])
            回执载荷 = json.loads(行.get("载荷") or "{}")
            out["版本史同票"] = 史载荷 == 回执载荷
        except (json.JSONDecodeError, TypeError):
            out["版本史同票"] = False
        if not out["版本史同票"]:
            out["问题"].append("回执快照与期望版本史不同票")

    out["valid"] = not out["问题"]
    out["说明"] = "；".join(out["问题"]) or (
        f"回执 v{out['回执版']} 与廊钉版字段、期望版本史同票"
        + (f"（工单 {out['工单']}）" if out["有工单"] else "（无工单）")
    )
    return out


def 查现场(
    conn: sqlite3.Connection,
    键: str | None = None,
    令号: str | None = None,
) -> dict[str, Any]:
    """只读回执表核证。键/令号 命中时给出令号、钉住版、工单有无、valid。"""
    rows: list[dict[str, Any]] = []
    错误 = ""
    try:
        条件, 参数 = "", []
        if 令号:
            条件, 参数 = " WHERE 令号=?", [令号]
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM 钉版回执账表" + 条件 + " ORDER BY 编号 DESC LIMIT 200", 参数
            ).fetchall()
        ]
    except Exception as e:  # 表未建等 —— 只读口不炸
        rows = []
        错误 = repr(e)

    if 键 and not 令号:
        行们 = [r for r in rows if 键 in [str(v) for v in r.values()]]
        if any(str(r.get("令号") or "") == str(键) for r in 行们):
            令号 = str(键)
            rows = [r for r in rows if str(r.get("令号") or "") == 令号]
        else:
            rows = 行们

    for r in rows:
        r["有工单"] = bool(str(r.get("工单") or "").strip())
        r["钉住版"] = int(r.get("钉住期望版") or 0)
        r["valid"] = False
        try:
            令 = conn.execute("SELECT * FROM 指令廊 WHERE 令号=?", (r.get("令号"),)).fetchone()
            if 令 is not None:
                核 = 校验回执(conn, 令)
                r["valid"] = bool(核["valid"])
                r["问题"] = 核["问题"]
        except Exception as e:
            r["问题"] = [repr(e)]

    汇总 = {
        "表": 表名(),
        "闸口": "执行闸",
        "接写": True,
        "nn": "24",
        "kind": "pin-receipt",
        "证明": rows,
        "回执数": len(rows),
        "有效回执数": sum(1 for r in rows if r.get("状态") == 状态_有效),
        "valid": bool(rows) and all(r["valid"] for r in rows if r.get("状态") == 状态_有效),
        "错误": 错误,
    }
    if 令号:
        有效 = next((r for r in rows if r.get("状态") == 状态_有效), None)
        汇总.update(
            {
                "令号": 令号,
                "回执号": 有效["编号"] if 有效 else None,
                "钉住期望版": 有效["钉住版"] if 有效 else None,
                "钉住的期望版": 有效["钉住版"] if 有效 else None,
                "钉住版": 有效["钉住版"] if 有效 else None,
                "工单": (有效.get("工单") or "") if 有效 else "",
                "工单有无": bool(有效 and 有效.get("有工单")),
                "有工单": bool(有效 and 有效.get("有工单")),
                "有回执": bool(有效),
                "valid": bool(有效 and 有效.get("valid")),
                "问题": (有效.get("问题") if 有效 else ["钉版回执缺失"]),
            }
        )
    return 汇总


def 抬版重发放行(conn: sqlite3.Connection | None, 键: str = "") -> bool:
    """抬版后重发/补投的放行判断：回执行与廊钉版同票才放行。"""
    if conn is None or not 键:
        return False
    try:
        令 = conn.execute("SELECT * FROM 指令廊 WHERE 令号=?", (键,)).fetchone()
        if 令 is None:
            return False
        执行闸(conn, 令)
        return True
    except Exception:
        return False


def 登记证明(conn: sqlite3.Connection | None, **kwargs: Any) -> str:
    """兼容旧调用：按参数登记一行回执，返回回执号字符串。"""
    if conn is None:
        return ""
    令号 = str(kwargs.get("令号") or "")
    if not 令号:
        return ""
    try:
        r = 登记回执(
            conn,
            令号,
            int(kwargs.get("钉住期望版") or 0),
            str(kwargs.get("期望快照") or kwargs.get("载荷") or ""),
            str(kwargs.get("工单") or ""),
            str(kwargs.get("时刻") or ""),
        )
        return str(r["回执号"])
    except Exception:
        return ""


def 巡检包(payload: dict | None = None) -> dict:
    base = {
        "kind": "pin-receipt",
        "nn": "24",
        "table": 表名(),
        "enforce": True,
        "linked": True,
        "arms": ["回执表核验臂", "廊钉版列臂"],
        "rules": [
            "钉版成功不得回执空",
            "无回执禁止用当前期望覆盖已钉执行",
            "邻令回执禁止串用",
            "回执与影子期望、指令廊同票",
            "抬版与补投送达交错失败闭",
        ],
    }
    if payload:
        base.update(payload)
    return base


def 现场摘要() -> dict:
    return {
        "nn": "24",
        "mod": "钉版回执账",
        "table": 表名(),
        "checklist": [
            "首次钉版同事务落回执",
            "回执哈希与钉版快照字节一致",
            "执行闸缺行禁止改钉",
            "廊钉版字段空禁止送达",
            "换钉新工单双侧可见",
        ],
    }
