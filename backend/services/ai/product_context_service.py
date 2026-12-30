from services.catalog.catalog_service import catalog_service

class ProductContextService:

    async def prepare(self, product_name):

        image = catalog_service.search(product_name)

        if image:
            print("FOUND IN CATALOG")
            return image

        # No online image lookup: detection does not need a reference image.
        return None

product_context_service = ProductContextService()