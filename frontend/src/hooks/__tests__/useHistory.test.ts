import { validateEntries } from "../useHistory";

test("validateEntries filters corrupt shapes", () => {
  // Corrupt-but-legal JSON must not poison every /chat request —
  // wrong shapes are dropped, well-formed entries survive.
  const dirty: unknown[] = [
    { role: "user", content: "ok" },
    { role: "hacker" },
    { role: "assistant", content: 42 },
    "junk",
    null,
    { role: "assistant", content: "also ok" },
  ];
  expect(validateEntries(dirty)).toEqual([
    { role: "user", content: "ok" },
    { role: "assistant", content: "also ok" },
  ]);
  expect(validateEntries("not an array")).toEqual([]);
  expect(validateEntries(null)).toEqual([]);
});
