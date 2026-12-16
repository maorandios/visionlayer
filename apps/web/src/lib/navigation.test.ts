import { describe, expect, it } from "vitest";
import {
  DESKTOP_RAIL_NAV,
  DRAWER_NAV,
  MOBILE_NAV,
  NAV_MORE,
  availableDevTools,
  isMoreActive,
  isNavActive,
} from "@/lib/navigation";
import type { HubInfo } from "@/lib/types";

const devHub: HubInfo = {
  name: "VisionLayer",
  version: "0.1.0",
  environment: "development",
  features: { simulate_detections: true, video_lab: true },
};

describe("navigation model", () => {
  it("desktop rail has six command-control workspaces", () => {
    expect(DESKTOP_RAIL_NAV.map((i) => i.label)).toEqual([
      "שליטה ובקרה",
      "אירועים",
      "מצלמות",
      "חקירה",
      "פעילות",
      "ניהול",
    ]);
  });

  it("mobile bottom nav has exactly 5 items", () => {
    expect(MOBILE_NAV.map((i) => i.label)).toEqual([
      "שליטה ובקרה",
      "אירועים",
      "מצלמות",
      "פעילות",
      "עוד",
    ]);
  });

  it("drawer lists product areas including admin and legacy links", () => {
    expect(DRAWER_NAV.map((i) => i.label)).toContain("שליטה ובקרה");
    expect(DRAWER_NAV.map((i) => i.label)).toContain("ניהול");
    expect(DRAWER_NAV.map((i) => i.label)).toContain("הגדרות");
    expect(DRAWER_NAV.some((i) => i.href.startsWith("/dev/"))).toBe(false);
  });

  it("dev tools are hidden outside development or when feature flags are off", () => {
    expect(availableDevTools({ ...devHub, environment: "production" })).toEqual([]);
    expect(availableDevTools(null)).toEqual([]);
    expect(availableDevTools({ ...devHub, features: {} })).toEqual([]);
    expect(availableDevTools({ ...devHub, features: { video_lab: true } }).map((d) => d.key)).toEqual([
      "video_lab",
      "benchmarks",
    ]);
    expect(availableDevTools(devHub).map((d) => d.key)).toEqual(["video_lab", "simulate", "benchmarks"]);
    expect(
      availableDevTools({
        ...devHub,
        features: { video_lab: true, semantic_search: true },
      }).map((d) => d.key),
    ).toEqual(["video_lab", "semantic_lab", "benchmarks"]);
  });

  it("active state: control is only /, cameras covers /cameras, admin covers settings", () => {
    const control = DESKTOP_RAIL_NAV[0];
    expect(isNavActive(control, "/")).toBe(true);
    expect(isNavActive(control, "/cameras")).toBe(false);
    expect(isNavActive(DESKTOP_RAIL_NAV[2], "/cameras")).toBe(true);
    expect(isNavActive(DESKTOP_RAIL_NAV[2], "/cameras/cam_1")).toBe(true);
    expect(isNavActive(DESKTOP_RAIL_NAV[1], "/events")).toBe(true);
    expect(isNavActive(DESKTOP_RAIL_NAV[5], "/settings")).toBe(true);
    expect(isNavActive(DESKTOP_RAIL_NAV[5], "/admin")).toBe(true);
    expect(isNavActive(DESKTOP_RAIL_NAV[3], "/dev/semantic-lab")).toBe(true);
    expect(isNavActive(DESKTOP_RAIL_NAV[4], "/insights")).toBe(true);
    expect(isMoreActive("/settings")).toBe(true);
    expect(isMoreActive("/dev/video-lab")).toBe(true);
    expect(isMoreActive("/events")).toBe(false);
    expect(isNavActive(NAV_MORE, "/more")).toBe(true);
  });
});
