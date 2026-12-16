/**
 * Command & control navigation — six primary workspaces.
 *
 * Desktop: persistent right-side rail (RTL).
 * Mobile: bottom nav (max 5) + More for secondary.
 *
 * Route compatibility: legacy /rules, /insights, /settings, /cameras paths remain valid.
 */
import {
  Activity,
  Bell,
  Camera,
  FlaskConical,
  Gauge,
  History,
  type LucideIcon,
  MoreHorizontal,
  Radar,
  Search,
  Settings,
  Shield,
  Workflow,
} from "lucide-react";
import type { HubInfo } from "@/lib/types";

export type NavItem = {
  href: string;
  label: string;
  icon: LucideIcon;
  /** When true the item is "active" only on an exact match (used for "/"). */
  exact?: boolean;
  /** Compact rail label (optional shorter Hebrew). */
  shortLabel?: string;
};

/** 1 — Control & Monitoring (primary operator home). */
export const NAV_CONTROL: NavItem = {
  href: "/",
  label: "שליטה ובקרה",
  shortLabel: "שליטה",
  icon: Radar,
  exact: true,
};

/** 2 — Security Event Center. */
export const NAV_EVENTS: NavItem = { href: "/events", label: "אירועים", icon: Bell };

/** 3 — Camera management (separate from monitoring wall). */
export const NAV_CAMERAS: NavItem = { href: "/cameras", label: "מצלמות", icon: Camera };

/** 4 — Investigation (semantic / historical search). */
export const NAV_INVESTIGATION: NavItem = {
  href: "/investigation",
  label: "חקירה",
  icon: Search,
};

/** 5 — Activity / metrics. */
export const NAV_ACTIVITY: NavItem = { href: "/activity", label: "פעילות", icon: Gauge };

/** 6 — Administration. */
export const NAV_ADMIN: NavItem = { href: "/admin", label: "ניהול", icon: Shield };

/** Legacy aliases kept for transitional imports. */
export const NAV_HOME = NAV_CONTROL;
export const NAV_RULES: NavItem = { href: "/rules", label: "חוקים ואוטומציות", icon: Workflow };
export const NAV_INSIGHTS: NavItem = { href: "/insights", label: "תובנות", icon: Activity };
export const NAV_SETTINGS: NavItem = { href: "/settings", label: "הגדרות", icon: Settings };
export const NAV_SYSTEM_STATUS: NavItem = {
  href: "/system-status",
  label: "מצב המערכת",
  icon: Activity,
};
export const NAV_MORE: NavItem = { href: "/more", label: "עוד", icon: MoreHorizontal };

/** Desktop right rail — six primary workspaces. */
export const DESKTOP_RAIL_NAV: NavItem[] = [
  NAV_CONTROL,
  NAV_EVENTS,
  NAV_CAMERAS,
  NAV_INVESTIGATION,
  NAV_ACTIVITY,
  NAV_ADMIN,
];

/** Mobile bottom navigation — max 5 items. */
export const MOBILE_NAV: NavItem[] = [
  NAV_CONTROL,
  NAV_EVENTS,
  NAV_CAMERAS,
  NAV_ACTIVITY,
  NAV_MORE,
];

/** Drawer / more menu — product areas including legacy links. */
export const DRAWER_NAV: NavItem[] = [
  NAV_CONTROL,
  NAV_EVENTS,
  NAV_CAMERAS,
  NAV_INVESTIGATION,
  NAV_ACTIVITY,
  NAV_ADMIN,
  NAV_RULES,
  NAV_SYSTEM_STATUS,
  NAV_SETTINGS,
];

/** @deprecated use DESKTOP_RAIL_NAV / DRAWER_NAV */
export const DESKTOP_NAV = DESKTOP_RAIL_NAV;

export type DevTool = NavItem & {
  hint: string;
  key: "video_lab" | "simulate" | "benchmarks" | "semantic_lab";
};

export const DEV_TOOLS: DevTool[] = [
  {
    key: "video_lab",
    href: "/dev/video-lab",
    label: "מעבדת וידאו",
    hint: "העלאת MP4 → זיהוי אמיתי → אזורים → חוקים → אירועים ומדדים",
    icon: FlaskConical,
  },
  {
    key: "semantic_lab",
    href: "/dev/semantic-lab",
    label: "מעבדת חיפוש סמנטי",
    hint: "אינדוקס וידאו מקומי + חיפוש בשפה טבעית (עברית/אנגלית)",
    icon: Search,
  },
  {
    key: "simulate",
    href: "/dev/simulate",
    label: "סימולציה",
    hint: "הזרקת זיהויים מדומים לבדיקת חוקים ואירועים",
    icon: FlaskConical,
  },
  {
    key: "benchmarks",
    href: "/dev/video-lab?view=history",
    label: "היסטוריית benchmark",
    hint: "הרצות ניתוח שמורות, בדיקת דיוק ו-False Positives",
    icon: History,
  },
];

/** Dev tools are visible only in a development environment and only when the matching feature flag is on. */
export function isDevEnvironment(hub: HubInfo | null | undefined): boolean {
  const env = hub?.environment;
  return env === "development" || env === "dev" || env === "local";
}

export function availableDevTools(hub: HubInfo | null | undefined): DevTool[] {
  if (!isDevEnvironment(hub)) return [];
  const features = hub?.features ?? {};
  return DEV_TOOLS.filter((tool) => {
    if (tool.key === "simulate") return features.simulate_detections === true;
    if (tool.key === "semantic_lab") return features.semantic_search === true;
    return features.video_lab === true;
  });
}

export function isNavActive(item: NavItem, pathname: string): boolean {
  if (item.exact) {
    // Control home: only "/" (not /cameras — cameras is its own workspace).
    if (item.href === "/") return pathname === "/";
    return pathname === item.href;
  }
  const base = item.href.split("?")[0];
  if (item.href === "/cameras") {
    return pathname === "/cameras" || pathname.startsWith("/cameras/");
  }
  if (item.href === "/investigation") {
    return (
      pathname === "/investigation" ||
      pathname.startsWith("/investigation/") ||
      pathname.startsWith("/dev/semantic-lab")
    );
  }
  if (item.href === "/activity") {
    return pathname === "/activity" || pathname === "/insights" || pathname.startsWith("/insights/");
  }
  if (item.href === "/admin") {
    return (
      pathname === "/admin" ||
      pathname === "/settings" ||
      pathname.startsWith("/settings/") ||
      pathname === "/system-status" ||
      pathname === "/more"
    );
  }
  return pathname === base || pathname.startsWith(`${base}/`);
}

/** The "more" tab on mobile covers admin + investigation + settings + dev. */
export function isMoreActive(pathname: string): boolean {
  return (
    isNavActive(NAV_MORE, pathname) ||
    isNavActive(NAV_ADMIN, pathname) ||
    isNavActive(NAV_INVESTIGATION, pathname) ||
    isNavActive(NAV_SETTINGS, pathname) ||
    isNavActive(NAV_SYSTEM_STATUS, pathname) ||
    pathname.startsWith("/dev/")
  );
}
