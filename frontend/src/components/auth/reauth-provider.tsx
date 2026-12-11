"use client";

import {
  createContext,
  useCallback,
  useContext,
  useRef,
  useState,
  type ReactNode,
} from "react";

import { isReauthRequired } from "@/lib/auth/mfa";

import { ReauthDialog } from "./reauth-dialog";

type RunWithReauth = <T>(action: () => Promise<T>) => Promise<T>;

/** Outside a provider (customer pages, tests) the action simply runs. */
const ReauthContext = createContext<RunWithReauth>((action) => action());

/** `run(action)`: when the server answers `reauthentication_required`, asks for the password or a code and retries once. */
export function useReauth(): RunWithReauth {
  return useContext(ReauthContext);
}

export function ReauthProvider({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const waiting = useRef<((confirmed: boolean) => void) | null>(null);

  const run = useCallback<RunWithReauth>(async (action) => {
    try {
      return await action();
    } catch (error) {
      if (!isReauthRequired(error)) throw error;
      const confirmed = await new Promise<boolean>((resolve) => {
        waiting.current = resolve;
        setOpen(true);
      });
      if (!confirmed) throw error;
      return action();
    }
  }, []);

  function done(confirmed: boolean): void {
    setOpen(false);
    waiting.current?.(confirmed);
    waiting.current = null;
  }

  return (
    <ReauthContext.Provider value={run}>
      {children}
      <ReauthDialog open={open} onDone={done} />
    </ReauthContext.Provider>
  );
}
