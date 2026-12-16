"use client";

import {
  ArrowLeftRight,
  Bike,
  Bus,
  Car,
  Moon,
  ScanEye,
  ShieldAlert,
  Timer,
  Truck,
  User,
  Users,
  type LucideIcon,
} from "lucide-react";
import { ChoiceCard, ChoicePill } from "@/components/rules/wizard/ChoiceCard";
import { StepTitle, useWizard } from "@/components/rules/wizard/wizard-context";
import { DETAILED_OBJECT_CHOICES } from "@/lib/rule-wizard/config";
import { SECURITY_SCENARIOS, SCENARIO_BY_ID, type SecurityScenarioId } from "@/lib/rule-wizard/scenarios";
import type { WizardSeverity } from "@/lib/rule-wizard/types";

const SCENARIO_ICONS: Record<string, LucideIcon> = {
  ShieldAlert,
  ArrowLeftRight,
  Timer,
  Moon,
  Car,
  ScanEye,
};

export function StepScenario() {
  const { state, choose } = useWizard();
  return (
    <div className="space-y-4" data-testid="wizard-scenario">
      <StepTitle
        title="איזה תרחיש אבטחה?"
        hint="בחרו את סוג ההתראה. ההגדרות בהמשך יותאמו לתרחיש."
      />
      <ul className="grid gap-3 sm:grid-cols-2">
        {SECURITY_SCENARIOS.map((sc) => {
          const Icon = SCENARIO_ICONS[sc.icon] ?? ShieldAlert;
          const selected = state.scenarioId === sc.id;
          return (
            <li key={sc.id}>
              <ChoiceCard
                title={sc.labelHe}
                description={sc.descriptionHe}
                selected={selected}
                icon={Icon}
                onClick={() =>
                  choose({
                    scenarioId: sc.id as SecurityScenarioId,
                    action: null,
                    entryMode: sc.defaultEntryMode,
                    durationSeconds: sc.defaultDurationSeconds,
                    direction: sc.defaultDirection,
                    severity: sc.defaultSeverity,
                    cooldownSeconds: sc.defaultCooldownSeconds,
                    useFullFrame: sc.geometry === "zone_or_full_frame",
                    zoneId: sc.geometry === "line" ? null : state.zoneId,
                    lineId: sc.geometry === "line" ? state.lineId : null,
                    objectFamilies:
                      sc.objects === "vehicle_only" ? ["VEHICLE"] : state.objectFamilies.length ? state.objectFamilies : ["PERSON"],
                    object: sc.objects === "vehicle_only" ? "vehicle" : state.object,
                    schedule:
                      sc.requiresAlarmSchedule && state.schedule.mode === "always"
                        ? { mode: "custom", from: "22:00", to: "06:00", days: null }
                        : state.schedule,
                  })
                }
                testId={`wizard-scenario-${sc.id}`}
              />
            </li>
          );
        })}
      </ul>
    </div>
  );
}

export function StepSecurityObject() {
  const { state, update, choose } = useWizard();
  const sc = state.scenarioId ? SCENARIO_BY_ID[state.scenarioId] : null;
  const vehicleOnly = sc?.objects === "vehicle_only";

  return (
    <div className="space-y-5" data-testid="wizard-security-object">
      <StepTitle title="מה נרצה לזהות?" hint="משפחה שלמה או מחלקות מפורטות מהגלאי." />

      {!vehicleOnly ? (
        <div className="flex flex-wrap gap-2">
          <ChoicePill
            label="לפי משפחה"
            selected={state.objectMode === "family"}
            onClick={() => update({ objectMode: "family", objectClasses: [] })}
          />
          <ChoicePill
            label="מחלקות מפורטות"
            selected={state.objectMode === "detailed"}
            onClick={() => update({ objectMode: "detailed", objectFamilies: [] })}
          />
        </div>
      ) : null}

      {state.objectMode === "family" || vehicleOnly ? (
        <ul className="grid gap-3 sm:grid-cols-2" data-testid="wizard-family-list">
          {!vehicleOnly ? (
            <li>
              <ChoiceCard
                title="אדם"
                description="משפחת PERSON"
                selected={state.objectFamilies.length === 1 && state.objectFamilies[0] === "PERSON"}
                icon={User}
                onClick={() => choose({ objectMode: "family", objectFamilies: ["PERSON"], object: "person", objectClasses: [] })}
                testId="wizard-family-person"
              />
            </li>
          ) : null}
          <li>
            <ChoiceCard
              title="כלי רכב"
              description="מכונית, משאית, אוטובוס, אופנוע, אופניים"
              selected={state.objectFamilies.length === 1 && state.objectFamilies[0] === "VEHICLE"}
              icon={Car}
              onClick={() => choose({ objectMode: "family", objectFamilies: ["VEHICLE"], object: "vehicle", objectClasses: [] })}
              testId="wizard-family-vehicle"
            />
          </li>
          {!vehicleOnly ? (
            <li className="sm:col-span-2">
              <ChoiceCard
                title="אדם ורכב"
                description="שתי המשפחות"
                selected={state.objectFamilies.length === 2}
                icon={Users}
                onClick={() =>
                  choose({ objectMode: "family", objectFamilies: ["PERSON", "VEHICLE"], object: "both", objectClasses: [] })
                }
                testId="wizard-family-both"
              />
            </li>
          ) : null}
        </ul>
      ) : (
        <ul className="grid gap-2 sm:grid-cols-2" data-testid="wizard-detailed-list">
          {DETAILED_OBJECT_CHOICES.filter((o) => !vehicleOnly || o.id !== "person").map((o) => {
            const selected = state.objectClasses.includes(o.id);
            const Icon =
              o.id === "person" ? User : o.id === "truck" ? Truck : o.id === "bus" ? Bus : o.id === "motorcycle" || o.id === "bicycle" ? Bike : Car;
            return (
              <li key={o.id}>
                <button
                  type="button"
                  aria-pressed={selected}
                  data-testid={`wizard-class-${o.id}`}
                  onClick={() => {
                    const next = selected
                      ? state.objectClasses.filter((c) => c !== o.id)
                      : [...state.objectClasses, o.id];
                    update({ objectMode: "detailed", objectClasses: next, objectFamilies: [], object: null });
                  }}
                  className={`flex w-full items-center gap-3 rounded-lg border px-3 py-3 text-start transition ${
                    selected ? "border-accent bg-accent-soft/40" : "border-border hover:border-border-strong"
                  }`}
                >
                  <Icon className="h-4 w-4 shrink-0 text-ink-muted" strokeWidth={1.75} aria-hidden />
                  <span className="text-sm font-medium text-ink">{o.label}</span>
                </button>
              </li>
            );
          })}
        </ul>
      )}

      {state.scenarioId === "restricted_area_intrusion" ? (
        <section className="space-y-3 rounded-lg border border-border bg-surface p-3" data-testid="wizard-entry-mode">
          <h3 className="text-sm font-medium text-ink">מתי להפעיל התראה?</h3>
          <ChoiceCard
            title="כניסה מאושרת מבחוץ פנימה בלבד"
            description="רק מעבר שנצפה מחוץ לאזור אל תוכו. הופעה ראשונה בתוך האזור לא נחשבת חדירה."
            selected={state.entryMode === "outside_to_inside"}
            onClick={() => update({ entryMode: "outside_to_inside" })}
            testId="wizard-entry-outside"
          />
          <ChoiceCard
            title="נוכחות מאושרת באזור"
            description="כולל אובייקט שהופיע לראשונה בתוך האזור (appeared_inside). אינה מציגה זאת כחציית גבול."
            selected={state.entryMode === "confirmed_presence"}
            onClick={() => update({ entryMode: "confirmed_presence" })}
            testId="wizard-entry-presence"
          />
        </section>
      ) : null}
    </div>
  );
}

export const SEVERITY_CHOICES: { id: WizardSeverity; label: string; hint: string }[] = [
  { id: "info", label: "מידע", hint: "עדיפות נמוכה" },
  { id: "warning", label: "אזהרה", hint: "ברירת מחדל" },
  { id: "critical", label: "קריטי", hint: "דורש תשומת לב" },
];
