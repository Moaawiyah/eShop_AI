"use client";

import { useCallback, useEffect, useState } from "react";

import type { MfaStatus } from "@/lib/api/models";
import { authApi } from "@/lib/auth/auth-api";

import { MfaEnroll } from "./mfa-enroll";
import { MfaManage } from "./mfa-manage";
import { RecoveryCodes } from "./recovery-codes";

type View =
  | { status: "loading" }
  | { status: "failed" }
  | { status: "ready"; mfa: MfaStatus };

async function loadStatus(): Promise<View> {
  try {
    return { status: "ready", mfa: await authApi.mfaStatus() };
  } catch {
    return { status: "failed" };
  }
}

/** Two-factor authentication for back-office accounts (account page). */
export function MfaPanel() {
  const [view, setView] = useState<View>({ status: "loading" });
  const [codes, setCodes] = useState<string[] | null>(null);

  const refresh = useCallback(async () => setView(await loadStatus()), []);
  useEffect(() => {
    let active = true;
    void loadStatus().then((next) => active && setView(next));
    return () => {
      active = false;
    };
  }, []);

  if (view.status === "loading") {
    return (
      <p role="status" className="text-sm text-muted-foreground">
        Loading two-factor settings…
      </p>
    );
  }
  if (view.status === "failed") {
    return (
      <p role="alert" className="text-sm font-medium text-destructive">
        Two-factor settings could not be loaded. Reload the page to try again.
      </p>
    );
  }
  const show = (issued: string[]) => {
    setCodes(issued);
    void refresh();
  };
  return (
    <div className="space-y-6">
      {codes ? (
        <RecoveryCodes codes={codes} onSaved={() => setCodes(null)} />
      ) : null}
      {view.mfa.enabled ? (
        <MfaManage
          remaining={view.mfa.recovery_codes_remaining}
          onRegenerated={show}
          onDisabled={() => void refresh()}
        />
      ) : (
        <MfaEnroll onActivated={show} />
      )}
    </div>
  );
}
