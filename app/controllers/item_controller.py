from app.services.item_service import ItemService
from app.views import json_view


class ItemController:
    @staticmethod
    def handle_get(path: str) -> tuple[int, dict[str, str], bytes] | None:
        if path == "/api/items":
            data = ItemService.list_items()
            return json_view.render(200, data)
        return None
