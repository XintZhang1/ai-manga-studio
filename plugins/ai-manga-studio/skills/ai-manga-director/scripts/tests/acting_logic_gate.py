"""Regression examples use performed text, not pre-populated action ledgers."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from acting_logic import check_acting_logic, ActingLogicError


def prompt(*rows, pre=""):
    return pre + "\n镜头内分时表演\n" + "\n".join(rows)


class ActingLogicTest(unittest.TestCase):
    def test_required_cue_and_scheduled_window(self):
        plan = {"acting_logic": {
            "before": [{"first": "等她接稳", "then": "侍女松指"}],
            "scheduled_actions": [{"pattern": "拿起陶杯", "windows": [[31, 60]], "meaning": "只能在F31–60取杯。"}],
        }}
        with self.assertRaisesRegex(ActingLogicError, "缺少指定的前提"):
            check_acting_logic(plan, prompt("F000–F030 侍女松指。"))
        with self.assertRaisesRegex(ActingLogicError, "超出白模安排"):
            check_acting_logic(plan, prompt("F000–F030 A01 拿起陶杯。"))
        check_acting_logic(plan, prompt("F000–F030 A01 没有拿起陶杯。", "F031–F060 A01 拿起陶杯。"))

    def test_competing_states(self):
        for line in [
            "F000–F099 A01 始终闭着双眼，同时睁着眼睛。",
            "F000–F099 A01 目光始终望向画面左，却仍目光望向画面右。",
            "F000–F099 A01 双手始终背在身后，同时右手推门。",
            "F000–F099 A01 全程在画外，面部清晰可见。",
            "F000–F099 F015 A01 站在原地。F015 A01 坐在床边。",
        ]:
            with self.subTest(line=line), self.assertRaises(ActingLogicError):
                check_acting_logic({}, prompt(line))
        for line in [
            "F000–F099 A01 闭着双眼，随后睁开眼睛。",
            "F000–F099 F012 A01 闭着双眼。F024 A01 睁开眼睛。",
            "F000–F099 A01 始终闭着双眼，同时A02睁着眼睛。",
            "F000–F099 A01 始终闭着双眼，没有睁开眼睛。",
            "F000–F099 A01 在画外说“我的面部清晰可见”。",
        ]:
            check_acting_logic({}, prompt(line))

    def test_held_prop_and_continuous_cut(self):
        first = check_acting_logic({}, prompt("F000–F023 A01 右手拿着同一把木锅铲。随后放下锅铲。"))
        for words in ["A01 右手仍握着锅铲。", "A02 将锅铲递给A03。"]:
            with self.assertRaises(ActingLogicError):
                check_acting_logic({}, prompt("F000–F023 " + words), prior=first)
        check_acting_logic({}, prompt("F000–F023 A02 拿起锅铲。A02 右手仍握着锅铲。"), prior=first)
        check_acting_logic({}, prompt("F000–F023 A01 并未放下同一把木锅铲。A01 右手仍然拿着锅铲。"))
        with self.assertRaises(ActingLogicError):
            check_acting_logic({}, prompt("F000–F030 A01 只用右手拿着同一把锅铲，左手仍握着锅铲。"))
        check_acting_logic({}, prompt("F000–F030 F010 A01 右手拿着同一把锅铲，左手同时握着锅铲。"))
        check_acting_logic(
            {}, prompt("F000–F030 A01 右手拿着同一把锅铲。A01 把锅铲换到左手，左手仍握着锅铲。")
        )

    def test_native_cup_double_release(self):
        header = "P77 单圆柱＝石沿上的陶杯，F000见于画面左侧。"
        with self.assertRaisesRegex(ActingLogicError, "F600"):
            check_acting_logic(
                {},
                prompt(
                    "F456–F599 她放下杯子，这才看见他把发红的右掌伸进流水。",
                    "F600–F719 她把杯子放到自己右侧的石沿，摸出随身的帕子。",
                    pre=header,
                ),
            )
        detail = check_acting_logic({}, prompt(
            "F456–F599 她放下杯子。",
            "F600–F719 他微微侧头，视线再次落回那只被放在石沿上的陶杯。", pre=header))
        self.assertEqual(detail["prop_events"], 1)
        still = check_acting_logic({}, prompt(
            "F000–F099 A04站在水边，陶杯还稳稳地放在石沿上。", pre=header), prior=detail)
        self.assertEqual(still["prop_events"], 0)
        # An actual pickup between the same two actions changes the result.
        check_acting_logic(
            {},
            prompt(
                "F456–F599 她放下杯子。", "F600–F719 她拿起杯子，再把杯子放到自己右侧的石沿。", pre=header
            ),
        )

    def test_latched_door_is_shared_across_actors(self):
        with self.assertRaises(ActingLogicError):
            check_acting_logic(
                {}, prompt("F000–F023 A01 推开左扇。", "F024–F047 A02 打开右扇。", pre="屋外右扇始终闩住。")
            )
        check_acting_logic(
            {},
            prompt(
                "F000–F023 A01 用右手推开左扇。", "F024–F047 A02 没有打开右扇。", pre="屋外右扇始终闩住。"
            ),
        )

    def test_pronoun_possession_between_beats(self):
        header = "P77 单圆柱＝传到女孩手中的陶杯，F102见于画面。"
        rows = ["F456–F599 拉克丝依然托着杯子。", "F600–F719 她把杯子放到自己右侧的石沿。"]
        plan = {"cast": {"A03": "少年拉克丝", "A04": "少年塞拉斯"},
                "acting_logic": {"actor_pronouns": {"A03": "她", "A04": "他"}}}
        cup = check_acting_logic(plan, prompt(*rows, pre=header))["props"]["杯子"]
        self.assertEqual((cup["actor"], cup["owner"]), ("A03", "released"))
        with self.assertRaisesRegex(ActingLogicError,"A04"):
            check_acting_logic(plan, prompt(rows[0], rows[1].replace("她", "他"), pre=header))
        for role, pronoun in (("侍女", "她"), ("摊主", None)):
            plan["cast"]["A05"] = role
            if pronoun:
                plan["acting_logic"]["actor_pronouns"]["A05"] = pronoun
            else:
                plan["acting_logic"]["actor_pronouns"].pop("A05", None)
            with self.subTest(role=role):
                cup = check_acting_logic(plan, prompt(*rows, pre=header))["props"]["杯子"]
                self.assertNotIn(cup["actor"], ("A03", "A05"))
                with self.assertRaisesRegex(ActingLogicError,"缺少接取"):
                    check_acting_logic(plan, prompt(rows[0], "F600–F640 她仍托着杯子。",
                                       f"F641–F719 {role}把杯子放在石沿。", pre=header))
        check_acting_logic(plan, prompt("F000–F119 她始终闭着双眼。她睁着眼睛。"))
        with self.assertRaises(ActingLogicError):
            check_acting_logic(plan, prompt("F000–F119 她始终闭着双眼，同时睁着眼睛。"))
        plan["acting_logic"]["pronoun_windows"] = [
            {"start": 600, "end": 719, "pronoun": "她", "actor": "A03"}]
        cup = check_acting_logic(plan, prompt(*rows, pre=header))["props"]["杯子"]
        self.assertEqual(cup["actor"], "A03")

    def test_two_hands_cannot_also_do_another_task(self):
        prefix = "F000–F099 A01 双手始终托着唯一的点心盒，"
        for other in ["同时用右手推开门", "同时用左手整理衣摆", "右手轻轻拉开木门"]:
            with self.subTest(other=other), self.assertRaisesRegex(ActingLogicError, "双手占用冲突"):
                check_acting_logic({}, prompt(prefix + other + "。"))
        with self.assertRaisesRegex(ActingLogicError, "双手占用冲突"):
            check_acting_logic({}, prompt(prefix + "先把钥匙转托在左臂，同时右手推开门。"))
        with self.assertRaisesRegex(ActingLogicError, "F32"):
            check_acting_logic({}, prompt("F000–F099 F032 A01双手捧着P219。F032 A01右手拿起P109。"))
        with self.assertRaisesRegex(ActingLogicError, "双手占用冲突"):
            check_acting_logic({}, prompt("F000–F079 双手始终托着唯一的点心盒，同时用右手推开门。"))
        for lines in [
            [prefix + "先把盒转托在左臂，再用右手推开门。"],
            [prefix + "同时A02用右手推门。"],
            [prefix + "同时不能用右手整理衣摆。"],
            ["F000–F099 A01不要演成双手始终托着点心盒，同时用右手推开门。"],
            ["F000–F099 错误示范：A01双手始终托着点心盒，同时用右手推开门。"],
            ["F000–F099 A01双手托着点心盒同时A02右手推开门。"],
            ["F000–F023 A01 双手始终托着点心盒。", "F024–F047 A01右手整理衣摆。"],
            ["F000–F099 F012 A01双手捧着P219。F032 A01右手拿起P109。"],
            ["F000–F099 A01双手捧着P219，同时右手握住P219。"],
        ]:
            with self.subTest(lines=lines):
                check_acting_logic({}, prompt(*lines))

    def test_explicit_order_visibility_and_reserved_dialogue(self):
        c = {"acting_logic": {"before": [{"first": "木铲落稳", "then": "抬手拥抱"}]}}
        with self.assertRaises(ActingLogicError):
            check_acting_logic(c, prompt("F000–F010 A02 抬手拥抱。", "F011–F023 木铲落稳。"))
        check_acting_logic(c, prompt("F000–F010 木铲落稳。", "F011–F023 A02 抬手拥抱。"))
        with self.assertRaises(ActingLogicError):
            check_acting_logic({}, prompt("F000–F023 A01 说“饭要糊了”。", pre="“饭要糊了”留到下一镜。"))
        plan = {
            "director_contract": {
                "white_model": {"performance_windows": [{"arrivals": {"A02": {"frame": 74}}}]}
            }
        }
        with self.assertRaises(ActingLogicError):
            check_acting_logic(plan, prompt("F000–F110 F040 A02 面部清晰可见。"))
        check_acting_logic(plan, prompt("F000–F110 F040 A02 在画外说话。F074 A02 面部清晰可见。"))


if __name__ == "__main__":
    unittest.main()
