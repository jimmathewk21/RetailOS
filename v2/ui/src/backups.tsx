import { useState } from "react";
import { Form } from "./accounts";
import { api } from "./api";
import { DataState, useData } from "./retail-shared";

export function Backups() {
  const status = useData<{ pending: boolean; failed: boolean }>("/workspace/restore");
  const [message, setMessage] = useState("");
  return <>
    <h1>Backups</h1>
    <article>
      <h2>Back up this workspace</h2>
      <p>Backups contain business records and account password hashes. Keep the unencrypted ZIP in a private, protected location.</p>
      <a download href="/api/workspace/backup">Download workspace backup</a>
    </article>
    <article>
      <h2>Restore a workspace</h2>
      <p>Restoring replaces business data and accounts at the next launch. RetailOS makes a safety backup first, rebuilds analytics, signs everyone out, and clears offline recovery credentials.</p>
      {status.data?.failed && <p role="alert">The last restore failed. RetailOS kept the previous business data.</p>}
      <DataState load={status}>{state => state.pending
        ? <Form submit="Cancel scheduled restore" message={message} onSave={async () => {
            await api("/workspace/restore", "DELETE");
            status.retry();
            setMessage("Scheduled restore cancelled.");
          }}>
            <p role="status">Restore scheduled. Close RetailOS and reopen it to apply the backup.</p>
          </Form>
        : <Form submit="Validate and schedule restore" message={message} onSave={async data => {
            const archive = data.get("archive");
            if (!(archive instanceof File) || !archive.size) throw new Error("Choose a backup ZIP.");
            const response = await fetch("/api/workspace/restore", {
              method: "POST", cache: "no-store", signal: AbortSignal.timeout(120_000), body: archive,
              headers: { "Content-Type": "application/zip", "X-RetailOS-Restore": String(data.get("confirmation")) },
            });
            if (!response.ok) {
              const result = await response.json();
              throw new Error(result.error?.message || "Could not validate the backup.");
            }
            setMessage("");
            status.retry();
          }}>
            <label>Backup ZIP<input name="archive" type="file" accept=".zip" required /></label>
            <label>Type RESTORE to confirm<input name="confirmation" required pattern="RESTORE" autoComplete="off" /></label>
          </Form>
      }</DataState>
    </article>
  </>;
}
