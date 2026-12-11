"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Film, Play, Search, Upload, X } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { Chip } from "@/components/ui/Chip";
import { Input } from "@/components/ui/Input";
import { EmptyBlock, ErrorBlock, LoadingBlock } from "@/components/ui/StateBlock";
import { api } from "@/lib/api";
import { describeVectorDb } from "@/lib/semantic-vector-db";
import { t } from "@/i18n/he";
import { useAuth } from "@/providers/AuthProvider";
import type {
  SemanticIndexAsset,
  SemanticParsedQuery,
  SemanticSearchHit,
  SemanticStatus,
} from "@/lib/types-semantic";

function fmtClock(sec: number | undefined | null): string {
  if (sec == null || Number.isNaN(sec)) return "—";
  const total = Math.max(0, Math.floor(sec));
  const m = Math.floor(total / 60);
  const r = total % 60;
  return `${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}`;
}

function statusHe(status: string, partialReason?: string | null): string {
  const map: Record<string, string> = {
    not_indexed: "לא מאונדקס",
    pending: "ממתין",
    indexing: "מאנדקס…",
    completed: "מוכן",
    failed: "נכשל",
    cancelled: "בוטל",
    stale: "מיושן",
    partial: "חלקי",
  };
  if (status === "partial") {
    const why = partialReason === "cancelled" ? "בוטל באמצע" : partialReason === "failed" ? "נכשל באמצע" : "";
    return why ? `${map.partial} (${why})` : map.partial;
  }
  return map[status] ?? status;
}

function Thumbnail({
  token,
  url,
  alt,
}: {
  token: string;
  url: string;
  alt: string;
}) {
  const [src, setSrc] = useState<string | null>(null);
  useEffect(() => {
    let objectUrl: string | null = null;
    let cancelled = false;
    void (async () => {
      try {
        const blob = await api.semantic.thumbnailBlob(token, url);
        if (cancelled) return;
        objectUrl = URL.createObjectURL(blob);
        setSrc(objectUrl);
      } catch {
        if (!cancelled) setSrc(null);
      }
    })();
    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [token, url]);
  if (!src) {
    return <div className="flex aspect-video items-center justify-center bg-muted text-xs text-ink-muted">…</div>;
  }
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img src={src} alt={alt} className="aspect-video w-full object-cover" />
  );
}

export default function SemanticLabPage() {
  const { token, hub } = useAuth();
  const enabled = hub?.features?.semantic_search === true;

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<SemanticStatus | null>(null);
  const [indexes, setIndexes] = useState<SemanticIndexAsset[]>([]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [intervalSec, setIntervalSec] = useState(1);
  const [provider, setProvider] = useState<"auto" | "cuda" | "cpu">("auto");
  const [indexMode, setIndexMode] = useState<"scene" | "object" | "hybrid">("hybrid");
  const [searchMode, setSearchMode] = useState<"auto" | "object" | "scene">("auto");
  const [classFilter, setClassFilter] = useState("");
  const [colorFilter, setColorFilter] = useState("");
  const [indexing, setIndexing] = useState(false);
  const [query, setQuery] = useState("");
  const [limit, setLimit] = useState(20);
  const [searching, setSearching] = useState(false);
  const [hits, setHits] = useState<SemanticSearchHit[]>([]);
  const [emptyMessage, setEmptyMessage] = useState<string | null>(null);
  const [parsedQuery, setParsedQuery] = useState<SemanticParsedQuery | null>(null);
  const [latencyMs, setLatencyMs] = useState<number | null>(null);
  const [filterAssets, setFilterAssets] = useState<string[]>([]);
  const [selectedHit, setSelectedHit] = useState<SemanticSearchHit | null>(null);
  const [player, setPlayer] = useState<{
    assetId: string;
    name: string;
    seekSec: number;
    url: string;
  } | null>(null);
  const [uploading, setUploading] = useState(false);
  const videoRef = useRef<HTMLVideoElement>(null);
  const pollRef = useRef<number | null>(null);

  const load = useCallback(async () => {
    if (!token) return;
    setError(null);
    try {
      const [st, idx] = await Promise.all([
        api.semantic.status(token),
        api.semantic.listIndexes(token),
      ]);
      setStatus(st);
      setIndexes(idx);
    } catch (e) {
      setError(e instanceof Error ? e.message : "שגיאה בטעינה");
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    const busy = indexes.some((a) => a.index_status === "indexing" || a.index_status === "pending");
    if (!busy) {
      if (pollRef.current != null) {
        window.clearInterval(pollRef.current);
        pollRef.current = null;
      }
      return;
    }
    if (pollRef.current != null) return;
    pollRef.current = window.setInterval(() => {
      void load();
    }, 1200);
    return () => {
      if (pollRef.current != null) {
        window.clearInterval(pollRef.current);
        pollRef.current = null;
      }
    };
  }, [indexes, load]);

  const toggleSelect = (id: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const startIndex = async () => {
    if (!token || selected.size === 0) return;
    setIndexing(true);
    setError(null);
    try {
      await api.semantic.startIndex(token, {
        asset_ids: [...selected],
        sample_interval_sec: intervalSec,
        execution_provider: provider,
        index_mode: indexMode,
      });
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "אינדוקס נכשל");
    } finally {
      setIndexing(false);
    }
  };

  const deleteIndex = async (assetId: string) => {
    if (!token) return;
    try {
      await api.semantic.deleteIndex(token, assetId);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "מחיקה נכשלה");
    }
  };

  const runSearch = async () => {
    if (!token || query.trim().length < 2) return;
    setSearching(true);
    setError(null);
    try {
      const res = await api.semantic.search(token, {
        query: query.trim(),
        asset_ids: filterAssets.length ? filterAssets : null,
        limit,
        search_mode: searchMode,
        class_filter: classFilter ? [classFilter] : null,
        color_filter: colorFilter || null,
      });
      setHits(res.results);
      setEmptyMessage(res.empty_message_he ?? (res.results.length ? null : "לא נמצאו תוצאות מתאימות לחיפוש."));
      setParsedQuery(res.parsed_query ?? null);
      setLatencyMs(res.latency_ms ?? null);
      setSelectedHit(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "חיפוש נכשל");
      setHits([]);
    } finally {
      setSearching(false);
    }
  };

  const openHit = async (hit: SemanticSearchHit) => {
    if (!token) return;
    try {
      const blob = await api.videoLab.videoBlob(token, hit.asset_id);
      const url = URL.createObjectURL(blob);
      setPlayer({
        assetId: hit.asset_id,
        name: hit.video_name,
        seekSec: hit.timestamp_sec,
        url,
      });
    } catch (e) {
      setError(e instanceof Error ? e.message : "לא ניתן לפתוח וידאו");
    }
  };

  useEffect(() => {
    const v = videoRef.current;
    if (!v || !player) return;
    const onMeta = () => {
      try {
        v.currentTime = Math.max(0, player.seekSec);
      } catch {
        /* seek abort */
      }
      void v.play().catch(() => undefined);
    };
    v.addEventListener("loadedmetadata", onMeta);
    return () => v.removeEventListener("loadedmetadata", onMeta);
  }, [player]);

  const onUpload = async (file: File | null) => {
    if (!token || !file) return;
    setUploading(true);
    setError(null);
    try {
      await api.videoLab.upload(token, file, file.name.replace(/\.[^.]+$/, "") || "סרטון");
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "העלאה נכשלה");
    } finally {
      setUploading(false);
    }
  };

  const vdb = useMemo(() => describeVectorDb(status), [status]);

  if (!enabled) {
    return <EmptyBlock message="מעבדת חיפוש סמנטי" hint="הפיצ׳ר כבוי — FEATURE_SEMANTIC_SEARCH" />;
  }
  if (loading) return <LoadingBlock />;

  return (
    <div className="mx-auto max-w-6xl space-y-4" data-testid="semantic-lab">
      <header className="flex items-start gap-3">
        <span className="flex h-10 w-10 items-center justify-center rounded-xl border border-dashed border-border bg-muted">
          <Search className="h-5 w-5 text-ink-muted" strokeWidth={1.75} aria-hidden />
        </span>
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-xl font-semibold text-ink">מעבדת חיפוש סמנטי</h1>
            <Chip tone="dashed">{t("devToolBadge")}</Chip>
          </div>
          <p className="text-xs text-ink-muted">
            אינדוקס מקומי של פריימים + חיפוש בשפה טבעית (עברית / English) — ללא ענן
          </p>
        </div>
      </header>

      {error ? <ErrorBlock message={error} onRetry={() => setError(null)} /> : null}

      <div className="grid gap-4 lg:grid-cols-[1fr_320px]">
        <div className="space-y-4">
          <Card className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-semibold text-ink">נכסי וידאו</h2>
              <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-ink-muted">
                <Upload className="h-3.5 w-3.5" />
                {uploading ? "מעלה…" : "העלאת MP4"}
                <input
                  type="file"
                  accept="video/mp4,video/*"
                  className="hidden"
                  disabled={uploading}
                  onChange={(e) => void onUpload(e.target.files?.[0] ?? null)}
                />
              </label>
            </div>
            {indexes.length === 0 ? (
              <p className="text-sm text-ink-muted">אין סרטונים — העלו MP4 או השתמשו בנכסים ממעבדת הווידאו</p>
            ) : (
              <ul className="divide-y divide-border">
                {indexes.map((a) => (
                  <li key={a.id} className="flex flex-wrap items-center gap-3 py-2 text-sm">
                    <input
                      type="checkbox"
                      checked={selected.has(a.id)}
                      onChange={() => toggleSelect(a.id)}
                      aria-label={`בחר ${a.name_he}`}
                    />
                    <Film className="h-4 w-4 text-ink-muted" />
                    <div className="min-w-0 flex-1">
                      <div className="truncate font-medium text-ink">{a.name_he}</div>
                      <div className="text-xs text-ink-muted">
                        {fmtClock(a.duration_sec)} · {a.width}×{a.height} · {statusHe(a.index_status, a.partial_reason)}
                        {a.indexed_frames ? ` · ${a.indexed_frames} סצנות` : ""}
                        {a.indexed_objects ? ` · ${a.indexed_objects} אובייקטים` : ""}
                        {a.needs_object_upgrade ? " · דורש שדרוג היברידי" : ""}
                        {a.job && (a.index_status === "indexing" || a.index_status === "pending")
                          ? ` · ${a.job.progress_pct}%`
                          : ""}
                      </div>
                    </div>
                    <div className="flex flex-wrap gap-1">
                      {a.job && (a.index_status === "indexing" || a.index_status === "pending") ? (
                        <Button
                          variant="secondary"
                          className="text-xs"
                          onClick={() =>
                            token && a.job?.id
                              ? void api.semantic.cancelJob(token, a.job.id).then(() => load())
                              : undefined
                          }
                        >
                          בטל
                        </Button>
                      ) : null}
                      {(a.index_status === "completed" || a.index_status === "stale" || a.indexed_frames > 0) &&
                      !(a.index_status === "indexing" || a.index_status === "pending") ? (
                        <Button
                          variant="secondary"
                          className="text-xs"
                          onClick={() =>
                            token
                              ? void api.semantic
                                  .reindex(token, a.id, {
                                    sample_interval_sec: intervalSec,
                                    execution_provider: provider,
                                    index_mode: indexMode,
                                  })
                                  .then(() => load())
                              : undefined
                          }
                        >
                          אינדוקס מחדש
                        </Button>
                      ) : null}
                      <Button variant="secondary" className="text-xs" onClick={() => void deleteIndex(a.id)}>
                        מחק אינדקס
                      </Button>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <Card className="space-y-3">
            <h2 className="text-sm font-semibold text-ink">בקרת אינדוקס</h2>
            <div className="flex flex-wrap gap-3 text-sm">
              <label className="flex items-center gap-2">
                מרווח דגימה
                <select
                  className="rounded border border-border bg-background px-2 py-1"
                  value={intervalSec}
                  onChange={(e) => setIntervalSec(Number(e.target.value))}
                >
                  {(status?.allowed_sample_intervals_sec ?? [0.5, 1, 2, 5]).map((v) => (
                    <option key={v} value={v}>
                      {v}s
                    </option>
                  ))}
                </select>
              </label>
              <label className="flex items-center gap-2">
                ספק
                <select
                  className="rounded border border-border bg-background px-2 py-1"
                  value={provider}
                  onChange={(e) => setProvider(e.target.value as "auto" | "cuda" | "cpu")}
                >
                  <option value="auto">auto</option>
                  <option value="cuda">CUDA</option>
                  <option value="cpu">CPU</option>
                </select>
              </label>
              <label className="flex items-center gap-2">
                מצב אינדוקס
                <select
                  className="rounded border border-border bg-background px-2 py-1"
                  value={indexMode}
                  onChange={(e) => setIndexMode(e.target.value as "scene" | "object" | "hybrid")}
                >
                  <option value="hybrid">היברידי (ברירת מחדל)</option>
                  <option value="scene">סצנה בלבד</option>
                  <option value="object">אובייקטים בלבד</option>
                </select>
              </label>
              <Button onClick={() => void startIndex()} disabled={indexing || selected.size === 0}>
                {indexing ? "מתחיל…" : `אנדקס נבחרים (${selected.size})`}
              </Button>
            </div>
            <p className="text-xs text-ink-muted">
              היברידי = סצנה מלאה + גזרי YOLOX. אירועים קצרים ממרווח הדגימה עלולים להחמיץ.
            </p>
          </Card>

          <Card className="space-y-3">
            <h2 className="text-sm font-semibold text-ink">חיפוש</h2>
            <div className="flex flex-col gap-2 sm:flex-row">
              <Input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="למשל: רכב לבן בכביש / white car on a road"
                onKeyDown={(e) => {
                  if (e.key === "Enter") void runSearch();
                }}
                className="flex-1"
              />
              <Button onClick={() => void runSearch()} disabled={searching || query.trim().length < 2}>
                <Search className="h-4 w-4" />
                {searching ? "מחפש…" : "חפש"}
              </Button>
            </div>
            <div className="flex flex-wrap gap-3 text-sm">
              <label className="flex items-center gap-2">
                מצב חיפוש
                <select
                  className="rounded border border-border bg-background px-2 py-1"
                  value={searchMode}
                  onChange={(e) => setSearchMode(e.target.value as "auto" | "object" | "scene")}
                >
                  <option value="auto">אוטומטי</option>
                  <option value="object">אובייקט</option>
                  <option value="scene">סצנה</option>
                </select>
              </label>
              <label className="flex items-center gap-2">
                מחלקה
                <select
                  className="rounded border border-border bg-background px-2 py-1"
                  value={classFilter}
                  onChange={(e) => setClassFilter(e.target.value)}
                >
                  <option value="">מהשאילתה</option>
                  {(status?.supported_object_classes ?? ["car", "truck", "bus", "motorcycle", "bicycle", "person"]).map(
                    (c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ),
                  )}
                </select>
              </label>
              <label className="flex items-center gap-2">
                צבע
                <select
                  className="rounded border border-border bg-background px-2 py-1"
                  value={colorFilter}
                  onChange={(e) => setColorFilter(e.target.value)}
                >
                  <option value="">מהשאילתה</option>
                  {["red", "white", "black", "blue", "green", "yellow", "gray", "orange", "brown"].map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </select>
              </label>
              <label className="flex items-center gap-2">
                תוצאות
                <select
                  className="rounded border border-border bg-background px-2 py-1"
                  value={limit}
                  onChange={(e) => setLimit(Number(e.target.value))}
                >
                  {(status?.allowed_result_limits ?? [10, 20, 50]).map((v) => (
                    <option key={v} value={v}>
                      {v}
                    </option>
                  ))}
                </select>
              </label>
              <label className="flex items-center gap-2">
                סינון וידאו
                <select
                  className="max-w-[200px] rounded border border-border bg-background px-2 py-1"
                  value={filterAssets[0] ?? ""}
                  onChange={(e) => setFilterAssets(e.target.value ? [e.target.value] : [])}
                >
                  <option value="">כל המאונדקסים</option>
                  {indexes
                    .filter(
                      (a) =>
                        a.indexed_frames > 0 ||
                        (a.indexed_objects ?? 0) > 0 ||
                        a.index_status === "completed" ||
                        a.index_status === "stale",
                    )
                    .map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.name_he}
                      </option>
                    ))}
                </select>
              </label>
              {latencyMs != null ? (
                <span className="text-xs text-ink-muted">latency: {latencyMs.toFixed(0)}ms</span>
              ) : null}
            </div>
            {parsedQuery ? (
              <div className="rounded border border-dashed border-border bg-muted/40 p-2 text-xs text-ink-muted">
                מצב: {parsedQuery.preferred_mode}
                {parsedQuery.object_classes?.length
                  ? ` · מחלקה: ${parsedQuery.object_classes.join(", ")}`
                  : ""}
                {parsedQuery.color ? ` · צבע: ${parsedQuery.color}` : ""}
                {parsedQuery.notes_he ? ` · ${parsedQuery.notes_he}` : ""}
              </div>
            ) : null}
          </Card>

          <Card className="space-y-3">
            <h2 className="text-sm font-semibold text-ink">תוצאות</h2>
            {hits.length === 0 ? (
              <p className="text-sm text-ink-muted">
                {searching ? "מחפש…" : emptyMessage || "הריצו חיפוש כדי לראות פריימים תואמים"}
              </p>
            ) : (
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {hits.map((hit) => (
                  <button
                    key={hit.point_id}
                    type="button"
                    className="overflow-hidden rounded-lg border border-border text-start transition hover:border-ink/40"
                    onClick={() => {
                      setSelectedHit(hit);
                      void openHit(hit);
                    }}
                  >
                    <div className="relative">
                      {token ? (
                        <Thumbnail token={token} url={hit.thumbnail_url} alt={hit.video_name} />
                      ) : null}
                      {hit.bbox_xyxy && hit.width > 0 && hit.height > 0 ? (
                        <span
                          className="pointer-events-none absolute border-2 border-amber-400"
                          style={{
                            left: `${(hit.bbox_xyxy[0] / hit.width) * 100}%`,
                            top: `${(hit.bbox_xyxy[1] / hit.height) * 100}%`,
                            width: `${((hit.bbox_xyxy[2] - hit.bbox_xyxy[0]) / hit.width) * 100}%`,
                            height: `${((hit.bbox_xyxy[3] - hit.bbox_xyxy[1]) / hit.height) * 100}%`,
                          }}
                        />
                      ) : null}
                    </div>
                    <div className="space-y-0.5 p-2 text-xs">
                      <div className="font-medium text-ink">
                        #{hit.rank} · {hit.video_name}
                        {hit.class_name ? ` · ${hit.class_name}` : ""}
                      </div>
                      <div className="text-ink-muted">
                        {fmtClock(hit.timestamp_sec)}
                        {hit.score != null ? ` · score ${hit.score.toFixed(3)}` : ""}
                        {hit.result_kind ? ` · ${hit.result_kind}` : ""}
                      </div>
                      <div className="flex items-center gap-1 text-ink-muted">
                        <Play className="h-3 w-3" /> נגן מהרגע
                      </div>
                    </div>
                  </button>
                ))}
              </div>
            )}
          </Card>
        </div>

        <aside className="space-y-4">
          <Card className="space-y-2 text-xs text-ink-muted">
            <h2 className="text-sm font-semibold text-ink">אבחון</h2>
            <p>מודל: {String(status?.model?.model_id ?? "google/siglip2-base-patch16-224")}</p>
            <p>סטטוס מודל: {String(status?.model?.status ?? status?.model?.effective_device ?? "—")}</p>
            <p>CUDA: {String(status?.model?.using_cuda ?? "—")}</p>
            <p>GPU: {String(status?.model?.gpu_name ?? "—")}</p>
            <p>וידאו מאונדקס: {status?.indexed_video_count ?? "לא זמין"}</p>
            <p>מסד וקטורים: {vdb.modeLabel}</p>
            <p>חיבור: {vdb.connectionLabel}</p>
            {vdb.errorText ? <p className="break-all text-red-600">{vdb.errorText}</p> : null}
            <p>סצנות: {vdb.sceneVectors ?? "לא זמין"}</p>
            <p>אובייקטים: {vdb.objectVectors ?? "לא זמין"}</p>
            <p>אחסון וקטורים: {vdb.storageLabel}</p>
            <p className="break-all">נתיב: {status?.semantic_data_dir}</p>
            {selectedHit ? (
              <div className="space-y-1 border-t border-border pt-2">
                <p className="font-medium text-ink">מועמד נבחר</p>
                <p>סוג: {selectedHit.result_kind}</p>
                <p>מחלקה: {selectedHit.class_name ?? "—"}</p>
                <p>confidence: {selectedHit.confidence?.toFixed?.(3) ?? "—"}</p>
                <p>score: {selectedHit.score?.toFixed?.(3) ?? "—"}</p>
                <p>החלטה: {selectedHit.decision ?? "—"}</p>
                {selectedHit.color_decision ? (
                  <p className="break-all">צבע: {JSON.stringify(selectedHit.color_decision)}</p>
                ) : null}
              </div>
            ) : null}
            <Button
              variant="secondary"
              className="w-full text-xs"
              onClick={() => token && void api.semantic.warmup(token, provider).then(() => load())}
            >
              טעינת מודל (warmup)
            </Button>
          </Card>
        </aside>
      </div>

      {player ? (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" dir="ltr">
          <div className="relative w-full max-w-3xl overflow-hidden rounded-xl border border-border bg-background">
            <div className="flex items-center justify-between border-b border-border px-3 py-2 text-sm">
              <span>
                {player.name} · {fmtClock(player.seekSec)}
              </span>
              <button
                type="button"
                className="rounded p-1 hover:bg-muted"
                onClick={() => {
                  URL.revokeObjectURL(player.url);
                  setPlayer(null);
                }}
                aria-label="סגור"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <video ref={videoRef} src={player.url} controls className="aspect-video w-full bg-black" playsInline />
          </div>
        </div>
      ) : null}
    </div>
  );
}
