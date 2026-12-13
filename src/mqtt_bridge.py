
import json
import logging
import threading
import time    # we can remove (unused)

from pathlib import Path

import paho.mqtt.client as mqtt

from .gripper_simulator import GripperSimulator


class MQTTGripperBridge:
    """
    Bridges the IODD-based gripper simulator
    with an MQTT broker.
    """

    COMMAND_TOPIC = "gripper/process_data/out"
    STATUS_TOPIC = "gripper/process_data/in"

    READ_TOPIC = "gripper/parameters/read"
    WRITE_TOPIC = "gripper/parameters/write"
    RESPONSE_TOPIC = "gripper/parameters/response"

    OBJECT_TOPIC = "gripper/simulation/object_present"
    EVENT_TOPIC = "gripper/events"
    AVAILABILITY_TOPIC = "gripper/availability"

    def __init__(
        self,
        gripper,
        host="127.0.0.1",
        port=1883,
        publish_interval=0.1
    ):
        if publish_interval <= 0:
            raise ValueError(
                "Publish interval must be positive"
            )

        self.gripper = gripper

        self.host = host
        self.port = port

        self.publish_interval = publish_interval

        self.logger = logging.getLogger(
            "MQTTGripperBridge"
        )

        self.lock = threading.Lock()
        self.connected = threading.Event()
        self.stop_event = threading.Event()

        self.client = mqtt.Client(
            callback_api_version=(
                mqtt.CallbackAPIVersion.VERSION2
            ),
            client_id="tg200-gripper-bridge",
            protocol=mqtt.MQTTv311
        )

        self.client.on_connect = self.on_connect
        self.client.on_disconnect = self.on_disconnect
        self.client.on_message = self.on_message

        # Automatically retry broker connections.
        self.client.reconnect_delay_set(
            min_delay=1,
            max_delay=10
        )

        # Published by the broker if this client
        # disconnects unexpectedly.
        self.client.will_set(
            self.AVAILABILITY_TOPIC,
            payload=json.dumps({
                "online": False
            }),
            qos=1,
            retain=True
        )

    def publish_json(
        self,
        topic,
        payload,
        qos=0,
        retain=False
    ):
        """Publish a Python dictionary as JSON."""

        return self.client.publish(
            topic,
            payload=json.dumps(payload),
            qos=qos,
            retain=retain
        )

    def on_connect(
        self,
        client,
        userdata,
        flags,
        reason_code,
        properties
    ):
        """Called when the broker connection succeeds."""

        if reason_code.is_failure:
            self.logger.error(
                "MQTT connection failed: %s",
                reason_code
            )
            return

        self.logger.info("Connected to MQTT broker")

        client.subscribe([
            (self.COMMAND_TOPIC, 1),
            (self.READ_TOPIC, 1),
            (self.WRITE_TOPIC, 1),
            (self.OBJECT_TOPIC, 1)
        ])

        self.connected.set()

        self.publish_json(
            self.AVAILABILITY_TOPIC,
            {"online": True},
            qos=1,
            retain=True
        )

    def on_disconnect(
        self,
        client,
        userdata,
        disconnect_flags,
        reason_code,
        properties
    ):
        """Called when the broker connection is lost."""

        self.connected.clear()

        self.logger.warning(
            "Disconnected from MQTT broker: %s",
            reason_code
        )

    def publish_error(self, topic, error):
        """Publish an error event."""

        self.logger.warning(
            "%s: %s", topic, error
        )

        self.publish_json(
            self.EVENT_TOPIC,
            {
                "success": False,
                "source_topic": topic,
                "error": str(error)
            },
            qos=1
        )

    def on_message(
        self,
        client,
        userdata,
        message
    ):
        """Process an incoming MQTT message."""

        try:
            # Do not execute retained control requests.
            if message.retain:
                raise ValueError(
                    "Retained control messages are not allowed"
                )

            payload = json.loads(
                message.payload.decode("utf-8")
            )

            if not isinstance(payload, dict):
                raise ValueError(
                    "Payload must be a JSON object"
                )

            with self.lock:
                self.handle_message(
                    message.topic,
                    payload
                )

        except (
            ValueError,
            TypeError,
            KeyError,
            UnicodeError,
            PermissionError
        ) as error:

            self.publish_error(
                message.topic,
                error
            )

    def handle_message(self, topic, payload):
        """Route messages to the appropriate operation."""

        if topic == self.COMMAND_TOPIC:

            data = payload["data"]

            state = self.gripper.apply_command(
                data
            )

            self.logger.info(
                "Command received: %s, state: %s",
                data,
                state
            )

        elif topic == self.OBJECT_TOPIC:

            present = payload["present"]

            if type(present) is not bool:
                raise ValueError(
                    "present must be true or false"
                )

            self.gripper.set_object_present(
                present
            )

            self.logger.info(
                "Object present: %s",
                present
            )

        elif topic == self.READ_TOPIC:

            self.handle_parameter(
                payload,
                write=False
            )

        elif topic == self.WRITE_TOPIC:

            self.handle_parameter(
                payload,
                write=True
            )

    def handle_parameter(
        self,
        payload,
        write=False
    ):
        """Handle acyclic parameter read/write requests."""

        response = {
            "request_id": payload.get("request_id"),
            "index": payload.get("index"),
            "success": False
        }

        try:
            index = payload["index"]

            if type(index) is not int:
                raise ValueError(
                    "Parameter index must be an integer"
                )

            if write:
                value = self.gripper.write_parameter(
                    index,
                    payload["value"]
                )

            else:
                value = self.gripper.read_parameter(
                    index
                )

            response["success"] = True
            response["value"] = value

        except (
            ValueError,
            TypeError,
            KeyError,
            PermissionError
        ) as error:

            response["error"] = str(error)

        self.publish_json(
            self.RESPONSE_TOPIC,
            response,
            qos=1
        )

    def publish_status(self):
        """Publish the current cyclic process data."""

        with self.lock:

            signals = self.gripper.get_status()

            data = self.gripper.encode_process_data(
                signals,
                "input"
            )

            counter_index = self.gripper.parameters[
                "CycleCounter"
            ]["index"]

            cycle_counter = (
                self.gripper.parameter_values[
                    self.gripper.parameter_indexes[
                        counter_index
                    ]
                ]
            )

            payload = {
                "data": data,
                "state": self.gripper.state.value,
                "signals": signals,
                "cycle_counter": cycle_counter
            }

        if self.connected.is_set():

            self.publish_json(
                self.STATUS_TOPIC,
                payload,
                qos=0,
                retain=False
            )

        return payload

    def start(self):
        """Start the MQTT network loop."""

        self.client.connect_async(
            self.host,
            self.port,
            keepalive=30
        )

        self.client.loop_start()

        self.logger.info(
            "Connecting to %s:%s",
            self.host,
            self.port
        )

    def run(self):
        """Run the periodic gripper update loop."""

        self.start()

        try:
            while not self.stop_event.is_set():

                self.publish_status()

                self.stop_event.wait(
                    self.publish_interval
                )

        except KeyboardInterrupt:

            self.logger.info(
                "Shutdown requested"
            )

        finally:

            self.stop()

    def stop(self):
        """Disconnect MQTT and stop background threads."""

        self.stop_event.set()

        try:
            if self.connected.is_set():

                message = self.publish_json(
                    self.AVAILABILITY_TOPIC,
                    {"online": False},
                    qos=1,
                    retain=True
                )

                message.wait_for_publish(
                    timeout=2.0
                )

        except (RuntimeError, ValueError) as error:

            self.logger.warning(
                "Shutdown publication failed: %s",
                error
            )

        finally:

            self.client.disconnect()
            self.client.loop_stop()

            self.connected.clear()

            self.logger.info(
                "MQTT bridge stopped"
            )


if __name__ == "__main__":

    logging.basicConfig(
        level=logging.INFO,
        format=(
            "%(asctime)s | %(levelname)s | %(message)s"
        )
    )

    xml_file = (
        Path(__file__).resolve().parent.parent
        / "iodd"
        / "TwoGrip-TG200-IODD1.1.xml"
    )

    gripper = GripperSimulator(xml_file)

    bridge = MQTTGripperBridge(
        gripper,
        host="127.0.0.1",
        port=1883,
        publish_interval=0.1
    )

    bridge.run()
