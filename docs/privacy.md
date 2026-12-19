# Chinnu AI — Privacy & Biometric Retention Policy

## 1. Wake-Word Detection & Microphone Privacy (§15)
- **Visible Indicator:** Whenever background wake-word listening is active, the UI displays an active microphone indicator in the TopBar status pill (`GET /api/voice/status`), the floating capsule, and the system tray.
- **Explicit Off Switch:** Users can disable background wake-word listening at any time via the TopBar toggle, Settings, or `POST /api/voice/wake/stop`. When exited completely, microphone capture stops immediately.
- **Local-Only Wake-Word Processing:** Continuous microphone audio for `"Chinnu"` wake-word detection is processed locally and is never streamed to cloud AI providers.
- **Raw Audio Retention:** Raw microphone and WASAPI loopback audio are **never persisted to disk by default**; audio frames are processed in bounded in-memory buffers and discarded after inference/encoding.

## 2. Speaker Verification Voiceprint (Biometric Data)
- **What is Stored:** Only a 24-dimensional acoustic embedding (`SpeakerVerifier`) is saved locally when the user explicitly completes voice enrollment. No raw enrollment recordings are retained.
- **User Deletion ("Forget My Voice"):** Users can delete their enrolled voiceprint at any time via Settings or `SpeakerVerifier.delete_enrollment()`, which immediately removes the stored embedding file.

## 3. Personal Media & Sensitive Field Restrictions
- `SafetyGate` enforces deterministic blocks on personal media directories (`Pictures`, `Videos`, `DCIM`, `Camera Roll`) and password/PIN/credential fields (`IsPasswordPropertyId` / `SENSITIVE_FIELD_WORDS`).
- `SafetyGate` + `PlannerEngine` tag screen-originated instructions (`provenance="screen_content"`) as untrusted data and escalate any resulting state-changing actions to explicit Guardian confirmation.

## 4. Local Memory Store (§11 MVP)
- **What is Stored:** Task summaries (30-day default retention) and explicit user preferences (retained until deleted by the user). Raw screenshots, raw transcripts, and model chain-of-thought are never persisted in `memory_notes`.
- **Indexing:** Indexed locally with SQLite **FTS5** keyword search only (no vector embeddings yet).
