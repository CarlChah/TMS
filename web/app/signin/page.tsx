"use client";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { Brand, CreateForm, SignInForm } from "@/components/AuthForms";
import { Tabs } from "@/components/ui";
import { api, DESKTOP } from "@/lib/api";
import { homeFor, useAuth } from "@/lib/auth";

function SignIn() {
  const router = useRouter();
  const q = useSearchParams();
  const { me, signIn } = useAuth();
  const [mode, setMode] = useState(q.get("mode") === "create" ? "create" : "signin");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const guest = !!me?.company.guest;
  const next = q.get("next");
  const go = (reply: any) => router.replace(reply.user.staff && next && next.startsWith("/") && !next.startsWith("//") ? next : homeFor(reply));
  // Someone already signed in to a real account has no business here.
  useEffect(() => {
    if (me && !me.company.guest) router.replace(homeFor(me));
  }, [me, router]);
  const tryDemo = async () => {
    setBusy(true);
    setError("");
    try {
      const reply = await api("/api/auth/guest", { method: "POST" });
      signIn(reply);
      router.replace("/");
    } catch (e: any) {
      setError(e.message === "Failed to fetch" ? "Cannot reach the TMS server. Try again in a moment." : e.message);
      setBusy(false);
    }
  };
  return (
    <div className="authpage">
      <section className="pitch">
        <Brand />
        <h1>Plan, dispatch and watch a trucking fleet, live.</h1>
        <p>A transportation management system for a carrier that owns its trucks: full truckload and LTL planning, backhaul optimization you can steer by cost, emissions or service, and a live map that reacts to traffic, weather and breakdowns.</p>
        <ul>
          {DESKTOP ? <>
            <li>This is the desktop app. It runs on this computer and needs no internet connection.</li>
            <li>Your work is saved on this computer and is there when you open the app again.</li>
          </> : <>
            <li>Each company has its own private carrier. Nobody else can see it.</li>
            <li>Your work is saved to your account: sign in from any device and pick up where you left off.</li>
          </>}
          <li>Start from the sample carrier, based in Boston, then bring your own data.</li>
        </ul>
      </section>
      <section className="authcard" aria-label="Sign in">
        {guest
          ? <div className="note">You are in a guest demo. Create an account to keep it, or sign in to an account you already have.</div>
          : null}
        <Tabs tabs={[["signin", "Sign in"], ["create", "Create account"]]} value={mode} onChange={setMode} />
        {mode === "signin" ? <SignInForm onDone={go} /> : <CreateForm onDone={go} keepGuest={guest} />}
        {!guest && <>
          <div className="or">or</div>
          <button className="pill" onClick={tryDemo} disabled={busy}>{busy ? "Loading the sample carrier" : "Try the demo without an account"}</button>
          <p className="muted small" style={{ margin: 0 }}>{DESKTOP
            ? "The demo is kept on this computer. You can turn it into an account at any time."
            : "The demo is private to your browser and is removed after a day without use. You can turn it into an account at any time."}</p>
        </>}
        {error && <div className="note bad" role="alert">{error}</div>}
      </section>
    </div>
  );
}

export default function Page() {
  return <Suspense fallback={<div className="gatewait">Loading</div>}><SignIn /></Suspense>;
}
