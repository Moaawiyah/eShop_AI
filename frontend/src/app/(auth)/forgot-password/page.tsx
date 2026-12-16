import type { Metadata } from "next";

import { AuthCard } from "@/components/auth/auth-card";
import { ForgotPasswordForm } from "@/components/auth/forgot-password-form";

export const metadata: Metadata = { title: "Forgot your password" };

export default function ForgotPasswordPage() {
  return (
    <AuthCard
      title="Forgot your password"
      description="Enter your account email and we will send a link to choose a new password. In this demo the message goes to a local mail catcher."
    >
      <ForgotPasswordForm />
    </AuthCard>
  );
}
