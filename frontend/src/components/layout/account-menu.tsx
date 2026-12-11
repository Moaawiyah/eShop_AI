"use client";

import {
  CircleUserIcon,
  HeartIcon,
  LayoutDashboardIcon,
  LogOutIcon,
  PackageIcon,
  ShieldCheckIcon,
  UserIcon,
} from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { authApi } from "@/lib/auth/auth-api";

/**
 * Signed-in header menu. `displayName` is rendered as text only. Back-office
 * accounts (`staff`) are not shoppers, so the customer entries are replaced
 * by the admin link.
 */
export function AccountMenu({
  displayName,
  staff = false,
}: {
  displayName: string;
  staff?: boolean;
}) {
  const router = useRouter();
  const [failed, setFailed] = useState(false);

  async function signOut(): Promise<void> {
    setFailed(false);
    try {
      await authApi.signOut();
      router.replace("/");
    } catch {
      setFailed(true);
    }
    router.refresh(); // server state is the truth either way
  }

  return (
    <div className="flex items-center gap-2">
      <div role="alert" className="max-w-32 text-xs text-destructive">
        {failed ? "Could not sign out. Try again." : null}
      </div>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button
            variant="ghost"
            size="lg"
            className="max-w-44 px-2"
            aria-label={`Account menu for ${displayName}`}
          >
            <CircleUserIcon aria-hidden="true" />
            <span className="hidden truncate sm:inline">{displayName}</span>
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-52">
          <DropdownMenuLabel className="truncate">
            {displayName}
          </DropdownMenuLabel>
          <DropdownMenuSeparator />
          {staff ? (
            <>
              <DropdownMenuItem asChild>
                <Link href="/admin">
                  <LayoutDashboardIcon aria-hidden="true" />
                  Admin
                </Link>
              </DropdownMenuItem>
              <DropdownMenuItem asChild>
                <Link href="/admin/account">
                  <ShieldCheckIcon aria-hidden="true" />
                  My account
                </Link>
              </DropdownMenuItem>
            </>
          ) : (
            <>
              <DropdownMenuItem asChild>
                <Link href="/account">
                  <UserIcon aria-hidden="true" />
                  Account
                </Link>
              </DropdownMenuItem>
              <DropdownMenuItem asChild>
                <Link href="/account/orders">
                  <PackageIcon aria-hidden="true" />
                  Orders
                </Link>
              </DropdownMenuItem>
              <DropdownMenuItem asChild>
                <Link href="/account/wishlist">
                  <HeartIcon aria-hidden="true" />
                  Wishlist
                </Link>
              </DropdownMenuItem>
            </>
          )}
          <DropdownMenuItem onSelect={() => void signOut()}>
            <LogOutIcon aria-hidden="true" />
            Sign out
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}
