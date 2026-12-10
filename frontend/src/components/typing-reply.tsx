import { useEffect, useRef, useState } from "react";

const CHARACTERS_PER_SECOND = 125;
const MAX_REVEAL_MS = 1800;
const MIN_REVEAL_MS = 220;

export function TypingReply({ text, animate, onDone }: {
  text: string;
  animate: boolean;
  onDone: () => void;
}) {
  const [visible, setVisible] = useState(0);
  const done = useRef(onDone);
  done.current = onDone;

  useEffect(() => {
    const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
    if (!animate) return;
    if (motion.matches || !text) {
      done.current();
      return;
    }

    const duration = Math.min(MAX_REVEAL_MS, Math.max(MIN_REVEAL_MS, text.length / CHARACTERS_PER_SECOND * 1000));
    const started = performance.now();
    let frame = 0;
    function reveal(now: number) {
      const progress = Math.min(1, (now - started) / duration);
      setVisible(Math.floor(progress * text.length));
      if (progress === 1) done.current();
      else frame = requestAnimationFrame(reveal);
    }
    function finishReducedMotion(event: MediaQueryListEvent) {
      if (!event.matches) return;
      cancelAnimationFrame(frame);
      done.current();
    }
    frame = requestAnimationFrame(reveal);
    motion.addEventListener("change", finishReducedMotion);
    return () => {
      cancelAnimationFrame(frame);
      motion.removeEventListener("change", finishReducedMotion);
    };
  }, [animate, text]);

  if (!text) return null;
  if (!animate) return <p className="whitespace-pre-wrap wrap-anywhere">{text}</p>;
  return (
    <p className="whitespace-pre-wrap wrap-anywhere">
      <span className="sr-only">{text}</span>
      <span aria-hidden="true">{text.slice(0, visible)}</span>
    </p>
  );
}
