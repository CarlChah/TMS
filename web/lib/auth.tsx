"use client";
import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { api, areaOf, getToken, setToken } from "./api";

export type Me = {
  user: { id: number; name: string; email: string | null; role: "owner" | "dispatcher" | "driver" | "customer"; driver_id: number | null; customer_id: number | null; staff: boolean; desk?: string | null };
  company: { name: string; carrier: string; public_id: string; guest: boolean; source: string };
};
type Auth = {
  /** undefined while checking, null when signed out */
  me: Me | null | undefined;
  /** Store the reply of a sign-in call and become that person. */
  signIn: (reply: Me & { token: string }) => void;
  signOut: () => Promise<void>;
  reload: () => void;
  /** Choose the desk whose home screen this person opens on. It changes nothing about what they can reach. */
  setDesk: (desk: string) => Promise<void>;
};
const Ctx = createContext<Auth>({ me: undefined, signIn: () => {}, signOut: async () => {}, reload: () => {}, setDesk: async () => {} });
export const useAuth = () => useContext(Ctx);

/** Where a person lands after signing in, by role. */
export function homeFor(me: Me): string {
  return me.user.role === "driver" ? "/driver" : me.user.role === "customer" ? "/portal" : "/";
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [me, setMe] = useState<Me | null | undefined>(undefined);
  const load = useCallback(() => {
    if (!getToken()) {
      setMe(null);
      return;
    }
    api<Me>("/api/auth/me")
      .then(setMe)
      .catch((e) => {
        // Only a refused token signs the person out; a server that cannot be reached keeps them where they are.
        if (e?.status === 401) {
          setToken(null);
          setMe(null);
        } else setMe((old) => (old === undefined ? null : old));
      });
  }, []);
  useEffect(() => {
    load();
    const onChange = () => {
      if (!getToken()) setMe(null);
    };
    window.addEventListener("tms-auth", onChange);
    window.addEventListener("storage", onChange);
    return () => {
      window.removeEventListener("tms-auth", onChange);
      window.removeEventListener("storage", onChange);
    };
  }, [load]);
  const signIn = useCallback((reply: Me & { token: string }) => {
    setToken(reply.token, areaOf(homeFor(reply)));  // a driver's or customer's account goes in its own slot
    setMe({ user: reply.user, company: reply.company });
  }, []);
  const signOut = useCallback(async () => {
    try {
      await api("/api/auth/logout", { method: "POST" });
    } catch {}
    setToken(null);
    setMe(null);
  }, []);
  const setDesk = useCallback(async (desk: string) => {
    await api("/api/auth/desk", { body: { desk } });
    setMe((old) => (old ? { ...old, user: { ...old.user, desk } } : old));
  }, []);
  return <Ctx.Provider value={{ me, signIn, signOut, reload: load, setDesk }}>{children}</Ctx.Provider>;
}
