"use client";

import Link from "next/link";
import {
  Activity,
  Camera,
  FlaskConical,
  Info,
  LogOut,
  Settings,
  Users,
  Workflow,
} from "lucide-react";
import { availableDevTools, NAV_SETTINGS, NAV_SYSTEM_STATUS } from "@/lib/navigation";
import { useAuth } from "@/providers/AuthProvider";
import { t } from "@/i18n/he";

function AdminRow({
  href,
  label,
  hint,
  icon: Icon,
}: {
  href: string;
  label: string;
  hint?: string;
  icon: React.ComponentType<{ className?: string; strokeWidth?: number; "aria-hidden"?: boolean }>;
}) {
  return (
    <Link
      href={href}
      className="flex min-h-12 items-center gap-3 border border-border bg-surface px-3 py-2.5 transition hover:bg-muted"
    >
      <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-sm bg-muted text-ink">
        <Icon className="h-4 w-4" strokeWidth={1.75} aria-hidden />
      </span>
      <span className="min-w-0 flex-1">
        <span className="block text-sm font-medium text-ink">{label}</span>
        {hint ? <span className="block truncate text-[11px] text-ink-muted">{hint}</span> : null}
      </span>
    </Link>
  );
}

/**
 * Administration workspace — configuration & maintenance entry points.
 * Frontend hiding is not a substitute for backend authorization.
 */
export default function AdminPage() {
  const { user, hub, logout } = useAuth();
  const role = user?.role ?? "";
  const canManageUsers = role === "admin" || role === "supervisor";
  const devTools = availableDevTools(hub);

  return (
    <div
      className="flex h-full min-h-0 flex-col overflow-y-auto p-3"
      data-testid="admin-workspace"
      dir="rtl"
    >
      <div className="mb-3">
        <h1 className="text-base font-semibold text-ink">{t("navAdmin")}</h1>
        <p className="text-xs text-ink-muted">{t("adminHint")}</p>
      </div>

      <section className="mb-4 space-y-2">
        <h2 className="text-[11px] font-medium uppercase tracking-wide text-ink-muted">
          {t("adminSectionSystem")}
        </h2>
        <div className="grid gap-2 sm:grid-cols-2">
          <AdminRow
            href={NAV_SYSTEM_STATUS.href}
            label={NAV_SYSTEM_STATUS.label}
            hint={t("adminSystemStatusHint")}
            icon={Activity}
          />
          <AdminRow
            href={NAV_SETTINGS.href}
            label={NAV_SETTINGS.label}
            hint={t("adminSettingsHint")}
            icon={Settings}
          />
          <AdminRow
            href="/cameras/new"
            label={t("cameraAddCta")}
            hint={t("adminAddCameraHint")}
            icon={Camera}
          />
          <AdminRow href="/rules" label={t("navRules")} hint={t("adminRulesHint")} icon={Workflow} />
          {canManageUsers ? (
            <AdminRow
              href="/settings?section=users"
              label={t("settingsUsers")}
              hint={t("adminUsersHint")}
              icon={Users}
            />
          ) : null}
          <AdminRow
            href="/settings?section=about"
            label={t("settingsAbout")}
            hint={hub ? `${hub.name} · ${hub.version}` : undefined}
            icon={Info}
          />
        </div>
      </section>

      {devTools.length > 0 ? (
        <section className="mb-4 space-y-2">
          <h2 className="text-[11px] font-medium uppercase tracking-wide text-ink-muted">
            {t("adminSectionDev")}
          </h2>
          <div className="grid gap-2 sm:grid-cols-2">
            {devTools.map((tool) => (
              <AdminRow key={tool.key} href={tool.href} label={tool.label} hint={tool.hint} icon={tool.icon} />
            ))}
          </div>
        </section>
      ) : null}

      <section className="space-y-2">
        <h2 className="text-[11px] font-medium uppercase tracking-wide text-ink-muted">
          {t("systemSection")}
        </h2>
        <div className="flex min-h-12 items-center gap-3 border border-border bg-surface px-3 py-2.5">
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-sm bg-muted text-ink">
            <FlaskConical className="h-4 w-4" strokeWidth={1.75} aria-hidden />
          </span>
          <div className="min-w-0 flex-1">
            <p className="text-[11px] text-ink-muted">{t("signedInAs")}</p>
            <p className="text-sm font-medium text-ink">
              {user?.username}
              {role ? <span className="text-ink-faint"> · {role}</span> : null}
            </p>
          </div>
          <button
            type="button"
            className="inline-flex items-center gap-1.5 rounded-sm border border-border px-2.5 py-1.5 text-xs text-ink-muted hover:bg-muted hover:text-ink"
            onClick={() => void logout()}
          >
            <LogOut className="h-3.5 w-3.5" aria-hidden />
            {t("logout")}
          </button>
        </div>
        <p className="text-[11px] text-ink-faint">{t("adminAclNote")}</p>
      </section>
    </div>
  );
}
