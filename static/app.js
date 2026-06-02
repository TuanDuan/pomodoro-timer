/**
 * Pomodoro Timer — Client-side logic.
 *
 * Architecture:
 *   - Receives {state, remaining, duration, ...} from server every ~1s.
 *   - Displays server-provided `remaining` directly — no local countdown drift.
 *   - Button actions emit WebSocket events to the server.
 *   - Session completion triggers browser notification + audio beep.
 */

// ---------------------------------------------------------------------------
// DOM references
// ---------------------------------------------------------------------------

const timerText = document.getElementById('timer-text');
const progressRing = document.getElementById('progress-ring');
const stateLabel = document.getElementById('state-label');
const sessionDots = document.getElementById('session-dots');
const btnPrimary = document.getElementById('btn-primary');
const btnReset = document.getElementById('btn-reset');
const btnSkip = document.getElementById('btn-skip');

// --- State labels (single source of truth for UI copy) ---
const STATE_META = {
    'IDLE':         { label: 'READY',       notification: null },
    'FOCUS':        { label: 'FOCUS',       notification: 'Time to focus!' },
    'SHORT_BREAK':  { label: 'SHORT BREAK', notification: 'Take a short break ☕' },
    'LONG_BREAK':   { label: 'LONG BREAK',  notification: 'Take a long break 🌿' },
    'PAUSED':       { label: 'PAUSED',      notification: null },
};

// --- Ring circumference: read from the SVG element at startup ---
const svgCircle = document.querySelector('.progress-ring');
const radius = svgCircle ? parseFloat(svgCircle.getAttribute('r')) : 90;
const CIRCUMFERENCE = 2 * Math.PI * radius;

// Set the CSS custom property so --ring-circumference stays in sync
document.documentElement.style.setProperty('--ring-circumference', CIRCUMFERENCE);

// Cached DOM references
const timerText = document.getElementById('timer-text');
const progressRing = svgCircle;            // same element
const stateLabel = document.getElementById('state-label');
const sessionDots = document.getElementById('session-dots');
const sessionDotElements = sessionDots ? [...sessionDots.querySelectorAll('.dot')] : [];
const btnPrimary = document.getElementById('btn-primary');
const btnReset = document.getElementById('btn-reset');
const btnSkip = document.getElementById('btn-skip');

// Current state snapshot
let currentState = 'IDLE';
let lastRingState = null;   // for guarding className writes

// Audio context (initialised lazily on first user gesture)
let audioCtx = null;

// ---------------------------------------------------------------------------
// Socket.IO connection
// ---------------------------------------------------------------------------

const socket = io();

socket.on('connect', () => {
    console.log('Connected to Pomodoro server');
    // Ask for notification permission on first interaction
    requestNotificationPermission();
});

socket.on('timer_update', (data) => {
    currentState = data.state;
    updateTimerDisplay(data.remaining);
    updateProgressRing(data.remaining, data.duration, data.state);
    updateStateLabel(data.state);
    updateButtons(data.state);
    updateSessionDots(data.completed_sessions);
});

socket.on('session_complete', (data) => {
    notifySessionComplete(data.next_state);

    // Flash the timer text briefly
    timerText.style.transform = 'translate(-50%, -50%) scale(1.15)';
    setTimeout(() => {
        timerText.style.transform = 'translate(-50%, -50%) scale(1)';
    }, 300);
});

// ---------------------------------------------------------------------------
// Button handlers
// ---------------------------------------------------------------------------

btnPrimary.addEventListener('click', () => {
    if (currentState === 'IDLE') {
        socket.emit('start');
    } else if (currentState === 'PAUSED') {
        socket.emit('resume');
    } else {
        socket.emit('pause');
    }
});

btnReset.addEventListener('click', () => {
    socket.emit('reset');
});

btnSkip.addEventListener('click', () => {
    socket.emit('skip');
});

// ---------------------------------------------------------------------------
// UI update functions
// ---------------------------------------------------------------------------

function updateTimerDisplay(remainingSeconds) {
    const mins = Math.floor(remainingSeconds / 60);
    const secs = remainingSeconds % 60;
    timerText.textContent = `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
}

function updateProgressRing(remaining, duration, state) {
    // Only touch className on state transitions
    if (lastRingState !== state) {
        progressRing.className = `progress-ring state-${state.toLowerCase()}`;
        lastRingState = state;
    }

    if (duration <= 0) {
        progressRing.style.strokeDashoffset = 0;
        return;
    }
    const fraction = remaining / duration;
    const offset = CIRCUMFERENCE * (1 - fraction);
    progressRing.style.strokeDashoffset = offset;
}

function updateStateLabel(state) {
    const meta = STATE_META[state];
    stateLabel.textContent = meta ? meta.label : state;
    stateLabel.className = `state-label state-${state.toLowerCase()}`;
}

function updateButtons(state) {
    if (state === 'IDLE') {
        btnPrimary.textContent = 'Start';
    } else if (state === 'PAUSED') {
        btnPrimary.textContent = 'Resume';
    } else {
        btnPrimary.textContent = 'Pause';
    }

    btnSkip.disabled = (state === 'IDLE');
}

function updateSessionDots(completed) {
    sessionDotElements.forEach((dot, i) => {
        dot.classList.toggle('filled', i < completed);
    });
}

// ---------------------------------------------------------------------------
// Notifications
// ---------------------------------------------------------------------------

function requestNotificationPermission() {
    if ('Notification' in window && Notification.permission === 'default') {
        Notification.requestPermission();
    }
}

function notifySessionComplete(nextState) {
    const meta = STATE_META[nextState];
    const body = (meta && meta.notification) ? meta.notification : `Next: ${nextState}`;

    // Browser notification
    if ('Notification' in window && Notification.permission === 'granted') {
        new Notification('🍅 Pomodoro', { body });
    }

    // Audio beep
    playBeep();
}

function playBeep() {
    try {
        if (!audioCtx) {
            audioCtx = new (window.AudioContext || window.webkitAudioContext)();
        }

        const osc = audioCtx.createOscillator();
        const gain = audioCtx.createGain();

        osc.type = 'sine';
        osc.frequency.setValueAtTime(880, audioCtx.currentTime);
        osc.frequency.setValueAtTime(1100, audioCtx.currentTime + 0.1);

        gain.gain.setValueAtTime(0.3, audioCtx.currentTime);
        gain.gain.exponentialRampToValueAtTime(0.01, audioCtx.currentTime + 0.6);

        osc.connect(gain);
        gain.connect(audioCtx.destination);
        osc.start(audioCtx.currentTime);
        osc.stop(audioCtx.currentTime + 0.6);
    } catch (e) {
        // AudioContext may fail in some environments — ignore
        console.warn('Audio beep failed:', e);
    }
}

// Tab visibility is handled automatically:
// the next server tick (within 1 s) delivers the correct remaining time
// via WebSocket regardless of how long the tab was backgrounded.
