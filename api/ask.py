"""Vercel starts here."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from webapp import handler as website  # noqa: E402


class handler(website):
    """Vercel looks for this name in this file."""
