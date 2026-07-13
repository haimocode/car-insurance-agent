from __future__ import annotations

import unittest

from services.agent.agent_core.slot_filling import parse_slot_turn


class SlotFillingTests(unittest.TestCase):
    def test_extracts_quote_fields_with_fullwidth_punctuation(self) -> None:
        result = parse_slot_turn("车牌：沪A12345，VIN：LSVNV2182E1234567；姓名：张三，身份证：110101199001011234，广州市")

        self.assertEqual(result.slots["plate_no"], "沪A12345")
        self.assertEqual(result.slots["vin"], "LSVNV2182E1234567")
        self.assertEqual(result.slots["owner_name"], "张三")
        self.assertEqual(result.slots["id_no"], "110101199001011234")
        self.assertEqual(result.slots["areaCode"], "440100")

    def test_city_code_and_small_city_table(self) -> None:
        self.assertEqual(parse_slot_turn("投保城市代码 440100").slots["areaCode"], "440100")
        self.assertEqual(parse_slot_turn("投保地广州").slots["areaCode"], "440100")

    def test_illegal_unknown_and_conflicting_city_clarify(self) -> None:
        self.assertTrue(parse_slot_turn("城市代码 999999").errors)
        self.assertTrue(parse_slot_turn("投保城市南京").errors)
        self.assertTrue(parse_slot_turn("广州和深圳哪个都行").errors)

    def test_city_correction_uses_affirmed_city(self) -> None:
        result = parse_slot_turn("不是深圳，是广州")

        self.assertEqual(result.slots["areaCode"], "440100")

    def test_recommended_plan_uses_stored_recommendation(self) -> None:
        result = parse_slot_turn("按刚才推荐的", {"recommended_plan_code": "vehicle_damage+tpl_300w"})

        self.assertEqual(result.slots["coverage_plan"], "vehicle_damage+tpl_300w")

    def test_control_semantics_are_separate_from_slots(self) -> None:
        self.assertEqual(parse_slot_turn("确认").control, "confirm")
        self.assertEqual(parse_slot_turn("确认信息无误").control, "confirm")
        self.assertEqual(parse_slot_turn("不确认").control, "deny")
        self.assertEqual(parse_slot_turn("退出").control, "cancel")


if __name__ == "__main__":
    unittest.main()
