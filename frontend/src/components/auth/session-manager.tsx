"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { ConfirmAction } from "@/components/account/confirm-action";
import { ApiError } from "@/lib/api/errors";
import type { SessionInfo } from "@/lib/api/models";
import { authApi } from "@/lib/auth/auth-api";
import { formatSessionTime } from "@/lib/auth/session-time";

type Load =
  | { status: "loading" }
  | { status: "failed" }
  | { status: "ready"; sessions: readonly SessionInfo[] };

async function loadSessions(): Promise<Load | "expired"> {
  try {
    const { sessions } = await authApi.listSessions();
    return { status: "ready", sessions };
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) return "expired";
    return { status: "failed" };
  }
}

/**
 * The signed-in user's active sessions (customers and back-office staff).
 * The server lists own sessions only and never returns tokens or IP addresses;
 * the current session is marked and cannot be revoked here (use Sign out).
 */
export function SessionManager({
  signInPath,
}: {
  /** Where an expired session is sent, e.g. `/sign-in?next=/account`. */
  signInPath: string;
}) {
  const router = useRouter();
  const [load, setLoad] = useState<Load>({ status: "loading" });

  const apply = useCallback(
    (result: Load | "expired") => {
      if (result === "expired") {
        router.replace(signInPath);
        router.refresh();
      } else setLoad(result);
    },
    [router, signInPath],
  );
  const refresh = useCallback(async () => apply(await loadSessions()), [apply]);

  useEffect(() => {
    let active = true;
    void loadSessions().then((result) => active && apply(result));
    return () => {
      active = false;
    };
  }, [apply]);

  if (load.status === "loading") {
    return (
      <p role="status" className="text-sm text-muted-foreground">
        Loading sessions…
      </p>
    );
  }
  if (load.status === "failed") {
    return (
      <p role="alert" className="text-sm font-medium text-destructive">
        Your sessions could not be loaded. Reload the page to try again.
      </p>
    );
  }
  const others = load.sessions.filter((session) => !session.current);
  return (
    <div className="space-y-4">
      <ul aria-label="Active sessions" className="space-y-3">
        {load.sessions.map((session) => (
          <li
            key={session.id}
            className="flex flex-wrap items-center justify-between gap-3 rounded-xl border bg-card p-4"
          >
            <div className="min-w-0">
              <p className="font-medium">
                {session.device}
                {session.current ? (
                  <span className="ml-2 rounded-full bg-primary/10 px-2 py-0.5 text-xs font-medium text-primary">
                    This device
                  </span>
                ) : null}
              </p>
              <p className="text-sm text-muted-foreground">
                Signed in {formatSessionTime(session.created_at)} · Last active{" "}
                {formatSessionTime(session.last_seen_at)}
              </p>
            </div>
            {session.current ? null : (
              <ConfirmAction
                label="Revoke"
                target={` ${session.device} session`}
                question={`Sign out ${session.device}?`}
                confirmLabel="Yes, sign it out"
                keepLabel="Keep it"
                pendingLabel="Revoking…"
                onConfirm={async () => {
                  await authApi.revokeSession(session.id);
                  await refresh();
                }}
              />
            )}
          </li>
        ))}
      </ul>
      {others.length > 0 ? (
        <ConfirmAction
          label="Sign out other sessions"
          question="Sign out every other browser and device?"
          confirmLabel="Yes, sign them out"
          keepLabel="Cancel"
          pendingLabel="Signing out…"
          onConfirm={async () => {
            await authApi.revokeOtherSessions();
            await refresh();
          }}
        />
      ) : (
        <p className="text-sm text-muted-foreground">
          No other sessions are signed in.
        </p>
      )}
    </div>
  );
}
