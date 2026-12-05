import { test } from "node:test";
import assert from "node:assert/strict";
import { validate } from "../src/validate.js";

test("validates types, enums, ranges, patterns and unexpected properties", () => {
  const schema = {
    type: "object", additionalProperties: false, required: ["a"],
    properties: {
      a: { type: "integer", minimum: 0, maximum: 2 },
      b: { type: "string", pattern: "^[A-Z]+$", minLength: 2 },
      c: { type: "array", items: { type: "string", enum: ["x", "y"] } },
    },
  };
  assert.deepEqual(validate({ a: 1, b: "AB", c: ["x"] }, schema), []);
  assert.match(validate({}, schema).join(), /missing required property 'a'/);
  assert.match(validate({ a: 3 }, schema).join(), /> maximum 2/);
  assert.match(validate({ a: 1.5 }, schema).join(), /expected integer/);
  assert.match(validate({ a: 1, b: "a" }, schema).join(), /does not match/);
  assert.match(validate({ a: 1, c: ["z"] }, schema).join(), /not one of/);
  assert.match(validate({ a: 1, zz: 1 }, schema).join(), /unexpected property 'zz'/);
  assert.match(validate([], schema).join(), /expected object, got array/);
});
