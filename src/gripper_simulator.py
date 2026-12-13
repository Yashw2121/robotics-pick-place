
from enum import Enum
from pathlib import Path
import time

from .iodd_parser import IODDParser


class GripperState(Enum):
    OPEN = "OPEN"
    OPENING = "OPENING"
    CLOSING = "CLOSING"
    CLOSED = "CLOSED"
    GRIPPED = "GRIPPED"


class GripperSimulator:
    """
    Simulates the TG-200 gripper using dynamically
    parsed IODD process data and parameters.
    """

    def __init__(
        self,
        xml_path,
        travel_time=1.0,
        clock=time.monotonic
    ):
        if travel_time <= 0:
            raise ValueError("Travel time must be positive")

        # Load device specifications from XML.
        parser = IODDParser(xml_path)
        self.spec = parser.parse()

        self.input_data = self.spec["process_data"]["input"]
        self.output_data = self.spec["process_data"]["output"]

        self.input_signals = self.input_data["signals"]
        self.output_signals = self.output_data["signals"]

        self.parameters = self.spec["parameters"]

        # Build a dynamic parameter index lookup.
        self.parameter_indexes = {
            info["index"]: name
            for name, info in self.parameters.items()
        }

        # Load parameter default values from XML.
        self.parameter_values = {
            name: info["default"]
            for name, info in self.parameters.items()
        }

        # Simulation initial value, not an XML default.
        self.parameter_values["CycleCounter"] = 0

        # Initial gripper state.
        self.state = GripperState.OPEN
        self.part_gripped = False
        self.object_present = False

        self.travel_time = travel_time
        self.clock = clock
        self.deadline = None

    def encode_process_data(self, values, direction):
        """Pack named Boolean signals into an integer."""

        if direction == "input":
            signals = self.input_signals
        elif direction == "output":
            signals = self.output_signals
        else:
            raise ValueError("Invalid process data direction")

        data = 0

        for name, value in values.items():

            if name not in signals:
                raise ValueError(f"Unknown signal: {name}")

            if (
                not isinstance(value, (bool, int))
                or value not in (0, 1)
            ):
                raise ValueError(
                    f"{name} must be 0 or 1"
                )

            offset = signals[name]["bit_offset"]

            data |= int(value) << offset

        return data

    def decode_process_data(self, data, direction):
        """Unpack an integer using XML-defined bit offsets."""

        if direction == "input":
            definition = self.input_data
        elif direction == "output":
            definition = self.output_data
        else:
            raise ValueError("Invalid process data direction")

        bit_length = definition["bit_length"]

        if (
            type(data) is not int
            or not 0 <= data < (1 << bit_length)
        ):
            raise ValueError("Invalid process data value")

        result = {}

        for name, info in definition["signals"].items():

            offset = info["bit_offset"]

            result[name] = (data >> offset) & 1

        return result

    def set_object_present(self, present):
        """Simulate whether an object is between the fingers."""

        self.object_present = bool(present)

    def apply_command(self, data):
        """Receive and validate a process data output command."""

        commands = self.decode_process_data(
            data, "output"
        )

        # Reject undefined/reserved command bits.
        valid_mask = self.encode_process_data(
            {
                name: 1
                for name in self.output_signals
            },
            "output"
        )

        if data & ~valid_mask:
            raise ValueError("Undefined command bits")

        close = commands["CmdClose"]
        open_gripper = commands["CmdOpen"]

        # Conflicting commands must not change the state.
        if close and open_gripper:
            raise ValueError("CONFLICTING_COMMANDS")

        if close:
            self.close()

        elif open_gripper:
            self.open()

        return self.state.value

    def close(self):
        """Start closing the gripper."""

        self.update()

        # Ignore repeated close commands.
        if self.state in (
            GripperState.CLOSING,
            GripperState.CLOSED,
            GripperState.GRIPPED
        ):
            return

        self.state = GripperState.CLOSING
        self.part_gripped = False

        self.deadline = (
            self.clock() + self.travel_time
        )

    def open(self):
        """Start opening the gripper."""

        self.update()

        # Ignore repeated open commands.
        if self.state in (
            GripperState.OPEN,
            GripperState.OPENING
        ):
            return

        self.state = GripperState.OPENING

        self.deadline = (
            self.clock() + self.travel_time
        )

    def update(self):
        """
        Complete pending actuator movement
        after the travel delay has elapsed.
        """

        if self.deadline is None:
            return

        if self.clock() < self.deadline:
            return

        if self.state == GripperState.CLOSING:

            if self.object_present:

                self.state = GripperState.GRIPPED
                self.part_gripped = True

                # Count completed successful grasps.
                bits = self.parameters["CycleCounter"]["bits"]

                self.parameter_values["CycleCounter"] = (
                    self.parameter_values["CycleCounter"] + 1
                ) % (1 << bits)

            else:

                self.state = GripperState.CLOSED
                self.part_gripped = False

        elif self.state == GripperState.OPENING:

            self.state = GripperState.OPEN
            self.part_gripped = False

        self.deadline = None

    def get_status(self):
        """Return the current named gripper status bits."""

        self.update()

        return {
            "PartGripped": int(self.part_gripped),

            "GripperOpen": int(
                self.state == GripperState.OPEN
            ),

            "GripperClosed": int(
                self.state == GripperState.CLOSED
            )
        }

    def get_status_byte(self):
        """Return the packed ProcessDataIn status byte."""

        return self.encode_process_data(
            self.get_status(),
            "input"
        )

    def read_parameter(self, index):
        """Read an acyclic parameter by its XML-defined index."""

        if index not in self.parameter_indexes:
            raise ValueError(
                f"Unknown parameter index: {index}"
            )

        name = self.parameter_indexes[index]

        self.update()

        return self.parameter_values[name]

    def write_parameter(self, index, value):
        """Write a parameter after validating access and range."""

        if index not in self.parameter_indexes:
            raise ValueError(
                f"Unknown parameter index: {index}"
            )

        name = self.parameter_indexes[index]
        info = self.parameters[name]

        if info["access"] != "rw":
            raise PermissionError(
                f"{name} is read-only"
            )

        if type(value) is not int:
            raise ValueError(
                "Parameter value must be an integer"
            )

        maximum = (1 << info["bits"]) - 1

        if not 0 <= value <= maximum:
            raise ValueError(
                f"Value must be between 0 and {maximum}"
            )

        self.parameter_values[name] = value

        return value


if __name__ == "__main__":

    xml_file = (
        Path(__file__).resolve().parent.parent
        / "iodd"
        / "TwoGrip-TG200-IODD1.1.xml"
    )

    gripper = GripperSimulator(xml_file)

    close_command = gripper.encode_process_data(
        {"CmdClose": 1},
        "output"
    )

    open_command = gripper.encode_process_data(
        {"CmdOpen": 1},
        "output"
    )

    print("\n===== GRIPPER SIMULATION =====\n")

    print("Initial status:", gripper.get_status())

    print("\n--- Successful grasp ---")

    gripper.set_object_present(True)
    gripper.apply_command(close_command)

    print("State:", gripper.state.value)
    print("During travel:", gripper.get_status())

    time.sleep(gripper.travel_time)

    print("Final status:", gripper.get_status())
    print("State:", gripper.state.value)
    print("Status byte:", gripper.get_status_byte())

    print("\n--- Open gripper ---")

    gripper.apply_command(open_command)

    time.sleep(gripper.travel_time)

    print("Status:", gripper.get_status())

    print("\n--- Missed grasp ---")

    gripper.set_object_present(False)
    gripper.apply_command(close_command)

    time.sleep(gripper.travel_time)

    print("Status:", gripper.get_status())
    print("State:", gripper.state.value)

    print("\n--- Conflicting commands ---")

    try:
        conflict = gripper.encode_process_data(
            {
                "CmdClose": 1,
                "CmdOpen": 1
            },
            "output"
        )

        gripper.apply_command(conflict)

    except ValueError as error:
        print("Rejected:", error)

    print("\n--- Parameter operations ---")

    force_index = gripper.parameters[
        "GrippingForce"
    ]["index"]

    counter_index = gripper.parameters[
        "CycleCounter"
    ]["index"]

    print(
        "Default force:",
        gripper.read_parameter(force_index)
    )

    gripper.write_parameter(force_index, 70)

    print(
        "Updated force:",
        gripper.read_parameter(force_index)
    )

    print(
        "Cycle counter:",
        gripper.read_parameter(counter_index)
    )

    try:
        gripper.write_parameter(counter_index, 100)

    except PermissionError as error:
        print("Rejected:", error)

    print("\n===== SIMULATION COMPLETE =====")
