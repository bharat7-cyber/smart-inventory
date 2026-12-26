from services.catalog.catalog_service import catalog_service
from services.search.global_search_service import global_search_service

class ProductContextService:

    async def prepare(self, product_name):

        image = catalog_service.search(product_name)

        if image:
            print("FOUND IN CATALOG")
            return image

        global_product = await global_search_service.search_product(
    product_name
)

        if not global_product:
         return None

        return global_product.get("image_url")

product_context_service = ProductContextService()