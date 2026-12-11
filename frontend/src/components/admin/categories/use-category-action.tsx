"use client";

import { useRouter } from "next/navigation";
import { useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { adminErrorMessage, isStaleRecord } from "@/lib/admin/messages";

export type CategoryAction = {
  pending: boolean;
  error: string | null;
  stale: boolean;
  notice: string | null;
  /** Runs one request at a time; true on success (the tree is then refreshed). */
  run: (request: () => Promise<unknown>, success: string) => Promise<boolean>;
  reload: () => void;
  clear: () => void;
};

/** Shared request flow for category writes: lock, error mapping, refresh. */
export function useCategoryAction(): CategoryAction {
  const router = useRouter();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [stale, setStale] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const lock = useRef(false);

  async function run(
    request: () => Promise<unknown>,
    success: string,
  ): Promise<boolean> {
    if (lock.current) return false;
    lock.current = true;
    setPending(true);
    setError(null);
    setStale(false);
    setNotice(null);
    try {
      await request();
      setNotice(success);
      router.refresh();
      return true;
    } catch (failure) {
      setStale(isStaleRecord(failure));
      setError(adminErrorMessage(failure));
      return false;
    } finally {
      lock.current = false;
      setPending(false);
    }
  }

  return {
    pending,
    error,
    stale,
    notice,
    run,
    reload: () => {
      setError(null);
      setStale(false);
      router.refresh();
    },
    clear: () => {
      setError(null);
      setNotice(null);
      setStale(false);
    },
  };
}

/** Live regions for a category action: success, failure and the stale reload. */
export function ActionFeedback({ action }: { action: CategoryAction }) {
  return (
    <div className="space-y-2">
      <div role="status" className="text-sm font-medium text-success-text">
        {action.notice}
      </div>
      <div role="alert" className="text-sm font-medium text-destructive">
        {action.error}
      </div>
      {action.stale ? (
        <Button type="button" variant="outline" onClick={action.reload}>
          Reload the latest version
        </Button>
      ) : null}
    </div>
  );
}
