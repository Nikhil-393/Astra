import { useState } from "react";
import { setSessionApiToken, type AuthRole } from "../api/client";

const roles: Array<{ key: AuthRole; label: string }> = [
  { key: "researcher", label: "Researcher" },
  { key: "approver", label: "Approver" },
  { key: "admin", label: "Administrator" },
];

export function ApiAccessSettings() {
  const [open, setOpen] = useState(false);
  const [tokens, setTokens] = useState<Record<AuthRole, string>>({ researcher: "", approver: "", admin: "" });
  const [saved, setSaved] = useState(false);

  const save = () => {
    for (const role of roles) setSessionApiToken(role.key, tokens[role.key]);
    window.dispatchEvent(new Event("astra-x-credentials-updated"));
    setSaved(true);
    window.setTimeout(() => setSaved(false), 1800);
  };

  return (
    <div className="relative">
      <button type="button" className="text-[9px] font-medium uppercase tracking-wider text-slate-400 hover:text-cyan-100" onClick={() => setOpen((value) => !value)} aria-expanded={open}>
        API access
      </button>
      {open && <div className="absolute right-0 top-8 z-50 w-[min(330px,calc(100vw-2rem))] rounded-lg border border-line bg-[#0d1926] p-4 shadow-xl">
        <p className="eyebrow">SESSION API CREDENTIALS</p>
        <p className="mt-1 text-[10px] leading-4 text-muted">Role-specific bearer tokens are held in memory only. Leave blank for local development researcher access.</p>
        <div className="mt-3 space-y-3">{roles.map((role) => <label className="block" key={role.key}><span className="eyebrow mb-1 block">{role.label.toUpperCase()}</span><input type="password" autoComplete="off" className="field-input w-full" value={tokens[role.key]} onChange={(event) => setTokens((current) => ({ ...current, [role.key]: event.target.value }))} placeholder={`${role.label} token`} /></label>)}</div>
        <div className="mt-3 flex items-center justify-between gap-3"><span role="status" className="text-[10px] text-emerald-200/80">{saved ? "Session credentials updated" : ""}</span><button type="button" className="button-primary px-3 py-1.5 text-[10px]" onClick={save}>Apply to session</button></div>
      </div>}
    </div>
  );
}
