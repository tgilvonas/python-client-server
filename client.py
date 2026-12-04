
import ipaddress
import json
import socket
import tkinter as tk

SERVER_PORT = 5000

root = tk.Tk()
root.title("Linux Motor Client")
root.geometry("440x280")

sock = None
running = True
pressed = set()
pending_releases = {}

status = tk.StringVar(value="Disconnected")

KEYS = {"Left", "Right", "Up", "Down"}


def send(kind, value):
    global sock

    if sock is None:
        return False

    message = json.dumps({
        "type": kind,
        "value": value
    }) + "\n"

    try:
        sock.sendall(message.encode("utf-8"))
        return True
    except OSError as e:
        status.set(f"Connection lost: {e}")
        sock.close()
        sock = None
        pressed.clear()
        return False


def connect():
    global sock

    if sock is not None:
        return

    try:
        address = str(ipaddress.IPv4Address(ip_entry.get().strip()))
        sock = socket.create_connection(
            (address, SERVER_PORT), timeout=3
        )
        sock.settimeout(1)
        status.set(f"Connected to {address}")
    except (ValueError, OSError) as e:
        status.set(f"Connection failed: {e}")


def motor_state():
    # Opposite keys on the same axis cancel each other.
    horizontal = int("Right" in pressed) - int("Left" in pressed)
    vertical = int("Up" in pressed) - int("Down" in pressed)

    return {
        "horizontal": horizontal,
        "vertical": vertical
    }


def send_motors():
    state = motor_state()
    if send("motor", state):
        status.set(
            f"Horizontal: {state['horizontal']} | "
            f"Vertical: {state['vertical']}"
        )


def key_down(event):
    key = event.keysym
    if key not in KEYS:
        return

    # Cancel a pending release caused by keyboard autorepeat.
    if key in pending_releases:
        root.after_cancel(pending_releases.pop(key))

    if key not in pressed:
        pressed.add(key)
        send_motors()

    return "break"


def release_key(key):
    pending_releases.pop(key, None)
    pressed.discard(key)
    send_motors()


def key_up(event):
    key = event.keysym
    if key not in KEYS:
        return

    if key in pending_releases:
        root.after_cancel(pending_releases[key])

    # Brief delay handles Linux keyboard autorepeat.
    pending_releases[key] = root.after(
        80, lambda: release_key(key)
    )
    return "break"


def send_text():
    word = text_entry.get().strip()
    if word and send("text", word):
        text_entry.delete(0, tk.END)


def heartbeat():
    if not running:
        return

    state = motor_state()
    if sock is not None and (
        state["horizontal"] or state["vertical"]
    ):
        send_motors()

    root.after(150, heartbeat)


def stop_on_focus_loss(event):
    # Ignore focus changes between widgets in our own window.
    def check_focus():
        if root.focus_displayof() is None:
            pressed.clear()
            for timer in pending_releases.values():
                root.after_cancel(timer)
            pending_releases.clear()
            send_motors()

    root.after_idle(check_focus)


def quit_app():
    global running, sock

    running = False
    pressed.clear()

    if sock is not None:
        send("motor", {"horizontal": 0, "vertical": 0})
        if sock is not None:
            send("quit", "")
        if sock is not None:
            sock.close()
            sock = None

    root.destroy()


tk.Label(root, text="Server IPv4 address").pack(pady=(10, 2))
ip_entry = tk.Entry(root, width=30)
ip_entry.pack()

tk.Button(root, text="Connect", command=connect).pack(pady=5)

tk.Label(root, text="Message to server").pack()
text_entry = tk.Entry(root, width=30)
text_entry.pack()
tk.Button(root, text="Send text", command=send_text).pack(pady=5)

tk.Label(root, text="Arrow keys: motor control").pack()
tk.Label(root, textvariable=status, wraplength=410).pack(pady=5)
tk.Button(root, text="Quit", command=quit_app).pack()

root.bind("<KeyPress>", key_down)
root.bind("<KeyRelease>", key_up)
root.bind("<FocusOut>", stop_on_focus_loss)
root.protocol("WM_DELETE_WINDOW", quit_app)

heartbeat()
root.mainloop()
