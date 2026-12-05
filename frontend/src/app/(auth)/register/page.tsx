import type { Metadata } from "next";

import { AuthCard } from "@/components/auth/auth-card";
import { RegisterForm } from "@/components/auth/register-form";

export const metadata: Metadata = { title: "Create an account" };

export default function RegisterPage() {
  return (
    <AuthCard
      title="Create an account"
      description="This is a portfolio demo: use a made-up email address and a password you do not use anywhere else."
    >
      <RegisterForm />
    </AuthCard>
  );
}
