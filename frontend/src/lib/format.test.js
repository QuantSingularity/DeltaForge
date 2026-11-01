import { afterEach, describe, expect, it, vi } from "vitest";
import {
  ago,
  dirBg,
  dirClass,
  eventColor,
  heatStyle,
  pct,
  pnlClass,
  signed,
  usd,
} from "./format";

describe("usd", () => {
  it("groups thousands and pads to two decimals", () => {
    expect(usd(1234567.8)).toBe("1,234,567.80");
  });

  it("honours a custom number of decimals", () => {
    expect(usd(3.14159, 3)).toBe("3.142");
    expect(usd(42, 0)).toBe("42");
  });

  it("treats a missing value as zero", () => {
    expect(usd(null)).toBe("0.00");
    expect(usd(undefined)).toBe("0.00");
  });
});

describe("signed", () => {
  it("adds a plus sign to gains and to zero", () => {
    expect(signed(5)).toBe("+5.00");
    expect(signed(0)).toBe("+0.00");
  });

  it("keeps the minus sign on losses", () => {
    expect(signed(-1234.5)).toBe("-1,234.50");
  });
});

describe("pct", () => {
  it("shows one decimal by default", () => {
    expect(pct(12.345)).toBe("12.3%");
  });

  it("honours a custom number of decimals", () => {
    expect(pct(12.345, 2)).toBe("12.35%");
    expect(pct(12.5, 0)).toBe("13%");
  });

  it("treats a missing value as zero", () => {
    expect(pct(null)).toBe("0.0%");
  });
});

describe("ago", () => {
  const NOW_SECONDS = 1_000_000;

  afterEach(() => {
    vi.useRealTimers();
  });

  function at(secondsAgo) {
    vi.useFakeTimers();
    vi.setSystemTime(NOW_SECONDS * 1000);
    return ago(NOW_SECONDS - secondsAgo);
  }

  it.each([
    [0, "0s"],
    [59, "59s"],
    [60, "1m"],
    [3599, "59m"],
    [3600, "1h"],
    [7300, "2h"],
  ])("reports %d seconds as %s", (secondsAgo, expected) => {
    expect(at(secondsAgo)).toBe(expected);
  });

  it("never reports a negative age for a timestamp in the future", () => {
    expect(at(-30)).toBe("0s");
  });
});

describe("direction and PnL classes", () => {
  it.each([
    ["BUY", "text-buy"],
    ["SELL", "text-sell"],
    ["FLAT", "text-flat"],
    [undefined, "text-flat"],
  ])("dirClass maps %s to %s", (direction, expected) => {
    expect(dirClass(direction)).toBe(expected);
  });

  it("dirBg gives each side its own badge", () => {
    expect(dirBg("BUY")).toContain("bg-buy/15");
    expect(dirBg("SELL")).toContain("bg-sell/15");
    expect(dirBg("FLAT")).toContain("bg-panel-800/60");
  });

  it("pnlClass treats zero as a gain", () => {
    expect(pnlClass(10)).toBe("text-buy");
    expect(pnlClass(0)).toBe("text-buy");
    expect(pnlClass(-0.01)).toBe("text-sell");
  });
});

describe("eventColor", () => {
  it.each([
    ["ENTRY", "text-ember-bright"],
    ["EXIT_WIN", "text-buy"],
    ["EXIT_LOSS", "text-sell"],
    ["TRAIL", "text-warn"],
    ["INFO", "text-ink-muted"],
  ])("colours %s as %s", (type, expected) => {
    expect(eventColor(type)).toBe(expected);
  });

  it("falls back to the muted colour for unknown event types", () => {
    expect(eventColor("SOMETHING_NEW")).toBe("text-ink-muted");
  });
});

describe("heatStyle", () => {
  it("is neutral for a flat signal or no confidence", () => {
    const neutral = { background: "rgba(74,86,103,0.12)" };

    expect(heatStyle("FLAT", 80)).toEqual(neutral);
    expect(heatStyle("BUY", 0)).toEqual(neutral);
    expect(heatStyle("SELL", undefined)).toEqual(neutral);
  });

  it("uses green for buys and red for sells", () => {
    expect(heatStyle("BUY", 50).background).toContain("38,208,124");
    expect(heatStyle("SELL", 50).background).toContain("255,77,94");
  });

  it("gets more opaque as confidence rises", () => {
    expect(heatStyle("BUY", 50).background).toBe("rgba(38,208,124,0.48)");
    expect(heatStyle("BUY", 100).background).toBe("rgba(38,208,124,0.78)");
  });

  it("caps the opacity at 0.85", () => {
    expect(heatStyle("BUY", 500).background).toBe("rgba(38,208,124,0.85)");
  });
});
