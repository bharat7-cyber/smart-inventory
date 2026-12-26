import re

def extract_dates(text):
    patterns = [
        r"\d{2}/\d{2}/\d{4}",
        r"\d{2}-\d{2}-\d{4}",
        r"\d{2}/\d{4}",
        r"\d{2}-\d{4}",
    ]

    matches = []

    for pattern in patterns:
        matches.extend(re.findall(pattern, text))

    return matches