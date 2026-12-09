"use client";
import { CheckCircle2, Upload } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Alert, Badge, Button, Card, Spinner, Textarea } from "@/components/ui";
import { api } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";

type Err = { path: string; message: string };
type View = { playbook: any; saved: boolean; warnings: string[]; prompts_on: boolean; prefix: string; prefix_chars: number; budget_chars: number };

/** Bid playbook: the bid team's standing facts and rules, edited as JSON and validated before saving. */
export function Playbook() {
  const { can } = useSession();
  const editable = can("rfp.approve");
  const current = useApi<View>("/rfp/playbook");
  const [text, setText] = useState("");
  const [dirty, setDirty] = useState(false);
  const [errors, setErrors] = useState<Err[]>([]);
  const [checked, setChecked] = useState<View | null>(null);
  const [busy, setBusy] = useState<"" | "validate" | "save">("");
  const [message, setMessage] = useState("");
  const file = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (current.data && !dirty) setText(JSON.stringify(current.data.playbook, null, 2));
  }, [current.data, dirty]);

  const edit = (v: string) => { setText(v); setDirty(true); setErrors([]); setChecked(null); setMessage(""); };

  const parse = (): any | null => {
    try {
      return JSON.parse(text);
    } catch (e) {
      setErrors([{ path: "JSON", message: (e as Error).message }]);
      return null;
    }
  };

  const validate = async () => {
    const body = parse();
    if (body === null) return null;
    setBusy("validate");
    try {
      const r = await api.post("/rfp/playbook/validate", body);
      setErrors(r.errors || []);
      setChecked(r.ok ? r : null);
      return r.ok ? body : null;
    } catch (e) {
      setErrors([{ path: "", message: (e as Error).message }]);
      return null;
    } finally {
      setBusy("");
    }
  };

  const save = async () => {
    const body = await validate();
    if (body === null) return;
    setBusy("save");
    try {
      await api.put("/rfp/playbook", body);
      setDirty(false);
      setChecked(null);
      setMessage("Playbook saved.");
      current.reload();
    } catch (e) {
      setErrors([{ path: "", message: (e as Error).message }]);
    } finally {
      setBusy("");
    }
  };

  const load = async (f?: File) => {
    if (!f) return;
    edit(await f.text());
    if (file.current) file.current.value = "";
  };

  if (current.loading && !current.data) return <div className="py-8"><Spinner /></div>;
  if (current.error) return <Alert tone="error">{current.error}</Alert>;
  const shown = checked || current.data;

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card title="Bid playbook (JSON)" actions={
        <>
          {current.data && (current.data.saved ? <Badge tone="success">Saved</Badge> : <Badge tone="warning">Not saved yet: defaults</Badge>)}
          {current.data && <Badge tone={current.data.prompts_on ? "info" : "neutral"}>{current.data.prompts_on ? "Used in AI prompts" : "Not used in AI prompts"}</Badge>}
        </>
      }>
        <p className="mb-2 text-sm text-muted">
          Company facts and rules every RFP AI step follows: capability gaps, OEM qualification facts, mandatory notes and output rules.
          Contact details are never sent to the AI. Set <code>feature_flags.playbook_prompts</code> to <code>true</code> to use it in prompts.
        </p>
        <Textarea rows={28} spellCheck={false} className="font-mono text-xs" value={text} readOnly={!editable}
          onChange={(e) => edit(e.target.value)} aria-label="Bid playbook JSON" />
        <div className="mt-3 flex flex-wrap items-center gap-2">
          {editable && (
            <>
              <input ref={file} type="file" accept=".json,application/json" className="hidden" onChange={(e) => load(e.target.files?.[0])} />
              <Button variant="ghost" onClick={() => file.current?.click()}><Upload size={14} /> Load file</Button>
              <Button onClick={validate} loading={busy === "validate"} disabled={!!busy}><CheckCircle2 size={14} /> Validate</Button>
              <Button variant="primary" onClick={save} loading={busy === "save"} disabled={!!busy || !dirty}>Save</Button>
            </>
          )}
          {!editable && <span className="text-sm text-muted">Only users who can approve RFP answers can change the playbook.</span>}
        </div>
        <div className="mt-3 space-y-2">
          {message && <Alert tone="success">{message}</Alert>}
          {errors.length > 0 && (
            <Alert tone="error">
              <div className="font-semibold">Fix these before saving:</div>
              <ul className="list-disc pl-4">{errors.map((e, i) => <li key={i}>{e.path && <code>{e.path}</code>} {e.message}</li>)}</ul>
            </Alert>
          )}
          {checked && errors.length === 0 && <Alert tone="success">Valid. Check the preview, then save.</Alert>}
        </div>
      </Card>
      <Card title="What the AI sees" actions={shown && <span className="text-xs text-muted">{shown.prefix_chars} of {shown.budget_chars} characters</span>}>
        {shown && shown.warnings.length > 0 && (
          <div className="mb-3"><Alert tone="warning"><ul className="list-disc pl-4">{shown.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul></Alert></div>
        )}
        <p className="mb-2 text-sm text-muted">
          {checked ? "Preview of the JSON on the left (not saved)." : "Saved playbook."} The lowest-priority lines are left out when it is over the limit.
        </p>
        <pre className="max-h-[36rem] overflow-auto whitespace-pre-wrap rounded border border-lightborder bg-mono-100 p-3 text-xs">{shown?.prefix}</pre>
      </Card>
    </div>
  );
}
