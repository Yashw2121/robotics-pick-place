
import json
import unittest

from pathlib import Path
from unittest.mock import Mock

from src.gripper_simulator import (
    GripperSimulator,
    GripperState
)

from src.mqtt_bridge import MQTTGripperBridge


XML_FILE = (
    Path(__file__).resolve().parent.parent
    / "iodd"
    / "TwoGrip-TG200-IODD1.1.xml"
)


class TestMQTTBridge(unittest.TestCase):

    def setUp(self):

        self.gripper = GripperSimulator(
            XML_FILE
        )

        self.bridge = MQTTGripperBridge(
            self.gripper
        )

        # Replace network publication with a mock.
        self.bridge.publish_json = Mock()

    def send_message(
        self,
        topic,
        payload,
        retain=False
    ):

        message = Mock()

        message.topic = topic
        message.retain = retain

        message.payload = json.dumps(
            payload
        ).encode("utf-8")

        self.bridge.on_message(
            None,
            None,
            message
        )

    def last_payload(self):

        return (
            self.bridge.publish_json
            .call_args.args[1]
        )

    def test_close_command(self):

        self.send_message(
            self.bridge.COMMAND_TOPIC,
            {"data": 1}
        )

        self.assertEqual(
            self.gripper.state,
            GripperState.CLOSING
        )

    def test_conflicting_commands(self):

        self.send_message(
            self.bridge.COMMAND_TOPIC,
            {"data": 3}
        )

        self.assertEqual(
            self.gripper.state,
            GripperState.OPEN
        )

        self.assertEqual(
            self.last_payload()["error"],
            "CONFLICTING_COMMANDS"
        )

    def test_object_present(self):

        self.send_message(
            self.bridge.OBJECT_TOPIC,
            {"present": True}
        )

        self.assertTrue(
            self.gripper.object_present
        )

    def test_invalid_object_present(self):

        self.send_message(
            self.bridge.OBJECT_TOPIC,
            {"present": "true"}
        )

        self.assertFalse(
            self.last_payload()["success"]
        )

    def test_parameter_read(self):

        self.send_message(
            self.bridge.READ_TOPIC,
            {
                "request_id": "r1",
                "index": 64
            }
        )

        response = self.last_payload()

        self.assertTrue(response["success"])
        self.assertEqual(response["value"], 50)
        self.assertEqual(
            response["request_id"], "r1"
        )

    def test_parameter_write(self):

        self.send_message(
            self.bridge.WRITE_TOPIC,
            {
                "request_id": "r2",
                "index": 64,
                "value": 70
            }
        )

        self.assertTrue(
            self.last_payload()["success"]
        )

        self.assertEqual(
            self.gripper.read_parameter(64),
            70
        )

    def test_read_only_parameter(self):

        self.send_message(
            self.bridge.WRITE_TOPIC,
            {
                "request_id": "r3",
                "index": 65,
                "value": 100
            }
        )

        self.assertFalse(
            self.last_payload()["success"]
        )

        self.assertEqual(
            self.gripper.read_parameter(65),
            0
        )

    def test_unknown_parameter(self):

        self.send_message(
            self.bridge.READ_TOPIC,
            {"index": 999}
        )

        self.assertFalse(
            self.last_payload()["success"]
        )

    def test_invalid_json(self):

        message = Mock()

        message.topic = (
            self.bridge.COMMAND_TOPIC
        )

        message.payload = b"invalid json"
        message.retain = False

        self.bridge.on_message(
            None,
            None,
            message
        )

        self.assertFalse(
            self.last_payload()["success"]
        )

    def test_missing_command_data(self):

        self.send_message(
            self.bridge.COMMAND_TOPIC,
            {}
        )

        self.assertFalse(
            self.last_payload()["success"]
        )

    def test_retained_command_rejected(self):

        self.send_message(
            self.bridge.COMMAND_TOPIC,
            {"data": 1},
            retain=True
        )

        self.assertEqual(
            self.gripper.state,
            GripperState.OPEN
        )

        self.assertFalse(
            self.last_payload()["success"]
        )

    def test_status_publication(self):

        self.bridge.connected.set()

        payload = self.bridge.publish_status()

        self.assertEqual(payload["data"], 2)

        self.assertEqual(
            payload["state"], "OPEN"
        )

        self.assertEqual(
            payload["signals"]["GripperOpen"],
            1
        )

        self.bridge.publish_json.assert_called_once_with(
            self.bridge.STATUS_TOPIC,
            payload,
            qos=0,
            retain=False
        )

    def test_disconnected_status(self):

        self.bridge.connected.clear()

        self.bridge.publish_status()

        self.bridge.publish_json.assert_not_called()


if __name__ == "__main__":
    unittest.main()
