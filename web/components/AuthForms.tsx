"use client";
import Link from "next/link";
import { useState } from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";

export function Brand() {
  return (
    <Link href="/" className="brand" aria-label="GehirnTruckOp TMS home">
      <svg width="30" height="30" viewBox="0 0 64 64" aria-hidden="true">
        <rect width="64" height="64" rx="14" fill="#16171a" />
        <g fill="#4b92f1"><rect x="8" y="26" width="30" height="20" rx="3" /><path d="M40 31h9l7 8v7H40z" /></g>
        <g fill="#ecebe8"><circle cx="18" cy="49" r="5" /><circle cx="47" cy="49" r="5" /></g>
      </svg>
      <span>GehirnTruckOp <small>TMS</small></span>
    </Link>
  );
}

function Field({ label, hint, ...p }: { label: string; hint?: string } & React.InputHTMLAttributes<HTMLInputElement>) {
  return (
    <label className="field">
      <span>{label}</span>
      <input {...p} />
      {hint && <small className="muted tiny">{hint}</small>}
    </label>
  );
}

/** Sign in with an email and password. */
export function SignInForm({ onDone }: { onDone: (reply: any) => void }) {
  const { signIn } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const reply = await api("/api/auth/login", { body: { email, password } });
      signIn(reply);
      onDone(reply);
    } catch (err: any) {
      setError(err.message === "Failed to fetch" ? "Cannot reach the TMS server. Try again in a moment." : err.message);
    }
    setBusy(false);
  };
  return (
    <form onSubmit={submit}>
      <Field label="Email" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
      <Field label="Password" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
      {error && <div className="note bad" role="alert">{error}</div>}
      <button className="pill cta" disabled={busy}>{busy ? "Signing in" : "Sign in"}</button>
    </form>
  );
}

/** Create an account. With `invite` the person joins an existing company, so no company name is asked. */
export function CreateForm({ onDone, invite, keepGuest }: { onDone: (reply: any) => void; invite?: string; keepGuest?: boolean }) {
  const { signIn } = useAuth();
  const [f, setF] = useState({ name: "", company: "", email: "", password: "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement>) => setF({ ...f, [k]: e.target.value });
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const reply = await api("/api/auth/signup", { body: { ...f, invite } });
      signIn(reply);
      onDone(reply);
    } catch (err: any) {
      setError(err.message === "Failed to fetch" ? "Cannot reach the TMS server. Try again in a moment." : err.message);
    }
    setBusy(false);
  };
  return (
    <form onSubmit={submit}>
      <Field label="Your name" autoComplete="name" required type="text" value={f.name} onChange={set("name")} />
      {!invite && <Field label="Company" autoComplete="organization" required type="text" value={f.company} onChange={set("company")}
        hint={keepGuest ? "Everything in this demo moves into the account." : "It starts with its own copy of the sample carrier, which you can replace with your data."} />}
      <Field label="Email" type="email" autoComplete="username" required value={f.email} onChange={set("email")} />
      <Field label="Password" type="password" autoComplete="new-password" required minLength={10} value={f.password} onChange={set("password")} hint="At least 10 characters." />
      {error && <div className="note bad" role="alert">{error}</div>}
      <button className="pill cta" disabled={busy}>{busy ? "Setting up your company" : invite ? "Join" : keepGuest ? "Save this demo to an account" : "Create account"}</button>
    </form>
  );
}
