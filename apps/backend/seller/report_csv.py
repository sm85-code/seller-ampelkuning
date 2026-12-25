"""CSV projection of already scoped and projected detailed report rows."""
import csv
from io import StringIO
from seller.order_export import csv_cell

COLUMNS={
    "report_product_status":("rows",("dt","dtDisplay","itemCount","onSaleItemCount","orderItemCount","onSaleItemIncCount")),
    "report_sales_distribution":("distribution",("label","rate")),
    "report_product_sales":("products",("platformItemId","shopId","saleCount","accountCurrencySaleAmount","payOrderCount",
        "refundOrderCount","refundItemCount","accountCurrencyRefundOrderAmount","refundItemRate","platform","title","platformItemNum","shopName")),
    "report_store_sales":("stores",("shopId","shopName","buyerCount","orderCount","accountCurrencyOrderAmount","payBuyerCount",
        "payOrderCount","accountCurrencyPayOrderAmount","accountCurrencyPaidOrderAmount","refundBuyerCount","refundOrderCount",
        "accountCurrencyRefundOrderAmount","validOrderCount")),
}

def export_report(key,data):
    row_key,fields=COLUMNS[key]
    rows=data[row_key]
    stream=StringIO()
    writer=csv.writer(stream)
    writer.writerow(fields)
    writer.writerows([csv_cell(row.get(k)) for k in fields] for row in rows)
    return {**{k:v for k,v in data.items() if k!=row_key},"csv":stream.getvalue(),"columns":list(fields),"row_count":len(rows)}
