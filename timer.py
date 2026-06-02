"""
PomodoroTimer — pure-Python state machine for a Pomodoro timer.

Timing strategy (time-difference based):
    remaining = duration - (now - start_time)
This computes against wall-clock time, so it's immune to thread-scheduling
jitter and browser tab backgrounding.
"""

from enum import Enum
import time


class TimerState(Enum):
    IDLE = 'IDLE'
    FOCUS = 'FOCUS'
    SHORT_BREAK = 'SHORT_BREAK'
    LONG_BREAK = 'LONG_BREAK'
    PAUSED = 'PAUSED'


class InvalidTransition(Exception):
    def __init__(self, current, action):
        super().__init__(f"Cannot {action} from {current.value}")


class PomodoroTimer:
    """
    Server-authoritative Pomodoro timer.

    State machine:
        IDLE ──start()──> FOCUS ──expire──> SHORT_BREAK ──expire──> FOCUS
                           │                   │
                           │                   │ (every 4th session)
                           │                   v
                           │                LONG_BREAK ──expire──> FOCUS
                           │
                           └── pause() ──> PAUSED ──resume()──> previous state
    """

    def __init__(self,
                 focus_minutes=25,
                 short_break_minutes=5,
                 long_break_minutes=15,
                 sessions_until_long_break=4):
        self.config = {
            'focus': focus_minutes * 60,
            'short_break': short_break_minutes * 60,
            'long_break': long_break_minutes * 60,
        }
        self.sessions_per_cycle = sessions_until_long_break

        self.state = TimerState.IDLE
        self.start_time = None        # epoch float; None when IDLE or PAUSED
        self.duration = 0             # total seconds for the current session
        self.paused_remaining = 0     # seconds frozen on pause
        self.completed_sessions = 0   # focus sessions done in current cycle
        self.pre_pause_state = None   # state before PAUSED, for resume

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def start(self) -> str:
        """Begin a focus session.  Only valid from IDLE."""
        if self.state != TimerState.IDLE:
            raise InvalidTransition(self.state, 'start')
        self._advance_state()
        return self.state.value

    def pause(self) -> str:
        """Pause the current session."""
        if self.state in (TimerState.IDLE, TimerState.PAUSED):
            raise InvalidTransition(self.state, 'pause')
        self.paused_remaining = self.remaining_seconds()
        self.pre_pause_state = self.state
        self.state = TimerState.PAUSED
        self.start_time = None
        return self.state.value

    def resume(self) -> str:
        """Resume from pause."""
        if self.state != TimerState.PAUSED:
            raise InvalidTransition(self.state, 'resume')
        self.state = self.pre_pause_state
        self.duration = self.paused_remaining
        self.start_time = time.time()
        self.pre_pause_state = None
        return self.state.value

    def reset(self) -> str:
        """Return to IDLE and reset the cycle counter."""
        self.state = TimerState.IDLE
        self.start_time = None
        self.duration = 0
        self.paused_remaining = 0
        self.completed_sessions = 0
        self.pre_pause_state = None
        return self.state.value

    def skip(self) -> str:
        """Skip the current session and advance to the next state."""
        if self.state == TimerState.IDLE:
            raise InvalidTransition(self.state, 'skip')
        if self.state == TimerState.PAUSED:
            # Skipping from pause: restore pre-pause state, then advance
            self.state = self.pre_pause_state
            self.pre_pause_state = None
        self._advance_state()
        return self.state.value

    def remaining_seconds(self) -> int:
        """Seconds remaining in the current session (0 when IDLE)."""
        if self.state == TimerState.IDLE:
            return 0
        if self.state == TimerState.PAUSED:
            return int(self.paused_remaining)
        elapsed = time.time() - self.start_time
        return max(0, int(self.duration - elapsed))

    def is_expired(self) -> bool:
        """Has the current session's timer elapsed?"""
        if self.state in (TimerState.IDLE, TimerState.PAUSED):
            return False
        return self.remaining_seconds() <= 0

    def tick_and_check(self) -> bool:
        """
        Call every ~1s from the background loop.
        If the current session has expired, auto-advance and return True.
        """
        if self.is_expired():
            self._advance_state()
            return True
        return False

    def to_dict(self) -> dict:
        """Serialisable snapshot for the WebSocket / REST clients."""
        return {
            'state': self.state.value,
            'remaining': self.remaining_seconds(),
            'duration': self.duration,
            'completed_sessions': self.completed_sessions,
            'sessions_per_cycle': self.sessions_per_cycle,
            'is_paused': self.state == TimerState.PAUSED,
        }

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _advance_state(self):
        """Transition to the next logical state."""
        if self.state == TimerState.IDLE:
            self.state = TimerState.FOCUS
            self.duration = self.config['focus']
        elif self.state == TimerState.FOCUS:
            self.completed_sessions += 1
            if self.completed_sessions >= self.sessions_per_cycle:
                self.state = TimerState.LONG_BREAK
                self.duration = self.config['long_break']
                self.completed_sessions = 0
            else:
                self.state = TimerState.SHORT_BREAK
                self.duration = self.config['short_break']
        elif self.state in (TimerState.SHORT_BREAK, TimerState.LONG_BREAK):
            self.state = TimerState.FOCUS
            self.duration = self.config['focus']
        self.start_time = time.time()


# ------------------------------------------------------------------
# Quick self-test (run `python timer.py` directly)
# ------------------------------------------------------------------
if __name__ == '__main__':
    t = PomodoroTimer(focus_minutes=0.05, short_break_minutes=0.03)  # tiny for testing

    assert t.state == TimerState.IDLE
    assert t.remaining_seconds() == 0

    # Start
    t.start()
    assert t.state == TimerState.FOCUS
    assert t.remaining_seconds() > 0

    # Pause
    t.pause()
    assert t.state == TimerState.PAUSED
    frozen = t.remaining_seconds()
    time.sleep(0.1)
    assert t.remaining_seconds() == frozen  # unchanged while paused

    # Resume
    t.resume()
    assert t.state == TimerState.FOCUS

    # Reset
    t.reset()
    assert t.state == TimerState.IDLE
    assert t.remaining_seconds() == 0

    # Tick expiry
    t.start()
    time.sleep(3.5)  # focus is 3s (0.05 min)
    assert t.is_expired()
    completed = t.tick_and_check()
    assert completed
    assert t.state == TimerState.SHORT_BREAK

    # Skip
    t.skip()
    assert t.state == TimerState.FOCUS

    # to_dict
    d = t.to_dict()
    assert set(d.keys()) == {'state', 'remaining', 'duration', 'completed_sessions', 'sessions_per_cycle', 'is_paused'}

    print("All tests passed!")
