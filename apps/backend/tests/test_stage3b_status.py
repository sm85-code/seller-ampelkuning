"""Regressions for EasyBoss workflow vs marketplace lifecycle, no writes."""
import pytest
from seller.mcp_read import normalized_status, output
from seller.mcp_catalog import resolve

@pytest.mark.parametrize("row,tab,expected", [
    ({"platform":"shopee","platformOrderStatus":"PROCESSED","platformPackageStatus":"LOGISTICS_REQUEST_CREATED","appPackageOperateStatus":"wait_audit"},"all","to_process"),
    ({"platform":"shopee","platformOrderStatus":"PROCESSED","appPackageOperateStatus":"wait_ship"},"all","to_ship"),
    ({"platform":"shopee","platformOrderStatus":"PROCESSED","platformPackageStatus":"LOGISTICS_REQUEST_CREATED","appPackageOperateStatus":"wait_audit","logisticsNo":"TEST-TRACK"},"waitProcess","to_ship"),
    ({"platform":"shopee","platformOrderStatus":"PROCESSED","platformPackageStatus":"LOGISTICS_REQUEST_CREATED","appPackageOperateStatus":"wait_audit","logisticsNo":"TEST-TRACK","cancelOrder":1},"waitProcess","cancelled"),
    ({"platform":"shopee","platformOrderStatus":"TO_RETURN","appPackageOperateStatus":"ship_success"},"closed","return"),
    ({"platform":"tiktok","platformOrderStatus":"DELIVERED","platformPackageStatus":"COMPLETED"},"all","completed"),
    ({"platform":"tiktok","platformOrderStatus":"DELIVERED"},"finished","completed"),
    ({"platform":"tiktok","platformOrderStatus":"DELIVERED"},"all","shipping"),
    ({"platform":"lazada","platformOrderStatus":"shipped_back_success","platformPackageStatus":"shipped_back_success"},"closed","return"),
    ({"platform":"lazada","platformOrderStatus":"confirmed"},"finished","completed"),
    ({"platform":"shopee","platformOrderStatus":"UNPAID"},"all","unpaid"),
    ({"platform":"shopee","platformOrderStatus":"READY_TO_SHIP"},"all","to_process"),
    ({"platform":"shopee","platformOrderStatus":"SHIPPED","appPackageOperateStatus":"ship_success"},"all","shipping"),
    ({"platform":"shopee","platformOrderStatus":"COMPLETED","appPackageOperateStatus":"ship_success"},"all","completed"),
    ({"platform":"shopee","platformOrderStatus":"CANCELLED","appPackageOperateStatus":"wait_audit"},"closed","cancelled"),
    ({"platform":"shopee","platformOrderStatus":"COMPLETED","returnOrder":1},"closed","return"),
    ({"platform":"shopee","platformOrderStatus":"READY_TO_SHIP","cancelOrder":True},"all","cancelled"),
    ({"platform":"tiktok","platformOrderStatus":"AWAITING_COLLECTION","returnOrder":"0"},"all","to_ship"),
    ({"platform":"tiktok","platformOrderStatus":"AWAITING_SHIPMENT"},"all","to_process"),
    ({"platform":"tiktok","platformOrderStatus":"IN_TRANSIT"},"all","shipping"),
    ({"platform":"lazada","platformOrderStatus":"pending","platformPackageStatus":"ready_to_ship"},"all","to_ship"),
    ({"platform":"lazada","platformOrderStatus":"delivered"},"all","completed"),
    ({"platform":"lazada","platformOrderStatus":"pending","platformPackageStatus":"packed"},"all","to_ship"),
    ({"platform":"lazada","platformOrderStatus":"pending","platformPackageStatus":"canceled"},"closed","cancelled"),
    ({"platform":"lazada","platformOrderStatus":"pending"},"all","to_process"),
    ({"platformPackageStatus":"shipped"},"all","shipping"),
    ({"appPackageOperateStatus":"ship_success"},"all","unknown"),
    ({"appPackageOperateStatus":"ship_success"},"finished","completed"),
    ({"appPackageOperateStatus":"ship_success"},"waitReceiverConfirm","shipping"),
    ({"appPackageOperateStatus":"wait_audit"},"closed","unknown"),
    ({"appPackageOperateStatus":"wait_audit"},"waitProcess","to_process"),
    ({"appPackageOperateStatus":"wait_ship"},"waitShip","to_ship"),
    ({}, "submitPlatform", "to_ship"),
])
def test_status(row,tab,expected):
    assert normalized_status(row,tab)==expected

def test_projection():
    _,args=resolve("orders",{"platform":"shopee","tab":"all"})
    raw={"total":1,"packageList":[{"shopId":"s","opOrderPackageId":"p",
        "appPackageOperateStatus":"ship_success","returnOrder":0,
        "orderInfo":{"platformOrderSn":"o","platform":"shopee","platformOrderStatus":"COMPLETED",
                     "orderAmount":"50000.00","buyerName":"private","email":"private"}}]}
    row=output("orders",raw,args,[])["orders"][0]
    assert row["order_status"]=="completed"
    assert row["platformOrderStatus"]=="COMPLETED"
    assert row["appPackageOperateStatus"]=="ship_success"
    assert "buyerName" not in row and "email" not in row
    _,args=resolve("order_detail",{"order_number":"o"})
    assert output("order_detail",raw,args,[])["orders"][0]["order_status"]=="completed"
