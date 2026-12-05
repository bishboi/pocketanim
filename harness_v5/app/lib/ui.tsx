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
    <select value={value} onChange={(e) => onChange(+e.target.value)} title="A voice over ~100 s is cut into parts; each part is written by its own call (all at once) and the parts are joined">
      <option value={45}>in parts of ~45 s</option>
      <option value={60}>in parts of ~60 s</option>
      <option value={90}>in parts of ~90 s</option>
      <option value={150}>in parts of ~150 s</option>
      <option value={0}>always one pass</option>
    </select>
  );
}
