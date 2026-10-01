"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

export function LoginForm({ next }: { next: string }) {
  const router = useRouter();
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setPending(true);
    setMessage(null);
    const form = new FormData(event.currentTarget);
    try {
      const response = await fetch("/api/admin/auth/login", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          email: form.get("email"),
          password: form.get("password"),
        }),
      });
      if (!response.ok) {
        setMessage(
          response.status === 401
            ? "Email or password was not accepted."
            : "Sign-in is temporarily unavailable.",
        );
        return;
      }
      const payload: unknown = await response.json().catch(() => null);
      if (
        !payload ||
        typeof payload !== "object" ||
        Array.isArray(payload) ||
        Object.keys(payload).length !== 1 ||
        (payload as Record<string, unknown>).status !== "authenticated"
      ) {
        setMessage("Sign-in is temporarily unavailable.");
        return;
      }
      router.replace(next);
      router.refresh();
    } catch {
      setMessage("Sign-in is temporarily unavailable.");
    } finally {
      setPending(false);
    }
  };
  return (
    <form className="admin-login-form" onSubmit={submit}>
      <label htmlFor="admin-email">Email</label>
      <input
        id="admin-email"
        name="email"
        type="email"
        required
        autoComplete="username"
        maxLength={320}
      />
      <label htmlFor="admin-password">Password</label>
      <input
        id="admin-password"
        name="password"
        type="password"
        required
        autoComplete="current-password"
        maxLength={1024}
      />
      {message && (
        <p className="admin-field-error" role="alert">
          {message}
        </p>
      )}
      <button
        type="submit"
        className="button button-primary"
        disabled={pending}
      >
        {pending ? "Signing in…" : "Sign in"}
      </button>
    </form>
  );
}
