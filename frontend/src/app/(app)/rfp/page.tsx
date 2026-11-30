"use client";
import { Download, Plus, Upload } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Alert, Badge, Button, Checkbox, Field, Input, Modal, PageHeader, Select, Spinner, StatusBadge, Table, Tabs } from "@/components/ui";
import { api, download, fmtDate, money } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import { Templates } from "@/components/Templates";

export default function RfpHome() {
  const { can } = useSession();
  const [tab, setTab] = useState(can("rfp.view") ? "workspaces" : "submitted");
  const tabs = [
    ...(can("rfp.view") ? [{ key: "workspaces", label: "Workspaces" }] : []),
    ...(can("submitted.view") ? [{ key: "submitted", label: "Submitted RFP repository" }] : []),
    ...(can("rfp.view") ? [{ key: "templates", label: "Templates and samples" }] : []),
  ];
  return (
    <>
      <PageHeader title="RFP Intelligence" subtitle="Analyse RFPs and prepare compliance responses, proposals, PQ/TQ responses and pre-bid queries." />
      <Tabs tabs={tabs} active={tab} onChange={setTab} />
      {tab === "workspaces" && <Workspaces />}
      {tab === "submitted" && <Submitted />}
      {tab === "templates" && <Templates module="rfp" />}
    </>
  );
}

function Workspaces() {
  const { can } = useSession();
  const router = useRouter();
  const { data, loading } = useApi<any[]>("/rfp/workspaces");
  const customers = useApi<any[]>("/customers");
  const [open, setOpen] = useState(false);
  const [f, setF] = useState<any>({ name: "", customer_id: "", product_version: "", due_date: "", products: ["ObserveOps", "ServiceOps"] });
  async function create() {
    const r = await api.post("/rfp/workspaces", { ...f, customer_id: f.customer_id ? Number(f.customer_id) : null, due_date: f.due_date || null });
    router.push(`/rfp/${r.id}`);
  }
  return (
    <>
      <div className="mb-4 flex justify-end">{can("rfp.create") && <Button variant="primary" onClick={() => setOpen(true)}><Plus size={16} /> New workspace</Button>}</div>
      {loading ? <Spinner /> : (
        <Table head={["Workspace", "Customer", "Status", "Due", "Revision", "Est. cost", "Updated"]} empty="No RFP workspaces yet.">
          {(data || []).map((w) => (
            <tr key={w.id}>
              <td><Link className="font-semibold hover:underline" href={`/rfp/${w.id}`}>{w.name}</Link></td>
              <td>{w.customer}</td><td><StatusBadge status={w.status} /></td><td>{fmtDate(w.due_date)}</td><td>{w.revision}</td>
              <td>{money(w.estimated_cost)}</td><td>{fmtDate(w.updated_at)}</td>
            </tr>
          ))}
        </Table>
      )}
      <Modal open={open} title="New RFP workspace" onClose={() => setOpen(false)}>
        <div className="flex flex-col gap-4">
          <Field label="Name"><Input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
          <Field label="Customer context"><Select value={f.customer_id} onChange={(e) => setF({ ...f, customer_id: e.target.value })}
            options={[{ value: "", label: "None" }, ...(customers.data || []).map((c) => ({ value: c.id, label: c.name }))]} /></Field>
          <div className="grid grid-cols-2 gap-4">
            <Field label="Product version answered against"><Input value={f.product_version} onChange={(e) => setF({ ...f, product_version: e.target.value })} /></Field>
            <Field label="Submission due"><Input type="date" value={f.due_date} onChange={(e) => setF({ ...f, due_date: e.target.value })} /></Field>
          </div>
          <Field label="Products">
            <div className="flex gap-4">{["ObserveOps", "ServiceOps"].map((p) => (
              <label key={p} className="flex items-center gap-1 text-sm"><input type="checkbox" checked={f.products.includes(p)}
                onChange={(e) => setF({ ...f, products: e.target.checked ? [...f.products, p] : f.products.filter((x: string) => x !== p) })} />{p}</label>))}
            </div>
          </Field>
          <div><Button variant="primary" disabled={!f.name} onClick={create}>Create</Button></div>
        </div>
      </Modal>
    </>
  );
}

function Submitted() {
  const { can } = useSession();
  const { data, loading, reload } = useApi<any[]>("/knowledge/submitted");
  const [open, setOpen] = useState(false);
  const [view, setView] = useState<number | null>(null);
  const detail = useApi<any>(view ? `/knowledge/submitted/${view}` : null, [view]);
  const [error, setError] = useState("");
  const [check, setCheck] = useState<any | null>(null);
  const [saved, setSaved] = useState("");
  const [saving, setSaving] = useState(false);
  const [picked, setPicked] = useState<number[]>([]);
  const [deleting, setDeleting] = useState(false);
  const rows = data || [];
  const manage = can("submitted.manage");
  const toggle = (id: number, on: boolean) => setPicked((p) => (on ? [...p, id] : p.filter((x) => x !== id)));
  async function deletePicked() {
    if (!picked.length || !confirm(`Delete ${picked.length} past RFP${picked.length > 1 ? "s" : ""} with their answers and files? This cannot be undone.`)) return;
    setDeleting(true); setError("");
    const failed: number[] = [];
    for (const id of picked) {
      try { await api.del(`/knowledge/submitted/${id}`); } catch { failed.push(id); }
    }
    setPicked(failed); setDeleting(false); reload();
    if (failed.length) setError(`${failed.length} could not be deleted. They are still selected.`);
  }
  async function upload(form: FormData, another: boolean, el: HTMLFormElement) {
    if (saving) return;  // one save at a time: repeated clicks made duplicate entries
    setError(""); setSaved(""); setSaving(true);
    try {
      const r = await api.upload("/knowledge/submitted", form);
      reload(); setCheck(null);
      if (another) { el.reset(); setSaved(`Saved ${r.customer}: ${r.pairs} answers. Add the next one.`); }
      else { setOpen(false); setSaved(""); }
    } catch (e) { setError((e as Error).message); }
    finally { setSaving(false); }
  }
  async function preview(f: File | undefined) {
    setCheck(null);
    if (!f) return;
    const fd = new FormData(); fd.set("compliance_sheet", f);
    try { setCheck(await api.upload("/knowledge/submitted/preview", fd)); } catch (e) { setError((e as Error).message); }
  }
  return (
    <>
      <div className="mb-4 flex items-center justify-between">
        <p className="text-sm text-muted">Past RFPs with the responses Motadata submitted. Ranked below current documentation when answers are reused. Hold back at least three for testing.</p>
        {can("submitted.upload") && <Button variant="primary" onClick={() => setOpen(true)}><Upload size={16} /> Add past RFP</Button>}
      </div>
      {manage && rows.length > 0 && (
        <div className="mb-2 flex flex-wrap items-center gap-2 text-sm">
          <Button variant="danger" disabled={!picked.length} loading={deleting} onClick={deletePicked}>Delete selected ({picked.length})</Button>
          <Button variant="ghost" onClick={() => setPicked(rows.filter((r) => !r.pairs).map((r) => r.id))}>Select the ones with 0 answers</Button>
          {picked.length > 0 && <Button variant="ghost" onClick={() => setPicked([])}>Clear selection</Button>}
        </div>)}
      {error && !open && <div className="mb-2"><Alert tone="error">{error}</Alert></div>}
      {loading ? <Spinner /> : (
        <Table head={[...(manage ? [<Checkbox key="all" label="Select all" checked={rows.length > 0 && picked.length === rows.length}
            indeterminate={picked.length > 0 && picked.length < rows.length}
            onChange={(on) => setPicked(on ? rows.map((r) => r.id) : [])} />] : []),
          "Customer", "Industry", "Submitted", "Version", "Pairs", "Test set", ""]} empty="No submitted RFPs yet.">
          {rows.map((r) => (
            <tr key={r.id}>
              {manage && <td><Checkbox label={`Select ${r.customer}`} checked={picked.includes(r.id)} onChange={(on) => toggle(r.id, on)} /></td>}
              <td className="font-semibold">{r.customer}<div className="text-sm text-muted">{r.title}</div></td><td>{r.industry}</td>
              <td>{fmtDate(r.submitted_on)}</td><td>{r.product_version}</td>
              <td>{r.pairs || <Badge tone="warning">0, sheet not read: delete and add again</Badge>}</td>
              <td>{r.held_back_for_testing ? <Badge tone="warning">Held back</Badge> : ""}
                {can("submitted.manage") && <Button variant="ghost" className="ml-2" onClick={() => api.patch(`/knowledge/submitted/${r.id}?held_back_for_testing=${!r.held_back_for_testing}`).then(reload)}>
                  {r.held_back_for_testing ? "Release" : "Hold back"}</Button>}</td>
              <td><Button variant="ghost" onClick={() => setView(r.id)}>Open</Button></td>
            </tr>
          ))}
        </Table>
      )}
      <Modal open={open} title="Add past RFP" onClose={() => { if (!saving) { setOpen(false); setCheck(null); setSaved(""); setError(""); } }}>
        <form className="flex flex-col gap-4" onSubmit={(e) => {
          e.preventDefault();
          const another = (e.nativeEvent as SubmitEvent).submitter?.getAttribute("value") === "another";
          upload(new FormData(e.currentTarget), another, e.currentTarget);
        }}>
          {error && <Alert tone="error">{error}</Alert>}
          {saved && <Alert tone="success">{saved}</Alert>}
          <div className="grid grid-cols-2 gap-4">
            <Field label="Customer"><Input name="customer" required /></Field>
            <Field label="Industry"><Input name="industry" /></Field>
            <Field label="Submitted on"><Input name="submitted_on" type="date" /></Field>
            <Field label="Product version"><Input name="product_version" /></Field>
          </div>
          <Field label="Title"><Input name="title" /></Field>
          <Field label="Compliance sheet (Excel, CSV, or Word with a table)" hint="Stored as requirement and response pairs, each searchable on its own. PDF cannot be read into pairs.">
            <input type="file" name="compliance_sheet" accept=".xlsx,.xls,.csv,.docx" onChange={(e) => preview(e.target.files?.[0])} /></Field>
          {check && (check.pairs ? (
            <div className="flex flex-col gap-2 text-sm">
              <Alert tone="success">{check.pairs} requirement and answer pairs will be imported. Check the columns:</Alert>
              {check.columns.map((c: any, i: number) => (
                <div key={i} className="flex flex-wrap gap-1"><span className="text-muted">{c.sheet}:</span>
                  <Badge tone="neutral">Requirement ← “{c.requirement}”</Badge><Badge tone="neutral">Compliance ← “{c.status}”</Badge>
                  {c.response && <Badge tone="neutral">Remarks ← “{c.response}”</Badge>}{c.ref && <Badge tone="neutral">Ref ← “{c.ref}”</Badge>}</div>))}
              <Table head={["Requirement", "Compliance", "Remarks"]}>{check.sample.map((p: any, i: number) => (
                <tr key={i}><td className="text-xs">{p.requirement}</td><td className="text-xs">{p.status}</td><td className="text-xs text-muted">{p.response}</td></tr>))}</Table>
            </div>)
            : <Alert tone="warning">No pairs found. The sheet needs a header row with a requirement / specification column and a compliance column.</Alert>)}
          <Field label="RFP and response documents"><input type="file" name="documents" multiple /></Field>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" name="held_back_for_testing" value="true" /> Hold back for testing (not used for answers)</label>
          <div className="flex items-center gap-2"><Button variant="primary" type="submit" value="close" loading={saving}>Save</Button>
            <Button type="submit" value="another" disabled={saving}>Save and add another</Button>
            {saving && <span className="text-sm text-muted">Saving and indexing the answers. A large sheet takes a minute.</span>}</div>
        </form>
      </Modal>
      <Modal open={!!view} title={detail.data ? `${detail.data.customer} · ${fmtDate(detail.data.submitted_on)}` : "Submitted RFP"} onClose={() => setView(null)} wide>
        {detail.data && (
          <div className="flex flex-col gap-4">
            <div className="flex flex-wrap gap-2">{detail.data.files.map((f: any) => (
              <Button key={f.file_id} onClick={() => download(`/knowledge/submitted/files/${f.file_id}`)}><Download size={16} /> {f.name}</Button>))}</div>
            <Table head={["Requirement", "Status", "Response", "Ref"]}>
              {detail.data.pairs.map((p: any) => <tr key={p.id}><td>{p.requirement}</td><td>{p.status}</td><td>{p.response}</td><td>{p.reference}</td></tr>)}
            </Table>
            {can("submitted.manage") && <div><Button variant="danger" onClick={() => api.del(`/knowledge/submitted/${view}`).then(() => { setPicked((p) => p.filter((x) => x !== view)); setView(null); reload(); })}>Delete</Button></div>}
          </div>
        )}
      </Modal>
    </>
  );
}
