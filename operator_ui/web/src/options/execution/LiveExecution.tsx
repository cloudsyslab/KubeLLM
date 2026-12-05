import clsx from "clsx";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { api } from "@/api/client";
import type { EventPhase, JobEvent, OperatorJob } from "@/api/types";
import { Button, Segmented, Tag } from "@/components/ui";
import { humanize } from "@/lib/cases";
import { duration } from "@/lib/format";
import { groundTruthLabel, verificationAgreement } from "@/lib/verdict";
import { attemptLook } from "./shared";
import { cellState, plannedAttempt, teardownSummary } from "./live-model";

const POLL_MS = 1500;
const ACTIVE = new Set(["queued", "running", "stop_requested"]);
const PHASES: { key: EventPhase; label: string; story: string }[] = [
  { key: "setup", label: "Setup", story: "Fixture and setup" },
  { key: "knowledge", label: "Knowledge", story: "Plan" },
  { key: "debug", label: "Debug", story: "Agent ran" },
  { key: "verify", label: "Verification", story: "Verifier" },
  { key: "truth", label: "Ground Truth", story: "Ground Truth" },
  { key: "teardown", label: "Teardown", story: "Teardown" },
];
type Scope = "phase" | "attempt" | "campaign";

// Batch replay to animation frames, and retain the last processed ID across
// reconnects. Fetch exposes a clean end-of-stream separately from a network
// failure, so a failed terminal replay is never mistaken for a complete one.
function useEvents(job: OperatorJob) {
  const [events, setEvents] = useState<JobEvent[]>([]);
  const [stream, setStream] = useState<"connecting" | "connected" | "ended" | "reconnecting">("connecting");
  const terminal = useRef(!ACTIVE.has(job.status));
  terminal.current = !ACTIVE.has(job.status);
  useEffect(() => {
    let cancelled = false;
    let cursor = 0;
    let pending: JobEvent[] = [];
    let frame: number | undefined;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const abort = new AbortController();
    setEvents([]);
    setStream("connecting");
    const flush = () => {
      frame = undefined;
      const batch = pending;
      pending = [];
      if (batch.length) setEvents((old) => [...old, ...batch]);
    };
    const wait = () => new Promise<void>((resolve) => { timer = setTimeout(resolve, 1500); });
    const read = async () => {
      while (!cancelled) {
        try {
          const response = await fetch(`/api/jobs/${encodeURIComponent(job.id)}/events`, {
            credentials: "same-origin", signal: abort.signal,
            headers: cursor ? { "Last-Event-ID": String(cursor) } : {},
          });
          if (!response.ok || !response.body) throw new Error("Event stream unavailable");
          if (cancelled) break;
          setStream("connected");
          const reader = response.body.getReader();
          const decoder = new TextDecoder();
          let buffer = "";
          let data: string[] = [];
          let id = "";
          const consume = (line: string) => {
            if (line.endsWith("\r")) line = line.slice(0, -1);
            if (!line) {
              if (data.length) {
                const event = JSON.parse(data.join("\n")) as JobEvent;
                const eventId = Number(id);
                if (!Number.isSafeInteger(eventId) || eventId !== event.id || eventId <= 0) throw new Error("Invalid event ID");
                if (eventId > cursor) {
                  cursor = eventId;
                  pending.push(event);
                  if (frame === undefined) frame = requestAnimationFrame(flush);
                }
              }
              data = []; id = "";
            } else if (line.startsWith("data:")) data.push(line.slice(5).replace(/^ /, ""));
            else if (line.startsWith("id:")) id = line.slice(3).trim();
          };
          try {
          while (!cancelled) {
            const chunk = await reader.read();
            buffer += decoder.decode(chunk.value, { stream: !chunk.done });
            let newline: number;
            while ((newline = buffer.indexOf("\n")) !== -1) { consume(buffer.slice(0, newline)); buffer = buffer.slice(newline + 1); }
            if (chunk.done) {
              if (buffer.trim() || data.length) throw new Error("Incomplete event stream");
              break;
            }
          }
          } finally { void reader.cancel().catch(() => undefined); }
          if (cancelled) break;
          if (terminal.current) { setStream("ended"); return; }
        } catch {
          if (cancelled) break;
        }
        setStream("reconnecting");
        await wait();
      }
    };
    void read();
    return () => { cancelled = true; abort.abort(); if (timer) clearTimeout(timer); if (frame !== undefined) cancelAnimationFrame(frame); };
  }, [job.id]);
  return { events, stream };
}

function ExecutionJob({ job, detailError }: { job: OperatorJob; detailError?: string }) {
  const client = useQueryClient();
  const { events, stream } = useEvents(job);
  const [selected, setSelected] = useState<number | null>(null);
  const [selectedPhase, setSelectedPhase] = useState<EventPhase | null>(null);
  const [scope, setScope] = useState<Scope>("phase");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(0);
  const [eventPage, setEventPage] = useState<number | null>(null);
  const stop = useMutation({ mutationFn: () => api.stopJob(job.id), onSuccess: () => { void client.invalidateQueries({ queryKey: ["operator-job", job.id] }); void client.invalidateQueries({ queryKey: ["operator-jobs"] }); } });
  const active = ACTIVE.has(job.status);
  const attempts = useMemo(() => new Map((job.attempts ?? []).map((item) => [item.sequence - 1, item])), [job.attempts]);
  const byAttempt = useMemo(() => {
    const result = new Map<number, JobEvent[]>();
    for (const event of events) { const bucket = result.get(event.attempt); if (bucket) bucket.push(event); else result.set(event.attempt, [event]); }
    return result;
  }, [events]);
  const started = useMemo(() => new Set(events.filter((event) => event.source === "runner" && event.text.startsWith(`Attempt ${event.attempt + 1} started ·`)).map((event) => event.attempt)), [events]);
  const latestStarted = [...started].reduce((max, index) => Math.max(max, index), -1);
  const latest = [...attempts.keys()].reduce((max, index) => Math.max(max, index), Math.max(0, latestStarted));
  const focus = selected ?? latest;
  const record = attempts.get(focus);
  const plan = plannedAttempt(job, focus) ?? (record ? { index: focus, caseId: record.case, model: record.debug_model, technique: record.technique, repetition: record.repetition } : undefined);
  const focusEvents = byAttempt.get(focus) ?? [];
  const defaultPhase = focusEvents.at(-1)?.phase ?? "setup";
  const phase = selectedPhase ?? defaultPhase;
  const filtered = useMemo(() => {
    const pool = scope === "campaign" ? events : scope === "attempt" ? focusEvents : focusEvents.filter((event) => event.phase === phase);
    const q = search.trim().toLowerCase();
    return q ? pool.filter((event) => event.text.toLowerCase().includes(q)) : pool;
  }, [events, focusEvents, scope, phase, search]);
  const c = job.campaign;
  const rowCount = c ? c.debug_models.length * c.techniques.length * c.repetitions : 0;
  const hasPlan = Boolean(c && rowCount > 0 && c.cases.length > 0);
  const pageSize = 20;
  const pages = Math.max(1, Math.ceil(rowCount / pageSize));
  const safePage = Math.min(page, pages - 1);
  useEffect(() => { if (selected === null && rowCount > 0) setPage(Math.floor((latest % rowCount) / pageSize)); }, [latest, rowCount, selected]);
  const maxIndex = Math.max(0, job.total - 1);
  const eventPageSize = 200;
  const eventPages = Math.max(1, Math.ceil(filtered.length / eventPageSize));
  const visibleEventPage = eventPage === null ? eventPages - 1 : Math.min(eventPage, eventPages - 1);
  const pick = (index: number) => { setSelected(index); setSelectedPhase(null); setScope("phase"); setEventPage(null); };
  return <div className="grid gap-4">
    <section className="grid gap-3 rounded-lg border border-line bg-surface p-4">
      <div className="flex flex-wrap items-center gap-3"><div className="mr-auto"><div className="label">Campaign · serial</div><h2 className="mt-1 text-[16px] font-medium">Campaign <span className="ident">{job.id.slice(0, 8)}</span></h2></div><Tag tone={job.status === "failed" || job.status === "blocked" || job.status === "interrupted" ? "warn" : "neutral"}>{job.status.replaceAll("_", " ")}</Tag><span className="num text-[13px]">{job.current_index} / {job.total} attempts</span><Tag tone={stream === "reconnecting" ? "warn" : "neutral"}>{stream === "ended" ? "Stream ended" : stream === "connected" ? "Stream connected" : stream === "connecting" ? "Connecting" : "Reconnecting"}</Tag>{active && <Button disabled={stop.isPending || job.status === "stop_requested"} onClick={() => stop.mutate()}>Stop after current attempt</Button>}</div>
      {job.current_label && <p className="text-[12.5px] text-fg-2">{job.current_label}</p>}
      {job.result?.reason && <p className="text-[12.5px] text-warn">{job.result.reason}</p>}
      {detailError && <p role="alert" className="text-[12.5px] text-warn">Latest detail unavailable; showing the last sample: {detailError}</p>}
      {stop.error && <p role="alert" className="text-[12.5px] text-warn">{stop.error.message}</p>}
      {job.total > 0 && <div className="h-1.5 overflow-hidden rounded bg-surface-3" role="progressbar" aria-label="Completed attempts" aria-valuenow={job.current_index} aria-valuemin={0} aria-valuemax={job.total}><div className="h-full bg-accent" style={{ width: `${Math.min(100, job.current_index / job.total * 100)}%` }} /></div>}
      {hasPlan && c ? <>
        <div className="overflow-x-auto"><table className="w-full min-w-[600px] border-separate border-spacing-[3px] text-[12px]"><thead><tr><th className="min-w-[190px] text-left font-normal text-fg-3">Model · technique · repetition</th>{c.cases.map((caseId, i) => <th key={`${caseId}-${i}`} scope="col" className="min-w-[90px] max-w-[180px] truncate text-left font-normal text-fg-2" title={caseId}>{humanize(caseId)}</th>)}</tr></thead><tbody>{Array.from({ length: Math.min(pageSize, rowCount - safePage * pageSize) }, (_, offset) => {
          const row = safePage * pageSize + offset;
          const model = c.debug_models[Math.floor(row / (c.techniques.length * c.repetitions))];
          const technique = c.techniques[Math.floor((row % (c.techniques.length * c.repetitions)) / c.repetitions)];
          const repetition = row % c.repetitions + 1;
          return <tr key={row}><th scope="row" className="max-w-[230px] pr-2 text-left font-normal"><span className="ident block truncate" title={model ?? "Case default"}>{model ?? "Case default"}</span><span className="text-[11px] text-fg-3">{technique} · rep {repetition}</span></th>{c.cases.map((caseId, col) => {
            const index = col * rowCount + row;
            const itemEvents = byAttempt.get(index) ?? [];
            const state = cellState(attempts.get(index), started.has(index), active && index === latestStarted, itemEvents.some((event) => event.level === "error"));
            const look = attemptLook(state);
            return <td key={`${caseId}-${col}`}><button type="button" onClick={() => pick(index)} aria-pressed={focus === index} aria-label={`Attempt ${index + 1}, ${caseId}, ${model ?? "case default"}, ${technique}, repetition ${repetition}: ${look.word}`} className={clsx("h-9 w-full rounded-[4px] text-[11px]", look.className, focus === index && "ring-2 ring-fg ring-offset-1 ring-offset-surface", state === "pass" && "text-bg", state === "fail" && "text-bad", state === "error" && "text-warn")}>{state === "pending" ? index + 1 : look.word}</button></td>;
          })}</tr>;
        })}</tbody></table></div>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-[11.5px] text-fg-3">{(["pass", "fail", "unknown", "running", "pending", "error"] as const).map((state) => <span key={state} className="inline-flex items-center gap-1.5"><span className={clsx("size-2.5 rounded-[2px]", attemptLook(state).className, "motion-safe:animate-none")} />{attemptLook(state).word}</span>)}{pages > 1 && <span className="ml-auto inline-flex items-center gap-2"><button type="button" disabled={safePage === 0} onClick={() => setPage(safePage - 1)} className="disabled:opacity-40">Previous</button><span>Rows {safePage * pageSize + 1}–{Math.min(rowCount, (safePage + 1) * pageSize)} of {rowCount}</span><button type="button" disabled={safePage + 1 >= pages} onClick={() => setPage(safePage + 1)} className="disabled:opacity-40">Next</button></span>}</div>
      </> : <p className="text-[12.5px] text-fg-3">Campaign plan is unavailable. Recorded attempts remain accessible below.</p>}
      {!hasPlan && job.attempts.length > 0 && <div className="flex flex-wrap gap-2">{job.attempts.map((item) => <Button key={item.sequence} size="sm" onClick={() => pick(item.sequence - 1)}>Attempt {item.sequence}</Button>)}</div>}
    </section>
    {(plan || focusEvents.length > 0) && focus <= maxIndex ? <section className="min-w-0 rounded-lg border border-line bg-surface" aria-label={`Attempt ${focus + 1}`}>
      <header className="flex flex-wrap items-center gap-3 border-b border-line px-4 py-3"><div className="mr-auto"><h2 className="text-[13.5px] font-medium">Attempt {focus + 1}{plan ? ` · ${humanize(plan.caseId)}` : ""}</h2>{plan && <p className="ident text-[12px] text-fg-3">{plan.model ?? "Case default"} · {plan.technique} · repetition {plan.repetition}</p>}</div>{record && <Tag tone={record.status === "RUNNER_ERROR" ? "warn" : "neutral"}>Runner · {record.status}</Tag>}{selected !== null && <Button size="sm" onClick={() => { setSelected(null); setSelectedPhase(null); }}>Follow latest</Button>}</header>
      <div className="grid xl:grid-cols-2"><div className="min-w-0 border-b border-line xl:border-r xl:border-b-0"><div className="label px-4 pt-3">Story</div><ol>{PHASES.map((meta) => {
        const phaseEvents = focusEvents.filter((event) => event.phase === meta.key);
        const last = phaseEvents.at(-1);
        let content = last?.text ?? "No event recorded.";
        if (meta.key === "debug") { const commands = phaseEvents.filter((event) => event.level === "command"); if (commands.length) content = commands.map((event) => event.text).join("\n"); }
        if (meta.key === "verify" && record) content = `Verifier: ${record.verified === true ? "Pass" : record.verified === false ? "Fail" : "Unknown"} · Agreement with Ground Truth: ${verificationAgreement(record)}.`;
        if (meta.key === "truth" && record) content = `Ground Truth: ${groundTruthLabel(record)}${record.ground_truth_configured === false ? " · not configured" : ""}.`;
        if (meta.key === "teardown") content = teardownSummary(phaseEvents);
        return <li key={meta.key} className={clsx("grid gap-1 border-b border-line px-4 py-2.5 last:border-b-0 sm:grid-cols-[140px_minmax(0,1fr)]", phase === meta.key && "bg-surface-2/70")}><button type="button" aria-pressed={phase === meta.key} onClick={() => { setSelectedPhase(meta.key); setScope("phase"); }} className="text-left text-[13px] text-fg hover:underline">{meta.story}<span className="block font-mono text-[11px] text-fg-3">{phaseEvents.length} events</span></button><span className="min-w-0 whitespace-pre-wrap break-words text-[12.5px] text-fg-2">{content}</span></li>;
      })}</ol></div><div className="grid min-w-0 content-start gap-3 p-4 pt-3"><div className="label">Trace</div><div role="group" aria-label="Observed phases" className="grid gap-1">{PHASES.map((meta) => { const phaseEvents = focusEvents.filter((event) => event.phase === meta.key); const first = phaseEvents[0]; const last = phaseEvents.at(-1); const span = focusEvents.length > 1 ? Math.max(0.001, focusEvents.at(-1)!.t - focusEvents[0].t) : 1; const left = first ? (first.t - focusEvents[0].t) / span * 100 : 0; const width = first && last ? Math.min(100 - left, Math.max(1, (last.t - first.t) / span * 100)) : 0; return <button key={meta.key} type="button" aria-pressed={phase === meta.key} onClick={() => { setSelectedPhase(meta.key); setScope("phase"); }} className={clsx("grid grid-cols-[95px_minmax(0,1fr)_55px] items-center gap-2 rounded px-1.5 py-1 text-left text-[12px]", phase === meta.key && "bg-surface-2")}><span>{meta.label}</span><span className="relative h-2 rounded bg-surface-3"><span className="absolute inset-y-0 rounded bg-accent" style={{ left: `${left}%`, width: `${width}%` }} /></span><span className="num text-right text-fg-3">{first && last ? duration(last.t - first.t) : "—"}</span></button>; })}</div><p className="text-[11px] text-fg-3">Bars show the first and last recorded event in each phase on the attempt timeline; they do not measure total phase duration.</p>
      <div className="min-w-0 rounded-md border border-line"><div className="flex flex-wrap gap-2 border-b border-line p-2"><Segmented label="Output scope" value={scope} onChange={(next) => { setScope(next); setEventPage(null); }} options={[{ value: "phase", label: "Phase" }, { value: "attempt", label: "Attempt" }, { value: "campaign", label: "Campaign" }]} /><input aria-label="Search events" value={search} onChange={(event) => { setSearch(event.target.value); setEventPage(null); }} placeholder="Search events" className="h-8 min-w-[140px] flex-1 rounded border border-line bg-bg px-2 text-[12px]" /></div><div className="border-b border-line px-3 py-1.5 text-[11.5px] text-fg-3">{filtered.length} events · sanitized runner progress{eventPages > 1 && <span className="ml-3 inline-flex gap-2"><button type="button" disabled={visibleEventPage === 0} onClick={() => setEventPage(visibleEventPage - 1)} className="disabled:opacity-40">Previous</button><span>Page {visibleEventPage + 1} of {eventPages}</span><button type="button" disabled={visibleEventPage + 1 >= eventPages} onClick={() => setEventPage(visibleEventPage + 1)} className="disabled:opacity-40">Next</button>{eventPage !== null && <button type="button" onClick={() => setEventPage(null)}>Latest</button>}</span>}</div><div className="max-h-[360px] overflow-auto px-3 py-2" role="log" aria-label="Recorded events">{filtered.length ? filtered.slice(visibleEventPage * eventPageSize, (visibleEventPage + 1) * eventPageSize).map((event) => <div key={event.id} className="grid grid-cols-[48px_minmax(0,1fr)] gap-2 py-0.5 font-mono text-[11.5px]"><span className="num text-fg-3">{duration(event.t)}</span><span className={clsx("break-words", event.level === "error" || event.level === "warn" ? "text-warn" : event.level === "fail" ? "text-bad" : event.level === "pass" ? "text-good" : "text-fg-2")}><span className="text-fg-3">{scope === "campaign" ? `A${event.attempt + 1} · ` : ""}{event.phase} · {event.source} · </span>{event.text}</span></div>) : <p className="py-8 text-center text-[12px] text-fg-3">{search ? "No events match." : stream === "ended" ? "No events recorded here." : "No events received here yet."}</p>}</div></div></div></div>
      <p className="border-t border-line px-4 py-2.5 text-[12px] text-fg-3">Ground Truth is the benchmark outcome; Verification is a separate signal. The trace contains sanitized progress events, not full command output.</p>
    </section> : <p className="rounded-lg border border-line bg-surface p-4 text-[12.5px] text-fg-3">No attempt has started yet.</p>}
  </div>;
}

export default function LiveExecution() {
  const [params] = useSearchParams();
  const requestedId = params.get("job");
  const jobs = useQuery({ queryKey: ["operator-jobs"], queryFn: api.jobs, enabled: !requestedId, refetchInterval: POLL_MS, retry: 0 });
  const listed = (jobs.data ?? []).find((job) => job.kind === "campaign" && ACTIVE.has(job.status)) ?? (jobs.data ?? []).find((job) => job.kind === "campaign");
  const id = requestedId || listed?.id;
  const detail = useQuery({ queryKey: ["operator-job", id], queryFn: () => api.job(id!), enabled: Boolean(id), refetchInterval: POLL_MS, retry: 0 });
  const job = detail.data ?? (requestedId ? undefined : listed);
  if ((!id && jobs.isLoading) || (id && detail.isLoading && !job)) return <p className="text-[12.5px] text-fg-3">Loading campaign…</p>;
  if (!job) return <p role={detail.error || jobs.error ? "alert" : undefined} className="rounded-lg border border-line bg-surface p-4 text-[12.5px] text-fg-3">{requestedId ? `Campaign ${requestedId} unavailable: ${detail.error?.message ?? "No job returned."}` : jobs.error ? `Jobs unavailable: ${jobs.error.message}` : <>No campaign jobs recorded yet. <Link to="/launch" className="underline">Plan a campaign</Link>.</>}</p>;
  if (job.kind !== "campaign") return <p role="alert" className="rounded-lg border border-line bg-surface p-4 text-[12.5px] text-warn">Job {job.id} is not a campaign.</p>;
  return <ExecutionJob key={job.id} job={job} detailError={detail.error?.message} />;
}
