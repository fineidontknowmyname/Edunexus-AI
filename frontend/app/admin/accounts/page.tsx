"use client";

import { useState } from "react";
import type { FormEvent } from "react";
import { apiFetch, errorMessage } from "../../lib/api";
import { useApi } from "../../lib/hooks/useApi";
import { useAuthActions } from "../../lib/hooks/useAuth";
import type { User } from "../../lib/types";
import { Button } from "../../components/ui/Button";
import { Alert, ErrorState } from "../../components/ui/Feedback";
import { Input } from "../../components/ui/Input";
import { PageContainer, PageHeader } from "../../components/ui/PageHeader";
import { PasswordInput } from "../../components/ui/PasswordInput";

type AccountRole = "educator" | "student";
const PAGE_SIZE = 50;

export default function AccountsPage() {
  const [role, setRole] = useState<AccountRole>("educator");
  const [offset, setOffset] = useState(0);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { logout } = useAuthActions();
  const accounts = useApi<User[]>(`/admin/accounts?role=${role}&offset=${offset}`);
  const singular = role === "educator" ? "teacher" : "student";

  async function createAccount(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saving) return;
    const form = event.currentTarget;
    const fields = new FormData(form);
    setSaving(true);
    setNotice(null);
    setError(null);
    try {
      await apiFetch<User>("/admin/accounts", {
        method: "POST",
        body: {
          role,
          full_name: String(fields.get("full_name") ?? "").trim(),
          email: String(fields.get("email") ?? "").trim(),
          password: fields.get("password"),
        },
      });
      form.reset();
      setNotice(`The ${singular} account was created.`);
      accounts.reload();
    } catch (err) {
      setError(errorMessage(err, "Could not create the account."));
    } finally {
      setSaving(false);
    }
  }

  return (
    <PageContainer width="wide">
      <PageHeader title="Accounts" actions={<Button variant="outline" onClick={logout}>Sign out</Button>} />
      <div className="mb-5 flex flex-wrap gap-2" role="group" aria-label="Account type">
        {(["educator", "student"] as const).map((value) => (
          <Button key={value} disabled={saving} aria-pressed={role === value}
            variant={role === value ? "primary" : "outline"}
            onClick={() => { setRole(value); setOffset(0); setNotice(null); setError(null); }}>
            {value === "educator" ? "Teachers" : "Students"}
          </Button>
        ))}
      </div>
      <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(16rem,1fr)]">
        <section className="min-w-0 rounded border border-line bg-surface p-4" aria-label={`${singular} accounts`}>
          {accounts.error ? <ErrorState message={accounts.error} onRetry={accounts.reload} /> : !accounts.data ? (
            <p role="status">Loading accounts…</p>
          ) : accounts.data.length === 0 ? <p>No {singular} accounts on this page.</p> : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead><tr><th scope="col" className="p-2">Name</th><th scope="col" className="p-2">Email</th><th scope="col" className="p-2">Status</th></tr></thead>
                <tbody>
                  {accounts.data.slice(0, PAGE_SIZE).map((user) => (
                    <tr key={user.id} className="border-t border-line">
                      <td className="p-2">{user.full_name}</td><td className="p-2 break-all">{user.email}</td>
                      <td className="p-2">{user.is_active ? "Active" : "Inactive"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {(offset > 0 || (accounts.data?.length ?? 0) > PAGE_SIZE) && (
            <div className="mt-3 flex gap-2">
              <Button size="sm" variant="outline" disabled={offset === 0} onClick={() => setOffset(offset - PAGE_SIZE)}>Previous</Button>
              <Button size="sm" variant="outline" disabled={(accounts.data?.length ?? 0) <= PAGE_SIZE} onClick={() => setOffset(offset + PAGE_SIZE)}>Next</Button>
            </div>
          )}
        </section>
        <form key={role} onSubmit={createAccount} className="grid gap-3 rounded border border-line bg-surface p-4">
          <h2 className="font-serif text-xl">Create {singular} account</h2>
          <Input label="Full name" name="full_name" required maxLength={255} autoComplete="off" />
          <Input label="Email" name="email" type="email" required autoComplete="off" />
          <PasswordInput label="New password" name="password" required minLength={8} maxLength={72} autoComplete="new-password" />
          {notice && <Alert tone="success">{notice}</Alert>}
          {error && <Alert tone="danger">{error}</Alert>}
          <Button type="submit" loading={saving}>Create account</Button>
        </form>
      </div>
    </PageContainer>
  );
}
