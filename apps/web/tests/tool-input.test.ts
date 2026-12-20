import { describe, expect, it } from "vitest";

import { exampleInput, parseToolInput } from "../lib/tool-input";

describe("parseToolInput", () => {
  it("accepts a JSON object", () => {
    const result = parseToolInput('{"order_id":"1001"}');

    expect(result).toEqual({ ok: true, value: { order_id: "1001" } });
  });

  it("rejects malformed JSON", () => {
    expect(parseToolInput("{")).toEqual({ ok: false, error: "Input must be valid JSON." });
  });

  it("rejects arrays and scalars", () => {
    expect(parseToolInput("[1,2]")).toEqual({ ok: false, error: "Input must be a JSON object." });
    expect(parseToolInput('"hello"')).toEqual({ ok: false, error: "Input must be a JSON object." });
  });
});

describe("exampleInput", () => {
  it("provides examples for the built-in tools", () => {
    expect(exampleInput("demo.order_status")).toEqual({ order_id: "1001" });
    expect(exampleInput("sql.query_readonly")).toHaveProperty("query");
  });

  it("falls back to an empty object", () => {
    expect(exampleInput("unknown.tool")).toEqual({});
  });
});
