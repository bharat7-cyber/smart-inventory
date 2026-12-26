import re

class ExpiryService:

    def extract_expiry(self,text):

        patterns = [
            r"\d{2}/\d{2}/\d{4}",
            r"\d{2}-\d{2}-\d{4}",
        ]

        for pattern in patterns:

            match = re.search(
                pattern,
                text
            )

            if match:
                return match.group()

        return None

expiry_service = ExpiryService()