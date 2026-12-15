"use client";

import { Check, Plus, Router } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";
import { t } from "@/i18n/he";
import { ApiError, api } from "@/lib/api";
import { formatFps } from "@/lib/live-camera";
import type { Camera, RtspTestResult } from "@/lib/types";
import { useAuth } from "@/providers/AuthProvider";

const FPS_CHOICES = [2, 5, 8, 10];

type Props = {
  name: string;
  location: string;
  onBack: () => void;
  onCreated: (camera: Camera) => void;
};

/**
 * RTSP camera details: URL (+ optional credentials), detection rate, connection test, save.
 * Credentials go to the server once; they are never read back or shown again.
 */
export function RtspCameraForm({ name, location, onBack, onCreated }: Props) {
  const { token } = useAuth();
  const [url, setUrl] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [fps, setFps] = useState(5);
  const [testing, setTesting] = useState(false);
  const [result, setResult] = useState<RtspTestResult | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const trimmed = url.trim();

  function creds() {
    return {
      rtsp_url: trimmed,
      ...(username.trim() ? { rtsp_username: username.trim() } : {}),
      ...(password ? { rtsp_password: password } : {}),
    };
  }

  async function runTest() {
    if (!token || !trimmed) {
      setError(t("rtspUrlRequired"));
      return;
    }
    setTesting(true);
    setError(null);
    setResult(null);
    try {
      setResult(await api.cameras.rtspTest(token, creds()));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : t("cameraCheckFail"));
    } finally {
      setTesting(false);
    }
  }

  async function save() {
    if (!token || !trimmed) {
      setError(t("rtspUrlRequired"));
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const cam = await api.cameras.create(token, {
        name: name.trim(),
        location: location.trim() || null,
        enabled: true,
        detection_fps: fps,
        ...creds(),
      });
      onCreated(cam);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : t("errorSave"));
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="glass-panel space-y-4 rounded-xl p-4" data-testid="add-camera-rtsp">
      <div className="flex items-center gap-2 text-ink">
        <Router className="h-5 w-5 text-ink-muted" strokeWidth={1.75} aria-hidden />
        <h2 className="text-base font-medium">{t("cameraSourceRtsp")}</h2>
      </div>

      <div>
        <label className="mb-1 block text-xs text-ink-muted">{t("rtspUrlLabel")}</label>
        <Input
          dir="ltr"
          value={url}
          onChange={(e) => {
            setUrl(e.target.value);
            setResult(null);
          }}
          placeholder="rtsp://127.0.0.1:8554/cam01"
          autoComplete="off"
          spellCheck={false}
          data-testid="rtsp-url"
        />
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <label className="mb-1 block text-xs text-ink-muted">
            {t("rtspUsernameLabel")} ({t("optional")})
          </label>
          <Input
            dir="ltr"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            autoComplete="off"
            data-testid="rtsp-username"
          />
        </div>
        <div>
          <label className="mb-1 block text-xs text-ink-muted">
            {t("rtspPasswordLabel")} ({t("optional")})
          </label>
          <Input
            dir="ltr"
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete="new-password"
            data-testid="rtsp-password"
          />
        </div>
      </div>
      <p className="text-[11px] text-ink-faint">{t("rtspCredentialsHint")}</p>

      <div>
        <label className="mb-1 block text-xs text-ink-muted">{t("rtspDetectionFpsLabel")}</label>
        <div className="flex gap-2">
          {FPS_CHOICES.map((v) => (
            <button
              key={v}
              type="button"
              aria-pressed={fps === v}
              onClick={() => setFps(v)}
              data-testid={`rtsp-fps-${v}`}
              className={`min-h-9 rounded-md border px-3 text-sm ${
                fps === v ? "border-accent bg-accent-soft text-accent" : "border-border bg-surface text-ink hover:bg-muted"
              }`}
            >
              {v}
            </button>
          ))}
        </div>
      </div>

      {testing ? <p className="text-sm text-ink-muted">{t("rtspTesting")}</p> : null}
      {result ? (
        result.ok ? (
          <div className="flex items-start gap-2 rounded-md bg-success/10 p-3 text-sm text-ink" data-testid="rtsp-test-ok">
            <Check className="mt-0.5 h-4 w-4 text-success" aria-hidden />
            <div>
              <p className="font-medium">{t("rtspTestOk")}</p>
              <p className="text-xs text-ink-muted">
                {t("rtspTestDetails")}: <bdi dir="ltr">{result.width}×{result.height}</bdi>{" "}
                <bdi dir="ltr">{result.codec ?? ""}</bdi>{" "}
                {result.fps ? <bdi dir="ltr">{formatFps(result.fps)} fps</bdi> : null}
              </p>
            </div>
          </div>
        ) : (
          <div className="rounded-md bg-danger/10 p-3 text-sm text-ink" data-testid="rtsp-test-fail">
            {result.message_he}
          </div>
        )
      ) : null}
      {error ? <p className="text-sm text-ink">{error}</p> : null}

      <div className="flex flex-wrap justify-between gap-2 pt-1">
        <Button variant="ghost" onClick={onBack}>
          {t("back")}
        </Button>
        <div className="flex gap-2">
          <Button variant="secondary" onClick={() => void runTest()} disabled={testing || !trimmed} data-testid="rtsp-test">
            {t("rtspTestConnection")}
          </Button>
          <Button onClick={() => void save()} disabled={saving || !trimmed} data-testid="rtsp-save">
            <Plus className="h-4 w-4" strokeWidth={2} aria-hidden />
            {saving ? t("loading") : t("rtspSaveAndStart")}
          </Button>
        </div>
      </div>
    </section>
  );
}
