/**
 * Natural Motion Director and Audio Director (deterministic modules). Text prompts guide motion;
 * they do not control it exactly, so every line here is phrased as direction, not a guarantee.
 */
export type PerformanceMode = "silent_avatar_voiceover" | "talking_influencer" | "fashion_showcase" | "voiceover_showcase";

/** The default for new campaigns and jobs: the avatar never speaks; narration is a separate track. */
export const DEFAULT_PERFORMANCE_MODE: PerformanceMode = "silent_avatar_voiceover";
export const SILENT_MODE: PerformanceMode = "silent_avatar_voiceover";

/** production.audio_strategy for the silent mode (schema 1.1). Mirrors tools/narration.py. */
export function silentAudioStrategy(language: string) {
  return { avatar_speaks: false, lip_sync_required: false, voiceover_mode: "external_postproduction", generation_audio: "none", narration_source: "undecided", language };
}

const COMMON = [
  "Every movement has a reason: she reaches for, lifts, turns or adjusts something; no idle choreography.",
  "Weight shifts are small and balanced; feet stay planted unless she is walking.",
  "Hands touch the product with plausible contact: fingers wrap the handle or strap, the product's weight pulls slightly down.",
  "The product swings and settles with gravity after she moves it (small secondary motion, no floating).",
  "Relaxed face, natural blinks, eyes move to the product and back.",
  "Camera stays close to static, phone-like; no fast pans, zooms or orbits.",
];

const BY_MODE: Record<PerformanceMode, string[]> = {
  silent_avatar_voiceover: [
    "She never speaks: lips stay relaxed and closed, or in a soft closed-mouth smile; no lip-sync.",
    "Natural blinks and small, real facial expressions; the face is never frozen or motionless.",
    "Subtle posture changes and one clear product action per narration segment; useful product angles.",
  ],
  talking_influencer: [
    "Speaks to the lens in a relaxed, conversational way, with natural pauses between sentences.",
    "Small head tilts and hand gestures on stressed words; gestures end before the next line.",
    "Mouth moves only while she speaks; closed, relaxed lips during pauses.",
  ],
  fashion_showcase: [
    "No speaking: mouth stays relaxed or softly smiling throughout.",
    "Show the product from at least two angles through her own movement (a quarter turn, a step, a lift).",
    "Pauses of about a second in each pose so the product reads clearly.",
  ],
  voiceover_showcase: [
    "She does not speak on camera: lips stay closed or softly smiling; narration is added in editing.",
    "Actions line up with the narration beats (one clear action per line).",
    "Occasional glances to camera are fine; no mouthing words.",
  ],
};

export function motionDirection(mode: PerformanceMode): string[] {
  return [...COMMON, ...BY_MODE[mode]];
}

export function audioDirection(mode: PerformanceMode, language: string, supportsDialogue: boolean | null): { plan: string; notes: string[] } {
  if (mode === "silent_avatar_voiceover") {
    return {
      plan: "silent_avatar_voiceover",
      notes: [
        `Narration (${language}) is a separate track: exports/narration-script.md with timed segments. Record it yourself or use an optional external TTS tool with a stock or licensed voice; no voice cloning of real people.`,
        "Clips are generated without speech, voice-over, music or subtitles; mix the narration with assemble.py --voiceover … --clip-audio mute.",
      ],
    };
  }
  if (mode === "fashion_showcase") {
    return { plan: "music_only", notes: ["No dialogue is generated.", "Add licensed background music in editing (record the licence); none is chosen automatically."] };
  }
  if (mode === "voiceover_showcase") {
    return {
      plan: "voiceover",
      notes: [
        `Record the narration separately (${language}): your own voice or a licensed voice. No voice cloning of real people.`,
        "Render clips without speech; assemble.py ducks clip audio under the voice-over (--voiceover-rights required).",
      ],
    };
  }
  return {
    plan: "on_camera_dialogue",
    notes: [
      `Dialogue in ${language}, spoken on camera.`,
      supportsDialogue === true
        ? "The provider is configured for spoken dialogue; check lip-sync and wording on every take."
        : "Spoken dialogue for this provider is unverified: if speech or lip-sync fails, re-render without speech and use the same script as a voice-over.",
    ],
  };
}
