import { metricTypeConfig } from "@/lib/vision-capabilities";
import type { MetricWizardState } from "@/lib/metric-wizard/types";

export function metricWizardErrors(state: MetricWizardState): string[] {
  const errors: string[] = [];
  if (!state.metricType) {
    errors.push("בחרו מה למדוד");
    return errors;
  }
  if (!state.objectType && state.metricType && !state.metricType.startsWith("alerts_")) {
    errors.push("בחרו סוג אובייקט");
    return errors;
  }

  const cfg = metricTypeConfig(state.metricType);
  if (cfg.spatial === "line") {
    if (!state.lineId) errors.push("בחרו או צרו קו");
    if (cfg.direction === true && state.direction !== "a_to_b" && state.direction !== "b_to_a") {
      errors.push("בחרו כיוון");
    }
    if (
      cfg.direction === "optional" &&
      state.direction != null &&
      state.direction !== "any" &&
      state.direction !== "a_to_b" &&
      state.direction !== "b_to_a"
    ) {
      errors.push("בחרו כיוון");
    }
  } else if (cfg.spatial === "zone") {
    if (!state.zoneId) errors.push("בחרו או צרו אזור");
  } else if (cfg.spatial === "optional_zone") {
    if (state.scopeType === "zone" && !state.zoneId) errors.push("בחרו או צרו אזור");
  } else if (cfg.spatial === "flexible") {
    if (state.scopeType === "zone" && !state.zoneId) errors.push("בחרו או צרו אזור");
    if (state.scopeType === "line" && !state.lineId) errors.push("בחרו או צרו קו");
  }

  if (!state.name.trim()) errors.push("תנו למדד שם");
  return errors;
}

export function canAdvance(step: string, state: MetricWizardState): boolean {
  if (step === "type") return !!state.metricType;
  if (step === "object") return !!state.objectType || Boolean(state.metricType?.startsWith("alerts_"));
  if (step === "place") {
    const cfg = state.metricType ? metricTypeConfig(state.metricType) : null;
    if (!cfg) return false;
    if (cfg.spatial === "line") {
      if (!state.lineId) return false;
      if (cfg.direction === true) return state.direction === "a_to_b" || state.direction === "b_to_a";
      return state.direction === "any" || state.direction === "a_to_b" || state.direction === "b_to_a";
    }
    if (cfg.spatial === "zone") return !!state.zoneId;
    if (cfg.spatial === "optional_zone") {
      return state.scopeType === "camera" || !!state.zoneId;
    }
    if (cfg.spatial === "camera") return true;
    if (cfg.spatial === "flexible") {
      if (state.scopeType === "zone") return !!state.zoneId;
      if (state.scopeType === "line") return !!state.lineId;
      return true;
    }
  }
  if (step === "settings") return true;
  return true;
}
