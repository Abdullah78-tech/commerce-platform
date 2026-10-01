import { LoginForm } from "@/components/admin/login-form";

export default async function LoginPage({
  searchParams,
}: {
  searchParams: Promise<{ next?: string | string[] }>;
}) {
  const values = await searchParams;
  const requested = typeof values.next === "string" ? values.next : "/admin";
  const next =
    /^\/admin(?:\/|$)/.test(requested) &&
    !requested.startsWith("//") &&
    !requested.includes("?") &&
    !requested.includes("#") &&
    !/[\\\u0000-\u001f\u007f]/u.test(requested)
      ? requested
      : "/admin";
  return (
    <main className="admin-entry">
      <div className="admin-entry-card">
        <p className="admin-eyebrow">Secure administration</p>
        <h1>Sign in to Commerce Studio</h1>
        <p>
          Your session is held in secure same-site cookies. Credentials are sent
          only to the authenticated backend.
        </p>
        <LoginForm next={next} />
      </div>
    </main>
  );
}
