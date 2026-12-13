
import unittest
import tempfile

from pathlib import Path

from src.gripper_simulator import (
    GripperSimulator,
    GripperState
)


PROJECT_ROOT = Path(__file__).resolve().parent.parent

XML_FILE = (
    PROJECT_ROOT
    / "iodd"
    / "TwoGrip-TG200-IODD1.1.xml"
)


class FakeClock:
    """Allows tests to simulate time without sleeping."""

    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class TestGripperSimulator(unittest.TestCase):

    def setUp(self):

        self.clock = FakeClock()

        self.gripper = GripperSimulator(
            XML_FILE,
            travel_time=1.0,
            clock=self.clock
        )

        self.close_command = (
            self.gripper.encode_process_data(
                {"CmdClose": 1},
                "output"
            )
        )

        self.open_command = (
            self.gripper.encode_process_data(
                {"CmdOpen": 1},
                "output"
            )
        )

    def test_initial_state(self):

        self.assertEqual(
            self.gripper.state,
            GripperState.OPEN
        )

        self.assertEqual(
            self.gripper.get_status_byte(), 2
        )

    def test_command_encoding(self):

        self.assertEqual(self.close_command, 1)
        self.assertEqual(self.open_command, 2)

    def test_command_decoding(self):

        result = self.gripper.decode_process_data(
            1, "output"
        )

        self.assertEqual(result["CmdClose"], 1)
        self.assertEqual(result["CmdOpen"], 0)

    def test_conflicting_commands(self):

        conflict = (
            self.close_command | self.open_command
        )

        with self.assertRaises(ValueError):
            self.gripper.apply_command(conflict)

        self.assertEqual(
            self.gripper.state,
            GripperState.OPEN
        )

    def test_actuator_settling(self):

        self.gripper.apply_command(
            self.close_command
        )

        self.clock.advance(0.5)

        status = self.gripper.get_status()

        self.assertEqual(
            self.gripper.state,
            GripperState.CLOSING
        )

        self.assertEqual(status["GripperClosed"], 0)
        self.assertEqual(status["PartGripped"], 0)

        self.clock.advance(0.5)

        status = self.gripper.get_status()

        self.assertEqual(status["GripperClosed"], 1)

    def test_successful_grasp(self):

        self.gripper.set_object_present(True)

        self.gripper.apply_command(
            self.close_command
        )

        self.clock.advance(1.0)

        status = self.gripper.get_status()

        self.assertEqual(status["PartGripped"], 1)
        self.assertEqual(status["GripperClosed"], 0)

        self.assertEqual(
            self.gripper.state,
            GripperState.GRIPPED
        )

    def test_missed_grasp(self):

        self.gripper.set_object_present(False)

        self.gripper.apply_command(
            self.close_command
        )

        self.clock.advance(1.0)

        status = self.gripper.get_status()

        self.assertEqual(status["PartGripped"], 0)
        self.assertEqual(status["GripperClosed"], 1)

    def test_open_gripper(self):

        self.gripper.apply_command(
            self.close_command
        )

        self.clock.advance(1.0)
        self.gripper.update()

        self.gripper.apply_command(
            self.open_command
        )

        self.assertEqual(
            self.gripper.state,
            GripperState.OPENING
        )

        self.clock.advance(1.0)

        status = self.gripper.get_status()

        self.assertEqual(status["GripperOpen"], 1)
        self.assertEqual(status["PartGripped"], 0)

    def test_read_write_parameter(self):

        self.assertEqual(
            self.gripper.read_parameter(64), 50
        )

        self.gripper.write_parameter(64, 70)

        self.assertEqual(
            self.gripper.read_parameter(64), 70
        )

    def test_read_only_parameter(self):

        with self.assertRaises(PermissionError):
            self.gripper.write_parameter(65, 100)

        self.assertEqual(
            self.gripper.read_parameter(65), 0
        )

    def test_parameter_range(self):

        with self.assertRaises(ValueError):
            self.gripper.write_parameter(64, 256)

        with self.assertRaises(ValueError):
            self.gripper.write_parameter(64, -1)

    def test_unknown_parameter(self):

        with self.assertRaises(ValueError):
            self.gripper.read_parameter(999)

    def test_cycle_counter(self):

        self.gripper.set_object_present(True)

        self.gripper.apply_command(
            self.close_command
        )

        self.clock.advance(1.0)
        self.gripper.update()

        self.assertEqual(
            self.gripper.read_parameter(65), 1
        )

        # Repeated close must not increment the counter.
        self.gripper.apply_command(
            self.close_command
        )

        self.clock.advance(1.0)
        self.gripper.update()

        self.assertEqual(
            self.gripper.read_parameter(65), 1
        )

    def test_repeated_command_during_travel(self):

        self.gripper.apply_command(
            self.close_command
        )

        self.clock.advance(0.5)

        # Repeated close must not reset the deadline.
        self.gripper.apply_command(
            self.close_command
        )

        self.clock.advance(0.5)

        self.gripper.update()

        self.assertEqual(
            self.gripper.state,
            GripperState.CLOSED
        )

    def test_invalid_command_byte(self):

        with self.assertRaises(ValueError):
            self.gripper.apply_command(256)

        with self.assertRaises(ValueError):
            self.gripper.apply_command(-1)

        with self.assertRaises(ValueError):
            self.gripper.apply_command(128)

    def test_dynamic_mapping(self):

        original_xml = XML_FILE.read_text(
            encoding="utf-8"
        )

        modified_xml = original_xml.replace(
            'subindex="1" bitOffset="0"',
            'subindex="1" bitOffset="3"'
        )

        with tempfile.TemporaryDirectory() as directory:

            xml_path = Path(directory) / "modified.xml"

            xml_path.write_text(
                modified_xml,
                encoding="utf-8"
            )

            gripper = GripperSimulator(
                xml_path,
                clock=self.clock
            )

            command = gripper.encode_process_data(
                {"CmdClose": 1},
                "output"
            )

            self.assertEqual(command, 8)

            gripper.set_object_present(True)
            gripper.apply_command(command)

            self.clock.advance(1.0)

            self.assertEqual(
                gripper.get_status_byte(), 8
            )


if __name__ == "__main__":
    unittest.main()
