"""Contract tests for the three-level menu/page/button permission model."""
from app.services.menu_permission_catalog import (
    MENU_CATALOG,
    button_permission_code,
    expand_api_permissions,
    menu_permission_code,
    pages,
    permission_specs,
    ui_codes_for_api_permissions,
    ui_permission_codes,
)
from app.services.seed_service import PERMISSIONS


def test_catalog_page_and_button_codes_are_unique_and_backed_by_api_permissions():
    specs = permission_specs()
    codes = [row[0] for row in specs]
    assert len(codes) == len(set(codes))
    assert len(ui_permission_codes()) == len(codes)

    seeded = {row[0] for row in PERMISSIONS}
    referenced = set()
    for _, page in pages():
        if page["path"] != "/":
            assert menu_permission_code(page["path"]).startswith("menu:")
        if page.get("apiPermission"):
            referenced.add(page["apiPermission"])
        for action in page.get("actions", []):
            referenced.add(action["apiPermission"])
            assert button_permission_code(page["path"], action["key"]).startswith("button:")
    assert referenced <= seeded
    assert len(MENU_CATALOG["groups"]) >= 1


def test_selecting_page_or_button_expands_its_api_permission():
    page_code = menu_permission_code("/data-hub/import")
    import_button = button_permission_code("/data-hub/import", "run-import")
    selected = {page_code, import_button}
    expanded = expand_api_permissions(selected)
    assert "datahub:view" in expanded
    assert "datahub:import:run" in expanded
    assert selected <= expanded


def test_legacy_role_backfill_is_limited_to_granted_api_capabilities():
    granted = ui_codes_for_api_permissions({"product:view", "selection:manage"})
    assert menu_permission_code("/product-selection/workbench") in granted
    assert menu_permission_code("/commerce/products") in granted
    assert button_permission_code("/product-selection/workbench", "manage-selection") in granted
    assert menu_permission_code("/system/users") not in granted
    assert button_permission_code("/system/users", "create-user") not in granted
