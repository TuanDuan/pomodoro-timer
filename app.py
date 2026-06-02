"""
Pomodoro Timer — Flask + SocketIO web application.

Run:
    pip install -r requirements.txt
    python app.py
    open http://localhost:5000
"""

from flask import Flask, render_template, jsonify
from flask_socketio import SocketIO, emit
from timer import PomodoroTimer, InvalidTransition

app = Flask(__name__)
app.config['SECRET_KEY'] = 'pomodoro-secret-key'
socketio = SocketIO(app, async_mode='threading', cors_allowed_origins='*')

timer = PomodoroTimer()
background_task_started = False


# ---------------------------------------------------------------------------
# HTTP routes
# ---------------------------------------------------------------------------

@app.route('/')
def index():
    return render_template('index.html')


@app.route('/api/status')
def api_status():
    return jsonify(timer.to_dict())


# ---------------------------------------------------------------------------
# WebSocket handlers
# ---------------------------------------------------------------------------

@socketio.on('connect')
def on_connect():
    global background_task_started
    # Send current state immediately on connect
    emit('timer_update', timer.to_dict())
    # Start the background tick loop exactly once
    if not background_task_started:
        background_task_started = True
        socketio.start_background_task(background_timer_loop)


def _ws_action(action_name: str):
    """Shared helper for WebSocket actions."""
    try:
        getattr(timer, action_name)()
    except InvalidTransition:
        app.logger.warning('Invalid transition: %s from %s', action_name, timer.state.value)
    emit('timer_update', timer.to_dict(), broadcast=True)


@socketio.on('start')
def ws_start():
    _ws_action('start')


@socketio.on('pause')
def ws_pause():
    _ws_action('pause')


@socketio.on('resume')
def ws_resume():
    _ws_action('resume')


@socketio.on('reset')
def ws_reset():
    _ws_action('reset')


@socketio.on('skip')
def ws_skip():
    prev_state = timer.state.value
    try:
        timer.skip()
    except InvalidTransition:
        app.logger.warning('Invalid transition: skip from %s', prev_state)
    new_state = timer.to_dict()
    emit('timer_update', new_state, broadcast=True)
    if prev_state != new_state['state']:
        socketio.emit('session_complete', {
            'next_state': new_state['state'],
            'completed_sessions': new_state['completed_sessions'],
        }, broadcast=True)


# ---------------------------------------------------------------------------
# Background timer loop
# ---------------------------------------------------------------------------

def background_timer_loop():
    """
    Runs forever in a background thread.
    Ticks the timer every ~1s and broadcasts state to all clients.
    """
    while True:
        socketio.sleep(1)
        if timer.state.value not in ('IDLE', 'PAUSED'):
            completed = timer.tick_and_check()
            if completed:
                new_state = timer.to_dict()
                socketio.emit('session_complete', {
                    'next_state': new_state['state'],
                    'completed_sessions': new_state['completed_sessions'],
                }, broadcast=True)
                socketio.emit('timer_update', new_state, broadcast=True)
            else:
                socketio.emit('timer_update', timer.to_dict(), broadcast=True)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == '__main__':
    print("Pomodoro Timer running at http://localhost:5000")
    socketio.run(app, debug=True, host='0.0.0.0', port=5000)
