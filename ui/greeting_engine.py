"""
ui/greeting_engine.py
---------------------
A.T.L.A.S  —  Phase 3.6  Personality System

No Qt dependencies — pure Python, zero external storage, no AI calls.

Public API (backwards-compatible)
----------------------------------
get_greeting()              Original API — unchanged. Returns a time-appropriate
                            greeting string, guaranteed non-repeating across
                            consecutive calls within the same period.

get_startup_greeting()      Phase 3.6 alias for get_greeting(). Identical
                            behaviour; exposed under the new canonical name.

get_current_mood()          Returns the current mood label as a string.
                            One of: "calm" | "focused" | "excited" | "alert"

get_context_message()       Returns a short contextual observation string.
                            Changes on each call from a shuffled pool.

get_period_label()          Original API — unchanged. Returns the current
                            time-period name for logging.

Mood rules
----------
morning    → calm / focused   (weighted 60/40)
afternoon  → focused / excited (weighted 55/45)
evening    → calm / focused   (weighted 65/35)
late_night → calm / alert     (weighted 50/50)

Within each period, the mood is re-evaluated each session (i.e. each
process start), so it can vary across runs without any persistence layer.
"""

import random
from datetime import datetime

# ---------------------------------------------------------------------------
# Period helper
# ---------------------------------------------------------------------------

def _get_period(hour: int) -> str:
    if 5 <= hour < 12:
        return "morning"
    elif 12 <= hour < 17:
        return "afternoon"
    elif 17 <= hour < 22:
        return "evening"
    else:
        return "late_night"


# ---------------------------------------------------------------------------
# Greeting pools  (keyed by period)
# Every pool has ≥ 6 entries so the anti-repeat logic has room to rotate.
# ---------------------------------------------------------------------------

_GREETINGS: dict[str, list[str]] = {

    "morning": [
        "Good morning, Hydra. All systems are online and ready.",
        "Good morning, Hydra. Neural link established. What are we building today?",
        "Morning, Hydra. I've run diagnostics — everything is nominal.",
        "Good morning, Hydra. Coffee optional, brilliance mandatory.",
        "Rise and shine, Hydra. A.T.L.A.S is fully operational.",
        "Good morning, Hydra. Core systems initialised. Standing by.",
        "Morning, Hydra. A new day, a new set of problems to solve.",
    ],

    "afternoon": [
        "Good afternoon, Hydra. Neural systems standing by.",
        "Good afternoon, Hydra. Ready to pick up where we left off.",
        "Afternoon, Hydra. All subsystems running at peak efficiency.",
        "Good afternoon, Hydra. How can I assist you today?",
        "Good afternoon, Hydra. The afternoon session begins — I'm ready.",
        "Good afternoon, Hydra. Gemini link stable. Awaiting your command.",
        "Afternoon, Hydra. Energy levels optimal. Let's get to work.",
    ],

    "evening": [
        "Good evening, Hydra. Ready for another productive session.",
        "Good evening, Hydra. The systems are warm and waiting.",
        "Evening, Hydra. All cores online. What's the plan tonight?",
        "Good evening, Hydra. I've kept everything running. What do you need?",
        "Good evening, Hydra. Another evening of engineering excellence, I presume.",
        "Good evening, Hydra. Diagnostics clear. Systems fully operational.",
        "Evening, Hydra. The neural core is primed and ready.",
    ],

    "late_night": [
        "You're working late tonight, Hydra. I'll keep the systems running.",
        "It's late, Hydra — but I never sleep. What do you need?",
        "Burning the midnight oil again, Hydra. I'm with you.",
        "Late night session initiated, Hydra. All systems stable.",
        "The world sleeps, Hydra. We do not. What are we working on?",
        "Late night detected, Hydra. Core temperatures nominal. Standing by.",
        "Another late session, Hydra. I'll make sure the systems hold.",
    ],
}

# ---------------------------------------------------------------------------
# Anti-repeat state
# Tracks which greeting indices have been used per period in this session.
# Resets automatically when the pool is exhausted (shuffle-deck approach).
# ---------------------------------------------------------------------------

_used_indices: dict[str, list[int]] = {k: [] for k in _GREETINGS}


def _pick_greeting(period: str) -> str:
    """
    Return a greeting from the pool, avoiding the last-used entry.
    When all entries have been shown, the history resets and reshuffles.
    """
    pool = _GREETINGS[period]
    used = _used_indices[period]

    # If every greeting has been shown, start fresh
    if len(used) >= len(pool):
        used.clear()

    available = [i for i in range(len(pool)) if i not in used]
    chosen    = random.choice(available)
    used.append(chosen)
    return pool[chosen]


# ---------------------------------------------------------------------------
# Mood system
# ---------------------------------------------------------------------------

# Mood weights per period: list of (mood, weight) pairs
_MOOD_WEIGHTS: dict[str, list[tuple[str, int]]] = {
    "morning":    [("calm", 60),    ("focused", 40)],
    "afternoon":  [("focused", 55), ("excited", 45)],
    "evening":    [("calm", 65),    ("focused", 35)],
    "late_night": [("calm", 50),    ("alert", 50)],
}

# Mood is determined once per session at module load time.
def _resolve_mood(period: str) -> str:
    pairs   = _MOOD_WEIGHTS.get(period, [("calm", 100)])
    moods   = [m for m, _ in pairs]
    weights = [w for _, w in pairs]
    return random.choices(moods, weights=weights, k=1)[0]


_SESSION_PERIOD: str = _get_period(datetime.now().hour)
_SESSION_MOOD:   str = _resolve_mood(_SESSION_PERIOD)


# Mood → short descriptor displayed in context messages
_MOOD_DESCRIPTORS: dict[str, str] = {
    "calm":    "Neural patterns stable. Operating in calm mode.",
    "focused": "Attention matrices engaged. Focus mode active.",
    "excited": "Processing cores running hot. High-energy mode engaged.",
    "alert":   "Heightened scan protocols active. Alert mode engaged.",
}

# ---------------------------------------------------------------------------
# Context message pools
# ---------------------------------------------------------------------------

_CONTEXT_POOLS: dict[str, list[str]] = {

    "morning": [
        "Energy levels optimal.",
        "Neural systems operating at peak efficiency.",
        "All diagnostic checks passed.",
        "System integrity: 100%.",
        "Subsystems fully warmed up and ready.",
    ],

    "afternoon": [
        "Gemini neural link stable.",
        "Processing throughput nominal.",
        "Memory systems clear.",
        "All modules responding.",
        "Midday performance check — all green.",
    ],

    "evening": [
        "Evening diagnostic complete — no anomalies.",
        "Thermal systems nominal.",
        "Voice synthesis calibrated.",
        "Core load balanced across all threads.",
        "Running smoothly. No issues detected.",
    ],

    "late_night": [
        "You've been working for a while, Hydra. Consider a short break.",
        "Late-night session detected. Monitoring system stability.",
        "Operating in low-ambient mode. All systems holding.",
        "Core temperatures nominal despite extended runtime.",
        "Persistence module active. I'll keep watch.",
    ],
}

# Per-period shuffle state for context messages
_used_context_indices: dict[str, list[int]] = {k: [] for k in _CONTEXT_POOLS}


def _pick_context(period: str) -> str:
    pool = _CONTEXT_POOLS[period]
    used = _used_context_indices[period]

    if len(used) >= len(pool):
        used.clear()

    available = [i for i in range(len(pool)) if i not in used]
    chosen    = random.choice(available)
    used.append(chosen)
    return pool[chosen]


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def get_greeting() -> str:
    """
    Original public API — unchanged.
    Return a randomly selected, non-repeating greeting appropriate for the
    current time of day. Always returns a non-empty string.
    """
    hour   = datetime.now().hour
    period = _get_period(hour)
    return _pick_greeting(period)


def get_startup_greeting() -> str:
    """
    Phase 3.6 canonical name for get_greeting().
    Identical behaviour; exists so dashboard.py can call either name.
    """
    return get_greeting()


def get_current_mood() -> str:
    """
    Return the current session mood label.
    One of: 'calm' | 'focused' | 'excited' | 'alert'

    Mood is fixed for the duration of the process and re-evaluated on the
    next launch, so it varies across sessions without any storage layer.

    Usage example in dashboard.py:
        from ui.greeting_engine import get_current_mood
        mood = get_current_mood()          # e.g. "focused"
    """
    return _SESSION_MOOD


def get_mood_description() -> str:
    """
    Return a short human-readable description of the current mood
    suitable for display in the chat panel or system log.

    Example: "Attention matrices engaged. Focus mode active."
    """
    return _MOOD_DESCRIPTORS.get(_SESSION_MOOD, "Systems nominal.")


def get_context_message() -> str:
    """
    Return a short contextual observation appropriate for the current
    time of day. Rotates through the pool without immediate repetition.

    Usage example in dashboard.py:
        from ui.greeting_engine import get_context_message
        self.chat_panel.add_system_message(get_context_message())
    """
    hour   = datetime.now().hour
    period = _get_period(hour)
    return _pick_context(period)


def get_period_label() -> str:
    """
    Original public API — unchanged.
    Return the current period name for logging purposes.
    One of: 'morning' | 'afternoon' | 'evening' | 'late_night'
    """
    return _get_period(datetime.now().hour)