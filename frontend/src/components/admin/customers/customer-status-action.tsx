"use client";

import { ActionDialog } from "@/components/admin/action-dialog";
import { useReauth } from "@/components/auth/reauth-provider";
import { customersApi } from "@/lib/admin/api";

/** Disable (revokes sessions) or enable a customer, after confirmation. */
export function CustomerStatusAction({
  userId,
  isActive,
  displayName,
}: {
  userId: number;
  isActive: boolean;
  displayName: string;
}) {
  const reauth = useReauth();
  return isActive ? (
    <ActionDialog
      triggerLabel="Disable account"
      triggerVariant="destructive"
      triggerSize="lg"
      title="Disable this account?"
      description={`${displayName} will be signed out everywhere (all sessions are revoked) and will not be able to sign in until the account is enabled again.`}
      confirmLabel="Disable account"
      pendingLabel="Disabling…"
      cancelLabel="Keep active"
      destructive
      run={() => reauth(() => customersApi.setActive(userId, false))}
    />
  ) : (
    <ActionDialog
      triggerLabel="Enable account"
      triggerSize="lg"
      title="Enable this account?"
      description={`${displayName} will be able to sign in again.`}
      confirmLabel="Enable account"
      pendingLabel="Enabling…"
      cancelLabel="Keep disabled"
      run={() => customersApi.setActive(userId, true)}
    />
  );
}
