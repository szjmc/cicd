from types import SimpleNamespace
from unittest.mock import patch

from app.skills.builtin import SelectionAnalyzeSkill


def test_selection_skill_forwards_weights():
    ctx = SimpleNamespace(db=object(), org_id=1, user_id=2)
    weights = {"market_trend": 0.8}
    with patch("app.agents.product_selection.service.ProductSelectionService") as svc:
        svc.return_value.analyze.return_value = {"has_data": True}
        assert SelectionAnalyzeSkill().execute(ctx, {"profile_id": 7, "weights": weights}) == {"has_data": True}
        svc.return_value.analyze.assert_called_once_with(7, weights)
