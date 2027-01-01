"use client";
import { useState } from "react";
import { Chip, Loading } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { DESKS, deskLabel } from "@/lib/desks";
import { useLive } from "@/lib/live";

const ROLE: Record<string, string> = { owner: "Owner", dispatcher: "Office staff", driver: "Driver", customer: "Customer" };
const when = (s?: string | null) => (s ? new Date(s + "Z").toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "never");

function LinkBox({ path, note }: { path: string; note: string }) {
  const [copied, setCopied] = useState(false);
  const url = typeof window === "undefined" ? path : window.location.origin + path;
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(url);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {}
  };
  return (
    <div style={{ display: "grid", gap: 6 }}>
      <div className="linkbox"><code>{url}</code><button className="btn sm" onClick={copy}>{copied ? "Copied" : "Copy"}</button></div>
      <div className="muted small">{note}</div>
    </div>
  );
}

export default function Team() {
  const { me, setDesk: setMyDesk } = useAuth();
  const { meta, toast } = useLive();
  const team = useApi<any>("/api/team");
  const fleet = useApi<any>("/api/fleet");
  const [role, setRole] = useState("dispatcher");
  const [ref, setRef] = useState("");
  const [desk, setInviteDesk] = useState("dispatch");
  const [made, setMade] = useState<{ path: string; note: string } | null>(null);
  const [pw, setPw] = useState({ current: "", new: "" });
  const [busy, setBusy] = useState(false);
  if (!team.data) return <div className="page"><Loading error={team.error} /></div>;
  const can = team.data.can_manage;
  const guest = !!me?.company.guest;
  const drivers: any[] = fleet.data?.drivers || [];
  const customers: any[] = meta?.customers || [];
  const target = () => (role === "driver" ? { driver_id: Number(ref) } : role === "customer" ? { customer_id: Number(ref) } : {});
  const run = async (fn: () => Promise<void>) => {
    setBusy(true);
    try {
      await fn();
    } catch (e: any) {
      toast(e.message, true);
    }
    setBusy(false);
  };
  const invite = () => run(async () => {
    const r = await api("/api/team/invites", { body: { role, ...(role === "dispatcher" ? { desk } : {}), ...target() } });
    setMade({ path: r.path, note: `Send this link to ${r.label || "the person"}. They choose their own password. It works once and expires in 14 days.` });
    team.reload();
  });
  const preview = () => run(async () => {
    const r = await api("/api/team/preview", { body: { role, ...target() } });
    setMade({ path: r.path, note: `Opens the ${role} view as ${r.name}, with no password, for 24 hours. Open it on a phone, or in a private window so this one stays signed in as you.` });
  });
  const setActive = (u: any, active: boolean) => run(async () => {
    await api(`/api/team/users/${u.id}`, { method: "PATCH", body: { active } });
    team.reload();
  });
  const setUserDesk = (u: any, d: string) => run(async () => {
    if (u.id === team.data.you) await setMyDesk(d);
    else await api(`/api/team/users/${u.id}`, { method: "PATCH", body: { desk: d } });
    team.reload();
    toast(u.id === team.data.you ? `You now open on the ${deskLabel(d).toLowerCase()} home screen.` : `${u.name} now opens on the ${deskLabel(d).toLowerCase()} home screen.`);
  });
  const changePw = (e: React.FormEvent) => {
    e.preventDefault();
    run(async () => {
      await api("/api/auth/password", { body: pw });
      setPw({ current: "", new: "" });
      toast("Password changed. Other browsers were signed out.");
    });
  };
  const needsRef = role !== "dispatcher";
  return (
    <div className="page">
      <div className="pagehead"><div className="grow"><h1>Team and access</h1>
        <p>Who can sign in to {me?.company.name}. Owners and office staff run the carrier and can reach every screen. Each one&apos;s desk decides the home screen they open on. A driver sees only their own trips, and a customer only their own shipments.</p></div></div>
      {guest && <div className="note warn" style={{ marginBottom: 14 }}>This is a guest demo. Create an account (top right) to invite people and keep your work.</div>}
      <div className="grid g2">
        <div className="panel">
          <div className="ph"><h3>People</h3></div>
          <div className="pb tight scroll">
            {team.data.users.length === 0 ? <div className="empty">Nobody has an account here yet.</div> :
              <table>
                <thead><tr><th>Name</th><th>Email</th><th>Role</th><th title="The home screen this person opens on. It does not limit what they can reach.">Desk</th><th>Last sign-in</th><th /></tr></thead>
                <tbody>{team.data.users.map((u: any) => (
                  <tr key={u.id}>
                    <td>{u.name}{u.id === team.data.you && <span className="muted"> (you)</span>}</td>
                    <td className="mono small">{u.email}</td>
                    <td><Chip label={ROLE[u.role] || u.role} tone={u.role === "owner" ? "acc" : ""} />{!u.active && <> <Chip label="Switched off" tone="bad" /></>}</td>
                    <td>{!u.desk ? null : can || u.id === team.data.you
                      ? <select className="pillsel" aria-label={`Desk for ${u.name}`} value={u.desk} disabled={busy} onChange={(e) => setUserDesk(u, e.target.value)}>{DESKS.map((d) => <option key={d.id} value={d.id}>{d.label}</option>)}</select>
                      : deskLabel(u.desk)}</td>
                    <td className="small">{when(u.last_login)}</td>
                    <td className="right">{can && u.id !== team.data.you && <button className="btn sm" disabled={busy} onClick={() => setActive(u, !u.active)}>{u.active ? "Switch off" : "Switch on"}</button>}</td>
                  </tr>))}</tbody>
              </table>}
          </div>
        </div>
        <div className="panel">
          <div className="ph"><h3>Give someone access</h3></div>
          <div className="pb" style={{ display: "grid", gap: 12 }}>
            <div className="row wrap" style={{ alignItems: "flex-end" }}>
              <label className="field" style={{ flex: "1 1 150px" }}><span>They are a</span>
                <select value={role} onChange={(e) => { setRole(e.target.value); setRef(""); setMade(null); }}>
                  <option value="dispatcher">Office staff</option><option value="driver">Driver</option><option value="customer">Customer</option>
                </select></label>
              {role === "dispatcher" && <label className="field" style={{ flex: "2 1 220px" }}><span>Their desk</span>
                <select value={desk} onChange={(e) => { setInviteDesk(e.target.value); setMade(null); }}>
                  {DESKS.map((d) => <option key={d.id} value={d.id}>{d.label}</option>)}
                </select></label>}
              {needsRef && <label className="field" style={{ flex: "2 1 220px" }}><span>{role === "driver" ? "Which driver" : "Which customer"}</span>
                <select value={ref} onChange={(e) => { setRef(e.target.value); setMade(null); }}>
                  <option value="">Choose</option>
                  {(role === "driver" ? drivers : customers).map((x: any) => <option key={x.id} value={x.id}>{x.name}{x.code ? ` · ${x.code}` : ""}</option>)}
                </select></label>}
            </div>
            <div className="row wrap">
              <button className="btn primary" disabled={busy || !can || (needsRef && !ref)} onClick={invite} title={can ? "" : "Only the account owner can invite people"}>Make an invite link</button>
              {needsRef && <button className="btn" disabled={busy || !ref} onClick={preview}>Make a 24-hour view-as link</button>}
            </div>
            {role === "dispatcher" && <div className="muted small">The desk decides the home screen they open on. {deskLabel(desk)}: {DESKS.find((d) => d.id === desk)?.hint.toLowerCase()}. They can still reach every screen, and can change it themselves under Setup.</div>}
            {!can && !guest && <div className="muted small">Only the account owner can invite people. You can still make view-as links.</div>}
            {made && <LinkBox path={made.path} note={made.note} />}
            {team.data.invites.length > 0 && <div>
              <div className="eyebrow" style={{ marginBottom: 6 }}>Invites not used yet</div>
              <table><tbody>{team.data.invites.map((i: any) => (
                <tr key={i.id}><td>{ROLE[i.role]}{i.desk ? ` · ${deskLabel(i.desk)} desk` : ""}</td><td>{i.label}</td><td className="small muted">expires {when(i.expires)}</td>
                  <td className="right">{can && <button className="btn sm" disabled={busy} onClick={() => run(async () => { await api(`/api/team/invites/${i.id}`, { method: "DELETE" }); team.reload(); })}>Cancel</button>}</td></tr>))}</tbody></table>
            </div>}
          </div>
        </div>
        {me?.user.email && <div className="panel">
          <div className="ph"><h3>Your password</h3></div>
          <form className="pb" style={{ display: "grid", gap: 12, maxWidth: 380 }} onSubmit={changePw}>
            <label className="field"><span>Current password</span><input type="password" autoComplete="current-password" required value={pw.current} onChange={(e) => setPw({ ...pw, current: e.target.value })} /></label>
            <label className="field"><span>New password</span><input type="password" autoComplete="new-password" required minLength={10} value={pw.new} onChange={(e) => setPw({ ...pw, new: e.target.value })} /></label>
            <div><button className="btn" disabled={busy}>Change password</button></div>
          </form>
        </div>}
      </div>
    </div>
  );
}
