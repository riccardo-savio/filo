import { useEffect, useRef, useState } from "react";

interface Props {
  text: string;
}

export function Transcript({ text }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const [pulse, setPulse] = useState(false);
  const lastLenRef = useRef(text.length);

  useEffect(() => {
    // Auto-scroll and flash an indicator when new text arrives.
    if (text.length !== lastLenRef.current) {
      lastLenRef.current = text.length;
      setPulse(true);
      const t = setTimeout(() => setPulse(false), 600);
      ref.current?.scrollTo({
        top: ref.current.scrollHeight,
        behavior: "smooth",
      });
      return () => clearTimeout(t);
    }
  }, [text]);

  return (
    <div className="relative h-full">
      <div
        ref={ref}
        className="h-full overflow-y-auto rounded-lg border border-ink-600 bg-ink-900 p-4 font-mono text-[13px] leading-relaxed whitespace-pre-wrap text-ink-100"
      >
        {text || (
          <span className="text-ink-300">In attesa della trascrizione…</span>
        )}
      </div>
      <div
        className={`absolute top-2 right-2 w-2 h-2 rounded-full transition-opacity ${
          pulse ? "bg-ok opacity-100" : "bg-ok opacity-0"
        }`}
      />
    </div>
  );
}
