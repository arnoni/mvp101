import pytest
from pydantic import ValidationError

from app.api.routes import _map_user_report_to_ugc, generate_ugc_dedup_fields
from app.schemas.user_reports import UserReportRequest


@pytest.mark.parametrize("nearby,result", [(True, True), (True, False), (True, None), (False, True)])
def test_proximity_is_optional_and_outside_dedup(nearby, result):
    request = UserReportRequest(
        lat=16.05, lon=108.2, report_type="active",
        is_nearby_now=nearby, device_within_100m=result,
    )
    report = _map_user_report_to_ugc(request)
    assert report._device_within_100m is (result if nearby else None)
    request.device_within_100m = None
    assert generate_ugc_dedup_fields(report) == generate_ugc_dedup_fields(
        _map_user_report_to_ugc(request)
    )


def test_proximity_rejects_non_boolean():
    with pytest.raises(ValidationError):
        UserReportRequest(lat=16.05, lon=108.2, report_type="active", device_within_100m="true")
