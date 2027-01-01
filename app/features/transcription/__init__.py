"""
Voice notes to text, with Google Gemini. The summaries use the same engine.

- command.py        the words of the command
- handler.py        answers the command, step by step
- pipeline.py       from file to text: check, clean, cut into pieces, transcribe, put together
- listeners.py      the three listening passes (A, B, C) and best-effort fallback
- judge.py          runs the passes and lets a judge pick the best text for one chunk
- prompts.py        the instructions and prompts sent to Gemini
- dialect.py        Arabic dialect checks, text comparison, word list and reading responses
- models.py         ordered Gemini model candidates and cooldowns after errors
- gemini.py         creating Gemini clients, single-pass calls with failover, and key checks
- keys.py           API key pool and rotating away from exhausted keys
- limits.py         speed limits and retries per key across all workers
- quota.py          shares the limits between all processes of the bot
- audio.py          ffmpeg: length, clean-up, cutting at silent places
- history.py, shared_cache.py   remember finished texts
"""

from app.features.transcription.handler import answer

__all__ = ["answer"]
