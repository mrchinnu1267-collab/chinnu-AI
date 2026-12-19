# Chinnu AI — UI & Agent Behavior Matrix

Every UI state and animation in Chinnu AI is causally driven by backend state transitions rather than decorative timers.

| State | Trigger | Data Source | Timing / Budget | Fallback |
| :--- | :--- | :--- | :--- | :--- |
| `idle` | Backend ready, `is_listening: true`, no active task | `GET /api/voice/status` (`state == "idle"`) | Polled every `400 ms` | Gentle opacity breath (`2.2 s`) |
| `listening` | Wake word `"Chinnu"` detected or mic active | `ChinnuWakeListener` RMS (`audio_level`) | Real-time `100 ms` audio blocks | Static active indicator if reduced-motion |
| `thinking` | Utterance finalized -> `TaskOrchestrator.run_instruction` | `voice.state == "thinking"` / `store.busy` | Immediate (`< 5 ms` state flip) | Spinner/badge text `"Executing..."` |
| `speaking` | `VoiceSubsystem.speak()` launches Windows SAPI | `voice.is_speaking == true` | Active until TTS process exits | Text response always rendered in chat |
| `awaiting_confirm` | `SafetyGate.evaluate()` returns `"confirm"` | `GET /api/confirm/pending` | Blocks execution until Approve/Reject | Rejects safely on cancel/timeout |
| `user_takeover` | Physical mouse delta `> 45 px` in `drive` mode | `WindowsExecutor.get_cursor_pos()` | Checked before every action step | Task marked `paused`; user keeps control |
| `emergency_stop` | `STOP` button, `Esc×2`, or `POST /api/emergency-stop` | `GET /health` (`emergency_stopped`) | Immediate (`asyncio.Event` + `release_all`) | Explicit Clear required or new UI Submit |
