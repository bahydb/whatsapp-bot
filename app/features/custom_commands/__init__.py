"""
Custom commands: the rules made in the dashboard, "when somebody writes X, answer Y".

- triggers.py    the words that start a command
- matching.py    which command fits a message, and who may use it
- answers.py     random answers, "copy the command"
- countdown.py   "27 days until ..."
- countdown_dates.py  a countdown to day zones, like holidays: before, during and after them
- counting.py    the right Arabic word after a number: 5 أيام, 13 يوم
- handler.py     sends the answer
"""

from app.features.custom_commands.handler import answer

__all__ = ["answer"]
