"""OCR integration placeholder for driving license and ID card images."""

from __future__ import annotations


def recognize_vehicle_document(image_path: str) -> dict[str, str]:
    return {
        "image_path": image_path,
        "plate_no": "沪A12345",
        "vin": "DEMO-VIN-REPLACE-ME",
        "owner": "演示用户",
    }


if __name__ == "__main__":
    print(recognize_vehicle_document("sample-driving-license.jpg"))
