import { useEffect, useState } from "react";
import { Form } from "./accounts";
import { api } from "./api";
import { DataState, Pager, stamp, Table, useData, value } from "./retail-shared";
import { SyntheticData } from "./synthetic";

type Job = {
  id: string; dataset: string; file_name: string; previewed_at: string; applied_at: string | null;
  total: number; valid: number; accepted: number; rejected: number; duplicate: number;
};
type Preview = Job & { rows: { row_number: number; data: Record<string, string>; status: string; reason: string }[] };
type Schemas = Record<string, { required: string[]; optional: string[] }>;
type Publication = {
  pending: boolean; published_at: string | null; event_sequence: number | null;
  source_revision: number; published_revision: number | null; last_failure: string | null;
};

const importsPath = "/data/imports";
const warehousePath = "/data/warehouse";

export function DataHub({ sandbox }: { sandbox: boolean }) {
  const [dataset, setDataset] = useState("products");
  const [job, setJob] = useState("");
  const [offset, setOffset] = useState(0);
  const [revision, setRevision] = useState(0);
  const [refresh, setRefresh] = useState(0);
  const [notice, setNotice] = useState("");
  const [publishMessage, setPublishMessage] = useState("");
  const schemas = useData<Schemas>(sandbox ? null : importsPath + "/schemas");
  const history = useData<Job[]>(sandbox ? null : importsPath, revision);
  const preview = useData<Preview>(job ? `${importsPath}/${job}?offset=${offset}` : null, revision);
  const status = useData<Publication>(warehousePath, refresh);
  useEffect(() => {
    const timer = window.setInterval(() => setRefresh(current => current + 1), 30_000);
    return () => window.clearInterval(timer);
  }, []);

  function select(id: string) {
    setJob(id);
    setOffset(0);
    setRevision(current => current + 1);
  }

  function updateStatus() {
    setRefresh(current => current + 1);
  }

  return <>
    <h1>Data Hub</h1>
    <SyntheticData sandbox={sandbox} />
    {!sandbox && <>
    <article>
      <h2>Import a CSV</h2>
      <p>Preview a UTF-8 CSV of up to 512 KiB and 1,000 records. Confirm to apply the valid rows.</p>
      <DataState load={schemas}>{definitions => <Form submit="Preview file" onSave={async data => {
        const file = data.get("file");
        if (!(file instanceof File) || !file.size) throw new Error("Choose a CSV file.");
        if (!file.name.toLowerCase().endsWith(".csv") || file.size > 512 * 1024) {
          throw new Error("Choose a CSV file of up to 512 KiB.");
        }
        const query = new URLSearchParams({ dataset: value(data, "dataset"), name: file.name });
        const result = await api<Preview>(importsPath + "/preview?" + query, "POST", file, 30000);
        setNotice(result.applied_at ? "This file was already confirmed." : "Preview ready. Operational records are unchanged.");
        select(result.id);
      }}>
        <div className="filters"><label>Dataset<select name="dataset" value={dataset} onChange={event => setDataset(event.target.value)}>
          {Object.keys(definitions).map(name => <option key={name} value={name}>{name[0].toUpperCase() + name.slice(1)}</option>)}
        </select></label>
        <label>CSV file<input name="file" type="file" accept=".csv,text/csv" required /></label></div>
        <p>Required header <code>{definitions[dataset]?.required.join(",")}</code></p>
        {Boolean(definitions[dataset]?.optional.length) && <p>Optional <code>{definitions[dataset].optional.join(",")}</code></p>}
      </Form>}</DataState>
    </article>
    {notice && <p role="status">{notice}</p>}
    {job && <article><h2>Validation and quarantine</h2>
      <DataState load={preview}>{result => <>
        <p>{result.file_name} · {result.total} rows · {result.accepted} accepted · {result.valid} valid · {result.duplicate} duplicates · {result.rejected} rejected</p>
        <Table columns={["Row", "Values", "Result", "Reason"]} empty="This file contains no data rows." records={result.rows.map(row => ({
          id: String(row.row_number), cells: [row.row_number,
            Object.entries(row.data).map(([label, field]) => `${label}=${field}`).join(" · "),
            row.status, row.reason || "—"],
        }))} />
        <Pager offset={offset} count={result.rows.length} change={setOffset} />
        {!result.applied_at && result.valid > 0 && <Form key={result.id} submit="Confirm import" onSave={async () => {
          const committed = await api<Preview>(`${importsPath}/${result.id}/confirm`, "POST", undefined, 30000);
          setNotice(`Import complete. ${committed.accepted} accepted, ${committed.rejected} rejected, ${committed.duplicate} duplicates.`);
          select(result.id);
          updateStatus();
        }} />}
        {result.applied_at && <p>Confirmed {stamp(result.applied_at)}</p>}
      </>}</DataState>
    </article>}
    <article><h2>Import history</h2>
      <DataState load={history}>{items => <Table columns={["File", "Dataset", "Status", "Accepted", "Rejected", "Duplicates"]}
        empty="No files have been previewed." records={items.map(item => ({ id: item.id, cells: [
          <button onClick={() => { setNotice(""); select(item.id); }}>{item.file_name}</button>,
          item.dataset, item.applied_at ? "Confirmed" : "Previewed", item.accepted, item.rejected, item.duplicate,
        ] }))} />}</DataState>
    </article>
    </>}
    <article><h2>Analytical warehouse</h2>
      <DataState load={status}>{info => <dl>
        <div><dt>Status</dt><dd>{info.pending ? "Updates pending" : "Up to date"}</dd></div>
        <div><dt>Last successful refresh</dt><dd>{info.published_at ? new Date(info.published_at).toLocaleString() : "No publication yet"}</dd></div>
        <div><dt>Source and published revisions</dt><dd>{info.source_revision} / {info.published_revision ?? "—"}</dd></div>
        <div><dt>Retail event checkpoint</dt><dd>{info.event_sequence ?? "—"}</dd></div>
        {info.last_failure && <div><dt>Last failed refresh</dt><dd>{new Date(info.last_failure).toLocaleString()}</dd></div>}
      </dl>}</DataState>
      <Form submit="Synchronize warehouse" message={publishMessage} onSave={async () => {
        try {
          const result = await api<Publication & { updated: boolean }>(warehousePath + "/publish", "POST", undefined, 30000);
          setPublishMessage(result.updated ? "Warehouse synchronized." : "Warehouse is already current.");
        } finally {
          updateStatus();
        }
      }} />
    </article>
  </>;
}
