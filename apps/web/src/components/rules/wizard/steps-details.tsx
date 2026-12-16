"use client";

import { CalendarClock, ChevronDown } from "lucide-react";
import { useState } from "react";
import { Input } from "@/components/ui/Input";
import { ChoiceCard, ChoicePill } from "@/components/rules/wizard/ChoiceCard";
import { SEVERITY_CHOICES } from "@/components/rules/wizard/steps-security";
import { StepTitle, useWizard } from "@/components/rules/wizard/wizard-context";
import { durationShort } from "@/lib/rule-wizard/convert";
import { DURATION_CHOICES, THRESHOLD_CHOICES, WEEKDAYS, WINDOW_CHOICES, OBJECT_BY_ID } from "@/lib/rule-wizard/config";
import { cooldownAppliesToState } from "@/lib/rule-wizard/steps";
// ---------------------------------------------------------------------------
// Details: duration / direction / count
// ---------------------------------------------------------------------------

export function StepDetails() {
  const { state } = useWizard();
  const blocks: React.ReactNode[] = [];
  const needsDuration =
    state.action === "dwell" ||
    state.scenarioId === "extended_presence" ||
    state.scenarioId === "vehicle_passage_dwell"; // legacy id — still dwell
  if (needsDuration) blocks.push(<DurationBlock key="duration" />);
  if (state.action === "count") blocks.push(<CountBlock key="count" />);
  if (state.legacy?.presenceDurationSeconds) blocks.push(<LegacyPresenceNote key="legacy" />);

  const title = needsDuration
    ? "כמה זמן צריך להישאר?"
    : state.action === "count"
      ? "ספירה"
      : "פרטים";

  return (
    <div className="space-y-6">
      <StepTitle title={title} />
      {blocks}
    </div>
  );
}

function DurationBlock() {
  const { state, update } = useWizard();
  const isPreset = DURATION_CHOICES.some((d) => d.seconds === state.durationSeconds);
  const [custom, setCustom] = useState(!isPreset);
  const objectLabel =
    state.object && state.object !== "both" && OBJECT_BY_ID[state.object]
      ? OBJECT_BY_ID[state.object].label
      : state.objectFamilies.includes("VEHICLE") && !state.objectFamilies.includes("PERSON")
        ? "כלי רכב"
        : "האובייקט";
  return (
    <section className="space-y-3" data-testid="wizard-duration">
      <div className="flex flex-wrap gap-2">
        {DURATION_CHOICES.map((d) => (
          <ChoicePill
            key={d.seconds}
            label={d.label}
            selected={!custom && state.durationSeconds === d.seconds}
            onClick={() => {
              setCustom(false);
              update({ durationSeconds: d.seconds });
            }}
          />
        ))}
        <ChoicePill label="מותאם אישית" selected={custom} onClick={() => setCustom(true)} />
      </div>
      {custom ? (
        <div className="flex items-center gap-2">
          <Input
            type="number"
            min={1}
            inputMode="numeric"
            className="w-28"
            value={state.durationSeconds || ""}
            onChange={(e) => update({ durationSeconds: Math.max(0, Number(e.target.value) || 0) })}
          />
          <span className="text-sm text-ink-muted">שניות</span>
        </div>
      ) : null}
      <p className="text-sm text-ink-muted">
        {`החוק יפעל כש${objectLabel} נשאר באזור יותר מ־${durationShort(state.durationSeconds || 0)}.`}
      </p>
      {state.scenarioId === "extended_presence" || state.scenarioId === "vehicle_passage_dwell" ? (
        <p className="text-xs text-ink-muted">
          מודד שהייה באזור בלבד — אינו מזהה חסימה פיזית או רכב שנעצר במכוון. לבחירת רכב בלבד השתמשו בשלב האובייקט.
        </p>
      ) : null}
    </section>
  );
}

function CountBlock() {
  const { state, update } = useWizard();
  const plural =
    state.object && state.object !== "both" && OBJECT_BY_ID[state.object]
      ? OBJECT_BY_ID[state.object].plural
      : "אובייקטים";
  const thresholdPreset = THRESHOLD_CHOICES.includes(state.countThreshold);
  const [customThreshold, setCustomThreshold] = useState(!thresholdPreset);
  const windowPreset = WINDOW_CHOICES.some((w) => w.seconds === state.countWindowSeconds);
  const [customWindow, setCustomWindow] = useState(!windowPreset);

  return (
    <section className="space-y-4" data-testid="wizard-count">
      <h3 className="text-sm font-medium text-ink">האם ליצור אירוע כשמגיעים לכמות מסוימת?</h3>
      <div className="grid gap-2 sm:grid-cols-2">
        <ChoiceCard
          title="כן, כשמגיעים לכמות"
          description="נוסיף תנאי: לפחות X בתוך פרק זמן."
          selected={state.countThresholdEnabled}
          onClick={() => update({ countThresholdEnabled: true })}
          testId="wizard-count-threshold-yes"
        />
        <ChoiceCard
          title="לא, רק לספור"
          description="כל חצייה/כניסה נרשמת כאירוע ספירה עם סה״כ מצטבר."
          selected={!state.countThresholdEnabled}
          onClick={() => update({ countThresholdEnabled: false })}
          testId="wizard-count-threshold-no"
        />
      </div>

      {state.countThresholdEnabled ? (
        <div className="space-y-4 rounded-lg border border-border bg-surface p-4">
          <p className="text-sm text-ink">
            צור אירוע כשיש <span className="font-semibold">לפחות {state.countThreshold || "—"} {plural}</span> בתוך{" "}
            <span className="font-semibold">{durationShort(state.countWindowSeconds || 0)}</span>.
          </p>
          <div className="space-y-2">
            <p className="text-xs text-ink-muted">לפחות כמה?</p>
            <div className="flex flex-wrap gap-2">
              {THRESHOLD_CHOICES.map((n) => (
                <ChoicePill
                  key={n}
                  label={String(n)}
                  selected={!customThreshold && state.countThreshold === n}
                  onClick={() => {
                    setCustomThreshold(false);
                    update({ countThreshold: n });
                  }}
                />
              ))}
              <ChoicePill label="אחר" selected={customThreshold} onClick={() => setCustomThreshold(true)} />
              {customThreshold ? (
                <Input
                  type="number"
                  min={1}
                  inputMode="numeric"
                  className="w-24"
                  value={state.countThreshold || ""}
                  onChange={(e) => update({ countThreshold: Math.max(0, Number(e.target.value) || 0) })}
                />
              ) : null}
            </div>
          </div>
          <div className="space-y-2">
            <p className="text-xs text-ink-muted">בתוך כמה זמן?</p>
            <div className="flex flex-wrap gap-2">
              {WINDOW_CHOICES.map((w) => (
                <ChoicePill
                  key={w.seconds}
                  label={w.label}
                  selected={!customWindow && state.countWindowSeconds === w.seconds}
                  onClick={() => {
                    setCustomWindow(false);
                    update({ countWindowSeconds: w.seconds });
                  }}
                />
              ))}
              <ChoicePill label="אחר" selected={customWindow} onClick={() => setCustomWindow(true)} />
              {customWindow ? (
                <div className="flex items-center gap-2">
                  <Input
                    type="number"
                    min={1}
                    inputMode="numeric"
                    className="w-24"
                    value={state.countWindowSeconds ? Math.round(state.countWindowSeconds / 60) : ""}
                    onChange={(e) => update({ countWindowSeconds: Math.max(0, Number(e.target.value) || 0) * 60 })}
                  />
                  <span className="text-sm text-ink-muted">דקות</span>
                </div>
              ) : null}
            </div>
          </div>
        </div>
      ) : null}
    </section>
  );
}

function LegacyPresenceNote() {
  const { state } = useWizard();
  return (
    <p className="rounded-xl border border-dashed border-border bg-muted px-3 py-2 text-xs text-ink-muted">
      החוק דורש נוכחות של לפחות {durationShort(state.legacy?.presenceDurationSeconds ?? 0)} — ההגדרה נשמרת כפי שהיא.
    </p>
  );
}

// ---------------------------------------------------------------------------
// Conditions: schedule (optional, collapsed)
// ---------------------------------------------------------------------------

export function StepConditions() {
  const { state, update } = useWizard();
  const custom = state.schedule.mode === "custom";
  const [open, setOpen] = useState(custom);
  const sched = state.schedule;
  const afterHours = state.scenarioId === "after_hours_activity";
  const showCooldown = cooldownAppliesToState(state);

  const setCustom = (patch: Partial<{ from: string; to: string; days: number[] | null }>) => {
    const base =
      sched.mode === "custom"
        ? sched
        : { mode: "custom" as const, from: afterHours ? "22:00" : "08:00", to: afterHours ? "06:00" : "18:00", days: null };
    update({ schedule: { ...base, ...patch, mode: "custom" } });
  };

  const allDays = sched.mode !== "custom" || sched.days === null;

  return (
    <div className="space-y-4">
      <StepTitle
        title={afterHours ? "מתי ההתראה פעילה?" : "מתי החוק פעיל?"}
        hint={
          afterHours
            ? "הגדירו את חלון השעות שבהן נוכחות תיצור התראה (כולל חציית חצות)."
            : undefined
        }
      />
      {afterHours ? (
        <p className="rounded-md border border-border bg-muted px-3 py-2 text-xs text-ink-muted" data-testid="wizard-after-hours-hint">
          השעות למטה הן שעות <span className="font-medium text-ink">פעילות ההתראה</span> — לא שעות הפעילות העסקית.
          לדוגמה 22:00–06:00 = התראה בלילה.
        </p>
      ) : null}
      <div className="grid gap-2 sm:grid-cols-2" data-testid="wizard-step-when">
        {!afterHours ? (
          <ChoiceCard
            icon={CalendarClock}
            title="כל הזמן"
            description="החוק פעיל 24/7."
            selected={!custom}
            onClick={() => {
              update({ schedule: { mode: "always" } });
              setOpen(false);
            }}
            testId="wizard-schedule-always"
          />
        ) : null}
        <ChoiceCard
          icon={CalendarClock}
          title={afterHours ? "שעות פעילות התראה" : "בשעות מוגדרות"}
          description={afterHours ? "חובה להגדיר חלון שעות." : "למשל בלילה או מחוץ לשעות הפעילות."}
          selected={custom}
          onClick={() => {
            if (!custom) setCustom({});
            setOpen(true);
          }}
          testId="wizard-schedule-custom"
        />
      </div>

      {custom ? (
        <div className="rounded-lg border border-border bg-surface">
          <button
            type="button"
            className="flex min-h-11 w-full items-center justify-between px-4 text-sm font-medium text-ink"
            onClick={() => setOpen((v) => !v)}
            aria-expanded={open}
          >
            <span>
              {sched.mode === "custom" ? `${sched.from}–${sched.to}` : ""}
              {allDays ? " · כל יום" : ""}
            </span>
            <ChevronDown className={`h-4 w-4 transition ${open ? "rotate-180" : ""}`} strokeWidth={1.75} aria-hidden />
          </button>
          {open && sched.mode === "custom" ? (
            <div className="space-y-4 border-t border-border p-4" data-testid="wizard-schedule-editor">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block text-xs text-ink-muted">משעה</label>
                  <Input type="time" value={sched.from} onChange={(e) => setCustom({ from: e.target.value })} />
                </div>
                <div>
                  <label className="mb-1 block text-xs text-ink-muted">עד שעה</label>
                  <Input type="time" value={sched.to} onChange={(e) => setCustom({ to: e.target.value })} />
                </div>
              </div>
              {sched.from > sched.to ? (
                <p className="text-xs text-ink-muted">הטווח חוצה חצות — החוק יפעל מהערב ועד הבוקר שאחריו.</p>
              ) : null}
              <div className="space-y-2">
                <p className="text-xs text-ink-muted">באילו ימים?</p>
                <div className="flex flex-wrap gap-2">
                  <ChoicePill label="כל יום" selected={allDays} onClick={() => setCustom({ days: null })} />
                  {WEEKDAYS.map((d) => {
                    const selected = !allDays && (sched.days ?? []).includes(d.value);
                    return (
                      <ChoicePill
                        key={d.value}
                        label={d.short}
                        selected={selected}
                        onClick={() => {
                          const current = allDays ? [] : [...(sched.days ?? [])];
                          const next = selected ? current.filter((v) => v !== d.value) : [...current, d.value];
                          setCustom({ days: next });
                        }}
                      />
                    );
                  })}
                </div>
              </div>
            </div>
          ) : null}
        </div>
      ) : null}

      <section className="space-y-2" data-testid="wizard-severity">
        <h3 className="text-sm font-medium text-ink">חומרת האירוע</h3>
        <div className="flex flex-wrap gap-2">
          {SEVERITY_CHOICES.map((s) => (
            <ChoicePill
              key={s.id}
              label={`${s.label} · ${s.hint}`}
              selected={state.severity === s.id}
              onClick={() => update({ severity: s.id })}
            />
          ))}
        </div>
      </section>

      {showCooldown ? (
        <section className="space-y-2" data-testid="wizard-cooldown">
          <h3 className="text-sm font-medium text-ink">המתנה על אותו אובייקט</h3>
          <p className="text-xs text-ink-muted">
            מונע התראות חוזרות כל עוד <span className="text-ink">אותו אובייקט</span> נשאר באזור.
            אובייקט חדש אחר (למשל רכב אחרי אדם) יתריע מיד — גם בתוך חלון ההמתנה.
          </p>
          <div className="flex items-center gap-2">
            <Input
              type="number"
              min={0}
              inputMode="numeric"
              className="w-28"
              value={state.cooldownSeconds}
              onChange={(e) => update({ cooldownSeconds: Math.max(0, Number(e.target.value) || 0) })}
            />
            <span className="text-sm text-ink-muted">שניות</span>
          </div>
        </section>
      ) : (
        <p className="text-xs text-ink-muted" data-testid="wizard-cooldown-exempt">
          לתרחיש זה אין המתנה בין התראות — כל כניסה/חצייה מאושרת של אובייקט נרשמת בנפרד.
        </p>
      )}
    </div>
  );
}
