"""Read physical WMS stock by warehouse and canonical barcode.

No marketplace account is inferred from box prefixes or warehouse names.
The caller must configure a same-scope comparison against accounting data.
"""
from ..models import Nomenclature, Warehouse
from ..blueprints.shipment_plan import _stock_by_nomenclature
from .wb_monitoring_reconciliation import StockLine


def physical_stock_rows(warehouse_scopes):
    """warehouse_scopes: {warehouse_id: (account, external_location)}.
    Require explicit mapping; include only active, physical WMS warehouses.
    """
    result = []
    seen = set()
    for warehouse_id, (account, location) in warehouse_scopes.items():
        scope = (account, location)
        if scope in seen or not account or not location:
            raise ValueError("Duplicate or missing warehouse scope")
        seen.add(scope)
        warehouse = Warehouse.query.filter_by(id=warehouse_id, is_active=True, marketplace=None).first()
        if warehouse is None:
            raise ValueError("Unknown or non-physical warehouse")
        quantities = _stock_by_nomenclature([warehouse.id])
        if not quantities:
            continue
        items = Nomenclature.query.filter(Nomenclature.id.in_(quantities)).all()
        if len(items) != len(quantities):
            raise ValueError("Stock has unmatched nomenclature")
        result.extend(StockLine(account, location, item.barcode, quantities[item.id])
                      for item in items)
    return result
