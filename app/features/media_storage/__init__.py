"""
The media library: files that custom commands can send.

- library.py   saves, lists and deletes the files
- previews.py  makes the small pictures for the dashboard
- handler.py   answers -save, which puts a file from WhatsApp into the library
"""

from app.features.media_storage.handler import answer

__all__ = ["answer"]
