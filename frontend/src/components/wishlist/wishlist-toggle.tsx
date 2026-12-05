"use client";

import { HeartIcon } from "lucide-react";
import Link from "next/link";
import { useRef, useState } from "react";

import { CartStatus } from "@/components/cart/cart-status";
import { Button } from "@/components/ui/button";
import { wishlistApi } from "@/lib/commerce/api";
import { actionError } from "@/lib/commerce/messages";

type WishlistToggleProps = {
  productId: number;
  name: string;
  initiallySaved: boolean;
};

/** Customer wishlist toggle; the pressed state mirrors the server's list. */
export function WishlistToggle({
  productId,
  name,
  initiallySaved,
}: WishlistToggleProps) {
  const [saved, setSaved] = useState(initiallySaved);
  const [pending, setPending] = useState(false);
  const [status, setStatus] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const lock = useRef(false);

  async function toggle(): Promise<void> {
    if (lock.current) return;
    lock.current = true;
    setPending(true);
    setError(null);
    try {
      if (saved) {
        await wishlistApi.remove(productId);
        setSaved(false);
        setStatus(`Removed ${name} from your wishlist.`);
      } else {
        await wishlistApi.add(productId);
        setSaved(true);
        setStatus(`Saved ${name} to your wishlist.`);
      }
    } catch (failure) {
      setError(actionError(failure));
    } finally {
      lock.current = false;
      setPending(false);
    }
  }

  return (
    <div className="space-y-2">
      <Button
        type="button"
        variant={saved ? "secondary" : "outline"}
        size="lg"
        className="h-10 px-4"
        aria-pressed={saved}
        disabled={pending}
        onClick={() => void toggle()}
      >
        <HeartIcon aria-hidden="true" className={saved ? "fill-current" : ""} />
        Wishlist
        <span className="sr-only">: {name}</span>
      </Button>
      <CartStatus status={status} error={error} />
    </div>
  );
}

/** Guests are sent to sign in and back to the product. */
export function WishlistSignInLink({ slug }: { slug: string }) {
  const next = encodeURIComponent(`/p/${slug}`);
  return (
    <Button asChild variant="outline" size="lg" className="h-10 px-4">
      <Link href={`/sign-in?next=${next}`}>
        <HeartIcon aria-hidden="true" />
        Sign in to save to wishlist
      </Link>
    </Button>
  );
}
