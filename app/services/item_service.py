from app.models import item as item_model


class ItemService:
    @staticmethod
    def list_items() -> dict:
        return {"items": item_model.get_all()}
