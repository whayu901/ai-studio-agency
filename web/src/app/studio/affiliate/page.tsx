"use client";
import { Suspense, useEffect, useMemo, useState, type ReactNode } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { PageHeader } from "@/components/Shell";
import { Badge, Button, Card, CopyButton, DownloadButton, Empty, ErrorBox, Field, Loading, Notice, Tabs, inputCls, cx } from "@/components/ui";
import { api, fileUrl, fmtDate } from "@/lib/client";
import { useData } from "@/lib/useData";

const RIGHTS = [["owned", "I own it"], ["licensed", "Licensed"], ["written_permission", "Written permission"], ["internal_test_only", "Internal test only"]] as const;
const lines = (s: string) => s.split("\n").map((x) => x.trim()).filter(Boolean);

export default function AffiliateStudioPage() {
  return (
    <Suspense fallback={<Loading />}>
      <Studio />
    </Suspense>
  );
}

function Studio() {
  const router = useRouter();
  const planId = useSearchParams().get("plan");
  const opts = useData<any>("/api/affiliate/options");
  const plans = useData<any>("/api/affiliate/plans");
  const open = (id: string | null) => router.push(id ? `/studio/affiliate?plan=${id}` : "/studio/affiliate");
  return (
    <>
      <PageHeader
        title="Affiliate Studio"
        subtitle="Upload a reference → select a product → select an avatar → Generate → copy the prompts. 30–50 s TikTok Shop / Shopee ads with a silent avatar and a separate Indonesian voice-over. Nothing is rendered here."
        actions={planId ? <Button onClick={() => open(null)}>New plan</Button> : undefined}
      />
      {planId ? <PlanResult id={planId} onDone={plans.reload} /> : opts.loading ? <Loading /> : opts.error ? <ErrorBox error={opts.error} onRetry={opts.reload} /> :
        <PlanForm opts={opts.data} onCreated={(id) => { plans.reload(); open(id); }} />}
      <RecentPlans data={plans.data} current={planId} onOpen={open} />
    </>
  );
}

// ----------------------------------------------------------------------------- form

function Step({ n, title, children, done }: { n: number; title: string; children: ReactNode; done?: boolean }) {
  return (
    <Card title={<span className="flex items-center gap-2"><span className={cx("grid h-6 w-6 place-items-center rounded-full text-xs font-semibold", done ? "bg-accent text-white" : "bg-panel-2 text-muted")}>{n}</span>{title}</span>}>
      {children}
    </Card>
  );
}

async function upload(kind: "video" | "image", file: File): Promise<string> {
  const r = await api<{ path: string }>(`/api/affiliate/uploads?kind=${kind}&filename=${encodeURIComponent(file.name)}`, { raw: file });
  return r.path;
}

function PlanForm({ opts, onCreated }: { opts: any; onCreated: (id: string) => void }) {
  const [refPath, setRefPath] = useState<string | null>(null);
  const [refRights, setRefRights] = useState("owned");
  const [refNote, setRefNote] = useState("");
  const [noRef, setNoRef] = useState(false);
  const [productMode, setProductMode] = useState<"brief" | "new">("brief");
  const [brief, setBrief] = useState<string>(opts.products.find((p: any) => !p.is_sample)?.brief ?? opts.products[0]?.brief ?? "");
  const [imgRights, setImgRights] = useState("owned");
  const [np, setNp] = useState({ name: "", category: "", description: "", features: "", visual: "", claims: "", prohibited: "", cta: "Cek keranjang kuning", image: "" });
  const [avatar, setAvatar] = useState<string>(opts.avatars.find((a: any) => a.status === "active")?.character_id ?? "");
  const [duration, setDuration] = useState(40);
  const [providers, setProviders] = useState<string[]>(["seedance", "google_flow"]);
  const [aiMode, setAiMode] = useState("auto");
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const product = opts.products.find((p: any) => p.brief === brief);
  const api_ok = opts.ai.modes.anthropic.available;

  const doUpload = async (kind: "video" | "image", f: File | undefined) => {
    if (!f) return;
    setBusy(kind);
    setErr(null);
    try {
      const p = await upload(kind, f);
      if (kind === "video") setRefPath(p);
      else setNp((x) => ({ ...x, image: p }));
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(null);
    }
  };

  const ready = (noRef || refPath) && avatar && providers.length > 0 && (productMode === "brief" ? !!brief : np.name && np.image && lines(np.features).length && lines(np.visual).length);
  const generate = async () => {
    setBusy("generate");
    setErr(null);
    try {
      const productBody = productMode === "brief" ? { kind: "brief", brief, image_rights: imgRights } : {
        kind: "new", name: np.name, category: np.category || "Product", description: np.description || np.name,
        key_features: lines(np.features), visual_identity: lines(np.visual),
        verified_claims: lines(np.claims).map((l) => { const [claim, ...src] = l.split("|"); return { claim: claim.trim(), source: src.join("|").trim() || "user-provided listing" }; }),
        prohibited_claims: lines(np.prohibited), cta: np.cta, image: np.image, image_rights: imgRights, language: "id",
      };
      const r = await api<any>("/api/affiliate/plans", {
        body: { character_id: avatar, duration_seconds: duration, providers, ai_mode: aiMode, product: productBody,
                reference: noRef || !refPath ? null : { path: refPath, rights: refRights, rights_note: refNote } },
      });
      onCreated(r.plan.id);
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="flex flex-col gap-4">
      <Step n={1} title="Upload an authorized reference video" done={!!refPath || noRef}>
        <div className="grid gap-4 md:grid-cols-2">
          <Field label="TikTok / Shopee reference (MP4 or MOV)" hint="Only a file you own or are authorized to use. Nothing is downloaded from any platform; only its structure is adapted.">
            {(id) => <input id={id} type="file" accept="video/mp4,video/quicktime" disabled={noRef || busy === "video"} className={inputCls} onChange={(e) => doUpload("video", e.target.files?.[0])} />}
          </Field>
          <Field label="Rights basis" required>
            {(id) => <select id={id} className={inputCls} value={refRights} disabled={noRef} onChange={(e) => setRefRights(e.target.value)}>{RIGHTS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>}
          </Field>
          <Field label="Rights note (optional)" hint="e.g. licence id or who gave permission">
            {(id) => <input id={id} className={inputCls} value={refNote} disabled={noRef} onChange={(e) => setRefNote(e.target.value)} />}
          </Field>
          <div className="flex flex-col justify-end gap-2 text-sm">
            {busy === "video" && <span className="text-muted">Uploading…</span>}
            {refPath && <span><Badge tone="ok">uploaded</Badge> <code className="text-xs">{refPath}</code></span>}
            <label className="flex items-center gap-2 text-muted"><input type="checkbox" checked={noRef} onChange={(e) => setNoRef(e.target.checked)} /> No reference (original structure)</label>
          </div>
        </div>
      </Step>

      <Step n={2} title="Select or upload the affiliate product" done={productMode === "brief" ? !!brief : !!(np.name && np.image)}>
        <Tabs tabs={[{ id: "brief", label: "Existing product" }, { id: "new", label: "New product" }]} active={productMode} onChange={(id) => setProductMode(id as "brief" | "new")} />
        <div className="mt-4">
          {productMode === "brief" ? (
            <div className="grid gap-3 md:grid-cols-3">
              {opts.products.map((p: any) => (
                <button key={p.brief} type="button" onClick={() => setBrief(p.brief)} aria-pressed={brief === p.brief}
                  className={cx("flex gap-3 rounded-xl border p-3 text-left", brief === p.brief ? "border-accent bg-accent-soft" : "border-line hover:bg-panel-2")}>
                  {p.image_exists ? <img src={fileUrl(p.image)} alt="" className="h-14 w-14 shrink-0 rounded-lg object-cover" /> : <div className="grid h-14 w-14 shrink-0 place-items-center rounded-lg bg-panel-2 text-[10px] text-muted">no image</div>}
                  <span className="min-w-0 text-sm"><span className="line-clamp-2 font-medium">{p.name}</span>
                    <span className="mt-1 flex flex-wrap gap-1">{p.is_sample && <Badge tone="warn">sample</Badge>}<Badge>{p.verified_claims} verified claim(s)</Badge></span></span>
                </button>
              ))}
            </div>
          ) : (
            <div className="grid gap-3 md:grid-cols-2">
              <Field label="Product name" required>{(id) => <input id={id} className={inputCls} value={np.name} onChange={(e) => setNp({ ...np, name: e.target.value })} />}</Field>
              <Field label="Product image" required hint={np.image || "JPG, PNG or WebP"}>{(id) => <input id={id} type="file" accept="image/jpeg,image/png,image/webp" className={inputCls} onChange={(e) => doUpload("image", e.target.files?.[0])} />}</Field>
              <Field label="Category">{(id) => <input id={id} className={inputCls} value={np.category} onChange={(e) => setNp({ ...np, category: e.target.value })} />}</Field>
              <Field label="CTA (spoken in the last clip)">{(id) => <input id={id} className={inputCls} value={np.cta} onChange={(e) => setNp({ ...np, cta: e.target.value })} />}</Field>
              <Field label="Description">{(id) => <textarea id={id} rows={2} className={inputCls} value={np.description} onChange={(e) => setNp({ ...np, description: e.target.value })} />}</Field>
              <Field label="Key features (one per line)" required>{(id) => <textarea id={id} rows={2} className={inputCls} value={np.features} onChange={(e) => setNp({ ...np, features: e.target.value })} />}</Field>
              <Field label="What must look right on screen (one per line)" required hint="shape, colour, logo, hardware">{(id) => <textarea id={id} rows={3} className={inputCls} value={np.visual} onChange={(e) => setNp({ ...np, visual: e.target.value })} />}</Field>
              <Field label="Verified claims: claim | source (one per line)" hint="Only these are ever spoken. Leave empty if you have none.">{(id) => <textarea id={id} rows={3} className={inputCls} value={np.claims} onChange={(e) => setNp({ ...np, claims: e.target.value })} />}</Field>
              <Field label="Prohibited claims (one per line)">{(id) => <textarea id={id} rows={2} className={inputCls} value={np.prohibited} onChange={(e) => setNp({ ...np, prohibited: e.target.value })} />}</Field>
            </div>
          )}
          <div className="mt-3 max-w-xs">
            <Field label="Product image rights" hint={product?.is_sample && productMode === "brief" ? "Sample product: always internal test only" : "Who may use the product photo"}>
              {(id) => <select id={id} className={inputCls} value={imgRights} onChange={(e) => setImgRights(e.target.value)}>{RIGHTS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>}
            </Field>
          </div>
        </div>
      </Step>

      <Step n={3} title="Select an avatar" done={!!avatar}>
        <div className="grid gap-3 sm:grid-cols-2 md:grid-cols-4">
          {opts.avatars.map((a: any) => (
            <button key={a.character_id} type="button" onClick={() => setAvatar(a.character_id)} aria-pressed={avatar === a.character_id}
              className={cx("flex items-center gap-3 rounded-xl border p-3 text-left", avatar === a.character_id ? "border-accent bg-accent-soft" : "border-line hover:bg-panel-2")}>
              {a.image ? <img src={fileUrl(a.image)} alt="" className="h-12 w-12 rounded-full object-cover" /> : <div className="h-12 w-12 rounded-full bg-panel-2" />}
              <span className="text-sm"><span className="block font-medium">{a.display_name}</span><Badge tone={a.status === "active" ? "ok" : "warn"}>{a.status}</Badge></span>
            </button>
          ))}
        </div>
        <p className="mt-2 text-xs text-muted">The avatar is silent in every clip (no dialogue, no lip-sync). Only this avatar&apos;s own reference images are used.</p>
      </Step>

      <Step n={4} title="Duration and providers" done>
        <div className="grid gap-4 md:grid-cols-3">
          <Field label={`Duration: ${duration} s`} hint="Split into the fewest clips both providers can render">
            {(id) => <input id={id} type="range" min={30} max={50} step={1} value={duration} onChange={(e) => setDuration(Number(e.target.value))} />}
          </Field>
          <div className="flex flex-col gap-1 text-sm">
            <span className="font-medium">Prompt packages</span>
            {(["seedance", "google_flow"] as const).map((p) => (
              <label key={p} className="flex items-center gap-2">
                <input type="checkbox" checked={providers.includes(p)} onChange={(e) => setProviders(e.target.checked ? [...providers, p] : providers.filter((x) => x !== p))} />
                {opts.providers[p]?.label ?? p} <span className="text-xs text-muted">max {opts.providers[p]?.max_clip_seconds}s{opts.providers[p]?.verified ? "" : " · unverified"}</span>
              </label>
            ))}
          </div>
          <Field label="Analysis and creative engine" hint={api_ok ? "Claude API configured (budget-limited)" : `Claude API not configured (${opts.ai.modes.anthropic.reason}); Auto uses labelled templates and a metadata-only reference analysis`}>
            {(id) => <select id={id} className={inputCls} value={aiMode} onChange={(e) => setAiMode(e.target.value)}>
              <option value="auto">Auto</option><option value="mock">Templates only (no AI)</option><option value="manual">Manual Claude (import an analysis)</option>
              <option value="anthropic" disabled={!api_ok}>Claude API{api_ok ? "" : " (not configured)"}</option>
            </select>}
          </Field>
        </div>
      </Step>

      {err != null && <ErrorBox error={err} />}
      <div className="flex items-center gap-3">
        <Button variant="primary" busy={busy === "generate"} disabled={!ready || !!busy} onClick={generate}>Generate</Button>
        <span className="text-xs text-muted">Validates everything automatically. No paid video generation.</span>
      </div>
    </div>
  );
}

// ----------------------------------------------------------------------------- results

const STATUS_TONE: Record<string, "ok" | "warn" | "bad" | "neutral"> = { pass: "ok", warn: "warn", fail: "bad" };

function Pre({ text, label = "Copy" }: { text: string; label?: string }) {
  return (
    <div className="relative">
      <pre className="max-h-80 overflow-auto whitespace-pre-wrap rounded-lg border border-line bg-panel-2 p-3 pr-20 text-xs leading-relaxed">{text}</pre>
      <div className="absolute right-2 top-2"><CopyButton text={text} label={label} /></div>
    </div>
  );
}

function PlanResult({ id, onDone }: { id: string; onDone: () => void }) {
  const { data, error, loading, reload } = useData<any>(`/api/affiliate/plans/${id}`);
  const [tab, setTab] = useState("hooks");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  useEffect(() => { if (data?.plan?.status === "done") onDone(); }, [data?.plan?.status]); // eslint-disable-line react-hooks/exhaustive-deps
  if (loading) return <Loading label="Loading plan…" />;
  if (error) return <ErrorBox error={error} onRetry={reload} />;
  const { plan, result: r } = data;
  const regenerate = async () => {
    setBusy(true);
    setErr(null);
    try { await api(`/api/affiliate/plans/${id}/generate`, { body: {} }); } catch (e) { setErr(e); } finally { setBusy(false); reload(); }
  };
  if (!r) {
    return (
      <Card title={`Plan ${plan.id}`}>
        {plan.status === "failed" ? <Notice tone="bad" title="Generation stopped">{plan.error}</Notice> : <Notice tone="info">Status: {plan.status} {plan.current_stage ? `(${plan.current_stage})` : ""}</Notice>}
        <StageList data={data} />
        <div className="mt-3"><Button busy={busy} onClick={regenerate}>Generate again</Button></div>
        {err != null && <div className="mt-3"><ErrorBox error={err} /></div>}
      </Card>
    );
  }
  const v = r.validation;
  const fails = v.checks.filter((c: any) => c.status === "fail").length;
  const warns = v.checks.filter((c: any) => c.status === "warn").length;
  const tabs = [
    { id: "hooks", label: "Hooks" }, { id: "voiceover", label: "Voice-over" }, { id: "storyboard", label: "Storyboard" },
    ...(r.packages.seedance ? [{ id: "seedance", label: "Seedance" }] : []), ...(r.packages.google_flow ? [{ id: "flow", label: "Google Flow" }] : []),
    { id: "reference", label: "Reference analysis" },
    { id: "checks", label: "Checks", badge: <Badge tone={fails ? "bad" : warns ? "warn" : "ok"}>{fails ? `${fails} fail` : warns ? `${warns} warn` : "pass"}</Badge> },
    { id: "export", label: "Export JSON" },
  ];
  const json = JSON.stringify(r, null, 2);
  return (
    <div className="flex flex-col gap-4">
      <Card>
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span className="font-semibold">{r.concept.concept.title}</span>
          <Badge tone={v.valid ? "ok" : "bad"}>{v.valid ? "validated" : "validation failed"}</Badge>
          <Badge>{r.inputs.duration_seconds}s · {r.storyboard.length} clips · {r.inputs.character_id}</Badge>
          <Badge tone="info">silent avatar · separate voice-over</Badge>
          <Badge tone={r.sources.reference_analysis.source === "anthropic_vision" ? "accent" : "neutral"} title={r.sources.reference_analysis.label}>Reference: {r.sources.reference_analysis.source.replaceAll("_", " ")}</Badge>
          <Badge tone={r.sources.creative === "anthropic" ? "accent" : "neutral"}>Creative: {r.sources.creative}</Badge>
          {Object.entries(v.readiness ?? {}).map(([p, x]: any) => <Badge key={p} tone={x.ready ? "ok" : "warn"} title={x.blockers.join("\n")}>{p === "google_flow" ? "Flow" : "Seedance"}: {x.ready ? "ready to render" : `${x.blockers.length} to do`}</Badge>)}
          <span className="ml-auto flex gap-2"><a className="text-xs text-accent underline" href={fileUrl(data.export_path, true)}>Download JSON</a><Button size="sm" busy={busy} onClick={regenerate}>Regenerate</Button></span>
        </div>
        <p className="mt-2 text-xs text-muted">{r.sources.reference_analysis.label}. {r.sources.rendering}. Generated {fmtDate(r.generated_at)}.</p>
        {err != null && <div className="mt-2"><ErrorBox error={err} /></div>}
      </Card>
      <Tabs tabs={tabs} active={tab} onChange={setTab} />
      {tab === "hooks" && <HooksView r={r} />}
      {tab === "voiceover" && <VoiceView r={r} />}
      {tab === "storyboard" && <StoryboardView r={r} />}
      {tab === "seedance" && <SeedanceView r={r} />}
      {tab === "flow" && <FlowView r={r} />}
      {tab === "reference" && <ReferenceView r={r} plan={plan} reload={reload} />}
      {tab === "checks" && <ChecksView r={r} data={data} />}
      {tab === "export" && (
        <Card title="Export" subtitle="This is AI Creative Studio's JSON format, not an upload format for Seedance or Google Flow: paste prompts into their web UIs by hand.">
          <div className="mb-3 flex flex-wrap gap-2">
            <CopyButton text={json} label="Copy full plan JSON" />
            <DownloadButton text={json} filename={`${plan.id}.json`} label="Download full plan" />
            {Object.entries(r.packages.files).map(([k, p]: any) => <a key={k} className="rounded-lg border border-line px-2.5 py-1 text-xs hover:bg-panel-2" href={fileUrl(p, true)}>{k.replace("_", " ")} package</a>)}
            {r.packages.markdown.map((p: string) => <a key={p} className="rounded-lg border border-line px-2.5 py-1 text-xs hover:bg-panel-2" href={fileUrl(p, true)}>{p.split("/").pop()}</a>)}
          </div>
          <Pre text={json} />
        </Card>
      )}
    </div>
  );
}

function HooksView({ r }: { r: any }) {
  const hs = r.hook_strategy;
  const ra = r.reference_analysis;
  return (
    <div className="grid gap-4 md:grid-cols-[1fr_1.4fr]">
      <Card title="Viral hook analysis" subtitle={`Evidence: ${ra.evidence.replace("_", " ")}`}>
        {ra.hook_mechanisms.length ? (
          <ul className="flex flex-col gap-2 text-sm">{ra.hook_mechanisms.map((m: any) => <li key={m.mechanism}><Badge tone={m.certainty === "observed" ? "ok" : "info"}>{m.certainty}</Badge> <span className="font-medium">{m.mechanism.replaceAll("_", " ")}</span><div className="text-xs text-muted">{m.evidence.join(" · ")}</div></li>)}</ul>
        ) : <p className="text-sm text-muted">No hook mechanism could be read from the reference frames.</p>}
        {ra.warnings.map((w: string) => <div key={w} className="mt-2"><Notice tone="warn">{w}</Notice></div>)}
        <p className="mt-3 text-xs text-muted">{ra.performance_data}</p>
      </Card>
      <Card title="Three original hooks" subtitle={hs.selection_reason}>
        <div className="flex flex-col gap-2">
          {hs.candidates.map((c: any) => (
            <div key={c.hook_id} className={cx("rounded-xl border p-3", c.hook_id === hs.selected_hook_id ? "border-accent bg-accent-soft" : "border-line")}>
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-base font-medium">“{c.text}”</span>
                {c.hook_id === hs.selected_hook_id && <Badge tone="accent">selected</Badge>}
                <span className="ml-auto"><CopyButton text={c.text} /></span>
              </div>
              <div className="mt-1 flex flex-wrap gap-1 text-xs">
                <Badge>{c.mechanism.replaceAll("_", " ")}</Badge><Badge>{c.source.replaceAll("_", " ")}</Badge>
                {c.fit_score != null && <Badge title="Transparent checklist, not a performance prediction">fit {c.fit_score}/100</Badge>}
                {c.claim_used && <Badge tone="ok">verified claim</Badge>}
                {c.adapts_reference?.length > 0 && <Badge tone="info">adapts: {c.adapts_reference.join(", ")}</Badge>}
              </div>
            </div>
          ))}
        </div>
      </Card>
    </div>
  );
}

function VoiceView({ r }: { r: any }) {
  const vo = r.voiceover;
  return (
    <Card title="Indonesian voice-over" subtitle={`${vo.words} words ≈ ${vo.estimated_seconds}s · ${vo.source} · recorded separately, never spoken on camera`}>
      <Pre text={vo.script} label="Copy script" />
      <table className="mt-4 w-full text-sm">
        <thead className="text-left text-xs text-muted"><tr><th className="w-14">Clip</th><th className="w-44">Time</th><th>Narration</th><th className="hidden w-56 md:table-cell">Delivery</th></tr></thead>
        <tbody>{vo.segments.map((s: any) => (
          <tr key={s.clip_id} className="border-t border-line align-top"><td className="py-2 font-medium">{s.clip_id}</td><td className="py-2 font-mono text-xs">{s.start_timecode}–{s.end_timecode}</td>
            <td className="py-2">{s.text || <span className="text-muted">(pause)</span>}</td><td className="hidden py-2 text-xs text-muted md:table-cell">{s.delivery_style}</td></tr>
        ))}</tbody>
      </table>
      {vo.notes.map((n: string) => <p key={n} className="mt-2 text-xs text-muted">{n}</p>)}
      <p className="mt-2 text-xs text-muted">{vo.recording}</p>
    </Card>
  );
}

function StoryboardView({ r }: { r: any }) {
  return (
    <div className="flex flex-col gap-3">
      {r.storyboard.map((c: any) => (
        <Card key={c.clip_id} title={`${c.clip_id} · ${c.start_seconds}–${c.end_seconds}s · ${c.beat.replace("_", " ")}`}>
          <dl className="grid gap-x-6 gap-y-2 text-sm md:grid-cols-2">
            {([["Camera angle", c.camera_angle], ["Framing", c.framing], ["Background", c.background], ["Lighting", c.lighting], ["Expression", c.avatar_expression], ["Gestures", c.gestures],
              ["Product interaction", c.product_interaction], ["Action", c.avatar_action], ["Camera", c.camera_direction], ["First frame", c.first_frame]] as [string, string][]).map(([k, val]) => (
              <div key={k}><dt className="text-xs text-muted">{k}</dt><dd>{val}</dd></div>
            ))}
            <div><dt className="text-xs text-muted">Natural motion</dt><dd><ul className="list-disc pl-4 text-xs">{c.motion_notes.map((m: string) => <li key={m}>{m}</li>)}</ul></dd></div>
            <div><dt className="text-xs text-muted">Continuity</dt><dd className="text-xs">{c.continuity.length ? c.continuity.join(" · ") : "First clip"}</dd></div>
          </dl>
        </Card>
      ))}
    </div>
  );
}

function SeedanceView({ r }: { r: any }) {
  const pkg = r.packages.seedance;
  return (
    <div className="flex flex-col gap-3">
      <Notice tone="info">{pkg.format_note}</Notice>
      {pkg.clips.map((c: any) => (
        <Card key={c.clip_id} title={`${c.clip_id} · ${c.start_seconds}–${c.end_seconds}s · ${c.generation_mode}`} subtitle={`Save the first frame as ${c.first_frame.save_as}`}>
          <h4 className="mb-1 text-xs font-semibold text-muted">1. First-frame image prompt</h4>
          <Pre text={c.first_frame.image_prompt ?? ""} />
          <h4 className="mb-1 mt-3 text-xs font-semibold text-muted">2. Motion prompt (paste into Dreamina)</h4>
          <Pre text={c.motion_prompt} />
          <p className="mt-2 text-xs text-muted">Avoid: {c.avoid.join(", ")}</p>
        </Card>
      ))}
    </div>
  );
}

function FlowView({ r }: { r: any }) {
  const pkg = r.packages.google_flow;
  return (
    <div className="flex flex-col gap-3">
      <Notice tone="info">{pkg.format_note}</Notice>
      {pkg.clips.map((c: any) => (
        <Card key={c.clip_id} title={`${c.clip_id} · ${c.start_seconds}–${c.end_seconds}s · ${c.generation_mode}`} subtitle={`Upload in order: ${c.upload_in_order.join(" → ")}`}>
          <Pre text={c.prompt} />
          <div className="mt-2"><Pre text={c.avoid.join(", ")} label="Copy avoid list" /></div>
        </Card>
      ))}
    </div>
  );
}

function ReferenceView({ r, plan, reload }: { r: any; plan: any; reload: () => void }) {
  const ra = r.reference_analysis;
  const [prompt, setPrompt] = useState<any>(null);
  const [pasted, setPasted] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const manualAvailable = !!plan.input.reference && r.sources.reference_analysis.source !== "anthropic_vision";
  const sections = useMemo(() => Object.entries(ra.sections ?? {}) as [string, any][], [ra.sections]);
  return (
    <div className="flex flex-col gap-4">
      <Card title="What the reference frames show" subtitle={r.sources.reference_analysis.label}>
        {sections.length === 0 ? <Empty title="No reference video">The plan uses an original structure.</Empty> : (
          <table className="w-full text-sm"><tbody>{sections.map(([k, s]) => (
            <tr key={k} className="border-t border-line align-top"><td className="w-44 py-2 font-medium">{k.replaceAll("_", " ")}</td>
              <td className="w-24 py-2"><Badge tone={s.status === "observed" ? "ok" : s.status === "inferred" ? "info" : "neutral"}>{s.status}</Badge></td>
              <td className="py-2 text-xs">{s.findings.map((f: any) => f.statement).join(" · ") || "—"}</td></tr>
          ))}</tbody></table>
        )}
        {ra.unknowns.length > 0 && <p className="mt-3 text-xs text-muted">Unknown: {ra.unknowns.join("; ")}</p>}
      </Card>
      <Card title="Adapted patterns" subtitle={r.concept.note}>
        {r.concept.reusable_patterns.length ? <ul className="list-disc pl-5 text-sm">{r.concept.reusable_patterns.map((p: any) => <li key={p.pattern}>{p.pattern} → {p.adapted_as}</li>)}</ul> : <p className="text-sm text-muted">No pattern was borrowed.</p>}
        <p className="mt-2 text-xs text-muted">Never copied: {r.concept.must_not_copy.join("; ")}</p>
      </Card>
      {manualAvailable && (
        <Card title="Improve with a manual Claude analysis (optional)" subtitle="Export the prompt, attach the listed frames in order in Claude, paste the JSON answer back. The plan is regenerated from it.">
          <div className="flex flex-wrap gap-2">
            <Button size="sm" onClick={async () => { try { setPrompt(await api(`/api/affiliate/plans/${plan.id}/analysis`)); } catch (e) { setErr(e); } }}>Show analysis prompt</Button>
          </div>
          {prompt && <div className="mt-3"><Pre text={prompt.text} label="Copy prompt" /><p className="mt-2 text-xs text-muted">Attach in order: {prompt.frames.length} frames in {plan.folder}/reference/</p></div>}
          <textarea aria-label="Analysis JSON" className={cx(inputCls, "mt-3 font-mono text-xs")} rows={5} value={pasted} onChange={(e) => setPasted(e.target.value)} placeholder="Paste the analysis JSON here" />
          <div className="mt-2"><Button size="sm" busy={busy} disabled={!pasted.trim()} onClick={async () => { setBusy(true); setErr(null); try { await api(`/api/affiliate/plans/${plan.id}/analysis`, { body: { text: pasted } }); setPasted(""); reload(); } catch (e) { setErr(e); } finally { setBusy(false); } }}>Import and regenerate</Button></div>
          {err != null && <div className="mt-2"><ErrorBox error={err} /></div>}
        </Card>
      )}
    </div>
  );
}

function StageList({ data }: { data: any }) {
  return (
    <ol className="mt-3 flex flex-wrap gap-2 text-xs">
      {data.stages.map((s: string) => {
        const st = data.plan.stages[s];
        return <li key={s}><Badge tone={st ? (st.status === "skipped" ? "neutral" : "ok") : data.plan.current_stage === s && data.plan.status === "failed" ? "bad" : "neutral"}>{data.stage_labels[s]}{st ? ` · ${st.status}` : ""}</Badge></li>;
      })}
    </ol>
  );
}

function ChecksView({ r, data }: { r: any; data: any }) {
  const v = r.validation;
  return (
    <div className="flex flex-col gap-4">
      <Card title="Automatic checks" subtitle="Run before every export. Warnings are informational; failures block the export.">
        <ul className="flex flex-col gap-2 text-sm">
          {v.checks.map((c: any) => (
            <li key={c.check_id} className="flex flex-wrap items-start gap-2 border-t border-line pt-2">
              <Badge tone={STATUS_TONE[c.status]}>{c.status}</Badge><span className="font-medium">{c.label}</span>
              {c.details.length > 0 && <ul className="w-full list-disc pl-6 text-xs text-muted">{c.details.map((d: string) => <li key={d}>{d}</li>)}</ul>}
            </li>
          ))}
        </ul>
      </Card>
      <Card title="Credit plan" subtitle={v.credit_plan.note}>
        <ul className="text-sm">{Object.entries(v.credit_plan.per_provider).map(([p, x]: any) => (
          <li key={p}><span className="font-medium">{p === "google_flow" ? "Google Flow" : "Seedance"}:</span> {x.generations} generation(s) · clips {x.clip_seconds.join(" / ")} s{x.render_and_trim?.length ? ` · render the next offered length and trim: ${x.render_and_trim.join(", ")} s` : ""}</li>
        ))}</ul>
      </Card>
      <Card title="Render readiness (manual rendering)">
        {Object.entries(v.readiness ?? {}).map(([p, x]: any) => (
          <div key={p} className="mb-2 text-sm"><span className="font-medium">{p === "google_flow" ? "Google Flow" : "Seedance"}:</span> {x.ready ? "ready" : x.blockers.join("; ")}</div>
        ))}
        <p className="text-xs text-muted">Seedance first frames are made from the first-frame prompts and saved to the listed paths. A person still reviews each render before any delivery.</p>
      </Card>
      <Card title="Stages"><StageList data={data} /></Card>
    </div>
  );
}

function RecentPlans({ data, current, onOpen }: { data: any; current: string | null; onOpen: (id: string) => void }) {
  if (!data?.plans?.length) return null;
  return (
    <div className="mt-8">
      <Card title="Recent plans">
        <table className="w-full text-sm">
          <tbody>{data.plans.map((p: any) => (
            <tr key={p.id} className={cx("border-t border-line", p.id === current && "bg-accent-soft")}>
              <td className="py-2"><button className="text-accent underline" onClick={() => onOpen(p.id)}>{p.id}</button></td>
              <td className="py-2">{p.character_id}</td><td className="py-2">{p.duration_seconds}s</td>
              <td className="py-2"><Badge tone={p.status === "done" ? "ok" : p.status === "failed" ? "bad" : "neutral"}>{p.status}</Badge></td>
              <td className="hidden py-2 text-xs text-muted md:table-cell">{fmtDate(p.created_at)}</td>
            </tr>
          ))}</tbody>
        </table>
      </Card>
    </div>
  );
}
