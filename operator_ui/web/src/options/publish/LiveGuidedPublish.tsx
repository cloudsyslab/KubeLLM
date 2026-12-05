import clsx from "clsx";
import { Check } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router";
import { api } from "@/api/client";
import type { OperatorJob, PublishPreview } from "@/api/types";
import { Button, Tag } from "@/components/ui";
import { checkedContent, previewIsValid } from "./review";

const ACTIVE = new Set(["queued", "running", "stop_requested"]);
const LABELS = ["Prepare a preview", "Review the export", "Publish", "Done"];

function targetLabel(preview: PublishPreview): string | null {
  const target = preview.target;
  if (typeof target === "string") return target.trim() || null;
  if (!target) return null;
  if (target.display) return target.display;
  // A remote and branch are required to show the actual push destination.
  if (!target.remote || !(target.branch ?? preview.branch)) return null;
  const location = `${target.remote}/${target.branch ?? preview.branch}`;
  const base = target.base_branch ? `based on ${target.base_branch}${target.base_sha ? ` @ ${target.base_sha}` : ""}` : "";
  return [location, base, target.worktree_path && `worktree ${target.worktree_path}`].filter(Boolean).join(" · ");
}

function Step({ index, current, children, summary, edit }: { index: number; current: number; children: ReactNode; summary?: ReactNode; edit?: () => void }) {
  const state = index === current ? "active" : index < current ? "done" : "todo";
  return <li className="relative grid grid-cols-[24px_minmax(0,1fr)] gap-x-4" aria-current={state === "active" ? "step" : undefined}>
    {index < LABELS.length - 1 && <span aria-hidden className="absolute top-7 bottom-0 left-[11.5px] w-px bg-line-strong" />}
    <span aria-hidden className={clsx("relative z-[1] grid size-6 place-items-center rounded-full font-mono text-[11px]", state === "active" ? "bg-accent text-accent-ink" : "border border-line-strong bg-surface text-fg-3")}>
      {state === "done" ? <Check className="size-3" /> : index + 1}
    </span>
    <div className={clsx("min-w-0", index < LABELS.length - 1 && "pb-7")}>
      <div className="flex min-h-6 items-center justify-between gap-2"><h3 id={`live-publish-step-${index}`} tabIndex={-1} className={clsx("text-[14px] font-medium outline-none", state === "todo" && "text-fg-3")}>{LABELS[index]}</h3>
        {state === "done" && edit && <button type="button" onClick={edit} className="text-[12.5px] text-fg-3 hover:text-fg">Edit<span className="sr-only"> {LABELS[index]}</span></button>}</div>
      {state === "done" && summary && <div className="mt-1 text-[12.5px] text-fg-2">{summary}</div>}
      {state === "active" && <section aria-labelledby={`live-publish-step-${index}`} className="mt-3">{children}</section>}
    </div>
  </li>;
}

function Receipt({ preview, target }: { preview?: PublishPreview; target: string | null }) {
  const lines: [string, string][] = preview ? [
    ["Recorded attempts", `${preview.attempts_recorded ?? "—"} / ${preview.attempts_planned ?? "—"}`],
    ["Ground Truth passed", `${preview.ground_truth_passed ?? "—"} / ${preview.ground_truth_known ?? "—"}`],
    ["Verification agreement", `${preview.verifier_agrees ?? "—"} / ${preview.verifier_comparable ?? "—"}`],
    ["Excluded attempts", String(preview.attempts_excluded ?? "—")],
    ["Unstarted attempts", String(preview.attempts_unstarted ?? "—")],
    ["Paths", String(preview.files.length)],
  ] : [];
  return <aside className="rounded-lg border border-line bg-surface p-5" aria-label="Sanitized export receipt">
    <div className="label">Sanitized export receipt</div>
    {!preview ? <p className="mt-2 text-[12.5px] text-fg-3">Prepare a preview to see the actual results, destination, and files.</p> : <>
      <p className="ident mt-2 break-all text-[12px]">Campaign {preview.campaign_job_id}</p>
      <dl className="mt-3 grid gap-1">{lines.map(([label, value]) => <div key={label} className="flex justify-between gap-3 text-[12.5px]"><dt className="text-fg-3">{label}</dt><dd className="num">{value}</dd></div>)}</dl>
      <div className="mt-4 border-t border-dashed border-line pt-3"><div className="label">Push destination</div><p className="ident mt-1 break-all text-[12px]">{target ?? "Unavailable"}</p></div>
      <p className="mt-3 text-[11.5px] text-fg-3">Preview expires {preview.expires_at && !Number.isNaN(Date.parse(preview.expires_at)) ? new Date(preview.expires_at).toLocaleString() : "at an unknown time"}.</p>
    </>}
  </aside>;
}

export default function LiveGuidedPublish() {
  const [params] = useSearchParams();
  const [jobId, setJobId] = useState(params.get("job") ?? "");
  const [current, setCurrent] = useState(0);
  const [preview, setPreview] = useState<PublishPreview>();
  const [preparing, setPreparing] = useState(false);
  const [error, setError] = useState("");
  const [files, setFiles] = useState<Record<string, string>>({});
  const [fileErrors, setFileErrors] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState<string[]>([]);
  const [reviewed, setReviewed] = useState<string[]>([]);
  const [targetReviewed, setTargetReviewed] = useState(false);
  const [publishId, setPublishId] = useState("");
  const [sending, setSending] = useState(false);
  const [now, setNow] = useState(Date.now());
  const generation = useRef(0);
  const jobs = useQuery({ queryKey: ["operator-jobs"], queryFn: api.jobs, refetchInterval: 1500, retry: 0 });
  const selectedQuery = useQuery({ queryKey: ["operator-job", jobId], queryFn: () => api.job(jobId), enabled: Boolean(jobId), retry: 0 });
  const publishQuery = useQuery({ queryKey: ["operator-job", publishId], queryFn: () => api.job(publishId), enabled: Boolean(publishId), refetchInterval: (query) => query.state.data && !ACTIVE.has(query.state.data.status) ? false : 1500, retry: 0 });
  const campaigns = (jobs.data ?? []).filter((job) => job.kind === "campaign" && !ACTIVE.has(job.status));
  const selected = selectedQuery.data;
  const canPrepare = selected?.kind === "campaign" && !ACTIVE.has(selected.status);
  const target = preview ? targetLabel(preview) : null;
  const expired = !previewIsValid(preview?.expires_at, now);
  const allReviewed = Boolean(preview?.files.length && target && targetReviewed && preview.files.every((file) => reviewed.includes(file.path)));
  const publishJob: OperatorJob | undefined = publishQuery.data;

  useEffect(() => { const timer = window.setInterval(() => setNow(Date.now()), 1000); return () => window.clearInterval(timer); }, []);
  useEffect(() => { if (publishJob && !ACTIVE.has(publishJob.status)) setCurrent(3); }, [publishJob]);
  const go = (index: number) => { setCurrent(index); window.requestAnimationFrame(() => document.getElementById(`live-publish-step-${index}`)?.focus({ preventScroll: true })); };
  const clearReview = () => { setPreview(undefined); setFiles({}); setFileErrors({}); setLoading([]); setReviewed([]); setTargetReviewed(false); setError(""); };
  const chooseJob = (id: string) => { generation.current += 1; setJobId(id); clearReview(); setPublishId(""); };
  const prepare = async () => {
    if (!canPrepare || preparing) return;
    const request = ++generation.current;
    clearReview(); go(0); setPreparing(true); setNow(Date.now());
    try {
      const result = await api.publishPreview(jobId);
      if (request !== generation.current) return;
      if (result.campaign_job_id !== jobId) throw new Error("The preview belongs to a different campaign.");
      setPreview(result); go(1);
    } catch (cause) { if (request === generation.current) setError(cause instanceof Error ? cause.message : "Preview unavailable."); }
    finally { if (request === generation.current) setPreparing(false); }
  };
  const loadFile = async (path: string, hash?: string) => {
    if (!preview || loading.includes(path)) return;
    const request = generation.current;
    setLoading((items) => [...items, path]); setFileErrors((items) => ({ ...items, [path]: "" }));
    try {
      const result = await api.publishPreviewFile(jobId, path);
      if (result.path !== path) throw new Error("The server returned a different file.");
      const content = await checkedContent(result.content, hash);
      if (request === generation.current) setFiles((items) => ({ ...items, [path]: content }));
    } catch (cause) { if (request === generation.current) setFileErrors((items) => ({ ...items, [path]: cause instanceof Error ? cause.message : "File unavailable." })); }
    finally { if (request === generation.current) setLoading((items) => items.filter((item) => item !== path)); }
  };
  const send = async () => {
    // Check wall time again at the click, not just the last timer tick.
    if (!preview || !allReviewed || !previewIsValid(preview.expires_at, Date.now()) || sending || publishId) return;
    setSending(true); setError("");
    try { const job = await api.publish(jobId, preview.preview_token); setPublishId(job.id); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Publication request failed."); }
    finally { setSending(false); }
  };
  const notice = (text: string) => <p role="alert" className="rounded-md border border-warn/40 bg-warn-soft p-3 text-[12.5px] text-warn">{text}</p>;
  const expiryNotice = expired && preview ? notice("This preview has expired or has no valid expiry. Prepare a fresh preview and review it again.") : null;
  return <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1fr)_340px]">
    <div className="min-w-0 rounded-lg border border-line bg-surface px-4 py-5 sm:px-6"><ol aria-label="Publication steps">
      <Step index={0} current={current} summary={preview ? `Campaign ${preview.campaign_job_id} · ${preview.files.length} paths` : undefined} edit={!publishId && !sending ? () => go(0) : undefined}>
        <div className="grid gap-3"><p className="text-[13px] text-fg-2">Prepare a private sanitized export to inspect its exact contents and push destination.</p>
          <label className="grid gap-1 text-[12px] text-fg-2">Ended campaign<select className="h-8 rounded border border-line bg-bg px-2 text-fg" value={jobId} disabled={preparing || sending || Boolean(publishId)} onChange={(event) => chooseJob(event.target.value)}><option value="">Choose a campaign</option>{jobId && !campaigns.some((job) => job.id === jobId) && <option value={jobId}>{jobId} · {selected?.status ?? "loading"}</option>}{campaigns.map((job) => <option key={job.id} value={job.id}>{job.id.slice(0, 8)} · {job.current_index}/{job.total} attempts · {job.status}</option>)}</select></label>
          {jobs.isError && notice(`Campaign list unavailable: ${jobs.error.message}`)}
          {jobs.isLoading && <p role="status" className="text-[12px] text-fg-3">Loading campaign jobs…</p>}
          {!jobs.isLoading && !jobs.isError && !campaigns.length && !jobId && <p className="text-[12px] text-fg-3">No ended campaigns are available.</p>}
          {selectedQuery.isError && notice(`Campaign unavailable: ${selectedQuery.error.message}`)}
          {selected && !canPrepare && notice("Choose an ended campaign to prepare an export.")}
          <div><Button variant="primary" disabled={!canPrepare || preparing || sending} onClick={() => void prepare()}>{preparing ? "Preparing preview…" : "Prepare preview"}</Button></div>
          {error && notice(error)}
        </div>
      </Step>
      <Step index={1} current={current} summary={`${reviewed.length} files reviewed · destination acknowledged`} edit={!publishId && !sending ? () => go(1) : undefined}>
        {preview && <div className="grid gap-4"><div className="xl:hidden"><Receipt preview={preview} target={target} /></div>
          <p className="text-[13px] text-fg-2">Review the receipt and destination, then load and confirm the exact contents of every file. Files are checked against the preview hashes.</p>
          {!target && notice("The preview did not identify a push destination. Publishing is disabled.")}
          {!preview.files.length && notice("The preview returned no files to review.")}
          <div className="grid gap-2">{preview.files.map((file) => <article key={file.path} className="grid gap-2 rounded-md border border-line p-3"><div className="flex flex-wrap items-center justify-between gap-2"><span className="ident min-w-0 break-all text-[12px]">{file.path}</span><Button size="sm" disabled={Object.hasOwn(files, file.path) || loading.includes(file.path)} onClick={() => void loadFile(file.path, file.sha256)}>{loading.includes(file.path) ? "Loading…" : Object.hasOwn(files, file.path) ? "Content loaded" : "Load exact content"}</Button></div>
            <span className="ident break-all text-[10.5px] text-fg-3">{file.bytes == null ? "Size unavailable" : `${file.bytes} bytes`} · SHA-256 {file.sha256 ?? "unavailable"}</span>
            {fileErrors[file.path] && notice(fileErrors[file.path])}
            {Object.hasOwn(files, file.path) && <><pre className="max-h-80 overflow-auto whitespace-pre-wrap break-words rounded border border-line bg-bg p-3 text-[11.5px]">{files[file.path]}</pre><label className="flex items-start gap-2 text-[12px] text-fg-2"><input type="checkbox" checked={reviewed.includes(file.path)} onChange={(event) => setReviewed((items) => event.target.checked ? [...new Set([...items, file.path])] : items.filter((item) => item !== file.path))} />I reviewed this file’s exact preview content.</label></>}
          </article>)}</div>
          <label className="flex items-start gap-2 border-t border-line pt-3 text-[12.5px] text-fg-2"><input type="checkbox" checked={targetReviewed} onChange={(event) => setTargetReviewed(event.target.checked)} />I reviewed the results summary and push destination.</label>
          {expiryNotice}<div className="flex flex-wrap gap-2"><Button variant="primary" disabled={!allReviewed || expired} onClick={() => go(2)}>Continue to publish</Button>{expired && <Button disabled={preparing} onClick={() => void prepare()}>Prepare a fresh preview</Button>}</div>
          {error && notice(error)}
        </div>}
      </Step>
      <Step index={2} current={current} summary={publishId ? `Publication job ${publishId}` : undefined}>
        {preview && <div className="grid gap-4"><p className="text-[13px] leading-relaxed text-fg-2">Publishing commits the {preview.files.length} reviewed paths and pushes the commit to <span className="ident break-all text-fg">{target ?? "an unavailable destination"}</span>. The backend rechecks the preview token, files, and Git target before proceeding.</p>
          {expiryNotice}{error && notice(error)}
          {!publishId ? <div className="flex flex-wrap gap-2"><Button variant="primary" disabled={!allReviewed || expired || sending} onClick={() => void send()}>{sending ? "Starting publication…" : "Publish reviewed export"}</Button><Button variant="ghost" disabled={sending} onClick={() => go(1)}>Back to review</Button>{expired && <Button disabled={preparing} onClick={() => void prepare()}>Prepare a fresh preview</Button>}</div> : <div className="grid gap-2"><Tag>Publication {publishJob?.status ?? "accepted"}</Tag><p role="status" className="text-[12.5px] text-fg-2">{publishJob?.current_label ?? "Waiting for the publication job…"}</p>{publishQuery.isError && notice(`Publication status unavailable: ${publishQuery.error.message}`)}<Link className="text-[12px] underline" to={`/jobs?job=${encodeURIComponent(publishId)}`}>Open publication job</Link></div>}
        </div>}
      </Step>
      <Step index={3} current={current}>
        <div className="grid gap-3"><Tag tone={publishJob?.status === "completed" ? "accent" : "warn"}>{publishJob?.status === "completed" ? "Published" : `Publication ${publishJob?.status ?? "unknown"}`}</Tag>
          <p className="text-[13px] text-fg-2">{publishJob?.current_label ?? "Publication status unavailable."}</p>
          {publishJob?.result?.remote && <p className="ident break-all text-[12px]">Remote: {publishJob.result.remote}</p>}{publishJob?.result?.branch && <p className="ident break-all text-[12px]">Branch: {publishJob.result.branch}</p>}{publishJob?.result?.commit && <p className="ident break-all text-[12px]">Commit: {publishJob.result.commit}</p>}
          <Link className="text-[12px] underline" to={`/jobs?job=${encodeURIComponent(publishId)}`}>Open publication job</Link>
        </div>
      </Step>
    </ol></div>
    <div className="hidden xl:sticky xl:top-[72px] xl:block"><Receipt preview={preview} target={target} /></div>
  </div>;
}
