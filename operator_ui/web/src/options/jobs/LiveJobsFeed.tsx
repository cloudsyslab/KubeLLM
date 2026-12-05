import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { ChevronDown, PackageCheck, Rocket, Search, ShieldCheck, Wrench } from "lucide-react";
import { Fragment, useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { Link, useSearchParams } from "react-router";
import { api } from "@/api/client";
import type { JobKind, OperatorJob } from "@/api/types";
import { humanize } from "@/lib/cases";
import { duration } from "@/lib/format";
import { groundTruthLabel, verificationAgreement } from "@/lib/verdict";

const POLL_MS = 2_000;
const GAP_MS = 6 * 60 * 60 * 1000;
const labels: Record<JobKind, string> = { readiness: "Preflight", prepare: "Preparation", campaign: "Campaign", publish: "Publication" };
const icons = { readiness: ShieldCheck, prepare: Wrench, campaign: Rocket, publish: PackageCheck };
const active = (job: OperatorJob) => ["queued", "running", "stop_requested"].includes(job.status);
const attention = (job: OperatorJob) => ["failed", "blocked", "interrupted"].includes(job.status);
const ms = (value: string | null | undefined) => value ? Date.parse(value) : NaN;
const time = (value: string | null | undefined) => {
  const n = ms(value);
  return Number.isFinite(n) ? new Date(n).toLocaleString("en-GB", { timeZone: "UTC", year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "—";
};
const clock = (n: number) => new Date(n).toLocaleTimeString("en-GB", { timeZone: "UTC", hour: "2-digit", minute: "2-digit" });
const startOf = (job: OperatorJob) => ms(job.started_at ?? job.created_at);
const endOf = (job: OperatorJob, now: number) => Number.isFinite(ms(job.finished_at)) ? ms(job.finished_at) : active(job) && job.started_at ? Math.max(now, startOf(job)) : startOf(job);
const statusText = (job: OperatorJob) => job.status.replaceAll("_", " ");

type Session = { id: string; jobs: OperatorJob[]; start: number; end: number };
function sessionsOf(jobs: OperatorJob[], now: number): Session[] {
  const sessions: Session[] = [];
  for (const job of [...jobs].sort((a, b) => startOf(a) - startOf(b))) {
    const start = startOf(job), end = endOf(job, now);
    if (!Number.isFinite(start) || !Number.isFinite(end)) continue;
    const last = sessions.at(-1);
    if (last && start - last.end < GAP_MS) {
      last.jobs.push(job);
      last.end = Math.max(last.end, end);
    } else sessions.push({ id: job.id, jobs: [job], start, end });
  }
  return sessions;
}

function JobDetails({ job }: { job: OperatorJob }) {
  const client = useQueryClient();
  const stop = useMutation({ mutationFn: () => api.stopJob(job.id), onSuccess: async () => {
    await Promise.all([client.invalidateQueries({ queryKey: ["operator-jobs"] }), client.invalidateQueries({ queryKey: ["operator-job", job.id] })]);
  } });
  const timeline = [
    { at: job.created_at, label: "Created" },
    ...(job.started_at ? [{ at: job.started_at, label: "Worker started" }] : []),
    ...job.attempts.flatMap((attempt) => [
      ...(attempt.started_at ? [{ at: attempt.started_at, label: `Attempt ${attempt.sequence} started · ${humanize(attempt.case)}` }] : []),
      ...(attempt.finished_at ? [{ at: attempt.finished_at, label: `Attempt ${attempt.sequence} recorded · ${attempt.status}` }] : []),
    ]),
    ...(job.finished_at ? [{ at: job.finished_at, label: `Job ${statusText(job)}` }] : []),
  ].sort((a, b) => ms(a.at) - ms(b.at));
  return <div className="grid gap-4 border-t border-line pt-3 text-[12px] sm:grid-cols-2 sm:gap-x-8">
    <section className="grid content-start gap-2"><h3 className="label">Timeline · UTC</h3>
      <ol className="grid gap-2 border-l border-line pl-3">{timeline.map((entry, i) => <li key={`${entry.at}-${i}`}><span className="num text-fg-3">{time(entry.at)}</span><span className="ml-2 text-fg-2">{entry.label}</span></li>)}</ol>
      {job.result?.reason && <p className="break-words text-warn">{job.result.reason}</p>}
      {job.current_label && <p className="break-words text-fg-2">{job.current_label}</p>}
      <p className="ident break-all text-fg-3">Job {job.id}</p>
      <div className="flex flex-wrap items-center gap-2">
        <Link className="underline underline-offset-2" to={job.kind === "campaign" ? `/execution?job=${encodeURIComponent(job.id)}` : job.kind === "publish" ? "/publish" : "/environment"}>Open {job.kind === "campaign" ? "execution" : job.kind === "publish" ? "publication" : "environment"}</Link>
        {job.kind === "campaign" && active(job) && <button type="button" disabled={stop.isPending || job.status === "stop_requested"} onClick={() => stop.mutate()} className="rounded border border-line-strong px-2 py-1 disabled:opacity-50">{job.status === "stop_requested" ? "Stop requested" : "Stop after current attempt"}</button>}
      </div>
      {stop.error && <p role="alert" className="text-warn">Could not request stop: {stop.error.message}</p>}
    </section>
    <section className="grid content-start gap-2">
      {job.campaign && <><h3 className="label">Campaign plan</h3><p className="text-fg-2">{job.campaign.cases.length} cases · {job.campaign.techniques.join(", ")} · {job.campaign.debug_models.map((model) => model ?? "case default").join(", ")} · {job.campaign.repetitions} repetitions</p><p className="text-fg-3">API {job.campaign.api_model || "case default"} · Verification {job.campaign.verification_model || "case default"}</p></>}
      {job.result?.readiness && <><h3 className="label">Readiness checks · {job.result.readiness.status}</h3><ul className="grid gap-1">{job.result.readiness.checks.map((check) => <li key={check.name} className="border-t border-line pt-1"><span>{check.label} · {check.status}{check.blocking ? " · blocking" : ""}</span>{check.detail && <span className="block break-words text-fg-3">{check.detail}</span>}</li>)}</ul></>}
      {job.result?.preparation?.length ? <><h3 className="label">Preparation actions</h3><ul>{job.result.preparation.map((repair, i) => <li key={`${repair.name}-${i}`} className="border-t border-line py-1">{repair.label} · {repair.status}{repair.message ? ` · ${repair.message}` : ""}</li>)}</ul></> : null}
      {job.kind === "publish" && job.result && <><h3 className="label">Publication receipt</h3>{job.result.branch && <p>Branch · <span className="ident break-all">{job.result.branch}</span></p>}{job.result.remote && <p>Remote · {job.result.remote}</p>}{job.result.commit && <p>Commit · <span className="ident break-all">{job.result.commit}</span></p>}</>}
    </section>
    {job.attempts.length > 0 && <section className="min-w-0 sm:col-span-2"><h3 className="label mb-2">Recorded attempt outcomes</h3><div className="overflow-x-auto"><table className="w-full text-left"><thead className="text-fg-3"><tr>{["#", "Case", "Technique", "Debug model", "Runner", "Ground Truth", "Verification agreement", "Run"].map((label) => <th key={label} className="pr-3 pb-1 font-normal">{label}</th>)}</tr></thead><tbody>{job.attempts.map((attempt) => <tr key={attempt.sequence} className="border-t border-line"><td className="pr-3 py-1.5">{attempt.sequence}</td><td className="pr-3">{humanize(attempt.case)}</td><td className="pr-3">{attempt.technique}</td><td className="pr-3">{attempt.debug_model ?? "Case default"}</td><td className="pr-3">{attempt.status}{attempt.outcome && attempt.outcome !== "recorded" ? ` · ${attempt.outcome}` : ""}</td><td className="pr-3">{groundTruthLabel(attempt)}</td><td className="pr-3">{verificationAgreement(attempt)}</td><td>{attempt.run_ref ? <Link className="underline underline-offset-2" to={`/runs/${encodeURIComponent(attempt.run_ref)}`}>Open run</Link> : "—"}</td></tr>)}</tbody></table></div></section>}
  </div>;
}

function JobEntry({ job, session, now, expanded, onToggle }: { job: OperatorJob; session: Session; now: number; expanded: boolean; onToggle: () => void }) {
  const start = startOf(job), end = endOf(job, now), width = Math.max(session.end - session.start, 1);
  const Icon = icons[job.kind];
  const elapsed = job.started_at ? Math.max(0, (end - start) / 1000) : null;
  return <li id={`job-${job.id}`} className="scroll-mt-28 grid grid-cols-[28px_minmax(0,1fr)] gap-3 md:grid-cols-[28px_minmax(0,1fr)_minmax(180px,30%)]">
    <span className={clsx("grid size-7 place-items-center rounded-full border", attention(job) ? "border-warn/50 text-warn" : active(job) ? "border-accent-line text-accent" : "border-line-strong text-fg-3")}><Icon className="size-3.5" aria-hidden /></span>
    <div className="min-w-0 pb-5"><div className="flex flex-wrap items-center gap-2"><span className="font-medium">{labels[job.kind]}</span><span className={clsx("text-[12px] capitalize", attention(job) ? "text-warn" : active(job) ? "text-accent" : "text-fg-2")}>{statusText(job)}</span><span className="ident text-[11px] text-fg-3">{job.id.slice(0, 8)}</span></div>
      {job.current_label && <p className="mt-1 break-words text-[12.5px] text-fg-2">{job.current_label}</p>}
      <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[12px] text-fg-3"><span>{job.started_at ? duration(elapsed) : "Not started"}</span>{job.total > 0 && <span>{job.current_index} / {job.total} {job.kind === "campaign" ? "attempts" : "checks"}</span>}<button type="button" data-job-toggle aria-expanded={expanded} aria-controls={`details-${job.id}`} onClick={onToggle} className="ml-auto inline-flex items-center gap-1 rounded px-2 py-1 text-fg-2 hover:bg-surface-2">{expanded ? "Hide details" : "Details"}<ChevronDown className={clsx("size-3.5", expanded && "rotate-180")} /></button></div>
      <div className="relative mt-2 h-2 rounded bg-surface-2 md:hidden" aria-label={`Job span: ${clock(start)} to ${clock(end)} UTC`}><span className={clsx("absolute h-2 min-w-[3px] rounded", attention(job) ? "bg-warn" : active(job) ? "bg-accent" : "bg-fg-3")} style={{ left: `${100 * (start - session.start) / width}%`, width: `${100 * Math.max(0, end - start) / width}%` }} /></div>
      {expanded && <div id={`details-${job.id}`} className="mt-2"><JobDetails job={job} /></div>}
    </div>
    <div className="hidden pt-2 md:block"><div className="relative h-3 rounded bg-surface-2"><span className={clsx("absolute h-3 min-w-[3px] rounded", attention(job) ? "bg-warn" : active(job) ? "bg-accent" : "bg-fg-3")} style={{ left: `${100 * (start - session.start) / width}%`, width: `${100 * Math.max(0, end - start) / width}%` }} /></div><p className="num mt-1 text-[10px] text-fg-3">{clock(start)}{end !== start ? `–${clock(end)}` : ""} UTC</p></div>
  </li>;
}

function Gap({ newer, older, session }: { newer: OperatorJob; older: OperatorJob; session: Session }) {
  const hidden = session.jobs.filter((job) => startOf(job) > startOf(older) && startOf(job) < startOf(newer)).length;
  if (hidden) return <li className="mb-3 pl-10 text-[11px] text-fg-3">{hidden} job{hidden === 1 ? "" : "s"} hidden by filters</li>;
  const end = ms(older.finished_at);
  if (!Number.isFinite(end) || !newer.started_at) return null;
  const gap = (startOf(newer) - end) / 1000;
  return <li className={clsx("mb-3 pl-10 text-[11px]", gap < 0 ? "text-warn" : "text-fg-3")}>{gap < 0 ? `Overlaps the earlier job by ${duration(-gap)}` : `${duration(gap)} idle between jobs`}</li>;
}

export default function LiveJobsFeed() {
  const [params, setParams] = useSearchParams();
  const kind = params.get("kind") ?? "all", status = params.get("status") ?? "all", text = params.get("q") ?? "", target = params.get("job");
  const list = useQuery({ queryKey: ["operator-jobs"], queryFn: api.jobs, refetchInterval: POLL_MS, staleTime: 0, retry: 0 });
  const listed = list.data ?? [];
  const targetListed = listed.some((job) => job.id === target);
  const detail = useQuery({ queryKey: ["operator-job", target], queryFn: () => api.job(target!), enabled: Boolean(target && !targetListed), refetchInterval: POLL_MS, retry: 0 });
  const [open, setOpen] = useState<Set<string>>(() => new Set());
  const feed = useRef<HTMLDivElement>(null);
  const lastScrolledTarget = useRef<string | null>(null);
  const jobs = useMemo(() => detail.data && !targetListed ? [detail.data, ...listed] : listed, [detail.data, listed, targetListed]);
  const now = Date.now();
  const sessions = sessionsOf(jobs, now);
  const matches = (job: OperatorJob) => (kind === "all" || job.kind === kind) && (status === "all" || (status === "active" ? active(job) : status === "attention" ? attention(job) : job.status === status)) && (!text.trim() || [job.id, job.kind, job.status, job.current_label ?? "", job.result?.reason ?? "", ...(job.campaign?.debug_models ?? []).filter((value): value is string => Boolean(value))].join(" ").toLowerCase().includes(text.trim().toLowerCase()));
  const patch = (key: string, value: string) => setParams((old) => { const next = new URLSearchParams(old); if (!value || value === "all") next.delete(key); else next.set(key, value); return next; }, { replace: true });
  useEffect(() => { if (target) setOpen((prev) => new Set(prev).add(target)); }, [target]);
  useEffect(() => {
    if (!target) { lastScrolledTarget.current = null; return; }
    if (lastScrolledTarget.current === target) return;
    const element = document.getElementById(`job-${target}`);
    if (element) { element.scrollIntoView({ block: "start" }); lastScrolledTarget.current = target; }
  }, [target, jobs, kind, status, text]);
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.target instanceof HTMLInputElement || event.target instanceof HTMLSelectElement || event.metaKey || event.ctrlKey || event.altKey) return;
    const delta = event.key === "j" ? 1 : event.key === "k" ? -1 : 0;
    if (!delta || !feed.current) return;
    const buttons = [...feed.current.querySelectorAll<HTMLButtonElement>("[data-job-toggle]")];
    const index = buttons.indexOf(document.activeElement as HTMLButtonElement);
    const next = buttons[index < 0 ? 0 : Math.max(0, Math.min(buttons.length - 1, index + delta))];
    if (next) { event.preventDefault(); next.focus(); }
  };
  return <div className="grid gap-5">
    <div className="grid gap-3 rounded-lg border border-line bg-surface p-3">
      <div className="flex flex-wrap gap-2"><label className="flex h-8 min-w-48 flex-1 items-center gap-2 rounded bg-surface-2 px-2"><Search className="size-3.5 text-fg-3" /><input aria-label="Search jobs" placeholder="Search jobs, IDs, models" value={text} onChange={(event) => patch("q", event.target.value)} className="w-full bg-transparent text-[12.5px] outline-none" /></label><select aria-label="Filter jobs by kind" value={kind} onChange={(event) => patch("kind", event.target.value)} className="rounded border border-line bg-bg px-2 text-[12px]"><option value="all">All kinds</option>{Object.entries(labels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select><select aria-label="Filter jobs by status" value={status} onChange={(event) => patch("status", event.target.value)} className="rounded border border-line bg-bg px-2 text-[12px]"><option value="all">Any status</option><option value="active">Active</option><option value="attention">Needs attention</option><option value="completed">Completed</option><option value="stopped">Stopped</option></select></div>
      <div><h2 className="text-[12.5px] font-medium">Sessions</h2><p className="mb-2 text-[12px] text-fg-3">Jobs separated by less than six hours share an axis. Select a session to jump to it.</p><div className="flex gap-2 overflow-x-auto">{sessions.map((session) => <button key={session.id} type="button" disabled={!session.jobs.some(matches)} onClick={() => document.getElementById(`session-${session.id}`)?.scrollIntoView({ block: "start" })} className="min-w-32 rounded border border-line px-2 py-1.5 text-left text-[11px] disabled:opacity-40"><span className="block">{time(new Date(session.start).toISOString())}</span><span className="text-fg-3">{session.jobs.filter(matches).length} of {session.jobs.length} jobs</span></button>)}</div></div>
    </div>
    {list.error && <p role="alert" className="text-[12px] text-warn">Jobs endpoint unavailable{listed.length ? "; showing the last cached response" : ""}: {list.error.message}</p>}
    {list.isLoading && <p className="text-[12px] text-fg-3">Loading operator jobs…</p>}
    {target && !targetListed && detail.error && <p role="alert" className="text-[12px] text-warn">Could not load requested job {target}: {detail.error.message}</p>}
    {target && !targetListed && detail.isLoading && <p className="text-[12px] text-fg-3">Loading requested job…</p>}
    {target && jobs.some((job) => job.id === target && !matches(job)) && <p className="text-[12px] text-warn">The requested job is hidden by the current filters. Clear the filters to view it.</p>}
    <div ref={feed} onKeyDown={onKeyDown} className="grid gap-5">{[...sessions].reverse().map((session) => {
      const visible = [...session.jobs].reverse().filter(matches); if (!visible.length) return null;
      const span = Math.max(1, session.end - session.start);
      return <section id={`session-${session.id}`} key={session.id} className="scroll-mt-24"><header className="mb-3 grid gap-2 border-b border-line pb-2"><div className="flex flex-wrap items-baseline gap-2"><h2 className="text-[13px] font-medium">{time(new Date(session.start).toISOString())} UTC</h2><span className="text-[12px] text-fg-3">{visible.length} of {session.jobs.length} jobs · through {time(new Date(session.end).toISOString())}</span></div><div className="relative h-3 rounded bg-surface-2" aria-label="Job spans on the session's shared time axis">{session.jobs.filter((job) => job.started_at).map((job) => <span key={job.id} className={clsx("absolute h-3 min-w-[3px] rounded", attention(job) ? "bg-warn" : active(job) ? "bg-accent" : "bg-fg-3")} style={{ left: `${100 * (startOf(job) - session.start) / span}%`, width: `${100 * Math.max(0, endOf(job, now) - startOf(job)) / span}%` }} />)}</div><div className="num flex justify-between text-[10px] text-fg-3"><span>{clock(session.start)} UTC</span><span>{clock(session.end)} UTC</span></div></header><ol>{visible.map((job, index) => <Fragment key={job.id}><JobEntry job={job} session={session} now={now} expanded={open.has(job.id)} onToggle={() => setOpen((prev) => { const next = new Set(prev); if (next.has(job.id)) next.delete(job.id); else next.add(job.id); return next; })} />{visible[index + 1] && <Gap newer={job} older={visible[index + 1]} session={session} />}</Fragment>)}</ol></section>;
    })}</div>
    {!list.isLoading && !jobs.some(matches) && <p className="rounded border border-line p-8 text-center text-[13px] text-fg-3">No jobs match these filters.</p>}
    <p className="text-[11.5px] text-fg-3">Times in UTC. The feed shows the latest 30 jobs plus any directly requested job. Press j / k to move between job details.</p>
  </div>;
}
