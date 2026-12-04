"""Step 8 简化测试：C-15..C-17（直接验证判定逻辑，不依赖复杂数据构造）。"""

import unittest
from malf.service import _derive_box_type


class TestFlashConsolidationLogic(unittest.TestCase):
    """C-15..C-17：consolidation_birth_bar 与 box_type 乙口径判定逻辑。"""

    def test_c15_flash_logic_adjacent_bars(self):
        """C-15：闪破判定逻辑（birth_bar == consolidation_birth_bar + 1）。"""
        # 场景：成立根 = 5，出生根 = 6（紧邻）
        result = _derive_box_type(birth_bar=6, consolidation_birth_bar=5)
        self.assertEqual(result, "闪破", "成立根紧邻出生根应判定为闪破")
        
        # 场景：成立根 = 10，出生根 = 11（紧邻）
        result = _derive_box_type(birth_bar=11, consolidation_birth_bar=10)
        self.assertEqual(result, "闪破")
        
        # 边界：成立根 = 0，出生根 = 1（首根紧邻）
        result = _derive_box_type(birth_bar=1, consolidation_birth_bar=0)
        self.assertEqual(result, "闪破")

    def test_c16_consolidation_logic_gap_two_or_more(self):
        """C-16：盘整判定逻辑（birth_bar >= consolidation_birth_bar + 2）。"""
        # 场景：成立根 = 5，出生根 = 7（间隔1根）
        result = _derive_box_type(birth_bar=7, consolidation_birth_bar=5)
        self.assertEqual(result, "盘整", "间隔 ≥1 根应判定为盘整")
        
        # 场景：成立根 = 5，出生根 = 10（间隔4根）
        result = _derive_box_type(birth_bar=10, consolidation_birth_bar=5)
        self.assertEqual(result, "盘整")
        
        # 边界：成立根 = 0，出生根 = 2（间隔1根）
        result = _derive_box_type(birth_bar=2, consolidation_birth_bar=0)
        self.assertEqual(result, "盘整")

    def test_c17_null_handling(self):
        """C-17：consolidation_birth_bar 为 None 时返回 None（非出生记录）。"""
        result = _derive_box_type(birth_bar=5, consolidation_birth_bar=None)
        self.assertIsNone(result, "非出生记录应返回 None")
        
        # 任意 birth_bar 值，只要 consolidation_birth_bar 是 None
        result = _derive_box_type(birth_bar=100, consolidation_birth_bar=None)
        self.assertIsNone(result)

    def test_invalid_gap_should_not_occur(self):
        """边界验证：birth_bar < consolidation_birth_bar + 1 不应出现（P20 保证）。
        
        由于 P20 "停一根"机制，出生根不可能早于或等于成立根。
        此测试仅验证函数在异常输入下的行为（实际不应触发）。
        """
        # 异常：出生根 = 成立根（同根，P20 下不可能）
        result = _derive_box_type(birth_bar=5, consolidation_birth_bar=5)
        self.assertEqual(result, "盘整", "birth_bar == consolidation_birth_bar，不满足闪破条件")
        
        # 异常：出生根 < 成立根（时序倒置，逻辑错误）
        result = _derive_box_type(birth_bar=3, consolidation_birth_bar=5)
        self.assertEqual(result, "盘整", "birth_bar < consolidation_birth_bar，不满足闪破条件")


if __name__ == "__main__":
    unittest.main()
