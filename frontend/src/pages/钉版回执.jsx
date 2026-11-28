import React, { useEffect, useState } from "react";
import { get, post } from "../api.js";
import { 核验卡, 令号回翻 } from "../钉版件.jsx";

function 摘要(s, n = 20) {
  if (!s) return "—";
  return String(s).length > n ? String(s).slice(0, n) + "…" : String(s);
}

export default function 钉版回执页() {
  const [册, set册] = useState([]);
  const [现场, set现场] = useState(null);
  const [焦点, set焦点] = useState(null);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState("");
  const [只核证, set只核证] = useState(null);

  const 刷 = async () => {
    try {
      const [a, b] = await Promise.all([get("/期望版本钉/令册"), get("/核证/钉版回执")]);
      set册(a);
      set现场(b);
    } catch (e) {
      setErr(String(e.message || e));
    }
  };
  useEffect(() => {
    刷();
  }, []);

  async function 核(号) {
    try {
      const v = await get("/期望版本钉/核验?令号=" + encodeURIComponent(号));
      set焦点(v);
    } catch (e) {
      setErr(String(e.message || e));
    }
  }

  async function 只核(号) {
    try {
      set只核证(await get("/核证/钉版回执?令号=" + encodeURIComponent(号)));
      set焦点(null);
    } catch (e) {
      setErr(String(e.message || e));
    }
  }

  async function 跑(ep, 名) {
    setBusy(名);
    setErr("");
    setMsg("");
    try {
      const j = await post(ep, {});
      setMsg(`${名}：${j.全部通过 ? "全部断言通过" : "存在失败断言"}`);
      set焦点(j.恢复后核验 || j.重发后核验 || j.换钉后核验 || j.核验 || j.首核验 || null);
      await 刷();
    } catch (e) {
      setErr(String(e.message || e));
    } finally {
      setBusy("");
    }
  }

  async function 重发(row) {
    if (!row.回执号) {
      setErr(`${row.令号} 缺回执，禁止重发`);
      return;
    }
    try {
      const j = await post("/期望版本钉/重发", { 令号: row.令号, 回执号: row.回执号 });
      setMsg(`重发 ${row.令号}：执行 v${j.执行期望版}（回执 ${j.回执号}）`);
      await 刷();
      await 核(row.令号);
    } catch (e) {
      setErr(String(e.message || e));
    }
  }

  const 只有令 = 册.filter((r) => r.取版策略 !== "读最新" && r.状态 !== "拒令");

  return (
    <div>
      <h2 className="题">钉版回执核证</h2>
      <p className="述">
        钉版成功的执行证据：首次钉版在<b className="铜字">同一事务</b>落回执（令号 / 钉住期望版 /
        载荷哈希 / 工单 / 回执时）。补投、在线重发、换钉都必须先过<b className="铜字">执行闸</b>：
        回执缺失、邻令回执串用、或回执与廊钉版字段不同票，一律 409 失败闭；执行载荷只咬廊钉版字段，
        回执表不另立真相。哈希算法与钉版快照字节一致（规范化 JSON 的 sha256）。
      </p>

      <div className="行">
        <button className="主钮" disabled={busy} onClick={() => 跑("/期望版本钉/场景/抹回执再抬版", "离线·抹回执再抬版")}>
          {busy === "离线·抹回执再抬版" ? "执行中…" : "夹具 A · 钉 v1 → 抹回执 → 抬 v2 补投不得漂"}
        </button>
        <button className="铜钮" disabled={busy} onClick={() => 跑("/期望版本钉/场景/在线重发", "在线·重发走回执闸")}>
          {busy === "在线·重发走回执闸" ? "执行中…" : "夹具 B · 抬版后在线重发亦走回执闸"}
        </button>
        <button className="铜钮" disabled={busy} onClick={() => 跑("/期望版本钉/场景/抬版补投抢锁", "离线·抬版补投抢锁")}>
          {busy === "离线·抬版补投抢锁" ? "执行中…" : "夹具 C · 抬版与补投抢锁"}
        </button>
        <button className="铜钮" disabled={busy} onClick={() => 跑("/期望版本钉/场景/换钉", "离线·换钉工单")}>
          {busy === "离线·换钉工单" ? "执行中…" : "夹具 D · 换钉工单两侧可见"}
        </button>
        <button onClick={刷}>刷新</button>
        {msg && <span className="讯">{msg}</span>}
        {err && <span className="坏 讯">{err}</span>}
      </div>

      {现场 && (
        <div className="带条" style={{ marginBottom: "1rem" }}>
          <div className="带项"><b>{现场.回执数 ?? 0}</b><span>回执行</span></div>
          <div className="带项"><b>{现场.有效回执数 ?? 0}</b><span>有效回执</span></div>
          <div className="带项">
            <b className={现场.valid ? "好" : "坏"}>{String(!!现场.valid)}</b>
            <span>核证总 valid</span>
          </div>
          <div className="带项"><b style={{ fontSize: "0.9rem" }}>{现场.表}</b><span>表</span></div>
        </div>
      )}

      <section className="结果区">
        <h3 className="小节">按令号只读核证（令号 / 钉住版 / 工单有无 / valid）</h3>
        <令号回翻 />
        {焦点 && <核验卡 v={焦点} onClose={() => set焦点(null)} />}
        {只核证 && (
          <div className={"核验卡 " + (只核证.valid ? "核验好" : "核验坏")}>
            <div className="核验头">
              <b>回执表核证口</b>
              <span className={"徽 " + (只核证.valid ? "徽磷" : "徽红")}>valid: {String(!!只核证.valid)}</span>
              <button className="小钮" style={{ marginLeft: "auto" }} onClick={() => set只核证(null)}>关闭</button>
            </div>
            <div className="核验格">
              <div><span>令号</span><code>{只核证.令号}</code></div>
              <div><span>钉住的期望版</span><b className="铜字">{只核证["钉住期望版"] ?? "无"}</b></div>
              <div><span>回执号</span><code>{只核证.回执号 ?? "—"}</code></div>
              <div><span>工单</span><b className={只核证["工单有无"] ? "" : "淡"}>{只核证.工单 || "（无工单）"}</b></div>
              <div><span>载荷哈希</span><code>{摘要((只核证.证明?.[0] || {}).载荷哈希, 24)}</code></div>
            </div>
            {(只核证.问题 || []).length > 0 && (
              <p className="坏 讯" style={{ marginBottom: 0 }}>{只核证.问题.join("；")}</p>
            )}
          </div>
        )}
      </section>

      <section className="结果区">
        <div className="行" style={{ justifyContent: "space-between" }}>
          <h3 className="小节" style={{ margin: 0 }}>廊钉版字段 ⇄ 回执版 同屏对照</h3>
          <span className="淡" style={{ fontSize: "0.8rem" }}>
            执行载荷只咬廊钉版字段；回执只做同票核证（禁止双真相）
          </span>
        </div>
        <table>
          <thead>
            <tr>
              <th>令号</th>
              <th>状态</th>
              <th>廊钉住版</th>
              <th>回执版</th>
              <th>快照核</th>
              <th>工单</th>
              <th>回执</th>
              <th>执行版</th>
              <th>动作</th>
            </tr>
          </thead>
          <tbody>
            {只有令.map((r) => {
              const 裂 = r.有回执 && !r.回执有效;
              return (
                <tr key={r.令号} className={裂 ? "行漂" : ""}>
                  <td><code>{r.令号}</code></td>
                  <td className={r.状态 === "送达" ? "好" : "淡"}>{r.状态}</td>
                  <td><span className="版徽 钉版徽">v{r.钉住期望版}</span></td>
                  <td>
                    <span className={"版徽 " + (r.回执有效 ? "钉版徽" : "徽红")}>
                      {r.有回执 ? "v" + r.回执版 : "缺回执"}
                    </span>
                  </td>
                  <td><code className="淡" style={{ fontSize: "0.72rem" }}>{摘要(r.快照核, 22)}</code></td>
                  <td className={r.工单 ? "" : "淡"}>{r.工单 || "—"}</td>
                  <td className={r.回执有效 ? "好" : "坏"}>
                    {r.有回执 ? `${r.回执号} ${r.回执有效 ? "同票" : "分裂"}` : "缺失"}
                  </td>
                  <td>{r.执行期望版 ? "v" + r.执行期望版 : "—"}</td>
                  <td>
                    <div className="行" style={{ margin: 0, gap: "0.3rem" }}>
                      <button className="小钮" onClick={() => 核(r.令号)}>核验</button>
                      <button className="小钮" onClick={() => 只核(r.令号)}>回执核证</button>
                      <button
                        className="小钮"
                        title={r.回执号 ? "带回回执号重发" : "缺回执禁止重发"}
                        disabled={!r.回执号}
                        onClick={() => 重发(r)}
                      >
                        重发
                      </button>
                    </div>
                  </td>
                </tr>
              );
            })}
            {只有令.length === 0 && (
              <tr><td colSpan={9} className="淡">暂无钉版令，先跑上方夹具。</td></tr>
            )}
          </tbody>
        </table>
      </section>
    </div>
  );
}
