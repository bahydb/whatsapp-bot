"""
-لخصها / -summarize, as a reply to a text, voice note, photo or video: sends a short summary.

- command.py   the words of the command
- handler.py   answers the command, step by step
- source.py    finds the message and downloads its file
- content.py   turns each kind of message into something Gemini can read
- writer.py    asks Gemini and lays the summary out for WhatsApp
- turns.py     one summary at a time in every chat
- usage.py     how many summaries a person may ask for
"""

from app.features.summaries.handler import answer

__all__ = ["answer"]
