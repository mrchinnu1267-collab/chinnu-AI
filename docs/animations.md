# Chinnu AI — Animation Causality Specification

1. **VoiceOrb (`apps/desktop/src/components/VoiceOrb.tsx`)**
   - **Data source:** `audio_level` (`0.0–1.0` RMS from 16 kHz `sounddevice` input stream) and `state` (`idle | listening | thinking | speaking`).
   - **Causality:** Dot vertical displacement (`4 + levelBoost px`) and `scaleY` (`1.35 + audioLevel * 0.5`) scale directly with measured microphone RMS energy.
   - **Echo gating:** When `is_speaking` is true, `audio_level` is forced to `0.0` for mic input so Chinnu's own SAPI voice does not drive `listening` animations.

2. **Page & Floating Assistant Transitions (`App.tsx`, `FloatingAssistant.tsx`)**
   - **Data source:** `tab` navigation state and `expanded` boolean.
   - **Timing:** Page crossfade `160 ms` (`easeOut`); Floating Assistant spring (`stiffness: 320, damping: 26`).
   - **Fallback:** All status badges (`Chinnu Connected`, `DRIVE`, `DRY-RUN`, `GUIDE`) update synchronously with state regardless of animation completion.
