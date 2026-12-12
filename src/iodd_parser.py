
import xml.etree.ElementTree as ET
from pathlib import Path
import json


class IODDParser:
    """
    Dynamically parses an IO-Link IODD XML file.
    Extracts device information, process data mappings,
    and indexed parameters.
    """

    NAMESPACE = {
        "iodd": "http://www.io-link.com/IODD/2010/10",
        "xsi": "http://www.w3.org/2001/XMLSchema-instance"
    }

    def __init__(self, xml_path):
        self.xml_path = Path(xml_path)

        if not self.xml_path.exists():
            raise FileNotFoundError(
                f"IODD file not found: {self.xml_path}"
            )

        self.tree = ET.parse(self.xml_path)
        self.root = self.tree.getroot()

        self.texts = self._load_texts()

    def _load_texts(self):
        """Resolve textId references using ExternalTextCollection."""

        texts = {}

        for element in self.root.findall(
            ".//iodd:ExternalTextCollection/"
            "iodd:PrimaryLanguage/iodd:Text",
            self.NAMESPACE
        ):
            text_id = element.get("id")
            value = element.get("value")

            if text_id and value:
                texts[text_id] = value

        return texts

    def _get_text_id(self, element):
        """Extract the technical textId from a Name element."""

        name_element = element.find(
            "iodd:Name", self.NAMESPACE
        )

        if name_element is None:
            return None

        return name_element.get("textId")

    def _resolve_name(self, element):
        """Convert a Name element's textId into readable text."""

        text_id = self._get_text_id(element)

        if text_id is None:
            return None

        return self.texts.get(text_id, text_id)

    def _get_datatype(self, element):
        """Read XML Schema datatype information."""

        datatype = element.find(
            "iodd:Datatype", self.NAMESPACE
        )

        if datatype is None:
            return None, None

        datatype_type = datatype.get(
            f"{{{self.NAMESPACE['xsi']}}}type"
        )

        bit_length = datatype.get("bitLength")

        return datatype_type, (
            int(bit_length) if bit_length else None
        )

    def get_device_info(self):
        """Extract device identity."""

        identity = self.root.find(
            ".//iodd:DeviceIdentity",
            self.NAMESPACE
        )

        if identity is None:
            raise ValueError("DeviceIdentity not found")

        device_name = identity.find(
            "iodd:DeviceName", self.NAMESPACE
        )

        name_id = (
            device_name.get("textId")
            if device_name is not None else None
        )

        return {
            "vendor_id": identity.get("vendorId"),
            "vendor": identity.get("vendorName"),
            "device_id": identity.get("deviceId"),
            "product": self.texts.get(name_id, name_id)
        }

    def get_process_data(self):
        """Extract ProcessDataIn and ProcessDataOut mappings."""

        process_data = {}

        directions = {
            "input": "ProcessDataIn",
            "output": "ProcessDataOut"
        }

        for direction, element_name in directions.items():

            element = self.root.find(
                f".//iodd:{element_name}",
                self.NAMESPACE
            )

            if element is None:
                raise ValueError(
                    f"{element_name} not found"
                )

            total_bits = int(element.get("bitLength"))

            if total_bits <= 0:
                raise ValueError(
                    f"Invalid bit length: {total_bits}"
                )

            signals = {}
            used_offsets = set()
            used_subindices = set()

            record_items = element.findall(
                ".//iodd:RecordItem",
                self.NAMESPACE
            )

            for item in record_items:

                subindex = int(item.get("subindex"))
                offset = int(item.get("bitOffset"))

                text_id = self._get_text_id(item)

                signal_name = (
                    text_id.removeprefix("TI_")
                    if text_id else None
                )

                label = self._resolve_name(item)

                if not signal_name:
                    raise ValueError(
                        f"Missing signal name at offset {offset}"
                    )

                if signal_name in signals:
                    raise ValueError(
                        f"Duplicate signal name: {signal_name}"
                    )

                if not 0 <= offset < total_bits:
                    raise ValueError(
                        f"Bit offset {offset} outside "
                        f"{element_name} size"
                    )

                if offset in used_offsets:
                    raise ValueError(
                        f"Duplicate bit offset: {offset}"
                    )

                if subindex in used_subindices:
                    raise ValueError(
                        f"Duplicate subindex: {subindex}"
                    )

                datatype_element = item.find(
                    "iodd:SimpleDatatype",
                    self.NAMESPACE
                )

                datatype = (
                    datatype_element.get(
                        f"{{{self.NAMESPACE['xsi']}}}type"
                    )
                    if datatype_element is not None
                    else None
                )

                # The TG-200 process data uses Boolean signals.
                if datatype != "BooleanT":
                    raise ValueError(
                        f"Unsupported signal datatype: {datatype}"
                    )

                used_offsets.add(offset)
                used_subindices.add(subindex)

                signals[signal_name] = {
                    "subindex": subindex,
                    "bit_offset": offset,
                    "datatype": datatype,
                    "label": label
                }

            process_data[direction] = {
                "id": element.get("id"),
                "bit_length": total_bits,
                "signals": signals
            }

        return process_data

    def get_parameters(self):
        """Extract indexed custom parameters."""

        parameters = {}
        used_indexes = set()

        variables = self.root.findall(
            ".//iodd:VariableCollection/iodd:Variable",
            self.NAMESPACE
        )

        for variable in variables:

            index = variable.get("index")

            # Ignore variables without an explicitly defined index.
            if index is None:
                continue

            index = int(index)

            text_id = self._get_text_id(variable)

            name = (
                text_id.removeprefix("TI_")
                if text_id else None
            )

            label = self._resolve_name(variable)

            datatype, bits = self._get_datatype(variable)

            if not name:
                raise ValueError(
                    f"Missing parameter name at index {index}"
                )

            if name in parameters:
                raise ValueError(
                    f"Duplicate parameter name: {name}"
                )

            if index in used_indexes:
                raise ValueError(
                    f"Duplicate parameter index: {index}"
                )

            access = variable.get("accessRights")

            if access not in ("ro", "rw"):
                raise ValueError(
                    f"Invalid access rights for {name}: {access}"
                )

            if datatype != "UIntegerT":
                raise ValueError(
                    f"Unsupported parameter datatype: {datatype}"
                )

            if bits is None or bits <= 0:
                raise ValueError(
                    f"Invalid parameter bit length for {name}"
                )

            default = self._convert_value(
                variable.get("defaultValue")
            )

            # Validate the unsigned integer default value.
            if default is not None:
                if not isinstance(default, int):
                    raise ValueError(
                        f"Invalid default value for {name}"
                    )

                if not 0 <= default <= (1 << bits) - 1:
                    raise ValueError(
                        f"Default value outside datatype range: {name}"
                    )

            used_indexes.add(index)

            parameters[name] = {
                "index": index,
                "access": access,
                "default": default,
                "datatype": datatype,
                "bits": bits,
                "label": label
            }

        return parameters

    @staticmethod
    def _convert_value(value):
        """Convert numeric XML values into Python integers."""

        if value is None:
            return None

        try:
            return int(value)
        except ValueError:
            return value

    def parse(self):
        """Build the complete parsed device description."""

        return {
            "device": self.get_device_info(),
            "process_data": self.get_process_data(),
            "parameters": self.get_parameters()
        }


if __name__ == "__main__":

    xml_file = (
        Path(__file__).resolve().parent.parent
        / "iodd"
        / "TwoGrip-TG200-IODD1.1.xml"
    )

    parser = IODDParser(xml_file)

    result = parser.parse()

    print("\n========== TG-200 IODD ==========\n")

    print(json.dumps(result, indent=4))

    print("\n========== PARSING SUCCESSFUL ==========\n")
