import { FormEvent, StrictMode, useCallback, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { Answer, api, Approval, Kpis, Me, Trend } from "./api";
import "./style.css";

const USERS = [
  ["demo-executive", "Executive"],
  ["demo-manager-halifax", "Property manager, Halifax"],
  ["demo-analyst", "Analyst"],
] as const;
const IDEAS: Record<string, string[]> = {
  "demo-executive": ["How is the portfolio performing?", "Which tenants are in arrears?"],
  "demo-manager-halifax": ["Who is behind on rent at Campus North?", "Show arrears for Maple Court"],
  "demo-analyst": ["Who is behind on rent?", "Show open maintenance tickets"],
};
const money = (n: number) => n.toLocaleString("en-CA", { style: "currency", currency: "CAD", maximumFractionDigits: 0 });

function TrendChart({ trend }: { trend: Trend }) {
  const W = 560, H = 170, L = 38, B = 24, T = 10;
  const values = trend.points.map((p) => p.occupancy_pct);
  const lo = Math.floor(Math.min(...values) / 10) * 10, hi = Math.min(100, Math.ceil((Math.max(...values) + 1) / 10) * 10);
  const x = (i: number) => L + (i * (W - L - 34)) / (values.length - 1);
  const y = (v: number) => T + ((hi - v) * (H - T - B)) / (hi - lo);
  const last = values.length - 1;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`Occupancy trend for ${trend.property}`}>
      {[lo, (lo + hi) / 2, hi].map((v) => (
        <g key={v}>
          <line x1={L} x2={W - 34} y1={y(v)} y2={y(v)} className="grid" />
          <text x={L - 6} y={y(v) + 4} textAnchor="end">{v}%</text>
        </g>
      ))}
      <polyline points={values.map((v, i) => `${x(i)},${y(v)}`).join(" ")} className="line" />
      {trend.points.map((p, i) => (
        <g key={p.month}>
          <circle cx={x(i)} cy={y(p.occupancy_pct)} r={i === last ? 4 : 2.5}><title>{`${p.month}: ${p.occupancy_pct}%`}</title></circle>
          {i % 2 === 0 && <text x={x(i)} y={H - 6} textAnchor="middle">{p.month.slice(5)}</text>}
        </g>
      ))}
      <text x={x(last) + 7} y={y(values[last]) + 4} className="strong">{values[last]}</text>
    </svg>
  );
}

function App() {
  const [token, setToken] = useState<string>(USERS[0][0]);
  return (
    <main>
      <header>
        <h1>Property Ops Agent</h1>
        <label>Viewing as{" "}
          <select value={token} onChange={(e) => setToken(e.target.value)}>
            {USERS.map(([t, label]) => <option key={t} value={t}>{label}</option>)}
          </select>
        </label>
      </header>
      {/* key: switching user discards everything the previous user loaded */}
      <Workspace key={token} token={token} />
      <footer>Synthetic data. Fictional properties and tenants.</footer>
    </main>
  );
}

function Workspace({ token }: { token: string }) {
  const [me, setMe] = useState<Me>();
  const [kpis, setKpis] = useState<Kpis>();
  const [selected, setSelected] = useState<string>();
  const [trend, setTrend] = useState<Trend>();
  const [approvals, setApprovals] = useState<Approval[]>([]);
  const [chat, setChat] = useState<{ q: string; a?: Answer; error?: string }[]>([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const fail = useCallback((e: Error) => setError(e.message), []);
  const loadApprovals = useCallback(() => api<Approval[]>(token, "/approvals").then(setApprovals).catch(fail), [token, fail]);

  useEffect(() => {
    api<Me>(token, "/me").then(setMe).catch(fail);
    api<Kpis>(token, "/kpis").then((k) => { setKpis(k); setSelected(k.properties[0].property_id); }).catch(fail);
    loadApprovals();
  }, [token, fail, loadApprovals]);

  useEffect(() => {
    if (!selected) return;
    let live = true;
    api<Trend>(token, `/properties/${selected}/occupancy`).then((t) => live && setTrend(t)).catch(fail);
    return () => { live = false; };
  }, [token, selected, fail]);

  async function send(q: string) {
    if (!q.trim() || busy) return;
    setBusy(true); setDraft("");
    setChat((c) => [...c, { q }]);
    const finish = (r: { a?: Answer; error?: string }) => setChat((c) => [...c.slice(0, -1), { q, ...r }]);
    try { finish({ a: await api<Answer>(token, "/chat", { question: q }) }); loadApprovals(); }
    catch (e) { finish({ error: (e as Error).message }); }
    setBusy(false);
  }
  const decide = (id: string, decision: "approved" | "rejected") =>
    api(token, `/approvals/${id}`, { decision }).then(loadApprovals).catch(fail);

  if (error) return <p className="error" role="alert">{error}</p>;
  if (!me || !kpis) return <p>Loading…</p>;
  const t = kpis.total;
  return (
    <div className="layout">
      <section>
        <dl className="kpis">
          <div><dt>Occupancy</dt><dd>{t.occupancy_pct}%</dd><small>{t.occupied} of {t.units} units</small></div>
          <div><dt>Rent collected</dt><dd>{t.collection_pct}%</dd><small>{money(t.collected)} of {money(t.billed)}</small></div>
        </dl>
        <table>
          <caption>Properties, {kpis.month}. Select one for its trend.</caption>
          <thead><tr><th>Property</th><th className="n">Occupancy</th><th className="n">Collected</th></tr></thead>
          <tbody>{kpis.properties.map((p) => (
            <tr key={p.property_id} className={p.property_id === selected ? "on" : ""}>
              <td><button className="link" aria-pressed={p.property_id === selected} onClick={() => setSelected(p.property_id)}>{p.property}</button> <small>{p.city}</small></td>
              <td className="n">{p.occupancy_pct}%</td><td className="n">{p.collection_pct}%</td>
            </tr>))}</tbody>
        </table>
        {trend && <figure><figcaption>{trend.property}: occupancy by month, 2026</figcaption><TrendChart trend={trend} /></figure>}
        {approvals.length > 0 && <>
          <h2>Drafts awaiting a person</h2>
          {approvals.map((a) => (
            <article key={a.id}>
              <strong>{a.subject}</strong><small>To {a.to}</small><pre>{a.body}</pre>
              {a.status === "pending"
                ? <p><button onClick={() => decide(a.id, "approved")}>Approve</button> <button className="quiet" onClick={() => decide(a.id, "rejected")}>Reject</button></p>
                : <small>{a.status === "approved" ? "Approved. This demo sends no email." : "Rejected."}</small>}
            </article>))}
        </>}
      </section>
      <section className="chat">
        <h2>Ask the agent</h2>
        <small>{me.planner === "rules" ? "Offline mode: keyword rules, no language model" : `Model: ${me.planner}`}</small>
        <div className="log" aria-live="polite">
          {chat.length === 0 && IDEAS[token].map((q) => <button className="quiet" key={q} onClick={() => send(q)}>{q}</button>)}
          {chat.map((c, i) => (
            <div key={i}>
              <p className="q">{c.q}</p>
              {c.a ? <><p>{c.a.answer}</p>{c.a.trace.map((s, j) => (
                <code key={j} className={s.outcome}>{s.tool}({Object.entries(s.args).map(([k, v]) => `${k}=${v}`).join(", ")}) · {s.outcome}</code>))}</>
                : c.error ? <p className="error">{c.error}</p> : <p>Working…</p>}
            </div>))}
        </div>
        <form onSubmit={(e: FormEvent) => { e.preventDefault(); send(draft); }}>
          <input aria-label="Question" value={draft} maxLength={1000} onChange={(e) => setDraft(e.target.value)} placeholder="Ask about rent, occupancy or repairs" />
          <button disabled={busy || !draft.trim()}>Ask</button>
        </form>
      </section>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(<StrictMode><App /></StrictMode>);
