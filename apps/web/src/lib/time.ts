/**
 * Absolute timestamps are UTC instants.
 * Display uses the configured operator timezone (default Asia/Jerusalem).
 * Relative video seconds and durations are not parsed here.
 */

export const DISPLAY_TIME_ZONE =
  process.env.NEXT_PUBLIC_VL_DISPLAY_TIMEZONE?.trim() || "Asia/Jerusalem";

const HAS_ZONE = /(?:Z|[+-]\d{2}:?\d{2})$/i;

/** Parse an API timestamp. A missing timezone is UTC, matching the backend contract. */
export function parseInstant(iso: string): Date {
  const raw = iso.trim();
  if (!raw) return new Date(Number.NaN);
  let text = raw.includes("T") ? raw : raw.replace(" ", "T");
  if (!HAS_ZONE.test(text) && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(text)) {
    text = `${text}Z`;
  }
  return new Date(text);
}

export function instantMs(iso: string): number {
  return parseInstant(iso).getTime();
}

type ZoneParts = {
  year: number;
  month: number;
  day: number;
  hour: number;
  minute: number;
  second: number;
};

export function zonedParts(date: Date, timeZone: string = DISPLAY_TIME_ZONE): ZoneParts {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
  }).formatToParts(date);
  const read = (type: Intl.DateTimeFormatPartTypes) =>
    Number(parts.find((part) => part.type === type)?.value ?? "0");
  return {
    year: read("year"),
    month: read("month"),
    day: read("day"),
    hour: read("hour"),
    minute: read("minute"),
    second: read("second"),
  };
}

export function zonedDayKey(date: Date, timeZone: string = DISPLAY_TIME_ZONE): string {
  const parts = zonedParts(date, timeZone);
  return `${parts.year}-${String(parts.month).padStart(2, "0")}-${String(parts.day).padStart(2, "0")}`;
}

function partsAsUtcMs(parts: ZoneParts): number {
  return Date.UTC(parts.year, parts.month - 1, parts.day, parts.hour, parts.minute, parts.second);
}

/** Convert a wall time in `timeZone` to a UTC instant. DST-safe via offset reconciliation. */
export function zonedWallTimeToUtc(
  year: number,
  month: number,
  day: number,
  hour: number,
  minute: number,
  timeZone: string = DISPLAY_TIME_ZONE,
): Date {
  const desired = Date.UTC(year, month - 1, day, hour, minute, 0);
  let utc = desired;
  for (let i = 0; i < 4; i += 1) {
    const shown = partsAsUtcMs(zonedParts(new Date(utc), timeZone));
    const delta = desired - shown;
    if (delta === 0) break;
    utc += delta;
  }
  return new Date(utc);
}

export function startOfZonedDay(date: Date, timeZone: string = DISPLAY_TIME_ZONE): Date {
  const parts = zonedParts(date, timeZone);
  return zonedWallTimeToUtc(parts.year, parts.month, parts.day, 0, 0, timeZone);
}

export function addZonedDays(dayStart: Date, days: number, timeZone: string = DISPLAY_TIME_ZONE): Date {
  const parts = zonedParts(dayStart, timeZone);
  const shifted = new Date(Date.UTC(parts.year, parts.month - 1, parts.day + days));
  return zonedWallTimeToUtc(
    shifted.getUTCFullYear(),
    shifted.getUTCMonth() + 1,
    shifted.getUTCDate(),
    0,
    0,
    timeZone,
  );
}

export function formatDateTime(iso: string, timeZone: string = DISPLAY_TIME_ZONE): string {
  try {
    return new Intl.DateTimeFormat("he-IL", {
      day: "2-digit",
      month: "2-digit",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
      timeZone,
    }).format(parseInstant(iso));
  } catch {
    return iso;
  }
}

export function formatClockTime(
  iso: string,
  options: { seconds?: boolean; timeZone?: string } = {},
): string {
  const timeZone = options.timeZone ?? DISPLAY_TIME_ZONE;
  try {
    return new Intl.DateTimeFormat("he-IL", {
      hour: "2-digit",
      minute: "2-digit",
      second: options.seconds ? "2-digit" : undefined,
      hour12: false,
      timeZone,
    }).format(parseInstant(iso));
  } catch {
    return iso;
  }
}

export function formatFeedClock(iso: string, now: Date = new Date(), timeZone: string = DISPLAY_TIME_ZONE): string {
  try {
    const date = parseInstant(iso);
    const time = formatClockTime(iso, { seconds: true, timeZone });
    if (zonedDayKey(date, timeZone) === zonedDayKey(now, timeZone)) return time;
    const day = new Intl.DateTimeFormat("he-IL", {
      day: "2-digit",
      month: "2-digit",
      timeZone,
    }).format(date);
    return `${day} ${time}`;
  } catch {
    return iso;
  }
}

export function isSameZonedDay(iso: string, now: Date = new Date(), timeZone: string = DISPLAY_TIME_ZONE): boolean {
  return zonedDayKey(parseInstant(iso), timeZone) === zonedDayKey(now, timeZone);
}

/** datetime-local value in the display timezone. */
export function toZonedInput(iso?: string, timeZone: string = DISPLAY_TIME_ZONE): string {
  if (!iso) return "";
  try {
    const parts = zonedParts(parseInstant(iso), timeZone);
    const pad = (n: number) => String(n).padStart(2, "0");
    return `${parts.year}-${pad(parts.month)}-${pad(parts.day)}T${pad(parts.hour)}:${pad(parts.minute)}`;
  } catch {
    return "";
  }
}

/** Interpret a datetime-local wall time in the display timezone and return UTC ISO. */
export function fromZonedInput(local: string, timeZone: string = DISPLAY_TIME_ZONE): string | undefined {
  if (!local) return undefined;
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(local);
  if (!match) return undefined;
  const date = zonedWallTimeToUtc(
    Number(match[1]),
    Number(match[2]),
    Number(match[3]),
    Number(match[4]),
    Number(match[5]),
    timeZone,
  );
  if (Number.isNaN(date.getTime())) return undefined;
  return date.toISOString();
}

export function formatNow(timeZone: string = DISPLAY_TIME_ZONE, withSeconds = true): string {
  return new Intl.DateTimeFormat("he-IL", {
    weekday: "short",
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: withSeconds ? "2-digit" : undefined,
    hour12: false,
    timeZone,
  }).format(new Date());
}
