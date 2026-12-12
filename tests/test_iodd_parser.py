
import unittest
import tempfile

from pathlib import Path
from src.iodd_parser import IODDParser


PROJECT_ROOT = Path(__file__).resolve().parent.parent

XML_FILE = (
    PROJECT_ROOT
    / "iodd"
    / "TwoGrip-TG200-IODD1.1.xml"
)


class TestIODDParser(unittest.TestCase):

    def setUp(self):
        self.parser = IODDParser(XML_FILE)
        self.result = self.parser.parse()

    def test_device_identity(self):
        device = self.result["device"]

        self.assertEqual(
            device["vendor_id"], "999"
        )

        self.assertEqual(
            device["device_id"], "5001"
        )

        self.assertEqual(
            device["product"], "TwoGrip TG-200"
        )

    def test_process_data_input(self):
        signals = self.result["process_data"]["input"]["signals"]

        self.assertEqual(
            signals["PartGripped"]["bit_offset"], 0
        )

        self.assertEqual(
            signals["GripperOpen"]["bit_offset"], 1
        )

        self.assertEqual(
            signals["GripperClosed"]["bit_offset"], 2
        )

    def test_process_data_output(self):
        signals = self.result["process_data"]["output"]["signals"]

        self.assertEqual(
            signals["CmdClose"]["bit_offset"], 0
        )

        self.assertEqual(
            signals["CmdOpen"]["bit_offset"], 1
        )

    def test_parameter_access(self):
        parameters = self.result["parameters"]

        self.assertEqual(
            parameters["GrippingForce"]["access"], "rw"
        )

        self.assertEqual(
            parameters["CycleCounter"]["access"], "ro"
        )

    def test_parameter_defaults(self):
        parameters = self.result["parameters"]

        self.assertEqual(
            parameters["GrippingForce"]["default"], 50
        )

        self.assertIsNone(
            parameters["CycleCounter"]["default"]
        )

    def test_dynamic_bit_offset(self):
        """
        Change an XML bit offset and verify that
        the parser detects the new value.
        """

        original_xml = XML_FILE.read_text(
            encoding="utf-8"
        )

        modified_xml = original_xml.replace(
            'bitOffset="0"',
            'bitOffset="3"',
            1
        )

        with tempfile.TemporaryDirectory() as temp_dir:

            temp_file = Path(temp_dir) / "test.xml"

            temp_file.write_text(
                modified_xml,
                encoding="utf-8"
            )

            modified_parser = IODDParser(temp_file)

            modified_result = modified_parser.parse()

            actual_offset = (
                modified_result["process_data"]
                ["input"]["signals"]
                ["PartGripped"]["bit_offset"]
            )

            self.assertEqual(actual_offset, 3)


if __name__ == "__main__":
    unittest.main()
