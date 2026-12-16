import { describe, expect, it } from "vitest";
import { layoutCellCount, layoutGridClass } from "@/lib/workspace-prefs";

describe("workspace prefs", () => {
  it("maps wall layouts to cell counts", () => {
    expect(layoutCellCount("1")).toBe(1);
    expect(layoutCellCount("2x2")).toBe(4);
    expect(layoutCellCount("3x3")).toBe(9);
    expect(layoutCellCount("4x4")).toBe(16);
  });

  it("maps wall layouts to grid classes", () => {
    expect(layoutGridClass("2x2")).toContain("grid-cols-2");
    expect(layoutGridClass("4x4")).toContain("grid-cols-4");
  });
});
