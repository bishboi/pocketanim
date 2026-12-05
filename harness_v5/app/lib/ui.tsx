"use client";

// Small pieces the pages share.
export function AutoFix({ value, onChange }: { value: boolean; onChange: (v: boolean) => void }) {
  return (
    <select value={value ? "on" : "off"} onChange={(e) => onChange(e.target.value === "on")}
            title="A job (or a part of a long one) that fails at its check or render gets one fix call with its error, by itself. Its first try is still counted as it was.">
      <option value="on">one fix call per failure</option>
      <option value="off">off: nothing mended unless asked</option>
    </select>
  );
}

export function PartSelect({ value, onChange }: { value: number; onChange: (v: number) => void }) {
  return (
    <select value={value} onChange={(e) => onChange(+e.target.value)}
            title="A voice longer than 1.25 x the part length is cut into even parts (at a line, a chapter's start where near); each part's code is written by its own call (all at once) and the parts are joined">
      <option value={90}>in parts of ~1.5 min</option>
      <option value={120}>in parts of ~2 min</option>
      <option value={180}>in parts of ~3 min</option>
      <option value={240}>in parts of ~4 min</option>
      <option value={0}>always one pass</option>
    </select>
  );
}
