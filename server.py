
#!/usr/bin/env python3

import socket
import json
import time
import sys

import gpiod
from gpiod.line import Direction, Value


# ============================================================
# TCP SERVER CONFIGURATION
# ============================================================

HOST = "0.0.0.0"
PORT = 5000

WATCHDOG_SECONDS = 0.75
CLIENT_TIMEOUT = 0.1
MAX_MESSAGE_SIZE = 65536


# ============================================================
# PINE A64+ GPIO CONFIGURATION
# ============================================================

GPIO_CHIP = "/dev/gpiochip0"

# Allwinner A64 PIO offsets.
# Verified against the gpiochip0 line listing.
#
# PD3 = 99
# PD4 = 100
# PD5 = 101
# PD6 = 102

GPIO_LINES = {
    "H_IN1": 99,
    "H_IN2": 100,
    "V_IN1": 101,
    "V_IN2": 102,
}

GPIO_CONSUMER = "pine64-robot-server"

# Break-before-make delay when reversing motor direction.
REVERSAL_DELAY = 0.02


# ============================================================
# MOTOR STATE
# ============================================================

STOP = {
    "horizontal": 0,
    "vertical": 0,
}


# ============================================================
# GPIO MOTOR CONTROLLER
# ============================================================

class MotorGPIO:

    def __init__(self):

        self.request = None

        self.state = STOP.copy()

        self.initialize_gpio()

    # --------------------------------------------------------
    # INITIALIZE GPIO
    # --------------------------------------------------------

    def initialize_gpio(self):

        print("Initializing Pine A64+ GPIO...")

        print(f"GPIO chip: {GPIO_CHIP}")

        for name, offset in GPIO_LINES.items():
            print(f"{name}: offset {offset}")

        # Configure all four GPIO lines as outputs.
        # Initial output state is LOW.

        config = {
            offset: gpiod.LineSettings(
                direction=Direction.OUTPUT,
                output_value=Value.INACTIVE,
            )
            for offset in GPIO_LINES.values()
        }

        self.request = gpiod.request_lines(
            GPIO_CHIP,
            consumer=GPIO_CONSUMER,
            config=config,
        )

        self.stop()

        print("GPIO initialization successful.")
        print("All four motor outputs are LOW.")

    # --------------------------------------------------------
    # SET ALL OUTPUTS LOW
    # --------------------------------------------------------

    def stop(self):

        if self.request is None:
            return

        self.request.set_values({
            offset: Value.INACTIVE
            for offset in GPIO_LINES.values()
        })

        self.state = STOP.copy()

    # --------------------------------------------------------
    # SET ONE MOTOR PAIR
    # --------------------------------------------------------

    def set_motor_pair(self, motor, direction):

        if motor == "horizontal":

            in1 = GPIO_LINES["H_IN1"]
            in2 = GPIO_LINES["H_IN2"]

        elif motor == "vertical":

            in1 = GPIO_LINES["V_IN1"]
            in2 = GPIO_LINES["V_IN2"]

        else:
            raise ValueError("Unknown motor")

        values = {
            in1: Value.INACTIVE,
            in2: Value.INACTIVE,
        }

        if direction == -1:
            values[in1] = Value.ACTIVE

        elif direction == 1:
            values[in2] = Value.ACTIVE

        self.request.set_values(values)

    # --------------------------------------------------------
    # APPLY MOTOR STATE
    # --------------------------------------------------------

    def set_motor_state(self, new_state):

        horizontal = new_state["horizontal"]
        vertical = new_state["vertical"]

        # Check whether either motor is reversing.
        reversing = []

        for motor in ("horizontal", "vertical"):

            old_direction = self.state[motor]
            new_direction = new_state[motor]

            if (
                old_direction != 0
                and new_direction != 0
                and old_direction != new_direction
            ):
                reversing.append(motor)

        # First deactivate both inputs of reversing motors.
        for motor in reversing:
            self.set_motor_pair(motor, 0)

        # Allow a short dead time before changing direction.
        if reversing:
            time.sleep(REVERSAL_DELAY)

        # Apply the requested directions.
        self.set_motor_pair("horizontal", horizontal)
        self.set_motor_pair("vertical", vertical)

        self.state = new_state.copy()

        print(
            f"Motors: horizontal={horizontal}, "
            f"vertical={vertical}",
            flush=True,
        )

    # --------------------------------------------------------
    # RELEASE GPIO
    # --------------------------------------------------------

    def close(self):

        if self.request is not None:

            print("Stopping all motors...")

            try:
                self.stop()

            finally:
                self.request.release()
                self.request = None

            print("GPIO resources released.")


# ============================================================
# MESSAGE VALIDATION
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

    # bool is a subclass of int in Python.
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

    print(f"\nClient connected: {address}")

    current_state = STOP.copy()

    last_command_time = time.monotonic()

    buffer = b""

    conn.settimeout(CLIENT_TIMEOUT)

    try:

        while True:

            try:

                data = conn.recv(4096)

            except socket.timeout:

                # ------------------------------------------------
                # WATCHDOG
                # ------------------------------------------------

                if (
                    current_state != STOP
                    and time.monotonic() - last_command_time
                    > WATCHDOG_SECONDS
                ):

                    print("WATCHDOG: No heartbeat. Stopping motors!")

                    motors.stop()

                    current_state = STOP.copy()

                continue

            if not data:

                print("Client disconnected.")
                break

            buffer += data

            # Process complete newline-delimited messages.
            while b"\n" in buffer:

                raw_message, buffer = buffer.split(b"\n", 1)

                if len(raw_message) > MAX_MESSAGE_SIZE:
                    print("Message too large. Closing connection.")
                    return

                if not raw_message:
                    continue

                try:

                    message = json.loads(
                        raw_message.decode("utf-8")
                    )

                except (UnicodeDecodeError, json.JSONDecodeError):

                    print("Invalid JSON received.")
                    continue

                if not isinstance(message, dict):
                    print("Invalid message structure.")
                    continue

                message_type = message.get("type")

                # ================================================
                # TEXT MESSAGE
                # ================================================

                if message_type == "text":

                    text = message.get("value")

                    if isinstance(text, str):
                        print(f"Client: {text}")

                # ================================================
                # MOTOR MESSAGE
                # ================================================

                elif message_type == "motor":

                    state = message.get("value")

                    if not valid_motor_state(state):

                        print("Invalid motor command.")
                        continue

                    motors.set_motor_state(state)

                    current_state = state.copy()

                    last_command_time = time.monotonic()

                # ================================================
                # QUIT MESSAGE
                # ================================================

                elif message_type == "quit":

                    print("Client requested disconnection.")

                    return

                else:

                    print(f"Unknown message type: {message_type}")

            if len(buffer) > MAX_MESSAGE_SIZE:

                print("Incomplete message exceeds size limit.")
                break

    except ConnectionResetError:

        print("Client connection reset.")

    except OSError as error:

        print(f"Socket error: {error}")

    except Exception as error:

        print(f"Client handling error: {error}")

    finally:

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

        # Initialize GPIO before accepting clients.
        motors = MotorGPIO()

        # Create TCP server.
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

        print("\n===================================")
        print("       PINE A64+ ROBOT SERVER")
        print("===================================")
        print(f"Listening on {HOST}:{PORT}")
        print("GPIO: gpiochip0")
        print("Watchdog:", WATCHDOG_SECONDS, "seconds")
        print("Waiting for client...")
        print("Press CTRL+C to stop.")
        print("===================================\n")

        while True:

            conn, address = server.accept()

            handle_client(conn, address, motors)

            print("\nWaiting for next client...")

    except KeyboardInterrupt:

        print("\nServer interrupted by user.")

    except Exception as error:

        print(f"\nSERVER ERROR: {error}")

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
