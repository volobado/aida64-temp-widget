"""
Lagrange - AIDA64 Temps.

The temperatures AIDA64 already measures, on the desktop, without AIDA64's
window: CPU, GPU and drives as a short list that stays out of the way.

Same shape as its siblings for Antigravity CLI and Claude Code — read the
numbers the tool itself reads, never estimate them, never make the person go
looking.
"""

__version__ = "1.0.0"

# The AIDA64 build this release was developed and verified against. Shown by
# `aida-temps doctor`, so a compatibility report carries both numbers.
VERIFIED_AIDA_VERSION = "6.85.6300"

__all__ = ["__version__", "VERIFIED_AIDA_VERSION"]
