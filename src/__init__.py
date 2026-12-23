"""groq-voice-multilang desktop application package."""

__app_name__ = "groq-voice-multilang"

try:
    from src._version import __release_tag__, __version__
except Exception:
    __version__ = "0.0.1"
    __release_tag__ = "exe-v0.0.1"
