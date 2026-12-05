"use client";

// Small pieces the pages share.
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
