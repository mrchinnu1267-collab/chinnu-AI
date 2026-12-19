import { motion } from "framer-motion";

export type VoiceOrbState = "idle" | "listening" | "thinking" | "speaking";

interface VoiceOrbProps {
  state?: VoiceOrbState;
  audioLevel?: number;
  size?: "sm" | "md" | "lg";
}

const DOT_COLORS = ["#007aff", "#ff3b30", "#ffcc00", "#34c759"];

export function VoiceOrb({ state = "idle", audioLevel = 0, size = "md" }: VoiceOrbProps) {
  const dotSize = size === "sm" ? 7 : size === "lg" ? 13 : 9;
  const gap = size === "sm" ? 4 : size === "lg" ? 8 : 5;
  const levelBoost = Math.min(1, Math.max(0, audioLevel)) * (size === "lg" ? 16 : 10);

  return (
    <div
      aria-label={`Chinnu voice state: ${state}`}
      style={{
        display: "inline-flex",
        alignItems: "center",
        justifyContent: "center",
        gap,
        height: dotSize * 2.6,
        padding: "0 4px",
      }}
    >
      {DOT_COLORS.map((color, idx) => {
        const delay = idx * 0.12;
        if (state === "listening") {
          return (
            <motion.span
              key={color}
              animate={{
                y: [0, -(4 + levelBoost + (idx % 2) * 3), 0],
                scaleY: [1, 1.35 + audioLevel * 0.5, 1],
              }}
              transition={{
                duration: 0.45,
                repeat: Infinity,
                delay,
                ease: "easeInOut",
              }}
              style={{
                width: dotSize,
                height: dotSize,
                borderRadius: "999px",
                background: color,
                boxShadow: `0 0 10px ${color}88`,
                display: "inline-block",
              }}
            />
          );
        }

        if (state === "thinking") {
          return (
            <motion.span
              key={color}
              animate={{
                y: [0, -6, 0],
                scale: [1, 1.25, 1],
                opacity: [0.65, 1, 0.65],
              }}
              transition={{
                duration: 0.65,
                repeat: Infinity,
                delay,
                ease: "easeInOut",
              }}
              style={{
                width: dotSize,
                height: dotSize,
                borderRadius: "999px",
                background: color,
                boxShadow: `0 0 12px ${color}99`,
                display: "inline-block",
              }}
            />
          );
        }

        if (state === "speaking") {
          return (
            <motion.span
              key={color}
              animate={{
                scaleY: [1, 2.1, 0.85, 1.7, 1],
              }}
              transition={{
                duration: 0.55,
                repeat: Infinity,
                delay,
                ease: "easeInOut",
              }}
              style={{
                width: dotSize,
                height: dotSize,
                borderRadius: "999px",
                background: color,
                boxShadow: `0 0 12px ${color}aa`,
                display: "inline-block",
              }}
            />
          );
        }

        return (
          <motion.span
            key={color}
            animate={{
              scale: [1, 1.12, 1],
              opacity: [0.75, 1, 0.75],
            }}
            transition={{
              duration: 2.2,
              repeat: Infinity,
              delay: idx * 0.25,
              ease: "easeInOut",
            }}
            style={{
              width: dotSize,
              height: dotSize,
              borderRadius: "999px",
              background: color,
              display: "inline-block",
            }}
          />
        );
      })}
    </div>
  );
}
