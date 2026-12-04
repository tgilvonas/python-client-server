#!/usr/bin/env python3

import socket
import json
import time
import signal
import glob
import sys

import gpiod
from gpiod.line import Direction, Value


# ============================================================
# TCP SERVER CONFIGURATION
# ============================================================

HOST = "0.0.0.0"
PORT = 5000

WATCHDOG_SECONDS = 0.75
MAX_MESSAGE_SIZE = 65536
CLIENT_TIMEOUT = 0.1


# ============================================================
# GPIO CONFIGURATION
# ============================================================

# These are candidate line names for the original Pine A64.
# VERIFY THEM with gpioinfo before connecting the H-bridges.

GPIO_LINES = {
    "H_IN1": "PD3",
    "H_IN2": "PD4",
    "V_IN1": "PD5",
    "V_IN2": "PD6",
}

REQUIRED_LINES = list(GPIO_LINES.values())

GPIO_CONSUMER = "pine64-robot-server"


# ============================================================
# MOTOR CONTROL
# ============================================================

STOP = {
    "horizontal": 0,
    "vertical": 0,
}


class MotorGPIO:

    def __init__(self):
        self.request = None
        self.offsets = {}

        self.initialize_gpio()

    def initialize_gpio(self):

        print("Searching for GPIO lines...")

        found = {}

        # Search all available GPIO chips by line name.
        for chip_path in sorted(glob.glob("/dev/gpiochip*")):

            try:
                with gpiod.Chip(chip_path) as chip:

                    chip_info = chip.get_info()

                    for offset in range(chip_info.num_lines):

                        line_info = chip.get_line_info(offset)
                        line_name = line_info.name

                        if line_name in REQUIRED_LINES:

                            if line_name in found:
                                raise RuntimeError(
                                    f"Duplicate GPIO line name: {line_name}"
                                )

                            found[line_name] = {
                                "chip": chip_path,
                                "offset": offset,
                            }

            except OSError as error:
                print(f"Cannot inspect {chip_path}: {error}")

        missing = [
            name for name in REQUIRED_LINES
            if name not in found
        ]

        if missing:
            raise RuntimeError(
                "GPIO lines not found: "
                + ", ".join(missing)
                + ". Check gpioinfo and GPIO_LINES configuration."
            )

        # All four lines must belong to the same GPIO chip.
        chip_paths = {
            found[name]["chip"]
            for name in REQUIRED_LINES
        }

        if len(chip_paths) != 1:
            raise RuntimeError(
                "GPIO lines belong to different chips. "
                "This server expects all four lines on one chip."
            )

        chip_path = next(iter(chip_paths))

        self.offsets = {
            logical_name: found[line_name]["offset"]
            for logical_name, line_name in GPIO_LINES.items()
        }

        print(f"Using GPIO chip: {chip_path}")

        for logical_name, line_name in GPIO_LINES.items():
            print(
                f"{logical_name}: {line_name}, "
                f"offset {self.offsets[logical_name]}"
            )

        # Configure all GPIOs as outputs, initially LOW.
        config = {
            offset: gpiod.LineSettings(
                direction=Direction.OUTPUT,
                output_value=Value.INACTIVE,
            )
            for offset in self.offsets.values()
        }

        self.request = gpiod.request_lines(
            chip_path,
            consumer=GPIO_CONSUMER,
            config=config,
        )

        self.stop()

        print("GPIO initialized. All motor inputs are LOW.")

    def stop(self):

        if self.request is None:
            return

        self.request.set_values({
            offset: Value.INACTIVE
            for offset in self.offsets.values()
        })

    def set_motor_state(self, state):

        h = state["horizontal"]
        v = state["vertical"]

        # Start with all inputs LOW.
        values = {
            offset: Value.INACTIVE
            for offset in self.offsets.values()
        }

        # Horizontal motor.
        if h == -1:
            values[self.offsets["H_IN1"]] = Value.ACTIVE

        elif h == 1:
            values[self.offsets["H_IN2"]] = Value.ACTIVE

        # Vertical motor.
        if v == 1:
            values[self.offsets["V_IN1"]] = Value.ACTIVE

        elif v == -1:
            values[self.offsets["V_IN2"]] = Value.ACTIVE

        # Break-before-make:
        # First deactivate all inputs.
        self.stop()

        # Then activate the required inputs.
        self.request.set_values(values)

        print(
            f"Motor command: H={h}, V={v}",
            flush=True,
        )

    def close(self):

        if self.request is not None:

            try:
                self.stop()
            finally:
                self.request.release()
                self.request = None

            print("GPIO released.")


# ============================================================
# VALIDATION
# ============================================================

def valid_motor_state(state):

    if not isinstance(state, dict):
        return False

    if "horizontal" not in state:
        return False

    if "vertical" not in state:
        return False

    h = state["horizontal"]
    v = state["vertical"]

    # bool is a subclass of int in Python, so reject it explicitly.
    if type(h) is not int or type(v) is not int:
        return False

    if h not in (-1, 0, 1):
        return False

    if v not in (-1, 0, 1):
        return False

    return True


# ============================================================
# CLIENT HANDLER
# ============================================================

def handle_client(conn, address, motors):

    print(f"Client connected: {address}")

    current_state = STOP.copy()
    last_command_time = time.monotonic()

    buffer = b""

    conn.settimeout(CLIENT_TIMEOUT)

    try:

        while True:

            try:
                data = conn.recv(4096)

            except socket.timeout:

                # Watchdog.
                if (
                    current_state != STOP
                    and time.monotonic() - last_command_time
                    > WATCHDOG_SECONDS
                ):

                    print("WATCHDOG: stopping motors!")

                    motors.stop()
                    current_state = STOP.copy()

                continue

            if not data:
                print("Client disconnected.")
                break

            buffer += data

            if len(buffer) > MAX_MESSAGE_SIZE:
                print("Client message buffer exceeded limit.")
                break

            # Process complete newline-delimited JSON messages.
            while b"\n" in buffer:

                raw_message, buffer = buffer.split(b"\n", 1)

                if not raw_message:
                    continue

                try:
                    message = json.loads(raw_message.decode("utf-8"))

                except (UnicodeDecodeError, json.JSONDecodeError):
                    print("Invalid JSON received.")
                    continue

                if not isinstance(message, dict):
                    print("Invalid message format.")
                    continue

                message_type = message.get("type")

                # ------------------------------------------------
                # TEXT MESSAGE
                # ------------------------------------------------

                if message_type == "text":

                    text = message.get("value")

                    if isinstance(text, str):
                        print(f"Client: {text}")

                # ------------------------------------------------
                # MOTOR MESSAGE
                # ------------------------------------------------

                elif message_type == "motor":

                    state = message.get("value")

                    if not valid_motor_state(state):
                        print("Invalid motor command.")
                        continue

                    motors.set_motor_state(state)

                    current_state = state.copy()
                    last_command_time = time.monotonic()

                # ------------------------------------------------
                # QUIT MESSAGE
                # ------------------------------------------------

                elif message_type == "quit":

                    print("Client requested shutdown.")

                    return

                else:

                    print(f"Unknown message type: {message_type}")

    except ConnectionResetError:
        print("Client connection reset.")

    except OSError as error:
        print(f"Socket error: {error}")

    finally:

        # Always stop motors when the client disconnects.
        print("Stopping motors after client disconnection.")

        motors.stop()

        current_state = STOP.copy()

        try:
            conn.close()
        except OSError:
            pass


# ============================================================
# MAIN SERVER
# ============================================================

def main():

    motors = None
    server = None

    try:

        print("Initializing GPIO...")

        motors = MotorGPIO()

        print("Starting TCP server...")

        server = socket.socket(
            socket.AF_INET,
            socket.SOCK_STREAM,
        )

        server.setsockopt(
            socket.SOL_SOCKET,
            socket.SO_REUSEADDR,
            1,
        )

        server.bind((HOST, PORT))
        server.listen(1)

        print(f"Server listening on {HOST}:{PORT}")
        print("Waiting for client...")

        while True:

            conn, address = server.accept()

            handle_client(conn, address, motors)

            print("Waiting for next client...")

    except KeyboardInterrupt:

        print("\nServer interrupted by user.")

    except Exception as error:

        print(f"SERVER ERROR: {error}")
        raise

    finally:

        if server is not None:
            server.close()

        if motors is not None:
            motors.close()

        print("Server stopped.")


# ============================================================
# ENTRY POINT
# ============================================================

if __name__ == "__main__":
    main()
