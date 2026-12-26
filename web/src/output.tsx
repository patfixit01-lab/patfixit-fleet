/** Output of an action, made readable: marks instead of emoji, quiet times, and a summary. */
import { useEffect, useRef, useState } from "react";

type Tone = "good" | "warn" | "bad" | "head" | "";
interface Line { time: string; text: string; tone: Tone }

const MARKS: [RegExp, Tone][] = [
  [/^(\u2705|\u2714\ufe0f?)\s*/u, "good"], [/^\u26a0\ufe0f?\s*/u, "warn"], [/^(\u274c|\u26d4|\u{1f6a8})\ufe0f?\s*/u, "bad"],
];

export function read(output: string): Line[] {
  return output.replace(/\n+$/, "").split("\n").map((raw) => {
    const parts = /^\d{4}-\d\d-\d\d (\d\d:\d\d:\d\d) \| ?(.*)$/s.exec(raw);
    const time = parts?.[1] ?? "", whole = parts?.[2] ?? raw;
    const indent = /^\s*/.exec(whole)![0], body = whole.slice(indent.length);
    for (const [mark, tone] of MARKS) if (mark.test(body)) return { time, text: indent + body.replace(mark, ""), tone };
    if (/^(error|fatal|failed)\b/i.test(body)) return { time, text: whole, tone: "bad" };
    if (/^===.*===$/.test(body)) return { time, text: body.replace(/^=+\s*|\s*=+$/g, ""), tone: "head" };
    return { time, text: indent + body.replace(/^\p{Extended_Pictographic}\ufe0f?\s*/u, ""), tone: "" };
  });
}

const count = (n: number, one: string) => `${n} ${n === 1 ? one : `${one}s`}`;

export function Output({ text, running }: { text: string; running: boolean }) {
  const box = useRef<HTMLDivElement>(null);
  const [copied, setCopied] = useState(false);
  const follow = useRef(true);  // stays at the end, until someone scrolls up to read
  useEffect(() => { const b = box.current; if (b && follow.current) b.scrollTop = b.scrollHeight; }, [text]);
  const lines = read(text);
  const bad = lines.filter((l) => l.tone === "bad").length, warn = lines.filter((l) => l.tone === "warn").length;
  const copy = async () => { try { await navigator.clipboard.writeText(text); setCopied(true); } catch { setCopied(false); } };
  return (
    <>
      <div className="output" ref={box} tabIndex={0} role="log" aria-label="Output"
        onScroll={(e) => { const b = e.currentTarget; follow.current = b.scrollHeight - b.scrollTop - b.clientHeight < 40; }}>
        {lines.map((l, i) => <p key={i} className={l.tone}>{l.time && <time>{l.time}</time>}<span>{l.text || "\u00a0"}</span></p>)}
      </div>
      {!running && (
        <div className="row under">
          <small>{[bad && count(bad, "error"), warn && count(warn, "warning")].filter(Boolean).join(", ")}</small>
          <button onClick={copy}>{copied ? "Copied" : "Copy output"}</button>
        </div>
      )}
    </>
  );
}
