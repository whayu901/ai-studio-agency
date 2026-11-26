/** Speech-duration estimates. Rates match prompts/scriptwriter.md (EN ≈ 2.3 words/s, ID ≈ 2.0 words/s). */
export const WORDS_PER_SECOND: Record<string, number> = { en: 2.3, id: 2.0 };
export const CLIP_EDGE_SILENCE = 1.0; // ≈0.5 s of no speech at each edge of every generated clip

export function rateFor(language: string): number {
  return WORDS_PER_SECOND[language.slice(0, 2).toLowerCase()] ?? 2.1;
}

export function countWords(text: string): number {
  return text.trim() ? text.trim().split(/\s+/).length : 0;
}

/** Split a script into sentences, keeping the punctuation. Never splits inside a sentence. */
export function sentences(script: string): string[] {
  const parts = script.replace(/\s+/g, " ").trim().match(/[^.!?…]+[.!?…]+["”')\]]*|[^.!?…]+$/g) ?? [];
  return parts.map((s) => s.trim()).filter(Boolean);
}

/** Narration window inside each clip for the silent mode: ≈0.3 s of air at each edge. */
export const VO_EDGE = 0.3;

export interface NarrationSegment {
  clip_id: string;
  start_seconds: number;
  end_seconds: number;
  sentences: string[];
}

/**
 * Silent avatar: share narration sentences out over the clips in order, never splitting a sentence
 * and never overfilling a clip's window. The hook stays in the first clip and the last sentence (the
 * CTA) goes to the last clip. Sentences that do not fit are returned as `dropped`.
 */
export function planNarration(lines: string[], clips: { clip_id: string; start_seconds: number; end_seconds: number }[], language: string): { segments: NarrationSegment[]; dropped: string[] } {
  const rate = rateFor(language);
  const segments: NarrationSegment[] = clips.map((c) => ({ clip_id: c.clip_id, start_seconds: +(c.start_seconds + VO_EDGE).toFixed(2), end_seconds: +(c.end_seconds - VO_EDGE).toFixed(2), sentences: [] }));
  const cap = (s: NarrationSegment) => Math.floor((s.end_seconds - s.start_seconds) * rate) - s.sentences.reduce((a, l) => a + countWords(l), 0);
  const dropped: string[] = [];
  if (!lines.length || !segments.length) return { segments, dropped };
  const body = [...lines];
  const cta = segments.length > 1 ? body.pop()! : null;
  let i = 0;
  const last = segments.length - (cta ? 1 : 0);
  for (const line of body) {
    while (i < last && cap(segments[i]) < countWords(line)) i++;
    if (i < last) segments[i].sentences.push(line);
    else if (cta && cap(segments[segments.length - 1]) >= countWords(line) + countWords(cta)) segments[segments.length - 1].sentences.push(line);
    else dropped.push(line);
  }
  if (cta) {
    if (cap(segments[segments.length - 1]) >= countWords(cta)) segments[segments.length - 1].sentences.push(cta);
    else dropped.push(cta);
  }
  return { segments, dropped };
}

export interface SpeechEstimate {
  words: number;
  seconds: number;
  rate: number;
  budget_seconds: number;
  fits: boolean;
  lines: { text: string; words: number; seconds: number }[];
}

export function estimateSpeech(script: string, language: string, durationSeconds: number, clipCount = 1): SpeechEstimate {
  const rate = rateFor(language);
  const lines = sentences(script).map((text) => {
    const words = countWords(text);
    return { text, words, seconds: +(words / rate).toFixed(2) };
  });
  const words = lines.reduce((a, l) => a + l.words, 0);
  const seconds = +(words / rate).toFixed(2);
  const budget = Math.max(0, durationSeconds - CLIP_EDGE_SILENCE * clipCount);
  return { words, seconds, rate, budget_seconds: +budget.toFixed(2), fits: seconds <= budget + 0.01, lines };
}
