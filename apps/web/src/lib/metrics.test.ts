import { describe, expect, it } from "vitest";
import { fillBuckets, formatSeconds, rangeFor } from "@/lib/metrics";
import { zonedWallTimeToUtc } from "@/lib/time";

describe("metrics helpers", () => {
  it("rangeFor('today') spans the Jerusalem calendar day", () => {
    const now = zonedWallTimeToUtc(2026, 10, 6, 14, 30);
    const { from, to } = rangeFor("today", now);
    expect(from).toBe(zonedWallTimeToUtc(2026, 10, 6, 0, 0).toISOString());
    expect(to).toBe(zonedWallTimeToUtc(2026, 10, 7, 0, 0).toISOString());
  });

  it("rangeFor('7d') includes today and the 6 previous Jerusalem days", () => {
    const now = zonedWallTimeToUtc(2026, 10, 6, 14, 30);
    const { from } = rangeFor("7d", now);
    expect(from).toBe(zonedWallTimeToUtc(2026, 9, 30, 0, 0).toISOString());
  });

  it("fillBuckets produces hourly points for today and maps values by bucket start", () => {
    const now = zonedWallTimeToUtc(2026, 10, 6, 14, 30);
    const nine = zonedWallTimeToUtc(2026, 10, 6, 9, 0).toISOString();
    const points = fillBuckets(
      { metric_type: "zone_entries", bucket: "hour", points: [{ bucket_start: nine, value: 7, count: 7 }] },
      "today",
      now,
    );
    expect(points.length).toBeGreaterThanOrEqual(23);
    expect(points.find((point) => point.label === "09")).toEqual({ label: "09", value: 7 });
    expect(points.filter((p) => p.value > 0)).toHaveLength(1);
  });

  it("fillBuckets produces 7 daily points for 7d", () => {
    const now = zonedWallTimeToUtc(2026, 10, 6, 14, 30);
    const points = fillBuckets(null, "7d", now);
    expect(points).toHaveLength(7);
    expect(points[6].label).toBe("6/10");
  });

  it("formatSeconds is human friendly", () => {
    expect(formatSeconds(0)).toBe("—");
    expect(formatSeconds(20)).toBe("20 שנ׳");
    expect(formatSeconds(90)).toBe("1:30 דק׳");
    expect(formatSeconds(3660)).toBe("1:01 שע׳");
  });
});
