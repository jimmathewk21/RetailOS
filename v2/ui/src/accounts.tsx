import { useEffect, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { api, roleName, roles } from "./api";
import type { Identity, Role, Store, User } from "./api";

export function Form({ children, onSave, submit, message }: {
  children?: ReactNode; onSave: (data: FormData) => Promise<void>; submit: string; message?: string;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function handle(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = event.currentTarget;
    const data = new FormData(form);
    setBusy(true);
    setError("");
    try {
      await onSave(data);
      for (const input of form.querySelectorAll("input[type=password]")) {
        (input as HTMLInputElement).value = "";
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Request failed. Try again.");
    } finally {
      setBusy(false);
    }
  }
  return <form onSubmit={handle}>
    <fieldset disabled={busy}>{children}<button type="submit">{busy ? "Working…" : submit}</button></fieldset>
    {error && <p role="alert">{error}</p>}
    {message && !error && <p role="status">{message}</p>}
  </form>;
}

export function Login({ enroll, storeSetup, refresh, notice }: {
  enroll: boolean; storeSetup: Identity["store_setup"]; refresh: () => Promise<void>; notice: string;
}) {
  const [recover, setRecover] = useState(false);
  const [recovered, setRecovered] = useState(false);
  if (recover && !enroll) return <section className="login"><article>
    <h1>Recover an owner account</h1>
    <p>Use the one-time credential saved by an owner. Keep the replacement password somewhere safe.</p>
    <Form submit="Reset owner password" onSave={async data => {
      await api("/auth/recovery/reset", "POST", {
        credential: String(data.get("credential")).trim(), password: data.get("password"),
      });
      setRecovered(true);
      setRecover(false);
    }}>
      <label>Recovery credential<input name="credential" type="password" required maxLength={64}
        autoComplete="off" /></label>
      <label>New password<input name="password" type="password" required minLength={12}
        maxLength={128} autoComplete="new-password" /></label>
    </Form>
    <button type="button" onClick={() => setRecover(false)}>Back to sign in</button>
  </article></section>;
  return <section className="login">
    <article>
      <h1>{enroll ? "Create the owner account" : "Sign in"}</h1>
      {notice && <p role="status">{notice}</p>}
      {recovered && <p role="status">Password reset. Sign in with the replacement password.</p>}
      {enroll && <p>{storeSetup ? "Choose credentials for this Store and enter its Master enrollment code."
        : "Enter the setup code provisioned for this workspace. Choose a password with at least 12 characters."}</p>}
      <Form key={String(enroll)} submit={enroll ? "Create owner account" : "Sign in"} onSave={async data => {
        await api(enroll ? "/auth/enroll" : "/auth/login", "POST", {
          username: data.get("username"), password: data.get("password"),
          ...(enroll && !storeSetup ? { setup_secret: data.get("setupSecret") } : {}),
          ...(storeSetup ? { enrollment_code: data.get("enrollmentCode"), trust_confirmed: data.has("trustConfirmed") } : {}),
        });
        await refresh();
      }}>
        <label>Username<input name="username" autoComplete="username" required minLength={3}
          maxLength={64} pattern={"[A-Za-z0-9_.\\-]{3,64}"} /></label>
        <label>Password<input name="password" type="password" required minLength={enroll ? 12 : 1}
          maxLength={128} autoComplete={enroll ? "new-password" : "current-password"} /></label>
        {enroll && !storeSetup && <label>Owner setup code<input name="setupSecret" type="password" required maxLength={128}
          autoComplete="off" /></label>}
        {storeSetup && <>
          <dl className="network-facts">
            <div><dt>Master address</dt><dd className="wrap-id">{storeSetup.address}</dd></div>
            <div><dt>Master CA fingerprint</dt><dd className="wrap-id">{storeSetup.fingerprint}</dd></div>
          </dl>
          <label>Enrollment code<input name="enrollmentCode" type="password" required minLength={43} maxLength={43}
            autoComplete="off" /></label>
          <label className="check"><input name="trustConfirmed" type="checkbox" required />I verified the Master address and CA fingerprint with the owner.</label>
        </>}
      </Form>
      {!enroll && <button type="button" onClick={() => setRecover(true)}>Recover owner account</button>}
    </article>
  </section>;
}

export function OwnerRecovery() {
  const [credential, setCredential] = useState("");
  return <article>
    <h2>Offline owner recovery</h2>
    <p>Save a recovery credential somewhere separate from this device. Generating a new one replaces the previous credential for your account.</p>
    <Form submit="Generate recovery credential" onSave={async data => {
      setCredential("");
      const result = await api<{ credential: string }>("/auth/recovery/issue", "POST", {
        current_password: data.get("current_password"),
      });
      setCredential(result.credential);
    }}>
      <label>Current password<input name="current_password" type="password" required maxLength={128}
        autoComplete="current-password" /></label>
    </Form>
    {credential && <div>
      <label>Save this one-time credential<input readOnly value={credential} onFocus={event => event.currentTarget.select()} /></label>
      <button onClick={() => setCredential("")}>I saved the credential</button>
    </div>}
  </article>;
}

export function ChangePassword({ signedOut }: { signedOut: () => Promise<void> }) {
  return <article><h2>Change password</h2>
    <p>Changing your password signs out every session for this account.</p>
    <Form submit="Change password" onSave={async data => {
      if (data.get("new_password") !== data.get("confirmation")) throw new Error("The new passwords do not match.");
      await api("/auth/password", "POST", {
        current_password: data.get("current_password"), new_password: data.get("new_password"),
      });
      await signedOut();
    }}>
      <label>Current password<input name="current_password" type="password" required maxLength={128} autoComplete="current-password" /></label>
      <label>New password<input name="new_password" type="password" required minLength={12} maxLength={128} autoComplete="new-password" /></label>
      <label>Confirm password<input name="confirmation" type="password" required minLength={12} maxLength={128} autoComplete="new-password" /></label>
    </Form>
  </article>;
}

export function ManageUsers({ currentId, refresh }: { currentId: string; refresh: () => Promise<void> }) {
  const [records, setRecords] = useState<{ users: User[]; stores: Store[] }>();
  const [selected, setSelected] = useState("");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  async function load() {
    setError("");
    try {
      const [users, stores] = await Promise.all([api<User[]>("/users"), api<Store[]>("/stores")]);
      setRecords({ users, stores });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load accounts.");
    }
  }
  useEffect(() => { void load(); }, []);
  if (error) return <article><p role="alert">{error}</p><button onClick={load}>Try again</button></article>;
  if (!records) return <p role="status">Loading accounts…</p>;
  const user = records.users.find(item => item.id === selected);
  return <>
    <article><h2>User accounts</h2>
      <label>Account<select value={selected} onChange={event => { setSelected(event.target.value); setMessage(""); }}>
        <option value="">Create a user</option>
        {records.users.map(item => <option key={item.id} value={item.id}>
          {item.username}{item.id === currentId ? " (you)" : ""}{item.enabled ? "" : " · inactive"}
        </option>)}
      </select></label>
      <Form key={selected} submit={user ? "Save access" : "Create user"} message={message} onSave={async data => {
        const access = { role: data.get("role"), store_ids: data.getAll("store") };
        if (user) {
          await api("/users/" + user.id, "PUT", { ...access, enabled: data.has("enabled") });
          if (user.id === currentId) return refresh();
        } else {
          const created = await api<{ id: string }>("/users", "POST", {
            ...access, username: data.get("username"), password: data.get("password"),
          });
          setSelected(created.id);
        }
        await load();
        setMessage(user ? "Account access saved." : "Account created.");
      }}>
        {!user && <>
          <label>Username<input name="username" required minLength={3} maxLength={64} pattern={"[A-Za-z0-9_.\\-]{3,64}"} /></label>
          <label>Initial password<input name="password" type="password" required minLength={12} maxLength={128} autoComplete="new-password" /></label>
        </>}
        <label>Role<select name="role" defaultValue={user?.roles[0] || "staff"}>
          {roles.map(role => <option key={role} value={role}>{roleName[role as Role]}</option>)}
        </select></label>
        {user && <label className="check"><input type="checkbox" name="enabled" defaultChecked={user.enabled} /> Account active</label>}
        <fieldset className="assignments"><legend>Assigned stores</legend>
          <p>Owners have access to all stores. Other roles are limited to their assignments.</p>
          {records.stores.map(store => <label className="check" key={store.id}>
            <input type="checkbox" name="store" value={store.id} defaultChecked={user?.store_ids.includes(store.id)} />
            {store.name} ({store.code})
          </label>)}
          {!records.stores.length && <p>Create a store identity below to assign it.</p>}
        </fieldset>
      </Form>
    </article>
    <article><h2>Store identities</h2>
      <Form submit="Add store identity" onSave={async data => {
        await api("/stores", "POST", { code: data.get("code"), name: data.get("name") });
        await load();
      }}>
        <label>Store code<input name="code" required maxLength={32} pattern={"[A-Za-z0-9_\\-]{1,32}"} /></label>
        <label>Store name<input name="name" required maxLength={100} /></label>
      </Form>
    </article>
  </>;
}
