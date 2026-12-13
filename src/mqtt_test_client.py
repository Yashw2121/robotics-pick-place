
import argparse
import json

from paho.mqtt import publish


def main():

    parser = argparse.ArgumentParser(
        description="Publish a gripper MQTT message"
    )

    parser.add_argument("topic")
    parser.add_argument("payload")

    args = parser.parse_args()

    payload = json.loads(args.payload)

    publish.single(
        topic=args.topic,
        payload=json.dumps(payload),
        qos=1,
        retain=False,
        hostname="127.0.0.1",
        port=1883
    )

    print("Published:", args.topic)
    print(json.dumps(payload, indent=4))


if __name__ == "__main__":
    main()
