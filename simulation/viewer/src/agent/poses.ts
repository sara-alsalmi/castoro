import idle from "../assets/agent/idle.png";
import wave from "../assets/agent/wave.png";
import thinking from "../assets/agent/thinking.png";
import talking from "../assets/agent/talking.png";
import thumbsup from "../assets/agent/thumbsup.png";

/** Castor poses: transparent PNGs on one aligned canvas (same size, same feet position). */
export const POSES = { idle, wave, thinking, talking, thumbsup } as const;
export type Pose = keyof typeof POSES;

/** Agent state -> pose. The one place that decides how Castor looks in each state. */
export type AgentState = "idle" | "listening" | "thinking" | "talking" | "success" | "working";
export const POSE_FOR_STATE: Record<AgentState, Pose> = {
  idle: "idle",
  listening: "wave",
  thinking: "thinking",
  talking: "talking",
  success: "thumbsup",
  working: "thinking",          // applying an approved change to the twin (a gear turns beside him)
};
